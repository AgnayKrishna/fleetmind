"""Fuel card and mileage import from a CSV or Excel (.xlsx) file, with a preview before anything is saved.
Pure functions: they get the file, the company's vehicles and what is already saved, and change nothing.

  preview("fuel", ...)     card transactions. Fuel goes in "rows"; AdBlue, washing, tolls and so on in "other".
  preview("mileage", ...)  odometer readings.
  hide_money(...)          any of these results without prices, for everyone but the company admin.
  summary(...)             per vehicle and period: litres, cost, km, L/100 km and cost per km, or the reason why not.

Every row has a stable "key": save it with a unique rule per company, pass the saved keys to the next preview, and
the same or an overlapping file adds nothing. Only the last 4 digits of a card number ever leave this module.

It follows setup_import.py (same upload size, same error list), but reads Excel files as a stream with limits, so a
small file that unpacks to gigabytes is refused. Formulas are never run and links to other files are never opened.
Rows with an error are left out, the good ones can be saved. Driver names are never read.
"""
import csv
import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime, timedelta
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from .setup_import import MAX_BYTES, _col_index
from .words import count

KINDS = ("fuel", "mileage")
MAX_ROWS = 5000                  # a month of card transactions of a big fleet
MAX_COLS = 100
MAX_CELL = 500                   # characters kept of one cell
MAX_PART = 10_000_000            # bytes of one unpacked part of an Excel file
MAX_MESSAGES = 300               # errors (and warnings) listed; the counts are always complete
HEADER_SEARCH = 15               # card companies put a title above the table: look for the header in these rows
RIGA = ZoneInfo("Europe/Riga")   # only for times written with a time zone; all other times are taken as they are

MAX_KM = 3_000_000
MAX_KM_PER_DAY = 2000            # two drivers, day and night
MAX_QUANTITY = {"L": 2000, "kWh": 1500}
PRICE_PER_UNIT = {"L": (0.2, 6.0), "kWh": (0.0, 3.0)}       # EUR; outside = a wrong number
MAX_AMOUNT_EUR = 10_000
# Rough value of 1 EUR, only to spot absurd prices. Never used to convert money.
CURRENCIES = {"EUR": 1, "USD": 1.1, "GBP": 0.86, "CHF": 0.95, "PLN": 4.3, "SEK": 11.3, "NOK": 11.6, "DKK": 7.5,
              "CZK": 25, "HUF": 395, "RON": 5, "BGN": 1.96, "UAH": 47, "RUB": 95, "BYN": 3.5}
SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP", "ZŁ": "PLN", "ZL": "PLN", "₽": "RUB", "РУБ": "RUB", "₴": "UAH"}

# column -> names used in English, Latvian and Russian files (compared without case, accents, spaces and dots)
_DATE = ("date", "transaction date", "trans date", "purchase date", "date time", "date and time", "datums",
         "darījuma datums", "datums un laiks", "datums laiks", "дата", "дата и время", "дата время",
         "дата транзакции", "дата операции", "дата заправки", "reading date", "nolasījuma datums")
_TIME = ("time", "transaction time", "laiks", "darījuma laiks", "время", "время транзакции", "время операции")
_PLATE = ("plate", "number plate", "licence plate", "license plate", "plate number", "registration", "reg", "reg no",
          "reg number", "registration number", "vehicle registration", "numurzīme", "valsts numurs",
          "valsts numura zīme", "reģistrācijas numurs", "reģ nr", "auto nr", "auto numurs", "automašīnas numurs",
          "a/m numurs", "transportlīdzekļa numurs", "госномер", "гос номер", "номер автомобиля", "номер машины",
          "номер авто", "номер тс", "регистрационный номер", "рег номер")
_VEHICLE = ("vehicle", "vehicle id", "truck", "car", "transportlīdzeklis", "automašīna", "auto", "автомобиль",
            "машина", "тс", "транспортное средство")
_ODOMETER = ("odometer", "odometer km", "odometer reading", "mileage", "mileage km", "km", "odometrs", "odometrs km",
             "odometra rādījums", "odometra rādījums km", "nobraukums", "nobraukums km", "spidometrs", "одометр",
             "одометр км", "показания одометра", "пробег", "пробег км", "спидометр", "км")
COLUMNS = {
    "fuel": {
        "date": _DATE, "time": _TIME, "plate": _PLATE, "vehicle": _VEHICLE,
        "litres": ("litres", "liters", "litre", "l", "volume", "volume l", "quantity l", "quantity litres", "litri",
                   "daudzums l", "daudzums litri", "tilpums", "tilpums l", "литры", "литров", "л", "объем", "объем л",
                   "количество л", "количество литров", "кол-во литров", "кол-во л"),
        "kwh": ("kwh", "energy kwh", "energy", "quantity kwh", "enerģija", "enerģija kwh", "daudzums kwh", "квтч",
                "квт*ч", "энергия", "энергия квтч"),
        "quantity": ("quantity", "qty", "daudzums", "apjoms", "количество", "кол-во"),
        "unit": ("unit", "uom", "unit of measure", "mērvienība", "mērv", "ед", "ед изм", "единица",
                 "единица измерения"),
        "amount": ("amount", "total", "total amount", "sum", "cost", "gross", "gross amount", "amount incl vat",
                   "amount with vat", "total incl vat", "total with vat", "summa", "summa ar pvn", "kopsumma", "kopā",
                   "kopā ar pvn", "сумма", "сумма с ндс", "итого", "итого с ндс", "всего", "стоимость"),
        "net": ("net", "net amount", "amount excl vat", "amount without vat", "total excl vat", "summa bez pvn",
                "сумма без ндс"),
        "currency": ("currency", "ccy", "valūta", "валюта"),
        "vat": ("vat", "vat amount", "tax", "pvn", "pvn summa", "ндс", "сумма ндс"),
        "vat_rate": ("vat %", "vat rate", "pvn %", "pvn likme", "ндс %", "ставка ндс"),
        "station": ("station", "fuel station", "filling station", "site", "location", "merchant", "stacija",
                    "uzpildes stacija", "degvielas uzpildes stacija", "dus", "vieta", "tirgotājs", "азс", "станция",
                    "заправка", "место"),
        "odometer": _ODOMETER,
        "card": ("card", "card number", "card no", "karte", "kartes numurs", "kartes nr", "карта", "номер карты"),
        "product": ("product", "product name", "fuel type", "fuel", "item", "goods", "description", "produkts", "prece",
                    "preces nosaukums", "degviela", "degvielas veids", "pakalpojums", "продукт", "товар", "топливо",
                    "вид топлива", "услуга", "наименование"),
        "type": ("transaction type", "darījuma veids", "darījuma tips", "тип операции", "тип транзакции",
                 "вид операции"),
        "receipt": ("receipt", "receipt no", "receipt number", "transaction id", "transaction no",
                    "transaction number", "čeks", "čeka nr", "čeka numurs", "darījuma nr", "darījuma numurs", "чек",
                    "номер чека", "номер транзакции", "id транзакции"),
    },
    "mileage": {"date": _DATE, "time": _TIME, "plate": _PLATE, "vehicle": _VEHICLE, "odometer": _ODOMETER},
}
# each group needs at least one of its columns
REQUIRED = {"fuel": (("date",), ("plate", "vehicle"), ("litres", "kwh", "quantity"), ("amount", "net")),
            "mileage": (("date",), ("plate", "vehicle"), ("odometer",))}
NUMBERS = ("litres", "kwh", "quantity", "amount", "net", "vat", "vat_rate", "odometer")
LABELS = {"plate": "number plate", "vat": "VAT", "vat_rate": "VAT rate", "kwh": "kWh", "net": "amount without VAT"}

# product words, first match wins, so "Diesel exhaust fluid" is AdBlue and not diesel (accents already removed)
PRODUCTS = (
    ("adblue", r"ad ?blue|exhaust fluid|\bdef\b|karbamid|мочевин|адблю"),
    ("wash", r"\b(car|truck)? ?wash(ing)?\b|mazgas|моика|моике|мытье"),
    ("toll", r"\btolls?\b|vignette|vinjet|\bmaut\b|cela nodev|celu lietosan|autocel|road charge|платон|"
             r"платн\w* дорог|виньет"),
    ("other", r"\boil\b|\bella\b|parking|autostavviet|стоянк|парковк|масло"),
    ("fuel", r"diesel|dizel|\bdd\b|\bd miles|дизел|\bдт\b|\bb7\b|\bb10\b|hvo|xtl|petrol|gasoline|benzin|бензин|"
             r"\b(e|аи ?|a|futura )?(92|95|98|100)\b|\be5\b|\be10\b|\be85\b|\blpg\b|\bcng\b|\blng\b|autogaze|\bgaze\b|"
             r"\bгаз\b|\bfuel\b|degviel|топлив|electric|elektr|электр|charging|uzlad|зарядк|kwh"),
)
ELECTRIC = r"electric|elektr|электр|charging|uzlad|зарядк|kwh"
REFUND = r"refund|\breturn|credit note|storno|reversal|atgriez|atgriesan|atmaks|kreditrekin|возврат|сторно"
TOTALS = ("kopa", "total", "grandtotal", "sumtotal", "итого", "всего")
VAT_RATES = {5, 7, 9, 12, 19, 20, 21, 22, 23, 24, 25, 25.5, 27}
_LOOKALIKE = str.maketrans("АВЕКМНОРСТУХ", "ABEKMHOPCTYX")     # Cyrillic letters typed in a number plate


NO_RESULT = "(formula without a saved result)"


class Num(str):
    """A number cell of an Excel file: the point is always the decimal sign, and a date is a day count."""


def _plain(s):
    """Lower case without accents: "Mērvienība" -> "mervieniba"."""
    s = unicodedata.normalize("NFKD", str(s or "").strip().lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _norm(s):
    return re.sub(r"[\s_\-./(),:;*#№·•∙⋅\[\]\"']+", "", _plain(s))


_NAMES = {kind: {_norm(a): col for col, names in cols.items() for a in names} for kind, cols in COLUMNS.items()}


# ---------------- reading the file ----------------
def read_table(filename, data):
    """([(row number in the sheet, [cell, ...]), ...], uses the 1904 date system) from a .csv or .xlsx file."""
    if not data:
        raise ValueError("the file is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"the file is too big (at most {MAX_BYTES // 1000} kB)")
    name = (filename or "").lower()
    if name.endswith(".xlsx") or data[:2] == b"PK":
        return read_xlsx(data)
    if name.endswith((".xls", ".ods", ".numbers")) or data[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError("save the file as .xlsx or .csv first (old .xls and other formats can't be read)")
    return read_csv(data), False


def _decode(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):             # Excel's "Unicode text"
        return data.decode("utf-16", errors="replace")
    if b"\0" in data:
        raise ValueError("this doesn't look like a CSV file; save it as .xlsx or .csv and try again")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    # Windows files: Russian words are runs of high bytes, Latvian ones have single high bytes between a-z.
    runs = len(re.findall(rb"[\xc0-\xff](?=[\xc0-\xff])", data))
    mixed = len(re.findall(rb"[A-Za-z](?=[\xc0-\xff])|[\xc0-\xff](?=[A-Za-z])", data))
    return data.decode("cp1251" if runs > mixed else "cp1257", errors="replace")


def read_csv(data):
    text = _decode(data)
    first = re.match(r"sep=([;,|\t])\r?\n", text, re.I)          # Excel's own delimiter hint
    if first:
        delimiter, text = first.group(1), "\n" + text[first.end():]
    else:                                                  # the delimiter that gives the most known column names
        head = "\n".join(text[:20_000].splitlines()[:HEADER_SEARCH])
        delimiter = max(";\t,", key=lambda d: max((sum(any(_norm(c) in n for n in _NAMES.values()) for c in line)
                                                   for line in csv.reader(io.StringIO(head), delimiter=d)), default=0))
    rows, reader = [], csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        for n, row in enumerate(reader, 1):
            cells = [re.sub(r'^="([^"]*)"$', r"\1", c.strip()[:MAX_CELL]) for c in row[:MAX_COLS]]   # ="0123" is text
            if any(cells):
                rows.append((n, cells))
            if len(rows) > MAX_ROWS + HEADER_SEARCH:
                break
    except csv.Error:
        raise ValueError(f"the file can't be read after row {rows[-1][0] if rows else 0}: check the quotes (\") there")
    return rows


class _Refused(ValueError):
    """Our own clear message about an Excel file."""


class _Part:
    """Base of the small stream readers: no tree in memory, and no DOCTYPE (that is where entity tricks live)."""
    def doctype(self, *_):
        raise _Refused("the Excel file contains a DOCTYPE, which Excel never writes; save it again as .xlsx")

    def start(self, tag, attrs):
        self.open(tag.rsplit("}", 1)[-1], attrs)

    def end(self, tag):
        self.shut(tag.rsplit("}", 1)[-1])

    def open(self, tag, attrs): pass
    def shut(self, tag): pass
    def data(self, text): pass
    def close(self): return self


class _Book(_Part):
    """workbook.xml: the first visible sheet and the date system."""
    def __init__(self):
        self.sheet, self.d1904 = None, False

    def open(self, tag, attrs):
        if tag == "workbookPr":
            self.d1904 = attrs.get("date1904") in ("1", "true")
        elif tag == "sheet" and self.sheet is None and attrs.get("state", "visible") == "visible":
            self.sheet = next((v for k, v in attrs.items() if k.endswith("}id")), "")


class _Rels(_Part):
    def __init__(self):
        self.targets = {}

    def open(self, tag, attrs):
        if tag == "Relationship" and attrs.get("TargetMode") != "External":
            self.targets[attrs.get("Id")] = attrs.get("Target", "")


class _Text(_Part):
    """Collects the text of <t> (and other) elements, at most MAX_CELL characters."""
    def __init__(self):
        self.on, self.buf, self.size = False, [], 0

    def data(self, text):
        if self.on and self.size < MAX_CELL:
            self.buf.append(text[:MAX_CELL])
            self.size += len(text)

    def take(self):
        text, self.buf, self.size = "".join(self.buf)[:MAX_CELL], [], 0
        return text


class _Strings(_Text):
    def __init__(self):
        super().__init__()
        self.items = []

    def open(self, tag, attrs):
        self.on = tag == "t"

    def shut(self, tag):
        self.on = False
        if tag == "si":
            self.items.append(self.take())


class _Sheet(_Text):
    def __init__(self, shared):
        super().__init__()
        self.shared, self.rows, self.n, self.next_col = shared, [], 0, 0
        self.cells, self.kind, self.col, self.formula = {}, None, 0, False

    def open(self, tag, attrs):
        if tag == "row":
            r = attrs.get("r", "")
            self.n = int(r) if re.fullmatch(r"[0-9]{1,7}", r) else self.n + 1
            self.cells, self.next_col = {}, 0
        elif tag == "c":
            self.col = _col_index(attrs["r"][:10]) if attrs.get("r") else self.next_col
            self.next_col, self.kind, self.formula = self.col + 1, attrs.get("t"), False
            self.take()
        elif tag == "f":
            self.formula = True
        self.on = tag in ("v", "t")

    def shut(self, tag):
        self.on = False
        if tag == "c" and self.col < MAX_COLS:
            value = self.value(self.take().strip())
            if value:
                self.cells[self.col] = value
        elif tag == "row" and self.cells and len(self.rows) <= MAX_ROWS + HEADER_SEARCH:
            self.rows.append((self.n, [self.cells.get(i, "") for i in range(max(self.cells) + 1)]))
            self.cells = {}

    def value(self, text):
        if not text:                      # a formula is never calculated here: only Excel's saved result is read
            return NO_RESULT if self.formula else ""
        if self.kind == "s":
            i = int(text) if re.fullmatch(r"[0-9]{1,9}", text) else -1
            return self.shared[i].strip() if 0 <= i < len(self.shared) else ""
        if self.kind == "b":
            return "TRUE" if text == "1" else "FALSE"
        if self.kind in (None, "n"):
            return Num(text[:-2] if re.fullmatch(r"-?[0-9]+\.0", text) else text)
        return text


def _parse(z, name, target):
    """Feed one part of the zip to a stream reader, and stop when it unpacks to too much."""
    if z.getinfo(name).compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise zipfile.BadZipFile
    parser, size = ET.XMLParser(target=target), 0
    with z.open(name) as f:
        while chunk := f.read(65536):
            size += len(chunk)
            if size > MAX_PART:
                raise _Refused("the Excel file unpacks to far too much data; save only the needed rows and try again")
            parser.feed(chunk)
    return parser.close()


def read_xlsx(data):
    """The first visible sheet. Only four known parts of the zip are read, and nothing is written to disk."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            book, path = _Book(), None
            if "xl/workbook.xml" in names:
                _parse(z, "xl/workbook.xml", book)
            if book.sheet and "xl/_rels/workbook.xml.rels" in names:
                target = _parse(z, "xl/_rels/workbook.xml.rels", _Rels()).targets.get(book.sheet, "")
                path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if path not in names:
                path = "xl/worksheets/sheet1.xml"
            shared = _parse(z, "xl/sharedStrings.xml", _Strings()).items if "xl/sharedStrings.xml" in names else []
            return _parse(z, path, _Sheet(shared)).rows, book.d1904
    except _Refused:
        raise
    except Exception:                    # a damaged zip raises almost anything: zlib, struct, seek and encoding errors
        raise ValueError("this doesn't look like an Excel .xlsx file; save it as .xlsx or .csv and try again")


# ---------------- text, numbers and dates ----------------
def safe_text(raw, limit=80):
    """Text that is safe to keep, show and export: no control characters, no card number, and a leading = + - @
    gets a ' in front, so a spreadsheet shows it as text instead of running it."""
    s = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in str(raw or ""))
    s = " ".join(s.split())
    s = re.sub(r"[0-9](?:[ .\-\u2010-\u2015/_]{0,3}[0-9]){11,}", lambda m: "*" + re.sub(r"[^0-9]", "", m.group())[-4:], s)
    return ("'" + s if s[:1] in tuple("=+-@＝＋－＠") else s)[:limit]


_UNITS = (r"(?:eur|usd|gbp|chf|pln|sek|nok|dkk|czk|huf|ron|bgn|uah|rub|byn|€|\$|£|zł|zl|₽|₴|руб|"
          r"l|ltr|litri|litres|liters|л|литров|kwh|квт[·*]?ч|km|км|%)\.?")
_GROUPED = re.compile(r"([0-9]{1,3})([ '.,])[0-9]{3}(?:\2[0-9]{3})*(?:([.,])[0-9]+)?")


def _bare(raw):
    """(is negative, digits and separators) of a number written as text."""
    s = re.sub(r"[\u00a0\u2009\u202f]", " ", str(raw)).replace("\u2212", "-").replace("’", "'").strip().lower()
    neg = False
    for _ in range(2):                                     # -12 EUR, EUR -12, 12-, (12)
        s = re.sub(rf"^{_UNITS}\s*|\s*{_UNITS}$", "", s).strip()
        if len(s) > 1 and (s[0] == "-" or s[-1] == "-" or s[0] + s[-1] == "()") and not neg:
            neg, s = True, (s[1:] if s[0] == "-" else s[:-1] if s[-1] == "-" else s[1:-1]).strip()
    return neg, s


def _sign_of(s):
    """The decimal sign this number proves, or None: "45,5" -> ",", "1.234,5" -> ",", "1.234" -> None."""
    m = _GROUPED.fullmatch(s)
    if m and m.group(3):
        return m.group(3) if m.group(3) != m.group(2) else None
    m2 = re.fullmatch(r"([0-9]+)([.,])[0-9]+", s)
    return m2.group(2) if m2 and (not m or m2.group(1).startswith("0")) else None


class _Unclear(ValueError):
    """It can be read in two ways, and the user has to choose."""


def number(raw, decimal=None, whole=False, chosen=False):
    """A number from a cell. decimal: the sign used in this file, if known. whole: an odometer, where 123.456 means
    123456. chosen: the user picked the sign. Raises _Unclear for 1,234 when nothing says what the comma means."""
    if isinstance(raw, Num):
        v = float(raw)
        if abs(v) > 1e15 or v != v:
            raise ValueError("not a sensible number")
        return v
    neg, s = _bare(raw)
    m = _GROUPED.fullmatch(s)
    if re.fullmatch(r"[0-9]{1,15}", s):
        v = float(s)
    elif _sign_of(s):
        sign = _sign_of(s)
        v = float(re.sub(r"[ '.,]", lambda x: "." if x.start() == s.rfind(sign) else "", s))
    elif m and not m.group(3):
        sep = m.group(2)
        single = len(re.findall(r"[ '.,]", s)) == 1 and sep in ".,"
        if single and (decimal is None and not whole or decimal == sep and whole and not chosen):
            raise _Unclear(f"{s} can be read as {s.replace(sep, '')} or as {s.replace(sep, '.')}: "
                           "choose the decimal sign of this file")
        v = float(s.replace(sep, "." if single and decimal == sep else ""))
    else:
        raise ValueError("not a number")
    return -v if neg else v


_CLOCK = r"([0-9]{1,2}):([0-9]{2})(?::([0-9]{2})(?:[.,][0-9]+)?)?\s*(am|pm)?\s*(z|[+-][0-9]{2}:?[0-9]{2})?"
_YMD = re.compile(rf"([0-9]{{4}})([-./])([0-9]{{1,2}})\2([0-9]{{1,2}})\.?(?:(?:\s*t\s*|[\s,]+){_CLOCK})?", re.I)
_DMY = re.compile(rf"([0-9]{{1,2}})([-./])([0-9]{{1,2}})\2([0-9]{{4}})\.?(?:\s*г\.?)?(?:[\s,]+{_CLOCK})?", re.I)


def _clock(h, m, s, half):
    h = int(h)
    if half:
        if not 1 <= h <= 12:
            raise ValueError
        h = h % 12 + (12 if half.lower() == "pm" else 0)
    return h, int(m), int(s or 0)


def when(raw, order=None, d1904=False):
    """datetime from a date cell. 03.04.2026 is day first (as in Latvia); 03/04/2026 needs order "dmy" or "mdy".
    Midnight means that no time was given."""
    if isinstance(raw, Num) and not re.fullmatch(r"20[0-9]{6}", raw):
        days = float(raw) + (1462 if d1904 else 0)
        if not 1 <= days < 2_958_466:
            raise ValueError
        return datetime(1899, 12, 30) + timedelta(seconds=round(days * 86400))
    s = str(raw).strip()
    if re.fullmatch(r"20[0-9]{6}", s):
        return datetime(int(s[:4]), int(s[4:6]), int(s[6:]))
    m = _YMD.fullmatch(s)
    if m:
        y, mon, d = int(m[1]), int(m[3]), int(m[4])
    else:
        m = _DMY.fullmatch(s)
        if not m:
            raise ValueError
        a, b, y = int(m[1]), int(m[3]), int(m[4])
        if order is None and m[2] != "." and a <= 12 and b <= 12 and a != b:
            raise _Unclear(f"{s[:10]} can be {a}.{b}. or {b}.{a}.: choose day first or month first")
        month_first = order == "mdy" or order is None and m[2] != "." and b > 12
        d, mon = (b, a) if month_first else (a, b)
    t = _clock(m[5], m[6], m[7], m[8]) if m[5] else (0, 0, 0)
    out = datetime(y, mon, d, *t)
    if m[9]:
        out = datetime.fromisoformat(out.isoformat() + m[9].upper()).astimezone(RIGA).replace(tzinfo=None)
    return out


def _time_cell(raw):
    """timedelta from a separate time column: 14:05, 2:05 PM or an Excel time."""
    if isinstance(raw, Num):
        return timedelta(seconds=round(float(raw) % 1 * 86400) % 86400)
    m = re.fullmatch(_CLOCK, str(raw).strip(), re.I)
    if not m or m[5]:
        raise ValueError
    h, mi, s = _clock(*m.groups()[:4])
    if h > 23 or mi > 59 or s > 59:
        raise ValueError
    return timedelta(hours=h, minutes=mi, seconds=s)


# ---------------- vehicles, products and cards ----------------
def _plate(s):
    """Without spaces, dashes and case. Every letter stays, so a plate with a strange one matches no vehicle."""
    return re.sub(r"[\W_]+", "", str(s or "").upper().translate(_LOOKALIKE))


class _Vehicles:
    """Finds a vehicle by id or number plate: exactly as written first, then without spaces, dashes and case."""
    def __init__(self, vehicles):
        self.all, self.exact, self.loose = {}, {}, {}
        for v in vehicles.values() if isinstance(vehicles, dict) else vehicles:
            self.all[v["id"]] = v
            for name in filter(None, (v["id"], v.get("plate"))):
                self.exact.setdefault(str(name).strip().upper(), set()).add(v["id"])
                if _plate(name):
                    self.loose.setdefault(_plate(name), set()).add(v["id"])

    def find(self, text):
        return self.exact.get(text.strip().upper()) or self.loose.get(_plate(text)) or set()


def product_group(text):
    """"fuel", "adblue", "wash", "toll", "other", or None for a product we don't know."""
    s = re.sub(r"[\s_\-./]+", " ", _plain(text))
    return next((group for group, words in PRODUCTS if re.search(words, s)), None)


def _unit(text):
    u = _norm(text)
    return "kWh" if u in ("kwh", "квтч") else "L" if u in ("l", "ltr", "litri", "litrs", "litre", "litres", "liter",
                                                         "liters", "л", "литр", "литры", "литров") else None


def card_last4(raw):
    """The last 4 digits, or None when they aren't there (hidden, or rounded by Excel: 7.00123E+17)."""
    s = re.sub(r"[\s\-]", "", str(raw))
    if re.search(r"[0-9]e\+?[0-9]", s, re.I) or isinstance(raw, Num) and len(s) > 15:
        return None
    m = re.search(r"[0-9]{4}$", s)
    return m.group() if m else None


def _currency(text):
    t = str(text).strip().upper().rstrip(".")
    return t if t in CURRENCIES else SYMBOLS.get(t)


def _key(*parts):
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()[:32]


# ---------------- hiding money ----------------
MONEY = ("amount", "net", "vat", "vat_rate", "currency", "cost", "costs", "other_costs", "cost_per_km")


def hide_money(x):
    """A copy without any money, for everyone but the company admin. x: a preview, a row, a summary or a list of them.
    The errors and warnings about money columns stay, without their text, because that can name a price."""
    if isinstance(x, (list, tuple)):
        return [hide_money(i) for i in x]
    if not isinstance(x, dict):
        return x
    if "message" in x and x.get("column") in MONEY:
        return x | {"message": "a problem with the money in this row: ask the company admin"}
    return {k: hide_money(v) for k, v in x.items() if k not in MONEY}


# ---------------- the preview ----------------
def _find_header(table, kind):
    """(index of the header row, {column: position}, {column: header text}, ignored names, currency in a header)"""
    best = None
    for i, (_, cells) in enumerate(table[:HEADER_SEARCH]):
        columns, titles, ignored, currency = {}, {}, [], None
        for pos, text in enumerate(cells):
            h = _norm(text)
            col = _NAMES[kind].get(h)
            if not col and (m := re.fullmatch(r"(.+?)(eur|usd|gbp|chf|pln|sek|nok|dkk|czk|huf|ron|bgn|uah|rub|byn|руб|[€$£₽₴])", h)):    # "Summa, EUR"
                col = _NAMES[kind].get(m[1])
                if col in ("amount", "net"):
                    currency = currency or _currency(m[2])
            if col and col not in columns:
                columns[col], titles[col] = pos, safe_text(text)
            elif str(text).strip():
                ignored.append(safe_text(text))
        missing = [g for g in REQUIRED[kind] if not any(c in columns for c in g)]
        found = (i, columns, titles, ignored, currency, missing)
        if not missing:
            return found
        if best is None or len(missing) < len(best[5]):
            best = found
    return best


def _vat_is_rate(body, columns):
    """A VAT column where every row says 21 is a rate, not a sum of money (with different amounts)."""
    if "vat" not in columns:
        return False
    def col(c):
        i = columns.get(c, MAX_COLS)
        return {str(cells[i]).strip() for _, cells in body if i < len(cells) and str(cells[i]).strip()}
    values = col("vat")
    if values and all(v.endswith("%") for v in values):
        return True
    try:
        rate = number(min(values)) if len(values) == 1 else 0
        return (rate in VAT_RATES or round(rate * 100, 2) in VAT_RATES) and len(col("amount") or col("net")) > 1
    except ValueError:
        return False


def preview(kind, filename, data, vehicles, now, *, readings=None, existing_keys=(), date_order=None, decimal=None,
            currency="EUR"):
    """Read and check a file; nothing is saved. Raises ValueError if the file can't be read at all.

    vehicles       [{"id", "plate"?, "tank"?, "unit"? ("L" or "kWh")}] of this company only (or a dict of them)
    now            the local date and time (naive); later rows are errors
    readings       saved odometer readings: {vehicle id: [(date or "2026-12-01" or "2026-12-01T14:05", km), ...]}
    existing_keys  keys of the rows already saved
    date_order     "dmy" or "mdy": the user's choice for dates like 03/04/2026
    decimal        "," or ".": the user's choice for numbers like 1,234
    currency       used, with a warning, when the file names none

    Returns {"columns", "ignored", "rows", "other", "errors", "warnings", "duplicates", "needs", "counts", "summary"}.
    errors / warnings / duplicates: {"row": spreadsheet row, "column", "message"}. Rows carry their row in "_row"."""
    if kind not in KINDS:
        raise ValueError("kind must be fuel or mileage")
    if date_order not in (None, "dmy", "mdy"):
        raise ValueError("date_order must be dmy or mdy")
    if decimal not in (None, ",", "."):
        raise ValueError("the decimal sign must be a comma or a point")
    if currency not in CURRENCIES:
        raise ValueError(f"unknown currency {safe_text(currency, 10)}")
    if isinstance(now, datetime) and now.tzinfo:
        now = now.astimezone(RIGA).replace(tzinfo=None)
    if not isinstance(now, datetime):
        now = datetime(now.year, now.month, now.day, 23, 59)
    table, d1904 = read_table(filename, data)
    out = {"kind": kind, "columns": {}, "ignored": [], "rows": [], "other": [], "errors": [], "warnings": [],
           "duplicates": [], "needs": {"date_order": False, "decimal": False}}
    if not table:
        out["errors"].append({"row": 1, "column": None, "message": "the file has no rows"})
        return _finish(out)
    top, columns, out["columns"], out["ignored"], head_currency, missing = _find_header(table, kind)
    if missing:
        names = [" or ".join(LABELS.get(c, c) for c in g) for g in missing]
        out["errors"].append({"row": table[top][0], "column": None, "message": "missing column"
                              + ("s" if len(names) > 1 else "") + ": " + ", ".join(names) + ". One row must name the "
                              f"columns ({', '.join(LABELS.get(c, c) for c in COLUMNS[kind])})."})
        return _finish(out)
    head_row, body = table[top][0], table[top + 1:]
    if len(body) > MAX_ROWS:
        out["errors"].append({"row": body[MAX_ROWS][0], "column": None, "message": f"at most {MAX_ROWS} rows per file"})
        body = body[:MAX_ROWS]
    ctx = {"kind": kind, "vehicles": _Vehicles(vehicles), "now": now, "order": date_order, "d1904": d1904,
           "chosen": decimal is not None, "decimal": decimal or _file_sign(body, columns),
           "currency": head_currency, "default_currency": currency, "vat_is_rate": _vat_is_rate(body, columns),
           "out": out, "no_currency": False}
    header = [_norm(c) for c in table[top][1]]
    existing, seen, good = set(existing_keys), {}, []
    for n, raw in body:
        cell = {c: raw[i] if i < len(raw) and str(raw[i]).strip() not in ("-", "–") else "" for c, i in columns.items()}
        first = _norm(next(c for c in raw if str(c).strip()))
        if [_norm(c) for c in raw] == header:              # the header again on the next printed page
            continue
        if first.startswith(TOTALS) and not (cell.get("date") and (cell.get("plate") or cell.get("vehicle"))):
            out["warnings"].append({"row": n, "column": None, "message": "a total line: not imported"})
            continue
        before = len(out["errors"])
        row = _check_row(n, cell, ctx)
        if len(out["errors"]) > before:
            continue
        if row["key"] in existing:
            out["duplicates"].append({"row": n, "column": None, "message": "already imported earlier: skipped"})
        elif row["key"] in seen:
            out["duplicates"].append({"row": n, "column": None, "message": f"the same as row {seen[row['key']]}: "
                                      "skipped. If it really happened twice, give both a time or receipt number"})
        else:
            seen[row["key"]] = n
            good.append(row)
    bad = _check_odometers(good, readings or {}, out["errors" if kind == "mileage" else "warnings"])
    for row in good:
        if row["_row"] in bad:
            if kind == "mileage":
                continue
            row["odometer_km"] = None
        out["rows" if row.get("category", "fuel") == "fuel" else "other"].append(row)
    if kind == "fuel":
        _check_consumption(out["rows"], ctx["vehicles"].all, out["warnings"])
    if ctx["no_currency"]:
        out["warnings"].insert(0, {"row": head_row, "column": "currency",
                                   "message": f"some rows name no currency: {currency} is used"})
    if kind == "fuel" and "amount" not in columns and not {"vat", "vat_rate"} & set(columns):
        out["warnings"].insert(0, {"row": head_row, "column": "amount", "message": "the amounts are without VAT"})
    return _finish(out)


def _finish(out):
    out["errors"].sort(key=lambda e: e["row"])
    out["warnings"].sort(key=lambda e: e["row"])
    c = out["counts"] = {k: len(out[k]) for k in ("rows", "other", "errors", "warnings", "duplicates")}
    out["refused"] = len({e["row"] for e in out["errors"]})        # rows left out: one row can have several errors
    out["errors"], out["warnings"] = out["errors"][:MAX_MESSAGES], out["warnings"][:MAX_MESSAGES]
    what = "fuel purchase" if out["kind"] == "fuel" else "odometer reading"
    out["summary"] = (f"{count(c['rows'], what)} ready, "
                      + (f"{count(c['other'], 'other purchase')}, " if out["kind"] == "fuel" else "")
                      + f"{c['duplicates']} already there, {count(c['errors'], 'error')}, {count(c['warnings'], 'warning')}")
    return out


def _file_sign(body, columns):
    """The decimal sign of the whole file, when its numbers prove exactly one."""
    signs = {_sign_of(_bare(cells[columns[c]])[1]) for _, cells in body for c in NUMBERS
             if c in columns and columns[c] < len(cells) and not isinstance(cells[columns[c]], Num)}
    signs.discard(None)
    return signs.pop() if len(signs) == 1 else None


LEFT_EMPTY = ". The purchase is kept, its odometer is left empty"


def _check_row(n, cell, ctx):
    """One checked row. Problems go to the error list; the caller drops a row that added an error."""
    out = ctx["out"]

    def err(col, msg):
        out["errors"].append({"row": n, "column": col, "message": msg})

    def warn(col, msg):
        out["warnings"].append({"row": n, "column": col, "message": msg})

    def num(col, whole=False, bad=err):
        if not cell.get(col):
            return None
        try:
            return number(cell[col], ctx["decimal"], whole, ctx["chosen"])
        except _Unclear as e:
            out["needs"]["decimal"] = True
            err(col, str(e))
        except ValueError:
            said = NO_RESULT if cell[col] == NO_RESULT else f"\"{safe_text(cell[col], 30)}\""
            bad(col, f"{LABELS.get(col, col)} must be a number, not {said}")
        return None

    row = {"_row": n, "vehicle_id": _row_vehicle(cell, ctx["vehicles"], err)}
    row["date"], row["time"] = _row_date(cell, ctx, err)
    # a driver's typing mistake at the pump doesn't make the purchase wrong: it stays, without the odometer
    bad_km = err if ctx["kind"] == "mileage" else lambda col, msg: warn(col, msg + LEFT_EMPTY)
    km = num("odometer", True, bad_km)
    if km is not None and not 0 <= km <= MAX_KM:
        bad_km("odometer", f"odometer must be between 0 and {MAX_KM}")
        km = None
    if ctx["kind"] == "mileage":
        if not cell["odometer"]:
            err("odometer", "odometer is empty")
        row["odometer_km"] = None if km is None else int(km)
        row["key"] = _key("mileage", row["vehicle_id"], row["date"], (row["time"] or "")[:5], row["odometer_km"])
        return row
    row["odometer_km"] = int(km) if km else None           # card terminals send 0 when the driver typed nothing
    _check_purchase(row, cell, ctx, num, err, warn)
    row["key"] = _key("fuel", row["vehicle_id"], row["date"], (row["time"] or "")[:5], row["category"],
                      _norm(cell.get("product")), row["quantity"], row["unit"], row["amount"], row["currency"],
                      _norm(cell.get("receipt")))
    return row


def _row_vehicle(cell, vehicles, err):
    found = {}
    for col in ("plate", "vehicle"):
        if cell.get(col):
            found[col] = vehicles.find(str(cell[col]))
    col = next(iter(found), "plate" if "plate" in cell else "vehicle")
    if not found:
        return err(col, f"{LABELS.get(col, col)} is empty")
    ids = set().union(*found.values())
    if not ids or not found.get("plate", ids):             # an unknown plate stays unknown, whatever the other column says
        return err(col, f"unknown vehicle {safe_text(cell[col], 20)}: add it to the fleet first")
    if len(ids) > 1:
        return err(col, f"{safe_text(cell[col], 20)} fits more than one vehicle ({', '.join(sorted(ids)[:4])}): "
                        "write the exact id")
    return ids.pop()


def _row_date(cell, ctx, err):
    if not cell["date"]:
        err("date", "date is empty")
        return None, None
    try:
        at = when(cell["date"], ctx["order"], ctx["d1904"])
    except _Unclear as e:
        ctx["out"]["needs"]["date_order"] = True
        err("date", str(e))
        return None, None
    except (ValueError, OverflowError):
        err("date", f"\"{safe_text(cell['date'], 30)}\" isn't a date like 31.12.2026 or 2026-12-31 (year with 4 digits)")
        return None, None
    if cell.get("time") and at.time() == datetime.min.time():
        try:
            at += _time_cell(cell["time"])
        except ValueError:
            err("time", "time must be like 14:05")
    if at.date() > ctx["now"].date() or at > ctx["now"] + timedelta(hours=1):       # 1 h: clocks differ a little
        err("date", f"{at:%d.%m.%Y %H:%M} is in the future")
    elif at.year < 2000:
        err("date", f"{at:%d.%m.%Y} is too long ago: check the date")
    timed = at.time() != datetime.min.time()
    return at.date().isoformat(), at.strftime("%H:%M:%S") if timed else None


def _check_purchase(row, cell, ctx, num, err, warn):
    """Product, quantity, money, card and station of one card transaction."""
    vehicle = ctx["vehicles"].all.get(row["vehicle_id"], {})
    product = str(cell.get("product") or "")
    group = product_group(product) if product else "fuel"
    if group is None:
        warn("product", f"\"{safe_text(product, 30)}\" isn't a known fuel: kept apart from fuel")
    fuel = group == "fuel"
    row["category"] = group or "other"
    # quantity and unit: the column's own name says it, then the unit column, the product and the vehicle
    col = next((c for c in ("litres", "kwh", "quantity") if cell.get(c)), None)
    qty = num(col) if col else None
    unit = {"litres": "L", "kwh": "kWh"}.get(col)
    if col == "quantity":
        unit = _unit(cell.get("unit"))
        if fuel and cell.get("unit") and not unit:
            err("unit", f"unit must be litres or kWh, not \"{safe_text(cell['unit'], 20)}\"")
        elif fuel and not unit:
            unit = "kWh" if re.search(ELECTRIC, _plain(product)) else "L" if product else vehicle.get("unit") or "L"
    # money: with VAT if the file has it
    amount, net, vat, rate = num("amount"), num("net"), num("vat"), num("vat_rate")
    if ctx["vat_is_rate"]:
        vat, rate = None, vat if rate is None else rate
    if rate is not None and 0 < rate < 1:                  # Excel keeps 21% as 0.21
        rate = round(rate * 100, 2)
    if rate is not None and not 0 <= rate <= 30:
        warn("vat_rate", "the VAT rate isn't plausible: left empty")
        rate = None
    money = "amount" if cell.get("amount") else "net"
    if not cell.get("amount") and net is not None:
        if vat is not None and net < 0 < vat:
            vat = -vat
        if vat is not None and (abs(vat) > abs(net) * 0.28 + 0.01 or vat * net < 0):
            warn("vat", "the VAT doesn't fit the amount: left empty")
            vat = None
        if vat is None and rate is None and ({"vat", "vat_rate"} & set(cell)):
            warn("net", "this amount is without VAT")
        amount = net + vat if vat is not None else net * (1 + rate / 100) if rate is not None else net
    if not cell.get("amount") and not cell.get("net"):
        err("amount", "amount is empty")
    cur = _row_currency(cell, ctx, err)
    # refunds: both numbers negative, or the file says so
    refund = bool(re.search(REFUND, _plain(f"{cell.get('type') or ''} {product}")))
    if refund:
        qty, amount, vat = (None if x is None else -abs(x) for x in (qty, amount, vat))
    refund = refund or amount is not None and amount < 0 and (qty or 0) <= 0
    if not refund and ((qty or 0) < 0 or (amount or 0) < 0):
        err(col if (qty or 0) < 0 else money, "only one of quantity and amount is negative: a refund has both negative")
    elif refund:
        warn(money, "a refund: it is taken off the total")
    if fuel and not refund and not qty and not (col and qty is None):          # an unreadable number is told already
        err(col or next(c for c in ("litres", "kwh", "quantity") if c in cell), "the quantity is empty or 0")
    if fuel and qty and unit:
        _check_fuel(abs(qty), unit, amount, cur, vehicle, col, money, err, warn)
    if amount is not None and cur and abs(amount) > MAX_AMOUNT_EUR * CURRENCIES[cur]:
        err(money, f"{amount:g} {cur} for one purchase can't be right")
    if vat is not None and amount is not None and (abs(vat) > abs(amount) * 0.28 + 0.01 or vat * amount < 0):
        warn("vat", "the VAT doesn't fit the amount: left empty")
        vat = None
    card = card_last4(cell["card"]) if cell.get("card") else None
    if cell.get("card") and not card:
        warn("card", "the last 4 digits of the card can't be read: left empty")
    row.update(product=safe_text(product, 60) or None, quantity=None if qty is None else round(qty, 3),
               unit=unit if qty is not None else None, amount=None if amount is None else round(amount, 2),
               currency=cur, vat=None if vat is None else round(vat, 2), vat_rate=rate, refund=refund,
               station=safe_text(cell.get("station")) or None, card_last4=card,
               receipt=safe_text(cell.get("receipt"), 40) or None)


def _row_currency(cell, ctx, err):
    if cell.get("currency"):
        cur = _currency(cell["currency"])
        if not cur:
            err("currency", f"unknown currency \"{safe_text(cell['currency'], 10)}\": use a code like EUR")
        return cur
    m = re.search(r"[^\W\d_]{2,3}|[€$£₽₴]", str(cell.get("amount") or cell.get("net") or ""))       # "12,50 EUR"
    cur = m and _currency(m.group()) or ctx["currency"]
    if not cur:
        ctx["no_currency"] = True
    return cur or ctx["default_currency"]


def _check_fuel(qty, unit, amount, cur, vehicle, col, money, err, warn):
    if qty > MAX_QUANTITY[unit]:
        return err(col, f"{qty:g} {unit} in one go can't be right")
    if vehicle.get("unit") and vehicle["unit"] != unit:
        warn(col, f"{vehicle['id']} doesn't use {'litres' if unit == 'L' else 'kWh'}: check the number plate")
    elif vehicle.get("tank") and qty > vehicle["tank"] * (1.15 if unit == "kWh" else 1):       # charging losses
        warn(col, f"{qty:g} {unit} is more than the {'tank' if unit == 'L' else 'battery'} of {vehicle['id']} "
                  f"({vehicle['tank']:g} {unit})")
    if amount == 0:
        warn(money, "the amount is 0")
    elif amount is not None and cur:
        lo, hi = (x * CURRENCIES[cur] for x in PRICE_PER_UNIT[unit])
        price = abs(amount) / qty
        if not lo <= price <= hi:
            err(money, f"{price:.2f} {cur} per {unit} can't be right: check the quantity and the amount")


# ---------------- odometer readings ----------------
def _stamp(day, time=None):
    """(date, time or None) of a reading: a date, a datetime, or "2026-12-01" / "2026-12-01T14:05"."""
    if isinstance(day, datetime):
        day = day.isoformat()
    elif isinstance(day, date):
        day = day.isoformat()
    d, _, t = str(day).replace(" ", "T").partition("T")
    t = time or t[:8]
    t += ":00" if len(t) == 5 else ""
    return date.fromisoformat(d), t if t not in ("", "00:00:00") else None


def _reading_problem(a, b):
    """Why reading b can't follow reading a (each (date, time, km, where)), or None."""
    (day_a, time_a, km_a, where), (day_b, time_b, km_b, _) = a, b
    days = (day_b - day_a).days
    said = f"{km_a:g} km on {day_a:%d.%m.%Y} ({where})"
    if km_b < km_a and (days or time_a and time_b):
        return f"goes backwards: it was already {said}"
    if abs(km_b - km_a) > MAX_KM_PER_DAY * (days + 1):
        return f"jumps too far: it was {said}"
    return None


def _check_odometers(rows, readings, problems):
    """Check each new reading against the saved ones and the good ones before it. Returns the bad row numbers."""
    bad, by_vehicle = set(), {}
    for r in rows:
        if r.get("odometer_km") is not None:
            by_vehicle.setdefault(r["vehicle_id"], []).append((*_stamp(r["date"], r["time"]), r["odometer_km"],
                                                               f"row {r['_row']}", r["_row"]))
    hint = LEFT_EMPTY if rows and "category" in rows[0] else ""
    for vid, new in by_vehicle.items():
        saved = [(*_stamp(day), km, "saved reading", None) for day, km in readings.get(vid, ()) if km is not None]
        order = lambda x: (x[0], x[1] or "", x[2])                                               # noqa: E731
        last, later = None, sorted(saved, key=order)
        for x in sorted(saved + new, key=order):
            if x[4] is None:
                later.pop(0)
                last = x if last is None or x[2] >= last[2] or last[4] is not None else last
                continue
            problem = last and _reading_problem(last[:4], x[:4])
            if not problem and later and x[2] > later[0][2] and _reading_problem(x[:4], later[0][:4]):
                nxt = later[0]
                problem = f"is higher than a later reading: {nxt[2]:g} km on {nxt[0]:%d.%m.%Y} (saved reading)"
            if problem:
                bad.add(x[4])
                problems.append({"row": x[4], "column": "odometer",
                                 "message": f"odometer {x[2]} {problem}{hint}"})
            elif last is None or x[2] >= last[2]:
                last = x
    return bad


def _check_consumption(rows, vehicles, warnings):
    """Warn when the fuel and the km of a vehicle in this file can't both be right. What was in the tank before and
    after isn't known, so one full tank more or less is always allowed."""
    by_vehicle = {}
    for r in rows:
        by_vehicle.setdefault(r["vehicle_id"], []).append(r)
    for vid, own in by_vehicle.items():
        s = _vehicle_summary(vid, own, (), _stamp(min(r["date"] for r in own))[0], _stamp(max(r["date"] for r in own))[0])
        for name, unit in PER_100KM:
            if s[name] is None or vehicles[vid].get("unit", unit) != unit:
                continue
            tank = (vehicles[vid].get("tank") or 600) / s["km"] * 100
            lo, hi = CONSUMPTION[unit]
            if s[name] - tank > hi or s[name] + tank < lo:
                last = max((r for r in own if r["odometer_km"] is not None), key=lambda r: r["odometer_km"])
                warnings.append({"row": last["_row"], "column": "odometer", "message":
                                 f"{vid}: {s[name]:g} {unit} per 100 km over {s['km']} km can't be right: check the "
                                 "odometer, the quantities and the number plates"})


# ---------------- summary ----------------
PER_100KM = (("l_per_100km", "L"), ("kwh_per_100km", "kWh"))
CONSUMPTION = {"L": (3, 90), "kWh": (8, 300)}      # per 100 km, from a small van to a heavy truck; outside = a wrong number
MIN_KM = 100                     # below this, L/100 km says more about the last fill than about the vehicle


def summary(rows, start, end, readings=None, vehicle_ids=None):
    """Per vehicle, for start..end (dates, both included). rows: saved fuel and other rows; readings: as in preview.

    L/100 km and cost per km use only the fuel bought after the first odometer reading of the period, up to the last
    one: the first fill pays for km driven before it. It is an average, because a tank isn't always filled up.
    Each value that the data can't support is None, with the reason in "reasons". "warning": an absurd L/100 km."""
    start, end = _stamp(start)[0], _stamp(end)[0]
    if end < start:
        raise ValueError("the period ends before it starts")
    by_vehicle, keys = {vid: [] for vid in vehicle_ids or ()}, set()
    for r in rows:
        if start <= _stamp(r["date"])[0] <= end and (r.get("key") is None or r["key"] not in keys):
            keys.add(r.get("key"))
            by_vehicle.setdefault(r["vehicle_id"], []).append(r)
    for vid, points in (readings or {}).items():
        if vehicle_ids is None and any(start <= _stamp(day)[0] <= end for day, _ in points):
            by_vehicle.setdefault(vid, [])
    return [_vehicle_summary(vid, by_vehicle[vid], (readings or {}).get(vid, ()), start, end)
            for vid in sorted(by_vehicle)]


def _vehicle_summary(vid, rows, points, start, end):
    at = lambda day, time=None: (lambda d, t: (d, t or "24:00"))(*_stamp(day, time))      # noqa: E731  no time = evening
    fuel = [r for r in rows if r.get("category", "fuel") == "fuel"]
    reasons = {}

    def quantity(items, unit):
        found = [r["quantity"] or 0 for r in items if r["unit"] == unit]
        return round(sum(found), 2) if found else None

    def money(items):
        costs = {}
        for r in items:
            costs[r["currency"]] = round(costs.get(r["currency"], 0) + (r["amount"] or 0), 2)
        return costs

    out = {"vehicle_id": vid, "start": start.isoformat(), "end": end.isoformat(), "fills": sum(not r.get("refund") for r in fuel),
           "litres": quantity(fuel, "L"), "kwh": quantity(fuel, "kWh"), "costs": money(fuel),
           "other_costs": money(r for r in rows if r.get("category", "fuel") != "fuel"), "cost": None,
           "currency": None, "km": None, "l_per_100km": None, "kwh_per_100km": None, "cost_per_km": None,
           "warning": None, "reasons": reasons}
    if len(out["costs"]) == 1:
        (out["currency"], out["cost"]), = out["costs"].items()
    else:
        reasons["cost"] = "purchases in more than one currency" if out["costs"] else "no fuel bought in this period"
    for name, unit in (("litres", "L"), ("kwh", "kWh")):
        if out[name] is None:
            reasons[name] = f"no {'litres' if unit == 'L' else 'kWh'} bought in this period"
    odo = {(at(day), km) for day, km in points if start <= _stamp(day)[0] <= end}
    odo |= {(at(r["date"], r.get("time")), r["odometer_km"]) for r in rows if r.get("odometer_km") is not None}
    odo = sorted(odo)
    if len(odo) < 2:
        why = "at least two odometer readings in this period are needed"
    elif any(b[1] < a[1] for a, b in zip(odo, odo[1:])):
        why = "the odometer readings go backwards"
    else:
        out["km"], why = round(odo[-1][1] - odo[0][1]), None
        if out["km"] < MIN_KM:
            why = f"only {out['km']} km between the readings (at least {MIN_KM} needed)"
    if out["km"] is None:
        reasons["km"] = why
    ratios = ("l_per_100km", "kwh_per_100km", "cost_per_km")
    if why:
        reasons.update(dict.fromkeys(ratios, why))
        return out
    used = [r for r in fuel if odo[0][0] < at(r["date"], r.get("time")) <= odo[-1][0]]
    for name, unit in PER_100KM:
        q = quantity(used, unit)
        if q and q > 0:
            out[name] = round(q / out["km"] * 100, 1)
            if not CONSUMPTION[unit][0] <= out[name] <= CONSUMPTION[unit][1]:
                out["warning"] = f"{out[name]:g} {unit} per 100 km isn't plausible: check the odometer and the quantities"
        else:
            reasons[name] = f"no {'litres' if unit == 'L' else 'kWh'} bought between the first and the last reading"
    costs = money(used)
    if len(costs) == 1 and min(costs.values()) > 0:
        out["cost_per_km"], out["currency"] = round(min(costs.values()) / out["km"], 3), next(iter(costs))
    else:
        reasons["cost_per_km"] = ("purchases in more than one currency" if len(costs) > 1
                                  else "no fuel cost between the first and the last reading")
    return out
