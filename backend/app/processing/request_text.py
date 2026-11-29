"""AutoRequest: a buyer's request (Ζήτηση) read from text or from link parameters.

Three inputs become one ``RequestDraft``:

* the "LIVE at Spitogatos" e-mail (``Αίτηση ζήτησης ακινήτου από επισκέπτη του Spitogatos Network``): request code,
  date, contact line (name, phone, e-mail), the "ψάχνει ακίνητο" line (type, sale/rent, price, size, area with its
  wider place in brackets) and the visitor's free message;
* free notes from a call ("ζητάει 3άρι Χαλάνδρι έως 350κ, Μαρία 69…"): the same rules over the whole text;
* ``autorequest:details?…`` link parameters (``from_params``).

The structured line gives the base values: its price is the most the buyer pays (``price_max``), its size the least
(``size_min``). The message is read by the same rules and what it states wins (105-140 τμ, 3 δωμάτια, the areas it lists,
χρονολογίας από το 2010). When the name model is downloaded, it reads the message too and fills what the rules missed
(``fill_from_model``). Places stay names here; ``autorequest.py`` matches them to the CRM's locations.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .vocab import PROPERTY_TYPES, clean_phone, fold, strip_accents

Source = Literal["spitogatos", "notes", "link"]


class RequestDraft(BaseModel):
    source: Source = "notes"
    source_code: Optional[str] = None  # Spitogatos "Κωδικός αίτησης"
    submitted: Optional[str] = None  # YYYY-MM-DD
    name: Optional[str] = None
    phone: Optional[str] = None  # clean_phone digits
    email: Optional[str] = None
    listing_type: Literal["sale", "rent"] = "sale"
    property_types: list[str] = Field(default_factory=list)  # vocab.PROPERTY_TYPES keys, one category
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    size_min: Optional[int] = None
    size_max: Optional[int] = None
    areas: list[str] = Field(default_factory=list)  # place names as written
    # Capitalised words in free notes that may be places: kept only when the CRM has a place of that name.
    area_guesses: list[str] = Field(default_factory=list)
    area_context: Optional[str] = None  # "Αθήνα - Βόρεια Προάστια": tells same-name places apart
    bedrooms_min: Optional[int] = None
    bathrooms_min: Optional[int] = None
    year_min: Optional[int] = None
    floor_min: Optional[int] = None  # the CRM's floor numbers: -1 basement, 0 ground floor
    parking: Optional[bool] = None
    elevator: Optional[bool] = None
    storage: Optional[bool] = None
    furnished: Optional[bool] = None
    pets: Optional[bool] = None
    message: Optional[str] = None
    summary_line: Optional[str] = None  # the site's "ψάχνει ακίνητο" line as written
    notes: str = ""  # the CRM request's "ΣΗΜΕΙΩΣΕΙΣ ΜΟΥ" (Description)
    from_model: list[str] = Field(default_factory=list)  # fields the name model filled
    guessed: list[str] = Field(default_factory=list)  # fields set by a default, not by the text


# Words for property types, folded (no accents, capitals). Order matters: longer words first.
TYPE_WORDS: list[tuple[str, list[str]]] = [
    ("ΟΡΟΦΟΔΙΑΜΕΡΙΣΜΑ", ["floor_apartment"]),
    ("ΔΙΑΜΕΡΙΣΜΑ", ["apartment", "floor_apartment"]),  # as the office files them: Διαμέρισμα + Οροφοδιαμέρισμα
    ("ΓΚΑΡΣΟΝΙΕΡΑ", ["studio"]),
    ("STUDIO", ["studio"]),
    ("ΣΤΟΥΝΤΙΟ", ["studio"]),
    ("ΜΕΖΟΝΕΤΑ", ["maisonette"]),
    ("ΜΟΝΟΚΑΤΟΙΚΙΑ", ["detached_house"]),
    ("ΔΙΠΛΟΚΑΤΟΙΚΙΑ", ["semi_detached"]),
    ("ΒΙΛΑ", ["villa"]),
    ("LOFT", ["loft"]),
    ("ΣΥΓΚΡΟΤΗΜΑ ΚΑΤΟΙΚΙΩΝ", ["apartment_complex"]),
    ("ΚΤΙΡΙΟ", ["building"]),
    ("ΓΡΑΦΕΙΟ", ["office"]),
    ("ΚΑΤΑΣΤΗΜΑ", ["store"]),
    ("ΒΙΟΜΗΧΑΝΙΚΟΣ ΧΩΡΟΣ", ["industrial"]),
    ("ΒΙΟΤΕΧΝΙΚΟΣ ΧΩΡΟΣ", ["craft_space"]),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΟΣ ΧΩΡΟΣ", ["office", "store"]),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΟ ΧΩΡΟ", ["office", "store"]),
    ("ΞΕΝΟΔΟΧΕΙΟ", ["hotel"]),
    ("ΑΙΘΟΥΣΑ", ["hall"]),
    ("ΟΙΚΟΠΕΔΟ", ["plot"]),
    ("ΑΓΡΟΤΕΜΑΧΙΟ", ["parcel"]),
    ("ΑΓΡΟΤΙΚΟ", ["parcel"]),
    ("ΜΟΝΟΚΑΤΟΙΚ", ["detached_house"]),
    ("ΣΠΙΤΙ", ["apartment", "floor_apartment", "maisonette", "detached_house"]),
    ("ΚΑΤΟΙΚΙΑ", ["apartment", "floor_apartment", "maisonette", "detached_house"]),
    ("APARTMENT", ["apartment", "floor_apartment"]),
    ("FLAT", ["apartment", "floor_apartment"]),
    ("HOUSE", ["detached_house", "maisonette"]),
]
DEFAULT_TYPES = ["apartment", "floor_apartment"]
# "Αποθήκη" is a property type only on the site's structured line; in a message it is a storage room.
FORM_ONLY_TYPES = [("ΑΠΟΘΗΚΗ", ["warehouse"])]

# The form's sale / rent words and the message's, folded.
RENT_WORDS = ("ΕΝΟΙΚΙΑΣ", "ΕΝΟΙΚΙΟ", "ΝΟΙΚΙΑΣ", "ΝΟΙΚΙΑΖ", "ΜΙΣΘΩΣ", "RENT", "LEASE")
SALE_WORDS = ("ΠΩΛΗΣ", "ΑΓΟΡΑ", "ΑΓΟΡΑΣ", "BUY", "PURCHASE", "SALE")

NUMBER_WORDS = {"ΕΝΑ": 1, "ΜΙΑ": 1, "ΔΥΟ": 2, "ΤΡΙΑ": 3, "ΤΡΕΙΣ": 3, "ΤΕΣΣΕΡΑ": 4, "ΤΕΣΣΕΡΙΣ": 4, "ΠΕΝΤΕ": 5,
                "ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5}
# "τριάρι" = three rooms with the living room = 2 bedrooms.
ROOMS_WORDS = {"ΔΥΑΡΙ": 1, "ΤΡΙΑΡΙ": 2, "ΤΕΣΣΑΡΙ": 3, "ΤΕΣΣΕΡΑΡΙ": 3, "ΠΕΝΤΑΡΙ": 4}

# Capitalised words that start sentences in requests and are never places (saves CRM lookups).
NOT_PLACES = {
    "ΕΝΔΙΑΦΕΡΟΜΑΙ", "ΘΕΛΩ", "ΘΕΛΕΙ", "ΘΕΛΟΥΝ", "ΨΑΧΝΩ", "ΨΑΧΝΕΙ", "ΖΗΤΑΕΙ", "ΖΗΤΑ", "ΖΗΤΗΣΗ", "ΜΕ", "ΓΙΑ", "ΣΕ",
    "Ο", "Η", "ΤΟ", "ΟΙ", "ΤΑ", "ΚΑΛΗΣΠΕΡΑ", "ΚΑΛΗΜΕΡΑ", "ΓΕΙΑ", "ΕΥΧΑΡΙΣΤΩ", "ΠΕΡΙΟΧΕΣ", "ΠΕΡΙΟΧΗ", "ΜΗΝΥΜΑ",
    "ΚΥΡΙΑ", "ΚΥΡΙΟΣ", "ΚΑΛΕΣΕ", "ΚΑΛΕΣΑ", "ΤΗΛ", "ΤΗΛΕΦΩΝΟ", "EMAIL", "ΔΙΑΜΕΡΙΣΜΑ", "ΜΕΖΟΝΕΤΑ", "ΜΟΝΟΚΑΤΟΙΚΙΑ",
    "ΣΠΙΤΙ", "ΟΧΙ", "ΝΑΙ", "ΚΑΙ", "Η", "ΑΠΟ", "ΕΩΣ", "ΜΕΧΡΙ", "ΠΡΟΤΙΜΑ", "ΠΡΟΤΙΜΗΣΗ", "ΙΔΑΝΙΚΑ", "ΕΙΝΑΙ",
    "ΧΡΕΙΑΖΕΤΑΙ", "ΧΡΕΙΑΖΟΜΑΣΤΕ", "ΘΕΛΟΥΜΕ", "ΨΑΧΝΟΥΜΕ", "HELLO", "HI", "I", "WE", "THE", "PARKING", "ΑΝ",
}
AREA_JOINERS = {"ΚΑΙ", "Η", "Ή", "&", "/", "ΑΛΛΑ", "AND", "OR"}
# Lower-case words that are part of place names ("Νέα Σμύρνη" never has them, but "Άγιος Ιωάννης Ρέντη" neither;
# "του"/"της" do: "Παλαιό Φάληρο" no, "Κηφισιά" no, "Ν. Ηράκλειο" no — but "Άνω Λιόσια του Δήμου" never in requests).
AREA_STOP = re.compile(r"^[a-zα-ωάέήίόύώϊϋΐΰ]")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+|00)?(?:30)?[\s-]?(?:69\d|2\d{2})[\s-]?\d{3}[\s-]?\d{4}(?!\d)|(?<!\d)(?:\+|00)\d[\d\s-]{8,16}\d(?!\d)")
_DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})")

# Numbers: "430.000", "1.250.000", "1,2", "350", "105". (Folded text: no accents, capitals.)
_NUM = r"\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?"
_RANGE = r"(?:-|–|—|ΕΩΣ|ΜΕΧΡΙ|ΩΣ|TO|ΚΑΙ)"
_MONEY_UNIT = r"(?:€|ΕΥΡΩ|EURO|EUR\b|K\b|Κ\b|ΧΙΛ\w*|ΧΙΛΙΑΡΙΚ\w*|ΕΚ\b|ΕΚΑΤ\w*|M\b|ΜΥΡΙ\w*)"
_SIZE_UNIT = r"(?:Τ\.?\s?Μ\.?|ΤΜ\b|ΤΕΤΡΑΓΩΝΙΚ\w*|M2|M²|Μ2|SQM|SQ\.?\s?M)"
_PRICE = re.compile(rf"(?:(?P<a>{_NUM})\s*(?P<ua>{_MONEY_UNIT})?\s*{_RANGE}\s*)?(?P<b>{_NUM})\s*(?P<ub>{_MONEY_UNIT})")
_SIZE = re.compile(rf"(?:(?P<a>\d{{2,4}})\s*{_SIZE_UNIT}?\s*{_RANGE}\s*)?(?P<b>\d{{2,4}})\s*(?P<plus>\+)?\s*{_SIZE_UNIT}")
_MAX_WORDS = re.compile(r"(?:ΕΩΣ|ΜΕΧΡΙ|ΩΣ|MAX\w*|ΜΑΞΙΜΟΥΜ|BUDGET|ΜΠΑΤΖΕΤ|ΠΡΟΥΠΟΛΟΓΙΣΜ\w*|ΤΟ ΠΟΛΥ|UP TO|UNDER|ΚΑΤΩ ΑΠΟ)\s*$")
_MIN_WORDS = re.compile(r"(?:ΑΠΟ|ΤΟΥΛΑΧΙΣΤΟΝ|ΤΟΥΛ\.?|ΠΑΝΩ ΑΠΟ|ΑΝΩ ΤΩΝ|MIN\w*|AT LEAST|OVER|ΜΕΓΑΛΥΤΕΡΟ ΑΠΟ)\s*$")


def _amount(text: str) -> float:
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", text):
        return float(re.sub(r"[.,]", "", text))
    return float(text.replace(",", "."))


def _money(number: str, unit: Optional[str]) -> int:
    value = _amount(number)
    unit = (unit or "").strip()
    if unit and (unit[0] in "KΚΧ" or unit.startswith("ΧΙΛ")):
        value *= 1_000
    elif unit and (unit.startswith("ΕΚ") or unit == "M" or unit.startswith("ΜΥΡΙ")):
        value *= 1_000_000
    return int(round(value))


def _folded(text: str) -> str:
    """Capitals without accents, with the same length as ``text`` (so positions line up)."""
    return "".join(strip_accents(c).upper() or c for c in text)


def find_price(text: str) -> tuple[Optional[int], Optional[int]]:
    """(min, max) from "έως 350κ", "350-400χιλ", "από 250.000 €", "1,2 εκ"; one bare amount is the most they pay."""
    folded = _folded(text)
    for m in _PRICE.finditer(folded):
        unit_b = m.group("ub")
        high = _money(m.group("b"), unit_b)
        if high < 100:  # "3 K" in "3 κουζίνες"? not money
            continue
        if m.group("a"):
            low = _money(m.group("a"), m.group("ua") or unit_b)
            if low < 1000 <= high and not m.group("ua"):  # "300-350χιλ": the unit belongs to both
                low = _money(m.group("a"), unit_b)
            return (min(low, high), max(low, high))
        before = folded[max(0, m.start() - 25):m.start()]
        if _MIN_WORDS.search(before) and not _MAX_WORDS.search(before):
            return high, None
        return None, high
    # No unit: a big number after "έως" / "από" / "budget" ("έως 300.000", "budget 250000") is money too.
    m = re.search(r"(ΕΩΣ|ΜΕΧΡΙ|ΑΠΟ|BUDGET|ΜΠΑΤΖΕΤ|ΤΙΜΗ|ΤΟΥΛΑΧΙΣΤΟΝ)\s+(\d{1,3}(?:[.,]\d{3})+|\d{5,8})(?!\s*[.,]?\d)(?!\s*" + _SIZE_UNIT + ")",
                  folded)
    if m:
        value = _money(m.group(2), None)
        return (value, None) if m.group(1) in ("ΑΠΟ", "ΤΟΥΛΑΧΙΣΤΟΝ") else (None, value)
    return None, None


def find_size(text: str) -> tuple[Optional[int], Optional[int]]:
    """(min, max) m² from "105-140 τμ", "από 100 τ.μ.", "100+ τμ", "έως 80τμ"; one bare size is the least they want."""
    folded = _folded(text)
    for m in _SIZE.finditer(folded):
        high = int(m.group("b"))
        if m.group("a"):
            low = int(m.group("a"))
            return min(low, high), max(low, high)
        before = folded[max(0, m.start() - 25):m.start()]
        if _MAX_WORDS.search(before) and not m.group("plus"):
            return None, high
        return high, None
    return None, None


def find_bedrooms(text: str) -> Optional[int]:
    folded = _folded(text)
    m = re.search(r"(\d)\s*(?:ΥΠΝΟΔΩΜΑΤΙ\w*|Υ/Δ|ΥΔ\b|ΔΩΜΑΤΙ\w*|ΚΡΕΒΑΤΟΚΑΜΑΡ\w*|BED\w*|ROOMS?\b)", folded)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(" + "|".join(NUMBER_WORDS) + r")\s+(?:ΥΠΝΟΔΩΜΑΤΙ\w*|ΔΩΜΑΤΙ\w*|ΚΡΕΒΑΤΟΚΑΜΑΡ\w*|BED\w*)", folded)
    if m:
        return NUMBER_WORDS[m.group(1)]
    m = re.search(r"(\d)\s*-?\s*ΑΡΙ\b", folded)  # "3άρι"
    if m:
        return max(0, int(m.group(1)) - 1) or None
    m = re.search(r"\b(" + "|".join(ROOMS_WORDS) + r")\b", folded)
    return ROOMS_WORDS[m.group(1)] if m else None


def find_bathrooms(text: str) -> Optional[int]:
    folded = _folded(text)
    m = re.search(r"(\d)\s*(?:ΜΠΑΝΙ\w*|BATH\w*)", folded)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(" + "|".join(NUMBER_WORDS) + r")\s+(?:ΜΠΑΝΙ\w*|BATH\w*)", folded)
    return NUMBER_WORDS[m.group(1)] if m else None


def find_year(text: str, today: Optional[date] = None) -> Optional[int]:
    folded = _folded(text)
    m = re.search(r"(?:ΧΡΟΝΟΛΟΓΙ\w*|ΚΑΤΑΣΚΕΥ\w*|ΕΤΟΣ|ΕΤΟΥΣ|ΜΕΤΑ\s+ΤΟ|ΑΠΟ\s+ΤΟ|ΝΕΟΤΕΡ\w*|BUILT|AFTER|ΣΕ\s+ΚΤΙΡΙΟ)"
                  r"[^\d\n]{0,25}?((?:19[5-9]|20[0-4])\d)(?!\s*(?:€|ΕΥΡΩ|Τ\.?Μ|ΤΜ))", folded)
    if m:
        return int(m.group(1))
    m = re.search(r"((?:19[5-9]|20[0-4])\d)\s*(?:\+|ΚΑΙ\s+ΜΕΤΑ|ΚΑΙ\s+ΝΕΟΤΕΡ\w*|ΕΩΣ\s+ΣΗΜΕΡΑ|ΚΑΙ\s+ΠΑΝΩ|AND\s+NEWER)", folded)
    if m:
        return int(m.group(1))
    if re.search(r"ΝΕΟΔΜΗΤ\w*|NEW\s*BUILD", folded):
        return (today or date.today()).year - 5
    return None


def find_floor(text: str) -> Optional[int]:
    folded = _folded(text)
    m = re.search(r"ΑΠΟ\s+(?:ΤΟΝ\s+)?(\d+)\s*(?:Ο|ΟΣ|ΟΥ)?\s+ΟΡΟΦ", folded) or re.search(r"(\d+)\s*(?:Ο|ΟΣ)\s+ΟΡΟΦ\w*\s+ΚΑΙ\s+(?:ΠΑΝΩ|ΑΝΩ)", folded)
    if m:
        return int(m.group(1))
    if re.search(r"(?:ΟΧΙ|ΕΚΤΟΣ|ΔΕΝ\s+ΘΕΛΕΙ|ΟΥΤΕ)\s+(?:ΣΕ\s+)?(?:ΙΣΟΓΕΙ|ΗΜΙΥΠΟΓΕΙ|ΥΠΟΓΕΙ)", folded):
        return 1
    if re.search(r"ΥΠΕΡΥΨΩΜΕΝ\w*\s+ΚΑΙ\s+ΠΑΝΩ|ΟΡΟΦΟ\s+ΚΑΙ\s+ΠΑΝΩ", folded):
        return 1
    return None


def find_extras(text: str) -> dict[str, bool]:
    folded = _folded(text)
    found = {}
    checks = {
        "parking": r"PARKING|ΠΑΡΚΙΝΓΚ|ΠΑΡΚΙΓΚ|ΘΕΣΗ\s+ΣΤΑΘΜΕΥΣΗΣ|ΓΚΑΡΑΖ|GARAGE",
        "elevator": r"ΑΣΑΝΣΕΡ|ΑΝΕΛΚΥΣΤΗΡ\w*|ELEVATOR|LIFT\b",
        "storage": r"ΑΠΟΘΗΚ\w*|STORAGE",
        "furnished": r"ΕΠΙΠΛΩΜΕΝ\w*|FURNISHED",
        "pets": r"ΚΑΤΟΙΚΙΔΙ\w*|ΣΚΥΛΟ|ΓΑΤΑ|PETS?\b|DOG|CAT\b",
    }
    for key, pattern in checks.items():
        m = re.search(pattern, folded)
        if m:
            before = folded[max(0, m.start() - 14):m.start()]
            if re.search(r"(?:ΧΩΡΙΣ|ΟΧΙ|ΔΕΝ\s+ΘΕΛΕΙ|ΑΝΕΠΙΠΛΩΤ\w*|UN|NO)\s*$", before) or re.search(r"ΑΝΕΠΙΠΛΩΤ", folded[m.start() - 2:m.end()]):
                continue  # "χωρίς κατοικίδια" says nothing the CRM can match
            found[key] = True
    return found


def find_types(text: str, form: bool = False) -> list[str]:
    folded = fold(text)
    words = TYPE_WORDS + (FORM_ONLY_TYPES if form else [])
    hits: list[tuple[int, list[str]]] = []
    for word, keys in words:
        for m in re.finditer(rf"\b{word}", folded):
            if not any(start <= m.start() < end for start, end, _ in hits):  # "ΟΡΟΦΟΔΙΑΜΕΡΙΣΜΑ" is not also "ΔΙΑΜΕΡΙΣΜΑ"
                hits.append((m.start(), m.start() + len(word), keys))
    if not hits and re.search(r"\d\s*-?\s*ΑΡΙ\b|\b(?:" + "|".join(ROOMS_WORDS) + r")\b", _folded(text)):
        return list(DEFAULT_TYPES)
    hits.sort()
    out: list[str] = []
    for _, _, keys in hits:
        out += [k for k in keys if k not in out]
    return one_category(out)


def one_category(types: list[str]) -> list[str]:
    """The CRM request has one category (Κατοικία / Επαγγελματικό / Γη): keep the first type's."""
    if not types:
        return []
    category = PROPERTY_TYPES[types[0]][2]
    return [t for t in types if PROPERTY_TYPES[t][2] == category]


def find_listing_type(text: str) -> Optional[str]:
    folded = fold(text)
    rent = min((folded.find(w) for w in RENT_WORDS if w in folded), default=-1)
    sale = min((folded.find(w) for w in SALE_WORDS if w in folded), default=-1)
    if rent >= 0 and (sale < 0 or rent < sale):
        return "rent"
    if sale >= 0:
        return "sale"
    return None


def find_areas(text: str) -> list[str]:
    """Place names after "περιοχή/-ές" (or "σε/στο/στη/στα/στις"), split at commas and "και"/"ή", each a run
    of capitalised words ("Αγια Παρασκευη", "Ν. Σμύρνη"). They are checked against the CRM's places later."""
    out: list[str] = []
    for m in re.finditer(r"(?i)(?<!\w)(?:περιοχ\w*|περιοχες|areas?|στις|στους|στα|στο|στη|στην|στον|σε)\s*[:\-]?\s*", text):
        out += _place_run(text[m.end():])
    return [a for a in dict.fromkeys(out) if fold(a) not in NOT_PLACES]


def _place_run(rest: str) -> list[str]:
    places, current = [], []
    for token in re.findall(r"[\w.'’-]+|[,;/&()]|\n", rest[:220]):
        key = fold(token)
        if token in (",", ";", "/", "&") or key in AREA_JOINERS:
            if current:
                places.append(" ".join(current))
                current = []
            continue
        if token in ("\n", "(", ")") or AREA_STOP.match(token) or token[0].isdigit():
            break
        if token[0].isupper() or (len(token) == 2 and token.endswith(".")):
            current.append(token)
            if token.endswith(".") and len(token) > 3:  # "…, Ατλαντίδα. Καλύτερα …": the sentence ends here
                break
        else:
            break
    if current:
        places.append(" ".join(current))
    return [p.strip(" .-") for p in places if len(p.strip(" .-")) >= 3]


def capitalised_runs(text: str) -> list[str]:
    """Runs of capitalised words anywhere ("Χαλάνδρι", "Αγία Παρασκευή"): place candidates in free notes."""
    out = []
    for m in re.finditer(r"(?:[A-ZΑ-ΩΆΈΉΊΌΎΏ][\w'’.-]+)(?:\s+[A-ZΑ-ΩΆΈΉΊΌΎΏ][\w'’.-]+){0,2}", text):
        run = m.group(0).strip(" .-")
        if fold(run) not in NOT_PLACES and len(run) >= 3 and not _EMAIL.search(run):
            out.append(run)
    return list(dict.fromkeys(out))


# -- whole texts ----------------------------------------------------------------------

SPITOGATOS_MARK = re.compile(r"(?i)spitogatos|σπιτογ[άα]τ")


def _label(text: str, label: str) -> Optional[str]:
    m = re.search(rf"(?im)^\s*{label}\s*:\s*(.*)$", text)
    return m.group(1).strip() if m else None


def parse_contact(line: str, draft: RequestDraft) -> None:
    email = _EMAIL.search(line)
    if email:
        draft.email = email.group(0).lower()
        line = line.replace(email.group(0), " ")
    phone = _PHONE.search(line)
    if phone:
        draft.phone = clean_phone(phone.group(0))
        line = line.replace(phone.group(0), " ")
    name = " ".join(p.strip() for p in re.split(r"[,;|]", line) if p.strip() and re.search(r"[^\W\d_]", p))
    draft.name = re.sub(r"\s+", " ", name).strip() or None


def _date(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = _DATE.search(text)
    if not m:
        return None
    day, month, year = (int(x) for x in m.groups())
    year += 2000 if year < 100 else 0
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_text(text: str, today: Optional[date] = None) -> RequestDraft:
    """A request from pasted text: the Spitogatos e-mail when it looks like one, else free notes."""
    text = (text or "").replace("\r\n", "\n").strip()
    if _label(text, r"Ο χρήστης ψάχνει ακίνητο με τα εξής στοιχεία") or (
            SPITOGATOS_MARK.search(text) and _label(text, r"Στοιχεία επικοινωνίας")):
        draft = _parse_spitogatos(text, today)
    else:
        draft = _parse_notes(text, today)
    draft.notes = default_notes(draft, today)
    return draft


def _parse_spitogatos(text: str, today: Optional[date]) -> RequestDraft:
    draft = RequestDraft(source="spitogatos")
    draft.source_code = (re.search(r"\d+", _label(text, r"Κωδικός αίτησης") or "") or [None])[0]
    draft.submitted = _date(_label(text, r"Ημερομηνία Υποβολής"))
    contact = _label(text, r"Στοιχεία επικοινωνίας")
    if contact:
        parse_contact(contact, draft)
    line = _label(text, r"Ο χρήστης ψάχνει ακίνητο με τα εξής στοιχεία") or ""
    draft.summary_line = line or None
    m = re.search(r"(?ims)^\s*Μήνυμα\s*:\s*(.*)\Z", text)
    draft.message = m.group(1).strip() if m and m.group(1).strip() else None

    # The line: "Διαμέρισμα, προς πώληση, 430.000 €, 110τ.μ., Χαλάνδρι (Αθήνα - Βόρεια Προάστια)"
    context = re.search(r"\(([^()]*)\)\s*$", line)
    if context:
        draft.area_context = context.group(1).strip()
        line_body = line[:context.start()]
    else:
        line_body = line
    parts = [p.strip() for p in re.split(r",(?!\d{3})", line_body) if p.strip()]
    areas = []
    for part in parts:
        folded = fold(part)
        types = find_types(part, form=True)
        if types and not draft.property_types:
            draft.property_types = types
        elif find_listing_type(part) and re.search(r"ΠΡΟΣ|ΓΙΑ", folded):
            draft.listing_type = find_listing_type(part)
        elif _PRICE.search(_folded(part)):
            draft.price_max = find_price(part)[1] or find_price(part)[0]
        elif _SIZE.search(_folded(part)):
            draft.size_min = find_size(part)[0] or find_size(part)[1]
        elif not types:
            areas.append(part)
    draft.areas = areas
    if draft.message:
        apply_message(draft, draft.message, today)
    _finish(draft)
    return draft


def _parse_notes(text: str, today: Optional[date]) -> RequestDraft:
    draft = RequestDraft(source="notes")
    email = _EMAIL.search(text)
    phone = _PHONE.search(text)
    if email:
        draft.email = email.group(0).lower()
    if phone:
        draft.phone = clean_phone(phone.group(0))
        draft.name = _name_near(text, phone.start(), phone.end())
    if not draft.name and email:
        draft.name = _name_near(text, email.start(), email.end())
    draft.message = text or None
    draft.property_types = find_types(text)
    draft.listing_type = find_listing_type(text) or "sale"
    apply_message(draft, text, today, override=True)
    name_words = set(fold(draft.name).split()) if draft.name else set()
    draft.areas = [a for a in find_areas(text) if not set(fold(a).split()) <= name_words]
    known = {fold(a) for a in draft.areas}
    draft.area_guesses = [run for run in capitalised_runs(text)
                          if fold(run) not in known and not set(fold(run).split()) & name_words]
    _finish(draft)
    return draft


def _name_near(text: str, start: int, end: int) -> Optional[str]:
    """The name written next to a phone / e-mail in notes: "Μαρία Κ. 6912345678" or "6912345678 Μαρία"."""
    before = re.findall(r"[^\W\d_][\w.'’-]*", re.split(r"[\n,;:]|\.\s", text[max(0, start - 40):start])[-1])
    after = re.findall(r"[^\W\d_][\w.'’-]*", re.split(r"[\n,;:]|\.\s", text[end:end + 40])[0])
    for words in (before[-3:], after[:3]):
        words = [w for w in words if w[0].isupper() and fold(w) not in NOT_PLACES and not _EMAIL.search(w)]
        if words:
            return " ".join(words)
    return None


def apply_message(draft: RequestDraft, text: str, today: Optional[date] = None, override: bool = True) -> None:
    """What the message states wins over the structured line: sizes, price, rooms, year, floor, areas, extras."""
    price = find_price(text)
    if price != (None, None):
        draft.price_min, draft.price_max = price
    size = find_size(text)
    if size != (None, None):
        draft.size_min, draft.size_max = size
    for key, finder in (("bedrooms_min", find_bedrooms), ("bathrooms_min", find_bathrooms), ("floor_min", find_floor)):
        value = finder(text)
        if value is not None:
            setattr(draft, key, value)
    year = find_year(text, today)
    if year is not None:
        draft.year_min = year
    for key, value in find_extras(text).items():
        setattr(draft, key, value)
    if draft.source == "spitogatos":
        types = find_types(text)
        if types and PROPERTY_TYPES[types[0]][2] == (PROPERTY_TYPES[draft.property_types[0]][2] if draft.property_types else
                                                     PROPERTY_TYPES[types[0]][2]):
            draft.property_types = one_category(list(dict.fromkeys(draft.property_types + types)))
        listing_type = find_listing_type(text)
        if listing_type and listing_type != draft.listing_type and not draft.summary_line:
            draft.listing_type = listing_type
        draft.areas = list(dict.fromkeys(draft.areas + find_areas(text)))


def _finish(draft: RequestDraft) -> None:
    if not draft.property_types:
        draft.property_types = list(DEFAULT_TYPES)
        draft.guessed.append("property_types")
    if draft.price_min and draft.price_max and draft.price_min > draft.price_max:
        draft.price_min, draft.price_max = draft.price_max, draft.price_min
    if draft.size_min and draft.size_max and draft.size_min > draft.size_max:
        draft.size_min, draft.size_max = draft.size_max, draft.size_min
    if draft.listing_type == "sale":
        draft.pets = None  # only a rental asks about pets
    if PROPERTY_TYPES[draft.property_types[0]][2] != "residential":
        draft.bedrooms_min = draft.bathrooms_min = None


SOURCE_NOTE = {"spitogatos": "Ζήτηση από Spitogatos", "notes": "Σημειώσεις", "link": "Ζήτηση"}


def default_notes(draft: RequestDraft, today: Optional[date] = None) -> str:
    """The request's "ΣΗΜΕΙΩΣΕΙΣ ΜΟΥ", the way the office writes them: "28/11/26 Ζήτηση από Spitogatos (κωδ. 520208)",
    the site's line, then the message."""
    when = date.fromisoformat(draft.submitted) if draft.submitted else (today or date.today())
    head = f"{when.strftime('%d/%m/%y')} {SOURCE_NOTE[draft.source]}"
    if draft.source_code:
        head += f" (κωδ. {draft.source_code})"
    lines = [head]
    if draft.summary_line:
        lines.append(draft.summary_line)
    if draft.message:
        lines.append(("Μήνυμα: " if draft.source != "notes" else "") + draft.message.strip())
    return "\n".join(lines)


# -- autorequest:details?… link parameters ----------------------------------------------

LINK_PARAMS = {
    # name → (field, kind). Several names per field so the extension can send what it has.
    "name": ("name", "text"), "fullname": ("name", "text"), "full_name": ("name", "text"),
    "phone": ("phone", "phone"), "tel": ("phone", "phone"), "mobile": ("phone", "phone"),
    "email": ("email", "email"), "mail": ("email", "email"),
    "deal": ("listing_type", "deal"), "listing_type": ("listing_type", "deal"), "purpose": ("listing_type", "deal"),
    "type": ("property_types", "types"), "types": ("property_types", "types"), "property_type": ("property_types", "types"),
    "price_min": ("price_min", "money"), "price_from": ("price_min", "money"),
    "price_max": ("price_max", "money"), "price_to": ("price_max", "money"), "price": ("price_max", "money"),
    "budget": ("price_max", "money"),
    "size_min": ("size_min", "int"), "size_from": ("size_min", "int"), "size": ("size_min", "int"), "sqm": ("size_min", "int"),
    "size_max": ("size_max", "int"), "size_to": ("size_max", "int"),
    "area": ("areas", "list"), "areas": ("areas", "list"), "region": ("areas", "list"), "location": ("areas", "list"),
    "area_context": ("area_context", "text"),
    "bedrooms": ("bedrooms_min", "int"), "bedrooms_min": ("bedrooms_min", "int"), "rooms": ("bedrooms_min", "int"),
    "bathrooms": ("bathrooms_min", "int"), "bathrooms_min": ("bathrooms_min", "int"),
    "year_min": ("year_min", "int"), "year": ("year_min", "int"), "built_after": ("year_min", "int"),
    "floor_min": ("floor_min", "int"), "floor": ("floor_min", "int"),
    "parking": ("parking", "bool"), "elevator": ("elevator", "bool"), "storage": ("storage", "bool"),
    "furnished": ("furnished", "bool"), "pets": ("pets", "bool"),
    "message": ("message", "text"), "notes": ("message", "text"), "comments": ("message", "text"),
    "code": ("source_code", "text"), "request_code": ("source_code", "text"),
    "date": ("submitted", "date"), "submitted": ("submitted", "date"),
    "source": ("source", "text"),
}
TRUE_WORDS = {"1", "TRUE", "YES", "ΝΑΙ", "ON", "Y"}


def from_params(params: dict[str, list[str] | str], today: Optional[date] = None) -> tuple[RequestDraft, list[str], Optional[str]]:
    """A request from ``autorequest:details?…`` parameters. Returns (draft, unknown parameter names, agent)."""
    draft = RequestDraft(source="link")
    unknown: list[str] = []
    agent: Optional[str] = None
    values = {k.strip().lower(): (v if isinstance(v, list) else [v]) for k, v in params.items()}
    source = None
    for key, raw_values in values.items():
        raw_values = [str(v).strip() for v in raw_values if str(v).strip()]
        if not raw_values:
            continue
        if key == "agent":
            agent = raw_values[0]
            continue
        if key not in LINK_PARAMS:
            unknown.append(key)
            continue
        field, kind = LINK_PARAMS[key]
        raw = raw_values[0]
        if field == "source":
            source = "spitogatos" if SPITOGATOS_MARK.search(raw) else None
        elif kind == "text":
            setattr(draft, field, raw)
        elif kind == "phone":
            draft.phone = clean_phone(raw)
        elif kind == "email":
            draft.email = raw.lower()
        elif kind == "deal":
            draft.listing_type = find_listing_type(raw) or ("rent" if fold(raw).startswith("R") else "sale")
        elif kind == "types":
            types = []
            for item in [x for v in raw_values for x in re.split(r"[,;|]", v)]:
                item = item.strip()
                types += [item] if item in PROPERTY_TYPES else find_types(item, form=True)
            draft.property_types = one_category(list(dict.fromkeys(types)))
        elif kind == "money":
            price = find_price(raw if re.search(r"[€KkΚκχεmM]", raw) else raw + " €")
            setattr(draft, field, price[1] if price[1] is not None else price[0])
        elif kind == "int":
            m = re.search(r"-?\d+", raw.replace(".", ""))
            if m:
                setattr(draft, field, int(m.group(0)))
        elif kind == "bool":
            setattr(draft, field, fold(raw) in TRUE_WORDS)
        elif kind == "list":
            draft.areas += [a.strip() for v in raw_values for a in re.split(r"[,;|]", v) if a.strip()]
        elif kind == "date":
            draft.submitted = _date(raw) or (raw if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw) else None)
    if source:
        draft.source = source
    draft.areas = list(dict.fromkeys(draft.areas))
    if draft.message:  # what the message says fills what the parameters left empty
        filled = draft.model_copy(deep=True)
        apply_message(filled, draft.message, today)
        for field in ("price_min", "price_max", "size_min", "size_max", "bedrooms_min", "bathrooms_min", "year_min",
                      "floor_min", "parking", "elevator", "storage", "furnished", "pets"):
            if getattr(draft, field) is None:
                setattr(draft, field, getattr(filled, field))
        if not draft.areas:
            draft.areas = find_areas(draft.message)
        if not draft.property_types:
            draft.property_types = find_types(draft.message)
    _finish(draft)
    draft.notes = default_notes(draft, today)
    return draft, unknown, agent


# -- the name model's reading of the message ----------------------------------------------

MODEL_FIELDS = ("listing_type", "property_types", "price_min", "price_max", "size_min", "size_max", "bedrooms_min",
                "bathrooms_min", "year_min", "floor_min", "parking", "elevator", "storage", "areas")


def model_messages(text: str) -> list[dict]:
    types = ", ".join(PROPERTY_TYPES)
    return [
        {"role": "system", "content": (
            "You read Greek real estate buyer requests and write JSON. Use null when the text does not say. "
            "price in euros (\"350κ\" = 350000), size in square metres, bedrooms_min = bedrooms "
            "(\"3άρι\" = 2 bedrooms, \"3 δωμάτια\" = 3), year_min = oldest construction year accepted, "
            "floor_min = lowest floor (0 = ground floor; \"όχι ισόγειο\" = 1), areas = the place names as written. "
            f"property_types from: {types}.")},
        {"role": "user", "content": text[:1500]},
    ]


def model_grammar() -> str:
    """GBNF for the model's answer: exactly the MODEL_FIELDS, in order."""
    types = " | ".join(f'"\\"{t}\\""' for t in PROPERTY_TYPES)
    return "\n".join([
        'root ::= "{" ws "\\"listing_type\\": " deal "," ws "\\"property_types\\": " types "," ws '
        '"\\"price_min\\": " num "," ws "\\"price_max\\": " num "," ws "\\"size_min\\": " num "," ws '
        '"\\"size_max\\": " num "," ws "\\"bedrooms_min\\": " small "," ws "\\"bathrooms_min\\": " small "," ws '
        '"\\"year_min\\": " year "," ws "\\"floor_min\\": " small "," ws "\\"parking\\": " flag "," ws '
        '"\\"elevator\\": " flag "," ws "\\"storage\\": " flag "," ws "\\"areas\\": " areas ws "}"',
        'deal ::= "\\"sale\\"" | "\\"rent\\"" | "null"',
        f"type ::= {types}",
        'types ::= "[" ( type ( ", " type ){0,5} )? "]"',
        'num ::= "null" | [1-9] [0-9]{0,8}',
        'small ::= "null" | [0-9]',
        'year ::= "null" | ( "19" [5-9] [0-9] ) | ( "20" [0-4] [0-9] )',
        'flag ::= "true" | "null"',
        'areas ::= "[" ( place ( ", " place ){0,7} )? "]"',
        'place ::= "\\"" [^"\\\\\\n0-9,]{2,40} "\\""',
        'ws ::= [ \\n]{0,2}',
    ])


def fill_from_model(draft: RequestDraft, answer: dict) -> None:
    """The model's reading fills what the rules left empty; its places are added (the CRM checks them)."""
    for field in MODEL_FIELDS:
        value = answer.get(field)
        if value in (None, [], ""):
            continue
        if field == "areas":
            new = [a for a in value if isinstance(a, str) and fold(a) not in {fold(x) for x in draft.areas}]
            if new:
                draft.areas += new
                draft.from_model.append(field)
        elif field == "property_types":
            if "property_types" in draft.guessed:
                draft.property_types = one_category([t for t in value if t in PROPERTY_TYPES]) or draft.property_types
                draft.guessed.remove("property_types")
                draft.from_model.append(field)
        elif field == "listing_type":
            continue  # the rules' sale/rent (default sale) stays: the model guesses it too freely
        elif getattr(draft, field) is None:
            setattr(draft, field, value)
            draft.from_model.append(field)
    _finish(draft)
