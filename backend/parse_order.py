"""Orders from pasted text: read an email or chat message and fill in a draft order. Simple rules, no
paid API, and no side effects: the draft only becomes an order when a person checks it and presses
Create order (POST /api/orders). English, Latvian and Russian.

If the rules can't find something an order needs, suggest() asks Claude for the open fields (ai.py), when it is on.
Its answers are suggestions next to the draft, each with the words of the message it comes from; the draft itself
stays as the rules read it until a person takes a suggestion over. Never a price.

What it reads:
- places (the app's known places, incl. Latvian case endings and Russian names) and which one is the
  pickup or the drop-off ("from X to Y", "no X uz Y", "из X в Y", "load at", "deliver to"...);
  otherwise the first place named is the pickup and the second the drop-off
- weight ("12 t", "12,5 tonnes", "8 000 kg", "8000кг"); without one, pallets x 400 kg as an estimate
- cargo keywords (mapped to the app's cargo types), urgency ("urgent", "ASAP", "steidzami", "срочно")
- a deadline ("by 14:00", "līdz 14:00", "до 14:00") and the customer ("SIA ...", a From: line or the
  name under "Regards")
"""
import re
import unicodedata

from . import ai
from .data import LOCATIONS
from .untrusted import MAX_ITEMS, plain

PALLET_KG = 400      # estimate when only a pallet count is given

# patterns run on lower-case text with Latvian diacritics removed (Cyrillic kept)
PLACES = {
    "FREEPORT": r"\bfreeport\b|\bport of riga\b|\briga (?:free ?)?port\b|\brigas (?:brivostas?|ostas?)\b|\bbrivost\w*|\bрижск\w* порт\w*|\bпорт\w* риг\w*",
    "RIX_CARGO": r"\b(?:riga )?airport\b|\brix\b|\b(?:rigas )?lidost\w*|\bаэропорт\w*(?: риги)?",
    "RIGA_DEPOT": r"\b(?:riga )?depot\b|\bgranita\b|\bmusu (?:bazes?|noliktav\w*)|\bour (?:yard|warehouse)\b",
    "SALASPILS": r"\bsalaspil\w*|\bсаласпил\w*",
    "KEKAVA": r"\bkekav\w*|\bкекав\w*",
    "OLAINE": r"\bolain\w*|\bолайн\w*",
    "MARUPE": r"\bmarup\w*|\bмаруп\w*",
    "ADAZI": r"\badaz\w*|\bадаж\w*",
    "JURMALA": r"\bjurmal\w*|\bюрмал\w*",
    "JELGAVA": r"\bjelgav\w*|\bелгав\w*",
    "OGRE": r"\bogre\w*|\bогре\w*|\bогр[аиу]?\b",
    "SIGULDA": r"\bsiguld\w*|\bсигулд\w*",
    "CESIS": r"\bces(?:is|u|im)\b|\bцесис\w*",
    "VALMIERA": r"\bvalmier\w*|\bвалмиер\w*",
    "TUKUMS": r"\btukum\w*|\bтукум\w*",
    "DOBELE": r"\bdobel\w*|\bдобел\w*",
    "BAUSKA": r"\bbausk\w*|\bбауск\w*",
    "AIZKRAUKLE": r"\baizkraukl\w*|\bайзкраукл\w*",
    "JEKABPILS": r"\bjekabpil\w*|\bекабпил\w*",
    "DAUGAVPILS": r"\bdaugavpil\w*|\bдаугавпил\w*|\bдвинск\w*",
    "REZEKNE": r"\brezekn\w*|\bрезекн\w*",
    "LIEPAJA": r"\bliepaj\w*|\bлиепа\w*",
    "VENTSPILS": r"\bventspil\w*|\bвентспил\w*",
    "LIMBAZI": r"\blimbaz\w*|\bлимбаж\w*",
    "SAULKRASTI": r"\bsaulkrast\w*|\bсаулкраст\w*",
}
RIGA = r"\brig(?:a|as|u|ai)\b|\bриг[аиуе]\b"     # "Riga" alone: the Riga depot, to be checked

PICKUP_CUES = r"\b(?:from|pick ?up|pick-up|collect\w*|load(?:ing)? (?:at|in)|loading|ex|origin|no|iekrau\w*|savak\w*|из|от|забрать|погрузк\w*|загрузк\w*)\b"
DROPOFF_CUES = r"\b(?:to|into|deliver\w*|drop(?:-? ?off)?|unload\w*|destination|uz|piegad\w*|izkrau\w*|в|во|на|доставк\w*|доставить|выгрузк\w*|разгрузк\w*)\b"

WEIGHT = re.compile(r"(\d{1,3}(?:[  .]\d{3})+|\d+(?:[.,]\d+)?)\s*(kgs?|kilo\w*|кг|t|tn|tons?|tonnes?|tonn\w*|т|тонн\w*)(?![\w])")
PALLETS = re.compile(r"(\d+)\s*(?:euro ?)?(?:pallets?|paletes?|palet\w*|паллет\w*|поддон\w*)")
URGENT = re.compile(r"\b(?:urgent\w*|asap|as soon as possible|rush|express|steidz\w*|срочн\w*)\b")
DEADLINE = re.compile(r"\b(?:by|before|until|till|no later than|latest|lidz|до|не позднее)\s*(\d{1,2})[:.](\d{2})\b")
COMPANY = re.compile(r"\b(SIA|AS|UAB|OÜ|OU|OOO|ООО)\s+[\"“'«]?([A-ZĀČĒĢĪĶĻŅŠŪŽА-Я][\w&.\- ]{1,40}?)[\"”'»]?(?=[,.\n]|$| -| \()")
# [ \t] where a line starts or ends, not \s: that runs over empty lines, and a message of only those took seconds
FROM_LINE = re.compile(r"^[ \t]*(?:from|no|от)[ \t]*:\s*\"?([^<\n\"]{2,60}?)\"?\s*(?:<[^>]*>)?\s*$", re.I | re.M)
SIGN_OFF = re.compile(r"^[ \t]*(?:best regards|kind regards|regards|thanks|thank you|br|ar cie\w+|paldies|с уважением|спасибо)[,!.]*[ \t]*$\n\s*([^\n]{2,60})", re.I | re.M)

CARGO_WORDS = [
    (r"fertili|mesl|удобрен", "fertiliser bags"),
    (r"timber|lumber|wood|kokmaterial|balk|древесин|пиломатериал|\bлес\b", "timber"),
    (r"steel|metal|teraud|сталь|металл", "steel coils"),
    (r"container|konteiner|контейнер", "containers"),
    (r"furniture|mebel|мебел", "furniture"),
    (r"electronic|elektronik|электрон", "electronics"),
    (r"building material|construction|buvmateriali|стройматериал", "building materials"),
    (r"glass ?fib|stikla skiedr|стекловолок", "glass fibre rolls"),
    (r"frozen|refrigerat|reefer|saldet|заморож|рефриж", "frozen food"),
    (r"paper|papir|бумаг", "paper rolls"),
    (r"medic|pharma|zales|медиц|лекарств", "medical supplies"),
    (r"auto ?parts|spare parts|car parts|rezerves dal|запчаст", "auto parts"),
    (r"beverage|drinks|dzerien|напит", "beverages"),
    (r"grocer|food|partik|продукт", "pallets of groceries"),
]


def _norm(text):
    """Lower case, Latvian letters without diacritics (ā -> a), Cyrillic kept as it is."""
    out = []
    for ch in text.lower():
        if "a" <= ch <= "z" or not ch.isalpha() or "Ѐ" <= ch <= "ӿ":
            out.append(ch)
        else:
            out.append(unicodedata.normalize("NFKD", ch)[0])
    return "".join(out)


def _places(t, known):
    """[(start, end, key, generic)] in text order, without a generic 'Riga' inside a specific match."""
    found = []
    patterns = {k: p for k, p in PLACES.items() if k in known}
    for key, (name, *_) in known.items():               # the company's own depots and customer addresses: by their full name
        if key not in PLACES and len(name) >= 4 and (n := _norm(name)) in t:       # there can be thousands
            patterns[key] = r"(?<!\w)" + re.escape(n) + r"(?!\w)"
    for key, pat in patterns.items():
        found += [(m.start(), m.end(), key, False) for m in re.finditer(pat, t)]
    # "Baltic Wood, Ogre" is that customer's address, not also the town of Ogre
    specific, longest = [], (0, 0)
    for f in sorted(found, key=lambda f: (f[0], -f[1])):
        if f[1] > longest[1]:
            longest = f[:2]
        if f[:2] == longest:                            # otherwise it lies inside the longer name
            specific.append(f)
    found = list(specific)
    for m in re.finditer(RIGA, t):
        if "RIGA_DEPOT" in known and not any(s <= m.start() < e for s, e, _, _ in specific):
            found.append((m.start(), m.end(), "RIGA_DEPOT", True))
    found.sort()
    seen, out = set(), []
    for f in found:            # one entry per place, first mention
        if f[2] not in seen:
            seen.add(f[2])
            out.append(f)
    return out


def _role(t, start):
    """'pickup' / 'dropoff' from the nearest cue word in the 40 characters before a place."""
    window = t[max(0, start - 40):start]
    p = [m.end() for m in re.finditer(PICKUP_CUES, window)]
    d = [m.end() for m in re.finditer(DROPOFF_CUES, window)]
    if not p and not d:
        return None
    return "pickup" if (p[-1] if p else -1) > (d[-1] if d else -1) else "dropoff"


def _number(s, unit):
    s = s.replace(" ", " ")
    if re.fullmatch(r"\d{1,3}(?:[ .]\d{3})+", s):          # 8 000 / 8.000 = thousands
        s = re.sub(r"[ .]", "", s)
    v = float(s.replace(",", "."))
    return v if unit.startswith(("kg", "kilo", "кг")) else v * 1000


def parse(text, places=None):
    """places: {key: (name, lat, lon)} of the company; a place it added itself is found by its name."""
    places = LOCATIONS if places is None else places
    text = plain(text, 5000, lines=True)
    t = _norm(text)
    if len(t) != len(text):       # rare letters whose lower case is longer: quote from the normalised text
        text = t
    found, missing = [], []

    # places and their roles
    found_at = _places(t, places)
    roles = {}
    for s, e, key, generic in found_at:
        r = _role(t, s)
        if r and r not in roles:
            roles[r] = (key, generic, text[s:e])
    rest = [p for p in found_at if p[2] not in {v[0] for v in roles.values()}]
    for r in ("pickup", "dropoff"):           # no cue word: first place named = pickup, next = drop-off
        if r not in roles and rest:
            s, e, key, generic = rest.pop(0)
            roles[r] = (key, generic, text[s:e])
    draft = {}
    for r in ("pickup", "dropoff"):
        if r in roles:
            key, generic, said = roles[r]
            draft[r] = {"key": key, "name": places[key][0], "said": said.strip(), "check": generic}
            found.append(f"{'Pickup' if r == 'pickup' else 'Drop-off'}: {places[key][0]} (“{said.strip()}”)"
                         + (" - only the city was given, so the Riga depot is a guess" if generic else ""))
        else:
            draft[r] = None
            missing.append("pickup place" if r == "pickup" else "drop-off place")
    if draft["pickup"] and draft["dropoff"] and draft["pickup"]["key"] == draft["dropoff"]["key"]:
        draft["dropoff"] = None
        missing.append("a drop-off different from the pickup")

    # weight
    weight, estimated = None, False
    m = WEIGHT.search(t)
    if m:
        weight = round(_number(m.group(1), m.group(2)))
        found.append(f"Weight: {weight:,} kg (“{m.group(0).strip()}”)")
    pal = PALLETS.search(t)
    if weight is None and pal:
        weight, estimated = int(pal.group(1)) * PALLET_KG, True
        found.append(f"Weight: about {weight:,} kg, estimated from {pal.group(1)} pallets x {PALLET_KG} kg")
    impossible = weight is not None and not 1 <= weight <= 40000
    if impossible:
        found.append(f"Weight {weight:,} kg is more than one truck carries (40 t); split it into several orders")
        weight = None
    if weight is None:
        missing.append("weight")

    # cargo
    cargo = next((name for pat, name in CARGO_WORDS if re.search(pat, t)), None)
    if pal and cargo in (None, "pallets of groceries") and not re.search(r"grocer|food|partik|продукт", t):
        cargo = f"{pal.group(1)} pallets"
    no_cargo = not cargo
    if cargo:
        found.append(f"Cargo: {cargo}")
    else:
        cargo = "general cargo"
        missing.append("what the cargo is")

    urgent = bool(URGENT.search(t))
    if urgent:
        found.append("Urgent")
    deadline = None
    d = DEADLINE.search(t)
    if d and int(d.group(1)) < 24 and int(d.group(2)) < 60:
        deadline = f"{int(d.group(1)):02d}:{d.group(2)}"
        found.append(f"Deadline: {deadline}")

    customer = None
    c = COMPANY.search(text)
    if c:
        customer = f"{c.group(1)} {c.group(2).strip()}"
    else:
        f = FROM_LINE.search(text) or SIGN_OFF.search(text)
        if f:
            customer = f.group(1).strip()
    if customer:
        found.append(f"Customer: {customer}")

    ready = draft["pickup"] is not None and draft["dropoff"] is not None and weight is not None
    unread = {"pickup": not draft["pickup"], "dropoff": not draft["dropoff"], "weight": weight is None and not impossible,
              "cargo": no_cargo, "deadline": not deadline, "customer": not customer}
    return {"pickup": draft["pickup"], "dropoff": draft["dropoff"], "weight": weight, "weight_estimated": estimated,
            "cargo": cargo, "urgent": urgent, "deadline": deadline, "customer": customer,
            "found": found, "missing": missing, "ready": ready,
            "check": [x for x in ("pickup", "dropoff") if draft[x] and draft[x]["check"]] + (["weight"] if estimated else []),
            "open": [f for f, yes in unread.items() if yes], "suggestions": []}


NEEDED = {"pickup", "dropoff", "weight", "cargo"}       # an order without a deadline or customer is a normal one


def suggest(text, draft, places=None, company=None):
    """The draft with Claude's suggestions for its open fields: [{"field", "value", "label", "quote"}]. Nothing else in
    it changes. No call if the rules found everything an order needs. Takes seconds: never call it under world.lock."""
    places = LOCATIONS if places is None else places
    if not NEEDED & set(draft["open"]):
        return draft
    # a prompt takes MAX_ITEMS places: the newest customer addresses that still fit. The rules above know all of them.
    offer = [k for k in places if not k.startswith("C-")]
    own = [k for k in places if k.startswith("C-")]
    offer = {k: places[k][0] for k in (offer + own[max(0, len(offer) + len(own) - MAX_ITEMS):])[:MAX_ITEMS]}
    got = ai.read_order(company, text, draft["open"], offer).value or {}
    ends = {r: (draft[r] or {}).get("key") or got.get(r, {}).get("value") for r in ("pickup", "dropoff")}
    if ends["pickup"] == ends["dropoff"]:                # the same place twice: one of them is wrong
        got = {f: s for f, s in got.items() if f not in ends}
    label = {"pickup": lambda k: places[k][0], "dropoff": lambda k: places[k][0], "weight": lambda kg: f"{kg:,} kg"}
    return draft | {"suggestions": [{"field": f, "value": s["value"], "label": label.get(f, str)(s["value"]),
                                     "quote": s["quote"]} for f, s in got.items()]}
