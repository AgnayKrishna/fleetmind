"""Telegram bot (skeleton): drivers use it instead of the phone page, the company admin gets a daily summary.

OFF BY DEFAULT. It only runs when both are set in the environment:
    TELEGRAM_ENABLED=1
    TELEGRAM_BOT_TOKEN=<token from @BotFather>            (never commit it; .env or the host's settings)
and, for the webhook, TELEGRAM_WEBHOOK_SECRET=<random string> (Telegram sends it back in a header).
Optional: TELEGRAM_SUMMARY_AT=18:00 (UTC) for the admin's daily summary.

How people connect (no passwords over Telegram):
  1. The company admin makes a one-time code for an account: POST /api/telegram/link-code {"username": "driver"}.
  2. The person sends the bot: /start 123456   (the code works once, for 15 minutes).

Driver commands:   /job (today's job)   /arrived   /loaded   /delivered [receiver name]   /help
Admin commands:    /summary (today so far)   /help
Everything a driver does goes through World.driver_action, the same as the phone page, so the same rules apply.

Updates arrive at POST /api/telegram/webhook (Telegram -> FleetMind). Replies go out through a transport:
HttpTransport calls the Telegram Bot API; the tests use FakeTransport and fake messages, never the network.
"""
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone

from .untrusted import plain

LINK_TTL_S = 15 * 60
SENT_KEY = "telegram_summary_day"        # the day of the last daily summary
HELP_DRIVER = ("FleetMind driver bot\n/job: today's job\n/arrived: arrived at the stop\n/loaded: loading done\n"
               "/delivered [name of the receiver]: delivery done\n/help: this list")
HELP_ADMIN = "FleetMind admin bot\n/summary: today so far\nYou also get a daily summary.\n/help: this list"
HELP_NEW = "Hello! Ask your company admin for a code, then send: /start 123456"
BAD_CODE = "That code isn't valid (codes work once, for 15 minutes). Ask your company admin for a new one."
OFF_TEXT = "Telegram is turned off for your company. Ask your company admin, or use the FleetMind app."


def enabled(env=None):
    env = os.environ if env is None else env
    return (env.get("TELEGRAM_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on") \
        and bool((env.get("TELEGRAM_BOT_TOKEN") or "").strip())


class HttpTransport:
    """Sends through the Telegram Bot API. Only used when the bot is enabled with a real token."""
    def __init__(self, token):
        self._url = f"https://api.telegram.org/bot{token}/sendMessage"

    def send(self, chat_id, text):
        import httpx
        try:
            r = httpx.post(self._url, json={"chat_id": chat_id, "text": text}, timeout=10)
            return r.status_code == 200
        except httpx.HTTPError:
            return False


class FakeTransport:
    """For tests and local trials: keeps what would have been sent."""
    def __init__(self):
        self.sent = []

    def send(self, chat_id, text):
        self.sent.append((chat_id, text))
        return True


def route(bots, update):
    """One Telegram bot serves every company: {company id: Bot}. A chat belongs to the company of the account it is
    linked to, and a new chat to the company whose admin made its code. Anybody else only gets the how-to text."""
    msg = (update or {}).get("message") or {}
    chat = str((msg.get("chat") or {}).get("id"))
    words = str(msg.get("text") or "").split()
    if len(words) >= 2 and words[0].split("@")[0].lower() == "/start":
        new = next((b for b in bots.values() if b.has_code(words[1])), None)
        if new:
            for b in bots.values():
                if b is not new:
                    b.unlink(chat)                  # one chat, one company
            return new.handle(update)
    mine = next((b for b in bots.values() if chat in b.links()), None)
    return mine.handle(update) if mine else next(iter(bots.values())).stranger(update)


def forget(store, bot, username):
    """Cut an account's Telegram link and its unused codes: it was disabled, or got another role or vehicle. Works while
    the bot is off (bot None) too, so an old link doesn't come back when it is turned on. A new code connects again."""
    if bot:
        bot.drop_codes(username)
    links = store.get_settings({"telegram_links": {}})["telegram_links"] or {}
    if username in links.values():
        store.set_setting("telegram_links", {c: u for c, u in links.items() if u != username}, by="User management")


class Bot:
    def __init__(self, world, store, transport, users=None):
        """users: function(username) -> {"username", "name", "role", "vehicle_id"} or None (store.get_user)."""
        self.w, self.store, self.transport = world, store, transport
        self._users = users or store.get_user
        self._codes, self._lock = {}, threading.Lock()
        self._last_summary_day = store.get_settings({SENT_KEY: None})[SENT_KEY]     # not again after a restart

    def get_user(self, username):
        """The account as it is now, or None (also when it is disabled)."""
        u = self._users(username)
        return u if u and u.get("status", "active") == "active" else None

    # ---------- linking a chat to an account ----------
    def drop_codes(self, username):
        with self._lock:
            self._codes = {c: v for c, v in self._codes.items() if v[0] != username}

    def links(self):
        return dict(self.store.get_settings({"telegram_links": {}})["telegram_links"] or {})

    def make_code(self, username):
        code = f"{secrets.randbelow(10 ** 6):06d}"
        with self._lock:
            now = time.time()
            self._codes = {c: v for c, v in self._codes.items() if v[1] > now}
            self._codes[code] = (username, now + LINK_TTL_S)
        return code

    def has_code(self, code):
        with self._lock:
            hit = self._codes.get(code)
        return bool(hit and hit[1] > time.time())

    def unlink(self, chat_id):
        links = self.links()
        if links.pop(str(chat_id), None):
            self.store.set_setting("telegram_links", links, by="Telegram bot")

    def stranger(self, update):
        """A chat that is linked to no company: say how to connect, nothing else."""
        msg = (update or {}).get("message") or {}
        chat, text = (msg.get("chat") or {}).get("id"), str(msg.get("text") or "").split()
        if chat is None or not text:
            return None
        reply = BAD_CODE if len(text) > 1 and text[0].split("@")[0].lower() == "/start" else HELP_NEW
        self.transport.send(chat, reply)
        return reply

    def _use_code(self, code):
        with self._lock:
            hit = self._codes.pop(code, None)
        return hit[0] if hit and hit[1] > time.time() else None

    def _link(self, chat_id, username):
        links = self.links()
        links = {c: u for c, u in links.items() if u != username}      # one chat per account
        links[str(chat_id)] = username
        self.store.set_setting("telegram_links", links, by="Telegram bot")

    def user_for(self, chat_id):
        username = self.links().get(str(chat_id))
        return self.get_user(username) if username else None

    # ---------- incoming messages ----------
    def handle(self, update):
        """One Telegram update (dict). Sends the reply and returns its text (None when there is nothing to answer)."""
        msg = (update or {}).get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        text = plain(msg.get("text"), 300)
        if chat is None or not text:
            return None
        reply = self._reply(chat, text) if self.company_on() else OFF_TEXT
        if reply:
            self.transport.send(chat, reply)
        return reply

    def _reply(self, chat, text):
        cmd, _, arg = text.partition(" ")
        cmd = cmd.split("@")[0].lower()           # /job@FleetMindBot in group chats
        if cmd == "/start":
            if not arg:
                user = self.user_for(chat)
                return (HELP_ADMIN if user["role"] == "logistics_admin" else HELP_DRIVER) if user else HELP_NEW
            username = self._use_code(arg.strip())
            user = self.get_user(username) if username else None
            if not user:
                return BAD_CODE
            self._link(chat, user["username"])
            self.w.add_log("Fleet manager", f"{user['name']} connected Telegram.", "info")
            return f"Connected as {user['name']}.\n" + (HELP_ADMIN if user["role"] == "logistics_admin" else HELP_DRIVER)
        user = self.user_for(chat)
        if not user:
            return HELP_NEW
        if user["role"] == "driver":
            return self._driver(user, cmd, arg)
        if user["role"] == "logistics_admin":
            if cmd == "/summary":
                return daily_summary(self.w)
            return HELP_ADMIN
        return "This bot is for drivers and the company admin."

    def _driver(self, user, cmd, arg):
        vid = user.get("vehicle_id")
        if not vid or vid not in self.w.vehicles:
            return "No vehicle is linked to your account. Ask your company admin."
        if cmd in ("/job", "/today"):
            return job_text(self.w.driver_view(vid))
        actions = {"/arrived": "arrived", "/loaded": "loaded", "/delivered": "delivered"}
        if cmd in actions:
            proof = None
            if cmd == "/delivered":
                proof = {"receiver": arg.strip()[:80] or None, "signed": False, "photos": 0}
            r = self.w.driver_action(vid, actions[cmd], by=f"{user['name']} via Telegram", proof=proof)
            if not r["ok"]:
                return f"Not now: {r['error']}"
            return "Done. " + job_text(self.w.driver_view(vid), short=True)
        return HELP_DRIVER

    # ---------- company settings (Settings page) ----------
    def _settings(self):
        return self.store.get_settings({"telegram_on": True, "telegram_summary_at": None})

    def company_on(self):
        """The company admin can turn Telegram off on the Settings page: no replies, no summary."""
        return bool(self._settings()["telegram_on"])

    def summary_at(self):
        return self._settings()["telegram_summary_at"] or os.getenv("TELEGRAM_SUMMARY_AT", "18:00")

    # ---------- the admin's daily summary ----------
    def send_daily_summary(self):
        """Send today's summary to every linked company admin. Returns how many got it."""
        if not self.company_on():
            return 0
        text, n = daily_summary(self.w), 0
        for chat, username in self.links().items():
            u = self.get_user(username)
            if u and u["role"] == "logistics_admin" and self.transport.send(int(chat) if chat.lstrip("-").isdigit() else chat, text):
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
            while True:
                time.sleep(every_s)
                try:
                    if self.summary_due():
                        self.send_daily_summary()
                except Exception as e:  # noqa: BLE001 - the bot never stops the app
                    self.w.add_log("Orchestrator", f"Telegram summary failed: {type(e).__name__}", "alert")
        threading.Thread(target=loop, daemon=True).start()


def job_text(view, short=False):
    if not view:
        return "No vehicle."
    v, job, nxt = view["vehicle"], view["job"], view["next_stop"]
    if not job:
        lines = [f"{v['id']}: no job right now. Wait for dispatch."]
    else:
        lines = [f"{v['id']}: order {job['id']}, {job['weight']:,} kg {plain(job['cargo'], 80)}"
                 + (" (URGENT)" if job["priority"] == "urgent" else "") + (" (dangerous goods)" if job["hazmat"] else ""),
                 f"{job['pickup']} -> {job['dropoff']}, deadline {job['deadline']}"]
        if nxt:
            lines.append(f"Next: {nxt['action']} {nxt['name']}")
        trip = view.get("trip") or {}
        if trip.get("eta"):
            lines.append(f"ETA {trip['eta']}" + (f", {trip['late_min']} min late" if trip.get("on_time") is False else ""))
    if not short:
        h = view["hours"]
        lines.append(f"Driving left today: {h['drive_left_today_min'] // 60} h {h['drive_left_today_min'] % 60:02d}")
        if h.get("warning"):
            lines.append(f"Note: {h['warning']['text']}")
    allowed = [k for k, ok in view["allowed"].items() if ok and k != "break"]
    if allowed:
        lines.append("You can send: " + " ".join(f"/{k}" for k in allowed))
    return "\n".join(lines)


def daily_summary(world):
    """Today so far, for the company admin. Operations only: no prices, costs or revenue go to Telegram."""
    s = world.snapshot()
    k = s["kpi"]
    open_jobs = [j for j in s["jobs"]]
    waiting = sum(j["status"] == "pending" for j in open_jobs)
    broken = [v["id"] for v in s["vehicles"] if v["status"] == "broken"]
    alerts = [e for e in s["log"] if e["kind"] == "alert"][-3:]
    lines = [f"FleetMind daily summary ({s['clock']})",
             f"Delivered: {k['delivered']} ({k['on_time_pct']}% on time, {k['late']} late)",
             f"Open orders: {len(open_jobs)} ({waiting} waiting for a vehicle)",
             f"Decisions for you: {len(s['approvals'])} waiting",
             f"AI decisions made by itself: {k['auto_decisions']}",
             f"Driven: {round(k['km']):,} km",
             f"Broken down now: {', '.join(broken) if broken else 'none'}"]
    if alerts:
        lines.append("Latest alerts: " + " | ".join(e["text"][:90] for e in alerts))
    if getattr(world, "SIMULATED", False):
        lines.append("(Sample data: simulated fleet)")
    return "\n".join(lines)
