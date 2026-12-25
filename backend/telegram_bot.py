"""Telegram bot: drivers use it instead of the phone page, the company admin gets a daily summary.

OFF BY DEFAULT. It only runs when both are set in the environment:
    TELEGRAM_ENABLED=1
    TELEGRAM_BOT_TOKEN=<token from @BotFather>            (never commit it; .env or the host's settings)
and, for the webhook, TELEGRAM_WEBHOOK_SECRET=<random string> (Telegram sends it back in a header; without it every
update is refused). Optional: TELEGRAM_BOT_USERNAME, so the driver page can open the bot with the code filled in, and
TELEGRAM_SUMMARY_AT=18:00 (UTC) for the admin's daily summary. Setup: DEPLOY.md.

How people connect (no passwords over Telegram):
  1. The driver makes a one-time code on the driver page, or the company admin makes one on the Settings page.
  2. The person sends the bot: /start 12345678   (the code works once, for 15 minutes).

Everything a driver does goes through the same World functions as the phone page, so the same rules apply. Texts in LV, RU
and EN: telegram_texts.py.

Safety:
  - Private chats of linked, active accounts only. The account, its role and vehicle are read again for every update.
  - Nothing happens twice: update ids that were handled are saved, and so is the one set of buttons per chat that still
    works. It belongs to one vehicle, order and step, and is used up by the first tap. A typed command that arrives more
    than 10 minutes late does nothing.
  - What a driver writes is data (untrusted.py): a receiver's name or a note, never an instruction to an AI.
  - Logs get the kind of an error only: an error's text can carry the token (it is in every address) or a message.

Updates arrive at POST /api/telegram/webhook (Telegram -> FleetMind). Replies go out through a transport: HttpTransport
calls the Telegram Bot API; the tests use FakeTransport and made-up updates, never the network.

Bot API 10.5 (read December 2026):
  https://core.telegram.org/bots/features#deep-linking      t.me/<bot>?start=CODE makes Telegram send "/start CODE"
  https://core.telegram.org/bots/api#update             update_id, message, edited_message (live location), callback_query
  https://core.telegram.org/bots/api#setwebhook         secret_token, allowed_updates; any answer but 2xx is sent again
  https://core.telegram.org/bots/api#sendmessage        at most 4096 characters
  https://core.telegram.org/bots/api#inlinekeyboardbutton   callback_data: 1-64 bytes
  https://core.telegram.org/bots/api#answercallbackquery    at most 200 characters
  https://core.telegram.org/bots/api#getfile            files up to 20 MB (we take photos.MAX_BYTES)
  https://core.telegram.org/bots/api#location           live_period, horizontal_accuracy (m), heading (1-360)
  https://core.telegram.org/bots/api#setmycommands

Tell Telegram where FleetMind is, once, with the settings above in the environment:
    python -m backend.telegram_bot connect https://<your FleetMind>
"""
import logging
import os
import re
import secrets
import sys
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timezone

from . import audit, auth, photos
from .db import NotActive
from .errorlog import note
from .sim import MOVING, World, clock_str
from .telegram_texts import EN, LANGS, TEXTS, language
from .trackers.base import Reading, number
from .untrusted import for_prompt, plain

log = logging.getLogger(__name__)
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)       # at INFO they write every address, so also the token

LINK_TTL_S = 15 * 60
CODE_DIGITS = 8
CODES = auth.LoginLimiter(max_fails=6, window_s=LINK_TTL_S)      # wrong codes per chat, in every company together
SENT_KEY = "telegram_summary_day"        # the day of the last daily summary
SEEN_KEY, KEEP_SEEN = "telegram_seen", 300       # update ids that were handled
CHATS_KEY = "telegram_chats"             # {chat: {"token", "at", "ask", "last", "problem"}}, see Bot._menu
LANGS_KEY = "telegram_langs"             # {username: "lv" | "ru" | "en"}
LATE_S, ASK_S, PROBLEM_S = 600, 600, 60
LAST_ORDER_S = 2 * 3600                  # photos can still be added to the order that was just delivered
PHONE_S = 15 * 60                        # one phone at a time gives a vehicle's position
MAX_ACCURACY_M = 200
MAX_UPDATE = 1_000_000                   # bytes
UPDATES = ["message", "edited_message", "callback_query"]
HELP_DRIVER, HELP_ADMIN, HELP_NEW = EN["help_driver"], EN["help_admin"], EN["help_new"]
BAD_CODE, OFF_TEXT = EN["bad_code"], EN["off"]

_NUM = r"\d+(?:[.,\s]\d{3})*(?:[.,]\d+)?"
_CUR = r"(?:€|\b(?:eur|euro|eiro)\b|\bевро\b)"
_MONEY = re.compile(rf"(?:{_CUR}\s?-?{_NUM})|(?:{_NUM}\s?(?:€|(?:eur|euro|eiro|евро)\b)(?![\s-]?(?:pal|пал)))", re.I)


def enabled(env=None):
    env = os.environ if env is None else env
    return (env.get("TELEGRAM_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on") \
        and bool((env.get("TELEGRAM_BOT_TOKEN") or "").strip())


def start_link(code, env=None):
    """The address that opens the bot with the code filled in, or None if TELEGRAM_BOT_USERNAME isn't set."""
    name = ((os.environ if env is None else env).get("TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    return f"https://t.me/{name}?start={code}" if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", name) else None


def no_money(text):
    """Amounts someone wrote into an order or an alert don't go to Telegram ("33 EUR pallets" stays)."""
    return _MONEY.sub("··", text)


# ---------------- what an update says ----------------
@dataclass
class Message:
    chat: int
    update_id: int | None = None
    code: str | None = None          # Telegram's language_code
    text: str = ""
    button: str | None = None        # the data of the tapped button
    press: str | None = None         # the id of that tap, to answer it
    file: dict | None = None         # {"id", "unique", "size"} of a photo, or {} for a file that is no photo
    place: dict | None = None        # a location
    edited: bool = False
    at: float | None = None          # when it was sent or last edited, seconds since 1970

    @property
    def late(self):
        return self.at is not None and time.time() - self.at > LATE_S


def _dict(x):
    return x if isinstance(x, dict) else {}


def _int(x):
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def _file(msg):
    sizes = msg.get("photo")
    if isinstance(sizes, list) and sizes:
        sizes = [s for s in sizes if isinstance(s, dict) and isinstance(s.get("file_id"), str)]
        fits = [s for s in sizes if (_int(s.get("file_size")) or 0) <= photos.MAX_BYTES]
        best = max(fits or sizes, key=lambda s: _int(s.get("width")) or 0, default=None)
    else:
        best = msg.get("document")
        if not isinstance(best, dict):
            return None
        if not str(best.get("mime_type") or "").startswith("image/") or not isinstance(best.get("file_id"), str):
            return {}
    return best and {"id": best["file_id"], "unique": str(best.get("file_unique_id") or best["file_id"])[:64],
                     "size": _int(best.get("file_size")) or 0}


def read(update):
    """A Message, or None for everything the bot doesn't take: groups, channels, other bots, other kinds of update."""
    update = _dict(update)
    tap, edit = _dict(update.get("callback_query")), _dict(update.get("edited_message"))
    msg = _dict(tap.get("message")) if tap else edit or _dict(update.get("message"))
    chat, who = _dict(msg.get("chat")), _dict(tap.get("from") if tap else msg.get("from"))
    cid = _int(chat.get("id"))
    # a private chat has the id of its person; groups have negative ids
    if cid is None or cid <= 0 or chat.get("type", "private") != "private" or who.get("is_bot") or who.get("id", cid) != cid:
        return None
    m = Message(cid, _int(update.get("update_id")), who.get("language_code"), edited=bool(edit))
    if tap:
        m.button, m.press = str(tap.get("data") or "")[:64], str(tap.get("id") or "")
        return m
    m.at = number(msg.get("edit_date") if edit else msg.get("date"), 0, 1e11)
    if isinstance(msg.get("location"), dict) and "venue" not in msg:
        m.place = msg["location"]
        return m
    if edit:                       # a changed text or caption is not a new message
        return None
    m.text, m.file = plain(msg.get("text"), 300), _file(msg)
    return m if m.text or m.file is not None else None


# ---------------- to Telegram ----------------
class TooBig(Exception):
    pass


class HttpTransport:
    """Sends through the Telegram Bot API. Only used when the bot is enabled with a real token."""
    def __init__(self, token, transport=None):
        """transport (httpx): for tests."""
        import httpx
        self._token = token
        self._http = httpx.Client(timeout=15, transport=transport, follow_redirects=False)

    def call(self, method, **params):
        """The result, or None if it didn't work. No error leaves here: its text would have the address, so the token."""
        try:
            r = self._http.post(f"https://api.telegram.org/bot{self._token}/{method}", json=params)
            body = r.json() if r.status_code == 200 else {}
            if body.get("ok"):
                note("telegram")
                return body["result"]
            problem = r.status_code
        except Exception as e:  # noqa: BLE001
            problem = type(e).__name__
        note("telegram", problem)
        log.warning("Telegram %s failed (%s)", method, problem)
        return None

    def send(self, chat_id, text, buttons=None):
        """buttons: rows of (label, data)."""
        more = {"reply_markup": {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row]
                                                     for row in buttons]}} if buttons else {}
        return self.call("sendMessage", chat_id=chat_id, text=text, link_preview_options={"is_disabled": True}, **more) is not None

    def answer(self, press_id, text=None):
        """Every tap is answered, or the button keeps waiting on the phone."""
        more = {"text": text[:200], "show_alert": True} if text else {}
        return self.call("answerCallbackQuery", callback_query_id=press_id, **more) is not None

    def get_file(self, file_id, limit):
        """The file's bytes, or None. TooBig if it has more than limit bytes, whatever Telegram says its size is."""
        path = str(_dict(self.call("getFile", file_id=file_id)).get("file_path") or "")
        if not re.fullmatch(r"[\w-][\w./-]{0,300}", path, re.A) or ".." in path:
            return None
        data = b""
        try:
            with self._http.stream("GET", f"https://api.telegram.org/file/bot{self._token}/{path}") as r:
                if r.status_code != 200:
                    log.warning("Telegram file download failed (%s)", r.status_code)
                    return None
                for chunk in r.iter_bytes(65536):
                    data += chunk
                    if len(data) > limit:
                        break
        except Exception as e:  # noqa: BLE001 - see call
            log.warning("Telegram file download failed (%s)", type(e).__name__)
            return None
        if len(data) > limit:
            raise TooBig
        return data


class FakeTransport:
    """For tests and local trials: keeps what would have been sent."""
    def __init__(self):
        self.sent, self.buttons, self.answers, self.files = [], [], [], {}

    def send(self, chat_id, text, buttons=None):
        self.sent.append((chat_id, text))
        self.buttons.append(buttons or [])
        return True

    def answer(self, press_id, text=None):
        self.answers.append((press_id, text))
        return True

    def get_file(self, file_id, limit):
        data = self.files.get(file_id)
        if data is not None and len(data) > limit:
            raise TooBig
        return data


def route(bots, update):
    """One Telegram bot serves every company: {company id: Bot}. A chat belongs to the company of the account it is
    linked to, and a new chat to the company whose admin made its code. Anybody else only gets the how-to text."""
    m = read(update)
    if m is None:
        return None
    chat, words = str(m.chat), m.text.split()
    if len(words) >= 2 and _command(words[0]) == "/start" and not CODES.retry_after(chat, chat):
        new = next((b for b in bots.values() if b.has_code(words[1])), None)
        if new:
            reply = new.handle(update)
            if chat in new.links():
                for b in bots.values():
                    if b is not new:
                        b.unlink(chat)                  # one chat, one company
            return reply
    mine = next((b for b in bots.values() if chat in b.links()), None)
    return mine.handle(update) if mine else next(iter(bots.values())).stranger(m)


def forget(store, bot, username, note=None):
    """Cut an account's Telegram link and its unused codes: disconnected by the admin, disabled, or another role or vehicle.
    Works while the bot is off (bot None) too, so an old link doesn't come back when it is turned on. A new code connects
    again. True if it was connected. note: for the audit log, if it was."""
    if bot:
        bot.drop_codes(username)
    with bot.lock if bot else threading.Lock():         # waits for a tap that is being handled
        saved = store.get_settings({"telegram_links": {}, CHATS_KEY: {}})
        links, chats = saved["telegram_links"] or {}, saved[CHATS_KEY] or {}
        gone = {c for c, u in links.items() if u == username}
        if gone:
            store.set_setting("telegram_links", {c: u for c, u in links.items() if c not in gone}, by="User management",
                              note=lambda _: note)
            store.set_setting(CHATS_KEY, {c: s for c, s in chats.items() if c not in gone}, by="User management")
        return bool(gone)


def linked(store):
    """The usernames that are connected, also while the bot is off."""
    return sorted(set((store.get_settings({"telegram_links": {}})["telegram_links"] or {}).values()))


def account_lang(store, username):
    """The language chosen for this account, on any page or in Telegram, or None. The same for every role."""
    return language((store.get_settings({LANGS_KEY: {}})[LANGS_KEY] or {}).get(username))


def save_lang(store, bot, username, lang, by):
    """One language per account: the dashboard, the driver page and the bot all read and write this one."""
    store.change_setting(LANGS_KEY, lambda old: (old or {}) | {username: lang}, by=by)


def _command(word):
    return word.split("@")[0].lower() if word.startswith("/") else ""       # /job@FleetMindBot


class Bot:
    def __init__(self, world, store, transport, users=None, tracking=None, save=None):
        """users: function(username) -> {"username", "name", "role", "vehicle_id"} or None (store.get_user).
        tracking: the live company's Tracking, None in a simulation. save: Tenant.save, so "Sent" is never lost in a
        crash; it returns False when a newer process has taken over."""
        self.w, self.store, self.transport = world, store, transport
        self._users = users or store.get_user
        self.tracking, self._save = tracking, save or (lambda: True)
        self.lock = threading.RLock()              # one update of this company at a time (not while a photo downloads)
        self._photo_lock = threading.Lock()
        self._codes, self._phones = {}, {}         # code -> (username, until, language); vehicle -> (chat, last heard)
        self._last_summary_day = store.get_settings({SENT_KEY: None})[SENT_KEY]     # not again after a restart

    def get_user(self, username):
        """The account as it is now, or None (also when it is disabled)."""
        u = self._users(username)
        return u if u and u.get("status", "active") == "active" else None

    # ---------- linking a chat to an account ----------
    def drop_codes(self, username):
        with self.lock:
            self._codes = {c: v for c, v in self._codes.items() if v[0] != username}

    def links(self):
        return self._saved("telegram_links")

    def make_code(self, username, lang=None):
        """A new code; an older one for the same account stops working. lang: the page's language, for an account
        that has none yet."""
        with self.lock:
            now = time.time()
            self._codes = {c: v for c, v in self._codes.items() if v[1] > now and v[0] != username}
            code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
            self._codes[code] = (username, now + LINK_TTL_S, language(lang))
        return code

    def has_code(self, code):
        with self.lock:
            hit = self._codes.get(code)
        return bool(hit and hit[1] > time.time())

    def code_open(self, username):
        """Does this account have a code that can still be used?"""
        with self.lock:
            return any(v[0] == username and v[1] > time.time() for v in self._codes.values())

    def unlink(self, chat_id):
        with self.lock:
            links = self.links()
            if username := links.pop(str(chat_id), None):
                note = audit.note(self._users(username), "telegram.disconnect", username, "the chat was connected to another account")
                self.store.set_setting("telegram_links", links, by="Telegram bot", note=lambda _: note)
                self._set_chat(chat_id, None)

    def stranger(self, m):
        """A chat that is linked to no company: say how to connect, nothing else."""
        if m.press:
            self.transport.answer(m.press)
        if m.edited:
            return None
        words, t = m.text.split(), TEXTS[language(m.code) or "en"]
        reply = self._wrong_code(m, t) if len(words) > 1 and _command(words[0]) == "/start" else t["help_new"]
        self.transport.send(m.chat, reply)
        return reply

    def _wrong_code(self, m, t):
        chat = str(m.chat)
        wait = CODES.retry_after(chat, chat)
        if wait:
            return t["too_many"].format(n=-(-wait // 60))
        CODES.failed(chat, chat)
        return t["bad_code"]

    def _use_code(self, code):
        """(username, language), or (None, None)."""
        hit = self._codes.pop(code, None)
        return (hit[0], hit[2]) if hit and hit[1] > time.time() else (None, None)

    def _link(self, chat_id, username, note=None):
        old = self.links()
        links = {c: u for c, u in old.items() if u != username}      # one chat per account
        links[str(chat_id)] = username
        self.store.set_setting("telegram_links", links, by="Telegram bot", note=lambda _: note)
        chats = {c: s for c, s in self._saved(CHATS_KEY).items() if c in links and c != str(chat_id)}
        self.store.set_setting(CHATS_KEY, chats, by="Telegram bot")

    def user_for(self, chat_id):
        username = self.links().get(str(chat_id))
        return self.get_user(username) if username else None

    # ---------- what is kept, so a restart changes nothing ----------
    def _saved(self, key):
        return dict(self.store.get_settings({key: {}})[key] or {})

    def _chat(self, chat):
        return self._saved(CHATS_KEY).get(str(chat)) or {}

    def _set_chat(self, chat, fields):
        """Change these fields of a chat's state; None forgets the chat."""
        chats = self._saved(CHATS_KEY)
        old = chats.pop(str(chat), {})
        if fields is not None:
            chats[str(chat)] = old | fields
        self.store.set_setting(CHATS_KEY, chats, by="Telegram bot")

    def _first_time(self, update_id):
        """False if this update was handled before. It is noted before anything is done: at worst a crash loses a tap,
        and the driver taps again; it never counts twice."""
        if update_id is None:
            return True
        with self.lock:
            seen = list(self.store.get_settings({SEEN_KEY: []})[SEEN_KEY] or [])
            if update_id in seen:
                return False
            try:
                self.store.set_setting(SEEN_KEY, (seen + [update_id])[-KEEP_SEEN:], by="Telegram bot")
            except NotActive:
                pass                                 # handle() says that the company is off, and does nothing
            return True

    # ---------- languages ----------
    def _lang(self, m, user):
        """The one chosen for the account, else the one of their Telegram."""
        return (user and account_lang(self.store, user["username"])) or language(m.code) or "en"

    def _set_lang(self, username, lang):
        save_lang(self.store, self, username, lang, by="Telegram bot")

    # ---------- incoming ----------
    def handle(self, update):
        """One Telegram update (dict). Sends the reply and returns its text (None when there is nothing to answer)."""
        m = read(update)
        if m is None:
            return None
        if m.edited:                       # live location moves on. Repeats are harmless: Track drops them
            return self._location(m)
        if not self._first_time(m.update_id):
            return None
        if not self.company_on():
            reply = TEXTS[language(m.code) or "en"]["off"]
        elif m.place is not None:
            reply = self._location(m)
        elif m.file is not None:
            reply = self._photo(m)
        else:
            with self.lock:
                reply = self._press(m) if m.button is not None else self._reply(m)
        text, buttons, toast = reply if isinstance(reply, tuple) else (reply, None, False)
        text = no_money(text)[:4096]
        if m.press:
            self.transport.answer(m.press, text if toast else None)
        if not toast:
            self.transport.send(m.chat, text, buttons)
        return text

    def _reply(self, m):
        """A typed message: (text, buttons, False) or just the text."""
        user = self.user_for(m.chat)
        t = TEXTS[self._lang(m, user)]
        word, _, arg = m.text.partition(" ")
        cmd, arg = _command(word), arg.strip()
        if cmd == "/start" and arg:
            return self._connect(m, arg.split()[0], t)
        if not user:
            return t["help_new"]
        if user["role"] not in ("driver", "logistics_admin"):
            return t["other_role"]
        if cmd == "/language":
            if language(arg):
                self._set_lang(user["username"], language(arg))
                return self._home(m, user, TEXTS[language(arg)]["language_set"])
            return self._languages(t)
        if user["role"] == "logistics_admin":
            return daily_summary(self.w, self._lang(m, user)) if cmd == "/summary" else (t["help_admin"], self._admin_buttons(t), False)
        return self._driver(m, user, t, cmd, arg)

    def _connect(self, m, code, t):
        chat = str(m.chat)
        username, lang = (None, None) if CODES.retry_after(chat, chat) else self._use_code(code)
        user = self.get_user(username) if username else None
        if not user:
            return self._wrong_code(m, t)
        self._link(m.chat, user["username"], audit.note(user, "telegram.connect", user["username"]))
        # a language chosen on the account wins; without one: the page the code came from, then Telegram's own
        # (kept, because the daily summary has no language_code)
        if not account_lang(self.store, user["username"]) and (lang := lang or language(m.code)):
            self._set_lang(user["username"], lang)
        self.w.add_log("Fleet manager", f"{user['name']} connected Telegram.", "info")
        self._save()
        t = TEXTS[self._lang(m, user)]
        text = t["connected"].format(name=plain(user["name"], 120))
        if user["role"] == "driver" and self._vehicle(user):
            return self._home(m, user, text + "\n" + t["help_driver"] + "\n")
        return text + "\n" + t["help_admin" if user["role"] == "logistics_admin" else "help_driver"]

    # ---------- screens ----------
    @staticmethod
    def _languages(t):
        return t["language"], [[(name, f"lang:{code}") for code, name in LANGS.items()]], False

    @staticmethod
    def _admin_buttons(t):
        return [[(t["b_summary"], "summary")], [(t["b_language"], "language")]]

    def _vehicle(self, user):
        vid = user.get("vehicle_id")
        return vid if vid in self.w.vehicles else None

    def _now(self, vid):
        """[vehicle, order, step]: what a button belongs to. While a route is being worked out, the step it is for."""
        with self.w.lock:
            v = self.w.vehicles[vid]
            return [vid, v["job_id"], (v.get("after_route") if v["status"] == "routing" else None) or v["status"]]

    def _home(self, m, user, first=None, short=False):
        """Today's job with the buttons that work now."""
        t = TEXTS[self._lang(m, user)]
        if user["role"] != "driver":
            return first or t["help_admin"], self._admin_buttons(t), False
        vid = self._vehicle(user)
        if not vid:
            return t["no_vehicle"]
        step = self._now(vid)[2]
        text = job_text(self.w.driver_view(vid), short, self._lang(m, user), step)
        rows = [[k] for k, ok in (("arrived", step in MOVING), ("loaded", step == "loading"),
                                  ("delivered", step == "unloading")) if ok]
        rows.append([k for k, ok in (("break", step in World.BREAKABLE), ("problem", step != "broken")) if ok])
        buttons = self._menu(m.chat, vid, t, rows) + [[(t["b_job"], "job"), (t["b_language"], "language")]]
        return (first + "\n" if first else "") + text, buttons, False

    def _menu(self, chat, vid, t, rows, ask=None):
        """New buttons; every older one of this chat stops working. ask: the bot waits for a text ("receiver" | "problem")."""
        token = secrets.token_hex(6)
        self._set_chat(chat, {"token": token, "at": self._now(vid), "ask": ask and [ask, time.time()]})
        return [[(t[f"b_{k}"], f"{k}:{token}") for k in row] for row in rows if row]

    # ---------- a driver ----------
    def _driver(self, m, user, t, cmd, arg):
        vid, state = self._vehicle(user), self._chat(m.chat)
        if not vid:
            return t["no_vehicle"]
        if cmd in ("/job", "/today"):
            return self._home(m, user)
        ask, asked = state.get("ask") or (None, 0)
        waiting = not cmd and ask and time.time() - asked < ASK_S and state["at"][0] == vid
        if m.late and (waiting or cmd in ("/arrived", "/loaded", "/delivered", "/break", "/problem")):
            return self._home(m, user, t["late"])
        if waiting:
            if ask == "problem":
                return self._problem(m, user, vid, m.text)
            if state["at"] != self._now(vid):
                return self._home(m, user, t["not_now"])
            return self._act(m, user, vid, "delivered", m.text)
        if cmd in ("/arrived", "/loaded", "/delivered", "/break"):
            return self._act(m, user, vid, cmd[1:], arg)
        if cmd == "/problem":
            return self._problem(m, user, vid, arg) if arg else self._ask(m, vid, t, "problem")
        return self._home(m, user, t["help_driver"]) if cmd == "/start" else t["help_driver"]

    def _press(self, m):
        """A tapped button. The ones that change something are "<what>:<token>" and work once."""
        user = self.user_for(m.chat)
        t = TEXTS[self._lang(m, user)]
        what, _, token = m.button.partition(":")
        if not user:
            return t["help_new"]
        if user["role"] not in ("driver", "logistics_admin"):
            return t["other_role"]
        if what == "lang" and token in LANGS:
            self._set_lang(user["username"], token)
            return self._home(m, user, TEXTS[token]["language_set"])
        if what == "language":
            return self._languages(t)
        if user["role"] == "logistics_admin":
            return daily_summary(self.w, self._lang(m, user)) if what == "summary" else (t["help_admin"], self._admin_buttons(t), False)
        vid, state = self._vehicle(user), self._chat(m.chat)
        if not vid:
            return t["no_vehicle"]
        if what == "job":
            return self._home(m, user)
        if not token or token != state.get("token") or state["at"][0] != vid:
            return t["old_button"], None, True
        self._set_chat(m.chat, {"token": None, "ask": None})           # used up, before anything is done
        if what == "cancel":
            return self._home(m, user, t["cancelled"])
        if what == "send":
            return self._problem(m, user, vid, "")
        if what == "problem":
            return self._ask(m, vid, t, "problem")
        if state["at"] != self._now(vid):                               # another order or step since then
            return self._home(m, user, t["not_now"])
        if what == "delivered":
            return self._ask(m, vid, t, "receiver")
        action = "delivered" if what == "no_name" else what
        return self._act(m, user, vid, action) if action in World.DRIVER_ACTIONS else (t["old_button"], None, True)

    def _ask(self, m, vid, t, ask):
        if ask == "receiver":
            return t["who_received"], self._menu(m.chat, vid, t, [["no_name"], ["cancel"]], ask), False
        return t["whats_wrong"], self._menu(m.chat, vid, t, [["send", "cancel"]], ask), False

    def _act(self, m, user, vid, action, receiver=""):
        t = TEXTS[self._lang(m, user)]
        job = self._now(vid)[1]
        proof = {"receiver": plain(receiver, 80) or None, "signed": False, "photos": 0} if action == "delivered" else None
        if not self.w.driver_action(vid, action, by=f"{user['name']} via Telegram", proof=proof, user=user)["ok"]:
            return self._home(m, user, t["not_now"])
        if action == "delivered" and job:
            self._set_chat(m.chat, {"last": [job, vid, time.time()]})
        if not self._save():
            return t["retry"]
        return self._home(m, user, t["done"], short=True)

    def _problem(self, m, user, vid, note):
        """The same as the phone page's "Report a problem" (POST /api/driver/problem)."""
        t = TEXTS[self._lang(m, user)]
        before = self._chat(m.chat).get("problem") or [None, 0]
        with self.w.lock:
            known = self.w.vehicles[vid]["status"] == "broken"
        if not known and not (before[0] == vid and time.time() - before[1] < PROBLEM_S):
            self._set_chat(m.chat, {"problem": [vid, time.time()]})
            note = for_prompt(note, 300)              # also takes phone numbers out: this goes to the activity log
            self.w.add_log("Fleet manager", f"Driver {user['name']} reported a problem on {vid} (Telegram)"
                           + (f": \"{note}\"" if note else "."), "alert")
            team = getattr(self.w, "team", None)
            if team:
                team.trigger("breakdown", vid, source="driver")
            if not self._save():
                return t["retry"]
        return self._home(m, user, t["reported"], short=True)

    # ---------- photos ----------
    def _photo(self, m):
        """Kept like the phone page's (POST /api/driver/photo): on the current order, or the one just delivered."""
        user, vid, t, error = self._photo_from(m)
        if error:
            return error
        big = t["photo_big"].format(n=photos.MAX_BYTES // 1_000_000)
        if not m.file:
            return t["photo_kind"]
        if m.file["size"] > photos.MAX_BYTES:
            return big
        with self._photo_lock:
            jid, error = self._photo_order(m, vid, t)
            if error:
                return error
            if self._has_photo(jid, m.file["unique"]):
                return t["photo_again"].format(job=jid)
            try:
                data = self.transport.get_file(m.file["id"], photos.MAX_BYTES)
            except TooBig:
                return big
            if not data:
                return t["photo_failed"]
            kind = photos.kind_of(data)
            if not kind:
                return t["photo_kind"]
            if self._photo_from(m)[:2] != (user, vid):            # disabled or moved while it was downloading
                return t["photo_failed"]
            try:
                pid = photos.save_for(self.store, jid, data, kind)
            except photos.PhotoStoreError:
                return t["photo_failed"]
            with self.lock:
                if self._photo_from(m)[:2] != (user, vid):
                    return t["photo_failed"]
                if not self.w.add_photo(jid, {"id": pid, "kind": kind, "bytes": len(data), "at": clock_str(self.w.sim),
                                              "by": user["name"], "telegram": m.file["unique"]}):
                    return t["photo_failed"]
        return t["photo_saved"].format(job=jid) if self._save() else t["retry"]

    def _photo_from(self, m):
        """(user, vehicle, texts, error)"""
        user = self.user_for(m.chat)
        t = TEXTS[self._lang(m, user)]
        if not user:
            return None, None, t, t["help_new"]
        vid = self._vehicle(user) if user["role"] == "driver" else None
        return user, vid, t, None if vid else t["no_vehicle" if user["role"] == "driver" else "other_role"]

    def _photo_order(self, m, vid, t):
        with self.w.lock:
            jid = self.w.vehicles[vid]["job_id"]
        if not jid:
            job, on, at = self._chat(m.chat).get("last") or (None, None, 0)
            jid = job if on == vid and time.time() - at < LAST_ORDER_S else None
        if not jid or self.w.photo_order(vid, jid, limit=10 ** 6)[1]:
            return None, t["photo_no_job"]
        if self.w.photo_order(vid, jid, limit=photos.MAX_PER_ORDER)[1]:
            return None, t["photo_max"].format(n=photos.MAX_PER_ORDER)
        return jid, None

    def _has_photo(self, jid, unique):
        with self.w.lock:
            return any(p.get("telegram") == unique for p in (self.w.jobs.get(jid) or {}).get("photos") or [])

    # ---------- live location ----------
    def _location(self, m):
        """Only a live location counts (a single one can be any place picked on the map), and only in a live company. Only
        the first message gets an answer, the updates that follow don't."""
        with self.lock:
            if m.edited and not self.company_on():
                return None
            user = self.user_for(m.chat)
            t = TEXTS[self._lang(m, user)]
            vid = self._vehicle(user) if user and user["role"] == "driver" else None
            if not vid:
                return None if m.edited else self._photo_from(m)[3]
            if not m.place.get("live_period"):
                if self._phones.get(vid, (None,))[0] == m.chat:
                    del self._phones[vid]                      # the last update: sharing has stopped
                return None if m.edited else t["loc_static"]
            answer = self._live(m, vid)
        return None if m.edited else t[answer].format(v=vid)

    def _live(self, m, vid):
        """Into the live GPS path, which judges it like any tracker's reading. Returns the text to answer with."""
        if self.tracking is None or self.w.SIMULATED:
            return "loc_simulation"
        chat, heard = self._phones.get(vid, (None, 0))
        if chat not in (None, m.chat) and time.monotonic() - heard < PHONE_S and str(chat) in self.links():
            return "loc_other"                                 # two drivers of one vehicle: it would jump between them
        lat, lon = number(m.place.get("latitude"), -90, 90), number(m.place.get("longitude"), -180, 180)
        rough = (number(m.place.get("horizontal_accuracy"), 0) or 0) > MAX_ACCURACY_M
        if lat is None or lon is None or m.at is None or rough:
            return "loc_on"
        heading = number(m.place.get("heading"), 1, 360)
        reading = Reading("telegram", datetime.fromtimestamp(m.at, UTC), lat, lon, heading=heading and heading % 360)
        if not self.tracking.take_phone(vid, reading):
            return "loc_tracker"
        self._phones[vid] = (m.chat, time.monotonic())
        return "loc_on"

    # ---------- company settings (Settings page) ----------
    def _settings(self):
        return self.store.get_settings({"telegram_on": True, "telegram_summary_at": None})

    def company_on(self):
        """The company admin can turn Telegram off on the Settings page: no replies, no summary. Also off when FleetMind
        has switched the company off."""
        me = next((c for c in self.store.companies() if c["id"] == self.store.company), None)
        return bool(self._settings()["telegram_on"]) and (me is None or me["status"] == "active")

    def summary_at(self):
        return self._settings()["telegram_summary_at"] or os.getenv("TELEGRAM_SUMMARY_AT", "18:00")

    # ---------- the admin's daily summary ----------
    def send_daily_summary(self):
        """Send today's summary to every linked company admin. Returns how many got it."""
        if not self.company_on():
            return 0
        n, langs = 0, self._saved(LANGS_KEY)
        for chat, username in self.links().items():
            u = self.get_user(username) if chat.isdigit() else None       # a group (negative id) never gets it
            if u and u["role"] == "logistics_admin" \
                    and self.transport.send(int(chat), no_money(daily_summary(self.w, language(langs.get(username)) or "en"))[:4096]):
                n += 1
        return n

    def summary_due(self, now=None, at=None):
        """True once a day, at the company's summary time (Settings; else TELEGRAM_SUMMARY_AT; UTC, default 18:00)
        or later."""
        now = now or datetime.now(timezone.utc)
        at = at or self.summary_at()
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", at.strip())
        hh, mm = (int(m.group(1)), int(m.group(2))) if m else (18, 0)
        if (now.hour, now.minute) < (hh, mm) or self._last_summary_day == now.date().isoformat():
            return False
        self._last_summary_day = now.date().isoformat()
        self.store.set_setting(SENT_KEY, self._last_summary_day, by="Telegram bot")
        return True

    def start(self, every_s=60):
        def loop():
            while not self.w.stopped:
                time.sleep(every_s)
                try:
                    if not self.store.replaced and self.summary_due():
                        self.send_daily_summary()
                except Exception as e:  # noqa: BLE001 - the bot never stops the app
                    log.exception("the daily Telegram summary failed")
                    self.w.add_log("Orchestrator", f"Telegram summary failed: {type(e).__name__}", "alert")
        threading.Thread(target=loop, daemon=True).start()


def job_text(view, short=False, lang="en", step=None):
    """step: Bot._now's; without it, the vehicle's status."""
    t = TEXTS[lang]
    v, job, nxt = view["vehicle"], view["job"], view["next_stop"]
    step = step or v["status"]
    if not job:
        lines = [t["no_job"].format(v=v["id"])]
    else:
        lines = [f"{v['id']}: {t['order']} {job['id']}, {job['weight']:,} kg {plain(job['cargo'], 80)}"
                 + (f" ({t['urgent']})" if job["priority"] == "urgent" else "") + (f" ({t['hazmat']})" if job["hazmat"] else ""),
                 f"{plain(job['pickup'], 80)} -> {plain(job['dropoff'], 80)}, {t['deadline']} {job['deadline']}"]
    if nxt and step in t["stops"]:
        lines.append(f"{t['next']}: {t['stops'][step]} {plain(nxt['name'], 80)}")
    trip = view.get("trip") or {}
    if job and trip.get("eta"):
        lines.append(f"{t['eta']} {trip['eta']}" + (f", {trip['late_min']} {t['late_min']}" if trip.get("on_time") is False else ""))
    if step == "break":
        lines.append(t["on_break"])
    if not short:
        h = view["hours"]
        lines.append(f"{t['drive_left']}: {_hm(h['drive_left_today_min'], t)}")
        if h.get("warning"):
            text = t["hw"].get(h["warning"]["code"], h["warning"]["text"])
            lines.append(text.replace("{t}", _hm(h["warning"]["min"], t)))
    allowed = [k for k, ok in view["allowed"].items() if ok and k != "break"]
    if allowed:
        lines.append(f"{t['you_can']}: " + " ".join(f"/{k}" for k in allowed))
    return "\n".join(lines)


def _hm(minutes, t):
    minutes = max(0, round(minutes))
    return f"{minutes // 60} {t['h']} {minutes % 60:02d}"


def daily_summary(world, lang="en"):
    """Today so far, for the company admin. Operations only: no prices, costs or revenue go to Telegram, and not what
    drivers wrote (the quoted part of an alert). The alerts themselves are in English, like the activity log."""
    t, s = TEXTS[lang], world.snapshot()
    k = s["kpi"]
    waiting = sum(j["status"] == "pending" for j in s["jobs"])
    broken = [v["id"] for v in s["vehicles"] if v["status"] == "broken"]
    alerts = [no_money(re.sub(r'"[^"]*"?', '"…"', e["text"]))[:90] for e in s["log"] if e["kind"] == "alert"][-3:]
    lines = [f"{t['s_title']} ({s['clock']})",
             t["s_delivered"].format(n=k["delivered"], pct=k["on_time_pct"], late=k["late"]),
             t["s_open"].format(n=len(s["jobs"]), waiting=waiting),
             t["s_decisions"].format(n=len(s["approvals"])),
             t["s_auto"].format(n=k["auto_decisions"]),
             t["s_km"].format(n=f"{round(k['km']):,}"),
             f"{t['s_broken']}: {', '.join(broken) if broken else t['s_none']}"]
    if alerts:
        lines.append(f"{t['s_alerts']}: " + " | ".join(alerts))
    if getattr(world, "SIMULATED", False):
        lines.append(t["s_sample"])
    return "\n".join(lines)


# ---------------- once: tell Telegram where FleetMind is ----------------
COMMANDS = {"job": "b_job", "arrived": "b_arrived", "loaded": "b_loaded", "delivered": "b_delivered", "break": "b_break",
            "problem": "b_problem", "language": "b_language"}


def secret_problem(secret):
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", secret):
        return "TELEGRAM_WEBHOOK_SECRET must have 32 to 256 letters, digits, - or _"
    return None


def connect(transport, url, secret):
    """Set the webhook and the command list. Returns what is wrong, or None."""
    if not re.fullmatch(r"https://[\w.-]+(?::\d+)?/?", url, re.A):
        return "give the address of FleetMind, like https://fleetmind.example"
    if problem := secret_problem(secret):
        return problem
    if transport.call("setWebhook", url=url.rstrip("/") + "/api/telegram/webhook", secret_token=secret,
                      allowed_updates=UPDATES, max_connections=10) is None:
        return "Telegram refused the webhook: check TELEGRAM_BOT_TOKEN and the address"
    for lang, t in TEXTS.items():
        more = {} if lang == "en" else {"language_code": lang}
        if transport.call("setMyCommands", commands=[{"command": c, "description": t[k]} for c, k in COMMANDS.items()],
                          scope={"type": "all_private_chats"}, **more) is None:
            return "the webhook is set, but the list of commands isn't: run this again"
    return None


def main(argv):
    if len(argv) != 2 or argv[0] != "connect":
        print("python -m backend.telegram_bot connect https://<your FleetMind>")
        return 2
    if not enabled():
        print("set TELEGRAM_ENABLED=1 and TELEGRAM_BOT_TOKEN first")
        return 1
    problem = connect(HttpTransport(os.environ["TELEGRAM_BOT_TOKEN"].strip()), argv[1],
                      os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip())
    print(problem or "Telegram now sends this bot's messages to FleetMind")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
