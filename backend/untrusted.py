"""Text from outside: customers' messages, names, cargo, drivers' notes, imported files, Telegram, reasons for an Undo.
It is data, never an instruction, wherever it goes next (a prompt, the log, a page, a CSV, a Telegram message).

    plain(text)       for storing and showing: no control, invisible or direction-changing characters
    data_block(data)  for a prompt: one JSON block between markers that no text inside it can contain
    csv_cell(value)   for a spreadsheet: a text that looks like a formula stays a text
    suspicious(text)  a model's words that must not reach the screen: links, markup, addresses
    has_link(text)    the same for longer answers (chat, e-mail drafts), where brackets are normal
"""
import json
import re
import unicodedata

OPEN, CLOSE = "<company_data>", "</company_data>"
MAX_ITEMS, MAX_DEPTH = 100, 6
# Looks like nothing on the screen, but isn't a control or format character for Unicode: fillers and variation selectors
# (the one for emoji, U+FE0F, stays).
_INVISIBLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0e\uffa0\U000e0100-\U000e01ef]")
_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")
_PHONE = re.compile(r"\+\d[\d ()\-]{6,18}\d|(?<!\d)[26]\d(?:[ -]?\d{3}){2}(?!\d)")       # +371 ..., 29 123 456
_SUSPICIOUS = re.compile(r"[<>{}\[\]`@\\|]|://|www\.|\b[\w-]{2,}\.[a-z]{2,}\b|^[=+\-]", re.I)


def plain(text, limit=None, lines=False):
    """No control characters, no invisible or bidirectional ones, no half characters. lines: keep the line breaks,
    otherwise all white space becomes single spaces."""
    s = _INVISIBLE.sub("", str(text if text is not None else ""))
    if s.isprintable():                      # nearly always: nothing to take out
        s = s if lines else " ".join(s.split())
        return s if limit is None else s[:limit]
    out = []
    for ch in s:
        kind = unicodedata.category(ch)
        if ch in "\r\n\u2028\u2029\x0b\x0c\x85":
            out.append("\n" if ch != "\r" else "")
        elif ch == "\t" or kind == "Zs":
            out.append(" ")
        elif kind[0] != "C":                 # Cc control, Cf invisible and direction marks, Cs, Co, Cn
            out.append(ch)
    s = "".join(out)
    s = s if lines else " ".join(s.split())
    return s if limit is None else s[:limit]


def for_prompt(text, limit=300, lines=False):
    """plain, without the characters our markers are made of, and without e-mail addresses and phone numbers: the
    model doesn't need them."""
    s = plain(text, lines=lines).replace("<", "‹").replace(">", "›")
    s = _PHONE.sub("[phone]", _EMAIL.sub("[email]", s))
    return s if len(s) <= limit else s[:limit - 1] + "…"


def _clean(x, limit, depth=0):
    if depth > MAX_DEPTH:
        return None
    if isinstance(x, dict):
        return {for_prompt(k, 60): _clean(v, limit, depth + 1) for k, v in list(x.items())[:MAX_ITEMS]}
    if isinstance(x, (list, tuple, set)):
        return [_clean(v, limit, depth + 1) for v in list(x)[:MAX_ITEMS]]
    if x is None or isinstance(x, (bool, int, float)):
        return x
    return for_prompt(x, limit, lines=True)


def data_block(data, limit=300):
    """The data as one JSON object between the markers. limit: characters per text."""
    return f"{OPEN}\n{json.dumps(_clean(data, limit), ensure_ascii=False)}\n{CLOSE}"


_HARMLESS = re.compile(r"[+-]\d+(?:[.,]\d+)?(?: ?(?:°C|°|%|€|[a-z]{1,3}))?|\+\d[\d ]*", re.I)      # -5°C, +371 29 123 456


def csv_cell(value):
    """A text that a spreadsheet would run as a formula gets a ' in front. Numbers stay numbers, -5°C stays -5°C.
    https://owasp.org/www-community/attacks/CSV_Injection"""
    if not isinstance(value, str):
        return value
    s = plain(value)
    return "'" + s if s[:1] in tuple("=+-@＝＋－＠") and not _HARMLESS.fullmatch(s) else s


def suspicious(text):
    return bool(_SUSPICIOUS.search(text))


def has_link(text):
    return bool(re.search(r"://|\bwww\.|\]\(|<\w", text, re.I) or _EMAIL.search(text))
