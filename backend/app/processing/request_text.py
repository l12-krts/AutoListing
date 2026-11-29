"""AutoRequest: buyers' requests (Ζητήσεις) read from text or from link parameters.

Pasted text can hold several requests (``split_requests``); each becomes one ``RequestDraft``. Three text forms:

* the "LIVE at Spitogatos" e-mail (``Αίτηση ζήτησης ακινήτου από επισκέπτη του Spitogatos Network``): request code,
  date, contact line (name, phone, e-mail), the "ψάχνει ακίνητο" line (type, sale/rent, price, size, area with its
  wider place in brackets) and the visitor's free message;
* the Spitogatos requests list (copied from the site's page of requests): "ΟΝΟΜΑ  25 Νοε 2026  +3069…  e-mail
  Ώρες επικοινωνίας: …  Μήνυμα …  Στοιχεία ακινήτου  Διαθέσιμο προς: Ενοικίαση  Κατηγορία ακινήτου: Κατοικία,
  Διαμέρισμα  Ενδεικτική τιμή: …  Περιοχές ενδιαφέροντος  Χαλάνδρι (Αθήνα - Βόρεια Προάστια) …". The office marks
  requests it already entered with a "ΖΗΤΗΣΗ <CRM request id>" line above them, and some with "$$";
* free notes from a call ("ζητάει 3άρι Χαλάνδρι έως 350κ, Μαρία 69…"): the same rules over the whole text.

``autorequest:details?…`` link parameters become a draft too (``from_params``).

The structured fields give the base values: the price is the most the buyer pays (``price_max``), the size the least
(``size_min``). The message is read by the same rules and what it states wins (105-140 τμ, 2 έως 3 υπνοδωμάτια,
χρονολογίας από το 2010). When the name model is downloaded it reads the message too: it answers with facts, each with
the words of the text it comes from, and only facts whose words are really there (with the number in them) fill what
the rules left empty (``model_messages`` / ``model_grammar`` / ``fill_from_model``). Places stay names here;
``autorequest.py`` matches them to the CRM's locations.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .vocab import PROPERTY_TYPES, clean_phone, fold, strip_accents

Source = Literal["spitogatos", "notes", "link"]

# The CRM's property types for requests: the listing types, plus the ones only requests use (EstateSvc::LookupData).
REQUEST_TYPES: dict[str, tuple[int, str, str]] = {
    **PROPERTY_TYPES,
    "garsoniera": (4, "Γκαρσονιέρα", "residential"),
    "country_house": (14, "Εξοχική Κατοικία", "residential"),
    "professional_space": (34, "Επαγγελματικός Χώρος", "commercial"),
    "office_apartment": (35, "Διαμέρισμα (επαγγ.)", "commercial"),
    "medical_office": (32, "Ιατρείο", "commercial"),
    "investment": (31, "Ακίνητο Απόδοσης", "commercial"),
}
# A category with no type named: what the office files such requests as (the most used sets in the CRM).
GENERIC_TYPES = {
    "residential": ["apartment", "floor_apartment", "detached_house", "semi_detached", "maisonette"],
    "commercial": ["office", "professional_space", "office_apartment"],
    "land": ["plot", "parcel"],
}
DEFAULT_TYPES = ["apartment", "floor_apartment"]


def category_of(types: list[str]) -> str:
    return REQUEST_TYPES[types[0]][2] if types and types[0] in REQUEST_TYPES else "residential"


class RequestDraft(BaseModel):
    source: Source = "notes"
    source_code: Optional[str] = None  # Spitogatos "Κωδικός αίτησης"
    submitted: Optional[str] = None  # YYYY-MM-DD
    name: Optional[str] = None
    phone: Optional[str] = None  # clean_phone digits
    email: Optional[str] = None
    listing_type: Literal["sale", "rent"] = "sale"
    property_types: list[str] = Field(default_factory=list)  # REQUEST_TYPES keys, one category
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    size_min: Optional[int] = None
    size_max: Optional[int] = None
    # Place names as written; "Χαλάνδρι (Αθήνα - Βόρεια Προάστια)" carries its wider place.
    areas: list[str] = Field(default_factory=list)
    # Places only maybe meant (capitalised words in notes, places in a message next to the site's own list): kept
    # only when the CRM has the place, and (when there are firm areas) only in their counties.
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
    autonomous_heating: Optional[bool] = None
    message: Optional[str] = None
    summary_line: Optional[str] = None  # the site's own fields, as written ("ψάχνει ακίνητο" line / "Στοιχεία ακινήτου")
    contact_hours: Optional[str] = None  # "Ώρες επικοινωνίας"
    existing_request_id: Optional[int] = None  # "ΖΗΤΗΣΗ 100001": the office already has it as this CRM request
    notes: str = ""  # the CRM request's "ΣΗΜΕΙΩΣΕΙΣ ΜΟΥ" (Description)
    from_model: list[str] = Field(default_factory=list)  # fields the name model filled
    guessed: list[str] = Field(default_factory=list)  # fields set by a default, not by the text

    @property
    def dedupe_key(self) -> Optional[str]:
        """The same site request: its code, else (Spitogatos list) the phone and the day it was sent."""
        if self.source_code:
            return f"{self.source}:{self.source_code}"
        if self.source == "spitogatos" and self.phone and self.submitted:
            return f"spitogatos:{self.phone}:{self.submitted}"
        return None


# Words for property types, folded (no accents, capitals): (word, types, generic). Longer words first. A generic word
# ("κατοικία", "επαγγ. στέγη") counts only when no specific type is named.
TYPE_WORDS: list[tuple[str, list[str], bool]] = [
    ("ΚΤΙΡΙΟ ΕΠΑΓΓΕΛΜΑΤΙΚΩΝ ΧΩΡΩΝ", ["commercial_building"], False),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΟ ΚΤΙΡΙΟ", ["commercial_building"], False),
    ("ΟΡΟΦΟΔΙΑΜΕΡΙΣΜΑ", ["floor_apartment"], False),
    ("ΔΙΑΜΕΡΙΣΜΑ", ["apartment", "floor_apartment"], False),  # as the office files them: Διαμέρισμα + Οροφοδιαμέρισμα
    ("ΓΚΑΡΣΟΝΙΕΡΑ", ["garsoniera", "studio"], False),
    ("STUDIO", ["studio", "garsoniera"], False),
    ("ΣΤΟΥΝΤΙΟ", ["studio", "garsoniera"], False),
    ("ΜΕΖΟΝΕΤΑ", ["maisonette"], False),
    ("ΜΟΝΟΚΑΤΟΙΚΙΑ", ["detached_house"], False),
    ("ΔΙΠΛΟΚΑΤΟΙΚΙΑ", ["semi_detached"], False),
    ("ΕΞΟΧΙΚΗ ΚΑΤΟΙΚΙΑ", ["country_house"], False),
    ("ΒΙΛΑ", ["villa"], False),
    ("LOFT", ["loft"], False),
    ("ΣΥΓΚΡΟΤΗΜΑ ΚΑΤΟΙΚΙΩΝ", ["apartment_complex"], False),
    ("ΚΤΙΡΙΟ", ["building"], False),
    ("ΓΡΑΦΕΙ", ["office"], False),
    ("ΚΑΤΑΣΤΗΜΑ", ["store"], False),
    ("ΙΑΤΡΕΙΟ", ["medical_office"], False),
    ("ΒΙΟΜΗΧΑΝΙΚΟ", ["industrial"], False),
    ("ΒΙΟΤΕΧΝΙΚΟ", ["craft_space"], False),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΟΣ ΧΩΡΟΣ", ["professional_space", "office"], False),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΟ ΧΩΡΟ", ["professional_space", "office"], False),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΟΥ ΧΩΡΟΥ", ["professional_space", "office"], False),
    ("ΞΕΝΟΔΟΧΕΙΟ", ["hotel"], False),
    ("ΑΙΘΟΥΣΑ", ["hall"], False),
    ("ΟΙΚΟΠΕΔΟ", ["plot"], False),
    ("ΑΓΡΟΤΕΜΑΧΙΟ", ["parcel"], False),
    ("ΑΓΡΟΤΙΚΟ", ["parcel"], False),
    ("ΜΟΝΟΚΑΤΟΙΚ", ["detached_house"], False),
    ("APARTMENT", ["apartment", "floor_apartment"], False),
    ("FLAT", ["apartment", "floor_apartment"], False),
    ("HOUSE", ["detached_house", "maisonette"], False),
    ("ΕΠΑΓΓ ΣΤΕΓΗ", GENERIC_TYPES["commercial"], True),
    ("ΕΠΑΓΓΕΛΜΑΤΙΚΗ ΣΤΕΓΗ", GENERIC_TYPES["commercial"], True),
    ("ΣΠΙΤΙ", GENERIC_TYPES["residential"], True),
    ("ΚΑΤΟΙΚΙΑ", GENERIC_TYPES["residential"], True),
    ("ΚΑΤΟΙΚΙΕΣ", GENERIC_TYPES["residential"], True),
]
# "Αποθήκη" is a property type on the site's category field, or when nothing else is asked for ("αναζητώ αποθήκη");
# next to a home it is a storage room (the storage extra).
WAREHOUSE = ("ΑΠΟΘΗΚΗ", ["warehouse"], False)
# The category field: "Κατοικία", "Επαγγ. Στέγη", "Γη" (then, after a comma, the type).
CATEGORY_WORDS = {"ΚΑΤΟΙΚΙΑ": "residential", "ΕΠΑΓΓ ΣΤΕΓΗ": "commercial", "ΕΠΑΓΓΕΛΜΑΤΙΚΗ ΣΤΕΓΗ": "commercial",
                  "ΓΗ": "land"}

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
    "ΣΠΙΤΙ", "ΟΧΙ", "ΝΑΙ", "ΚΑΙ", "ΑΠΟ", "ΕΩΣ", "ΜΕΧΡΙ", "ΠΡΟΤΙΜΑ", "ΠΡΟΤΙΜΗΣΗ", "ΙΔΑΝΙΚΑ", "ΕΙΝΑΙ",
    "ΧΡΕΙΑΖΕΤΑΙ", "ΧΡΕΙΑΖΟΜΑΣΤΕ", "ΘΕΛΟΥΜΕ", "ΨΑΧΝΟΥΜΕ", "HELLO", "HI", "I", "WE", "THE", "PARKING", "ΑΝ",
    "ΑΝΑΖΗΤΩ", "ΑΝΑΖΗΤΑ", "ΑΝΑΖΗΤΟΥΜΕ", "ΠΑΡΑΚΑΛΩ", "ΣΑΣ", "ΝΑ", "ΟΠΩΣΔΗΠΟΤΕ", "ΕΠΙΘΥΜΗΤΗ", "ΕΠΙΘΥΜΗΤΟ", "ΜΕΤΡΟ",
    "ΚΑΤΟΙΚΙΑ", "ΑΠΟΘΗΚΗ", "ΓΡΑΦΕΙΟ", "ΚΑΤΑΣΤΗΜΑ", "ΟΙΚΟΠΕΔΟ", "ΒΙΛΑ", "ΣΤΑΘΜΟ", "ΣΤΑΘΜΟΣ", "ΚΟΝΤΑ",
}
AREA_JOINERS = {"ΚΑΙ", "Η", "Ή", "&", "/", "ΑΛΛΑ", "AND", "OR"}
AREA_STOP = re.compile(r"^[a-zα-ωάέήίόύώϊϋΐΰ]")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+|00)?(?:30)?[\s-]?(?:69\d|2\d{2})[\s-]?\d{3}[\s-]?\d{4}(?!\d)|(?<!\d)(?:\+|00)\d[\d\s-]{8,16}\d(?!\d)")
_DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})")
# "25 Νοε 2026" (the Spitogatos list), months as the site abbreviates them.
_MONTHS = {"ΙΑΝ": 1, "ΦΕΒ": 2, "ΜΑΡ": 3, "ΑΠΡ": 4, "ΜΑΙ": 5, "ΜΑΪ": 5, "ΙΟΥΝ": 6, "ΙΟΥΛ": 7, "ΑΥΓ": 8, "ΣΕΠ": 9,
           "ΟΚΤ": 10, "ΝΟΕ": 11, "ΔΕΚ": 12}
_WORD_DATE = re.compile(r"(?<!\d)(\d{1,2})\s+(Ιαν|Φεβ|Μαρ|Απρ|Μα[ιΐίϊ]|Ιουν|Ιουλ|Αυγ|Σεπ|Οκτ|Νο[εέ]|Δεκ)[α-ωάέήίόύώϊϋ]*\.?\s+(\d{4})",
                        re.IGNORECASE)

# Numbers: "430.000", "1.250.000", "1,2", "350", "105". (Folded text: no accents, capitals.)
_NUM = r"\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?"
_RANGE = r"(?:-|–|—|ΕΩΣ|ΜΕΧΡΙ|ΩΣ|TO|ΚΑΙ)"
_MONEY_UNIT = r"(?:€|ΕΥΡΩ|EURO|EUR\b|K\b|Κ\b|ΧΙΛ\w*|ΧΙΛΙΑΡΙΚ\w*|ΕΚ\b|ΕΚΑΤ\w*|M\b|ΜΥΡΙ\w*)"
_SIZE_UNIT = r"(?:Τ\.?\s?Μ\.?|ΤΜ\b|ΤΕΤΡΑΓΩΝΙΚ\w*|M2|M²|Μ2|SQM|SQ\.?\s?M)"
_PRICE = re.compile(rf"(?:(?P<a>{_NUM})\s*(?P<ua>{_MONEY_UNIT})?\s*{_RANGE}\s*)?(?P<b>{_NUM})\s*(?P<ub>{_MONEY_UNIT})")
_SIZE = re.compile(rf"(?:(?P<a>\d{{2,4}})\s*{_SIZE_UNIT}?\s*{_RANGE}\s*)?(?P<b>\d{{2,4}})\s*(?P<plus>\+)?\s*{_SIZE_UNIT}")
_MAX_WORDS = re.compile(r"(?:ΕΩΣ|ΜΕΧΡΙ|ΩΣ|MAX\w*|ΜΑΞΙΜΟΥΜ|BUDGET|ΜΠΑΤΖΕΤ|ΠΡΟΥΠΟΛΟΓΙΣΜ\w*|ΤΟ ΠΟΛΥ|UP TO|UNDER|ΚΑΤΩ ΑΠΟ|ΚΟΣΤΟΣ)\s*$")
_MIN_WORDS = re.compile(r"(?:ΑΠΟ|ΤΟΥΛΑΧΙΣΤΟΝ|ΤΟΥΛ\.?|ΠΑΝΩ ΑΠΟ|ΑΝΩ ΤΩΝ|MIN\w*|AT LEAST|OVER|ΜΕΓΑΛΥΤΕΡΟ ΑΠΟ)\s*$")
# The site's own sentences around a message ("Παρακαλώ επικοινωνήστε μαζί μου…"): they say nothing about the property.
_BOILERPLATE = re.compile(r"(?is)Παρακαλώ\s+επικοινωνήστε.*?(?:επιλογές|μαζί μου)[.!]*|Σας\s+ευχαριστώ(?:\s+εκ\s+των\s+προτέρων)?[.!]*")
# The site's generated message: "Αναζητώ κατοικία προς ενοικίαση στις περιοχές Χαλάνδρι, Αγία Παρασκευή...."
_TEMPLATE = re.compile(r"(?is)^\s*Αναζητώ\s+[^.]{0,80}?\s+προς\s+(?:ενοικίαση|πώληση|αγορά)(?:\s+στ(?:ις|ην)\s+περιοχ[ήέ]ς?\s+[^0-9]*?)?[.\s]*$")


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


def clean_message(text: Optional[str]) -> str:
    """The message without the site's own politeness sentences."""
    return re.sub(r"\s+", " ", _BOILERPLATE.sub(" ", text or "")).strip()


def is_template(text: Optional[str]) -> bool:
    """Only the site's generated sentence ("Αναζητώ κατοικία προς ενοικίαση στις περιοχές …"): nothing to read in it
    that the site's own fields do not already say."""
    message = clean_message(text)
    return not message or bool(_TEMPLATE.match(message))


def find_price(text: str) -> tuple[Optional[int], Optional[int]]:
    """(min, max) from "έως 350κ", "350-400χιλ", "από 250.000 €", "1,2 εκ"; one bare amount is the most they pay.
    A range anywhere beats a single amount."""
    folded = _folded(text)
    single: Optional[tuple[Optional[int], Optional[int]]] = None
    for m in _PRICE.finditer(folded):
        unit_b = m.group("ub")
        high = _money(m.group("b"), unit_b)
        if high < 100:  # "3 K" in "3 κουζίνες"? not money
            continue
        if m.group("a"):
            low = _money(m.group("a"), m.group("ua") or unit_b)
            if low < 1000 <= high and not m.group("ua"):  # "300-350χιλ": the unit belongs to both
                low = _money(m.group("a"), unit_b)
            if low >= 100:
                return min(low, high), max(low, high)
        if single is None:
            before = folded[max(0, m.start() - 25):m.start()]
            single = (high, None) if _MIN_WORDS.search(before) and not _MAX_WORDS.search(before) else (None, high)
    if single:
        return single
    # No unit: a big number after "έως" / "από" / "budget" ("έως 300.000", "budget 250000") is money too.
    m = re.search(r"(ΕΩΣ|ΜΕΧΡΙ|ΑΠΟ|BUDGET|ΜΠΑΤΖΕΤ|ΤΙΜΗ|ΤΟΥΛΑΧΙΣΤΟΝ|ΚΟΣΤΟΣ)\s+(\d{1,3}(?:[.,]\d{3})+|\d{5,8})(?!\s*[.,]?\d)(?!\s*"
                  + _SIZE_UNIT + ")", folded)
    if m:
        value = _money(m.group(2), None)
        return (value, None) if m.group(1) in ("ΑΠΟ", "ΤΟΥΛΑΧΙΣΤΟΝ") else (None, value)
    return None, None


def find_size(text: str) -> tuple[Optional[int], Optional[int]]:
    """(min, max) m² from "105-140 τμ", "από 100 τ.μ.", "100+ τμ", "έως 80τμ"; one bare size is the least they want.
    A range anywhere beats a single size ("περίπου 85 τ.μ. (78–100 τ.μ.)" → 78–100)."""
    folded = _folded(text)
    single: Optional[tuple[Optional[int], Optional[int]]] = None
    for m in _SIZE.finditer(folded):
        high = int(m.group("b"))
        if m.group("a"):
            low = int(m.group("a"))
            return min(low, high), max(low, high)
        if single is None:
            before = folded[max(0, m.start() - 25):m.start()]
            single = (None, high) if _MAX_WORDS.search(before) and not m.group("plus") else (high, None)
    return single or (None, None)


_BEDROOM_WORD = r"(?:ΥΠΝΟΔΩΜΑΤΙ\w*|Υ/Δ|ΥΔ\b|ΔΩΜΑΤΙ\w*|ΚΡΕΒΑΤΟΚΑΜΑΡ\w*|BED\w*|ROOMS?\b)"


def find_bedrooms(text: str) -> Optional[int]:
    folded = _folded(text)
    m = re.search(rf"(\d)\s*(?:-|–|ΕΩΣ|Ή|Η|TO|OR)\s*\d\s*{_BEDROOM_WORD}", folded)  # "2 έως 3 υπνοδωμάτια" → 2
    if m:
        return int(m.group(1))
    m = re.search(rf"(\d)\s*\+?\s*{_BEDROOM_WORD}", folded)
    if m:
        return int(m.group(1))
    words = "|".join(NUMBER_WORDS)
    m = re.search(rf"\b({words})\s+(?:(?:ΕΩΣ|Ή|Η)\s+(?:{words})\s+)?(?:ΥΠΝΟΔΩΜΑΤΙ\w*|ΔΩΜΑΤΙ\w*|ΚΡΕΒΑΤΟΚΑΜΑΡ\w*|BED\w*)", folded)
    if m:
        return NUMBER_WORDS[m.group(1)]
    m = re.search(r"(\d)\s*-?\s*ΑΡΙ\b", folded)  # "3άρι"
    if m:
        return max(0, int(m.group(1)) - 1) or None
    m = re.search(r"\b(" + "|".join(ROOMS_WORDS) + r")\b", folded)
    return ROOMS_WORDS[m.group(1)] if m else None


def find_bathrooms(text: str) -> Optional[int]:
    folded = _folded(text)
    m = re.search(r"(\d)\s*\+?\s*(?:ΜΠΑΝΙ\w*|BATH\w*)", folded)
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
    m = (re.search(r"ΑΠΟ\s+(?:ΤΟΝ\s+)?(\d+)\s*(?:Ο|ΟΣ|ΟΥ)?\s+ΟΡΟΦ", folded)
         or re.search(r"(\d+)\s*(?:Ο|ΟΣ|ΟΥ)\s+ΟΡΟΦ\w*\s+(?:ΚΑΙ\s+)?(?:ΠΑΝΩ|ΑΝΩ|ΑΝΩΤΕΡ\w*|ΚΑΙ\s+ΠΑΝΩ)", folded)
         or re.search(r"ΟΡΟΦ\w*\s*:?\s*(\d+)\s*\+", folded))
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
        "parking": r"PARKING|ΠΑΡΚΙΝΓΚ|ΠΑΡΚΙΓΚ|ΘΕΣ\w*\s+ΣΤΑΘΜΕΥΣ\w*|ΓΚΑΡΑΖ|GARAGE",
        "elevator": r"ΑΣΑΝΣΕΡ|ΑΝΕΛΚΥΣΤΗΡ\w*|ELEVATOR|LIFT\b",
        "storage": r"ΑΠΟΘΗΚ\w*|STORAGE",
        "furnished": r"ΕΠΙΠΛΩΜΕΝ\w*|FURNISHED",
        "pets": r"ΚΑΤΟΙΚΙΔΙ\w*|ΣΚΥΛΟ|ΓΑΤΑ|PETS?\b|DOG|CAT\b",
        "autonomous_heating": r"ΑΥΤΟΝΟΜ\w*\s+ΘΕΡΜΑΝΣ\w*|ΘΕΡΜΑΝΣ\w*\s*:?\s*ΑΥΤΟΝΟΜ\w*",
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
    """Property types the text names. Specific types win over a generic word ("Κατοικία, Μονοκατοικία" →
    Μονοκατοικία); "αποθήκη" is a warehouse on the site's category field (``form``) or when nothing else is named."""
    folded = fold(text).replace(".", " ")
    folded = re.sub(r"\s+", " ", folded)
    hits: list[tuple[int, int, list[str], bool]] = []
    for word, keys, generic in TYPE_WORDS + [WAREHOUSE]:
        for m in re.finditer(rf"\b{word}", folded):
            if not any(start <= m.start() < end for start, end, _, _ in hits):  # "ΟΡΟΦΟΔΙΑΜΕΡΙΣΜΑ" is not "ΔΙΑΜΕΡΙΣΜΑ"
                hits.append((m.start(), m.start() + len(word), keys, generic))
    hits.sort()
    warehouse = [h for h in hits if h[2] == WAREHOUSE[1]]
    others = [h for h in hits if h[2] != WAREHOUSE[1]]
    home = [h for h in others if not h[3] or h[2] == GENERIC_TYPES["residential"]]
    if warehouse and (form or not home):  # "αναζητώ αποθήκη", "Επαγγ. Στέγη, Αποθήκη"; not "διαμέρισμα με αποθήκη"
        hits = warehouse + [h for h in others if not h[3] and category_of(h[2]) == "commercial"]
    else:
        hits = others
    specific = [h for h in hits if not h[3]]
    chosen = specific or hits
    if not chosen and re.search(r"\d\s*-?\s*ΑΡΙ\b|\b(?:" + "|".join(ROOMS_WORDS) + r")\b", _folded(text)):
        return list(DEFAULT_TYPES)
    out: list[str] = []
    for _, _, keys, _ in chosen:
        out += [k for k in keys if k not in out]
    return one_category(out)


def one_category(types: list[str]) -> list[str]:
    """The CRM request has one category (Κατοικία / Επαγγελματική Στέγη / Γη): keep the first type's."""
    types = [t for t in types if t in REQUEST_TYPES]
    if not types:
        return []
    category = category_of(types)
    return [t for t in types if REQUEST_TYPES[t][2] == category]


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
        if token in ("\n", "(", ")") or AREA_STOP.match(token) or token[0].isdigit() or token[0] in "-.":
            break
        if token[0].isupper() or (len(token) == 2 and token.endswith(".")):
            current.append(token)
            if token.endswith(".") and len(token.rstrip(".")) > 2:  # "…, Ατλαντίδα. Καλύτερα …": the sentence ends here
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
        if fold(run) not in NOT_PLACES and len(run) >= 3 and not _EMAIL.search(run) and not run.isupper():
            out.append(run)
    return list(dict.fromkeys(out))


# -- whole texts ----------------------------------------------------------------------

SPITOGATOS_MARK = re.compile(r"(?i)spitogatos|σπιτογ[άα]τ")
_EMAIL_HEADER = re.compile(r"(?im)^.*Αίτηση ζήτησης ακινήτου.*$")
_LIST_LABELS = ("Στοιχεία ακινήτου", "Διαθέσιμο προς", "Κατηγορία ακινήτου", "Περιοχές ενδιαφέροντος")
_NOTED = re.compile(r"(?im)^\s*ΖΗΤΗΣΗ\s*:?\s*(\d{5,})\s*$")


def split_requests(text: str) -> list[str]:
    """The requests in a pasted text, one text each: several "Αίτηση ζήτησης ακινήτου" e-mails, or several entries of
    the Spitogatos requests list (each starts with the line "ΟΝΟΜΑ  25 Νοε 2026  +30…", with the office's
    "ΖΗΤΗΣΗ <id>" line above it when it has one). Anything else is one request."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    starts = [m.start() for m in _EMAIL_HEADER.finditer(text)]
    if len(starts) < 2 and any(label in text for label in _LIST_LABELS):
        starts = []
        for m in _WORD_DATE.finditer(text):
            if not _PHONE.search(text[m.end():m.end() + 40]):
                continue
            start = text.rfind("\n", 0, m.start()) + 1
            above = text.rfind("\n", 0, max(0, start - 1)) + 1
            if start and _NOTED.match(text[above:start]):  # "ΖΗΤΗΣΗ 100001" belongs to the entry below it
                start = above
            starts.append(start)
    if len(starts) < 2:
        return [text]
    starts = sorted(set(starts))
    lead = text[:starts[0]]
    if _PHONE.search(lead) or _EMAIL.search(lead):  # text before the first entry is a request only with a contact
        starts = [0] + starts
    chunks = [text[a:b].strip() for a, b in zip(starts, starts[1:] + [len(text)])]
    return [c for c in chunks if c and (_PHONE.search(c) or _EMAIL.search(c) or len(c) > 40)]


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
    if m:
        day, month, year = (int(x) for x in m.groups())
    else:
        m = _WORD_DATE.search(text)
        if not m:
            return None
        month = next((v for k, v in _MONTHS.items() if fold(m.group(2)).startswith(k)), 0)
        day, year = int(m.group(1)), int(m.group(3))
    year += 2000 if year < 100 else 0
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_text(text: str, today: Optional[date] = None) -> RequestDraft:
    """One request from pasted text: the Spitogatos e-mail or list entry when it looks like one, else free notes."""
    text = (text or "").replace("\r\n", "\n").strip()
    if _label(text, r"Ο χρήστης ψάχνει ακίνητο με τα εξής στοιχεία") or (
            SPITOGATOS_MARK.search(text) and _label(text, r"Στοιχεία επικοινωνίας")):
        draft = _parse_email(text, today)
    elif sum(label in text for label in _LIST_LABELS) >= 2:
        draft = _parse_list_entry(text, today)
    else:
        draft = _parse_notes(text, today)
    draft.notes = default_notes(draft, today)
    return draft


def parse_requests(text: str, today: Optional[date] = None) -> list[RequestDraft]:
    """Every request in a pasted text."""
    return [parse_text(chunk, today) for chunk in split_requests(text)]


def _parse_email(text: str, today: Optional[date]) -> RequestDraft:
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
        apply_message(draft, draft.message, today, areas_firm=True)
    _finish(draft)
    return draft


# The Spitogatos list's fields, each "Label:  value" up to the next run of spaces / tab / line end.
_LIST_FIELDS = {
    "deal": r"Διαθέσιμο\s+προς", "category": r"Κατηγορία\s+ακινήτου", "price": r"Ενδεικτική\s+τιμή",
    "size": r"Ενδεικτικό\s+εμβαδόν", "bedrooms": r"Ενδεικτικά\s+υπνοδωμάτια", "floor": r"Ενδεικτικός\s+όροφος",
    "elevator": r"Απαραίτητη\s+χρήση\s+ανελκυστήρα", "hours": r"Ώρες\s+επικοινωνίας",
}
_LIST_SEP = r"(?=\s{2,}|\t|\n|$)"


def _list_field(text: str, label: str) -> Optional[str]:
    m = re.search(rf"{label}\s*:[ \t]*(.*?){_LIST_SEP}", text)
    value = m.group(1).strip() if m else None
    return value if value and value not in ("-", "Αδιάφορο") else None


def _plus_number(value: Optional[str]) -> Optional[int]:
    """"2+" → 2; "Αδιάφορο" (left out by ``_list_field``) → None."""
    m = re.search(r"-?\d+", value or "")
    return int(m.group(0)) if m else None


def _parse_list_entry(text: str, today: Optional[date]) -> RequestDraft:
    """One entry of the Spitogatos requests list (see the module docstring)."""
    draft = RequestDraft(source="spitogatos")
    noted = _NOTED.search(text)
    if noted:
        draft.existing_request_id = int(noted.group(1))
        text = text[:noted.start()] + text[noted.end():]
    head = _WORD_DATE.search(text)
    if head:
        draft.submitted = _date(head.group(0))
        name = text[:head.start()].strip().lstrip("$").strip()
        draft.name = re.sub(r"\s+", " ", name).strip(" ,") or None
    rest = text[head.end():] if head else text
    phone = _PHONE.search(rest)
    if phone:
        draft.phone = clean_phone(phone.group(0))
    email = _EMAIL.search(rest)
    if email:
        draft.email = email.group(0).lower()
    draft.contact_hours = _list_field(text, _LIST_FIELDS["hours"])
    m = re.search(r"(?s)Μήνυμα\s*:?\s*(.*?)\s*(?:Στοιχεία\s+ακινήτου|$)", text)
    draft.message = clean_message(m.group(1)) if m and clean_message(m.group(1)) else None

    deal = _list_field(text, _LIST_FIELDS["deal"])
    draft.listing_type = find_listing_type(deal or "") or find_listing_type(draft.message or "") or "sale"
    category = _list_field(text, _LIST_FIELDS["category"])
    if category:
        parts = [p.strip() for p in category.split(",") if p.strip()]
        group = CATEGORY_WORDS.get(fold(parts[0]).replace(".", ""), None) if parts else None
        types = find_types(", ".join(parts[1:]), form=True) if len(parts) > 1 else []
        draft.property_types = types or (GENERIC_TYPES[group] if group else find_types(category, form=True))
    price = _list_field(text, _LIST_FIELDS["price"])
    if price:
        draft.price_max = find_price(price if "€" in price else price + " €")[1]
    size = _list_field(text, _LIST_FIELDS["size"])
    if size:
        draft.size_min = find_size(size if re.search(r"τ\.?μ", size) else size + " τ.μ.")[0]
    draft.bedrooms_min = _plus_number(_list_field(text, _LIST_FIELDS["bedrooms"]))
    draft.floor_min = _plus_number(_list_field(text, _LIST_FIELDS["floor"]))
    if fold(_list_field(text, _LIST_FIELDS["elevator"]) or "") == "ΝΑΙ":
        draft.elevator = True
    m = re.search(r"(?s)Περιοχές\s+ενδιαφέροντος\s*:?\s*(.*)$", text)
    if m:
        draft.areas = [a.strip(" ,") for a in re.split(r"\s{2,}|\t|\n", m.group(1)) if len(a.strip(" ,")) >= 3]
    m = re.search(r"(?s)Στοιχεία\s+ακινήτου\s*(.*?)\s*(?:Περιοχές\s+ενδιαφέροντος|$)", text)
    if m:  # the site's fields as one line for the notes: "Διαθέσιμο προς: Ενοικίαση · Κατηγορία ακινήτου: Κατοικία · …"
        pairs = re.findall(r"([^:\n\t]+?)\s*:\s*(.+?)(?=\s{2,}|\t|\n|$)", m.group(1))
        draft.summary_line = " · ".join(f"{k.strip()}: {v.strip()}" for k, v in pairs if v.strip()) or None

    if draft.message and not is_template(draft.message):
        before = draft.property_types
        apply_message(draft, draft.message, today, areas_firm=False)
        if category:  # the site's category field says what it is; the message may only narrow it within it
            narrowed = [t for t in draft.property_types if t in before]
            draft.property_types = narrowed or before
    _finish(draft)
    if draft.property_types == ["warehouse"]:
        draft.storage = None
    return draft


def _parse_notes(text: str, today: Optional[date]) -> RequestDraft:
    draft = RequestDraft(source="notes")
    noted = _NOTED.search(text)
    if noted:
        draft.existing_request_id = int(noted.group(1))
        text = (text[:noted.start()] + text[noted.end():]).strip()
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
    listing_type = find_listing_type(text)
    draft.listing_type = listing_type or "sale"
    if not listing_type:
        draft.guessed.append("listing_type")
    apply_message(draft, text, today, areas_firm=True)
    name_words = set(fold(draft.name).split()) if draft.name else set()
    draft.areas = [a for a in draft.areas if not set(fold(a).split()) <= name_words]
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


def apply_message(draft: RequestDraft, text: str, today: Optional[date] = None, areas_firm: bool = True) -> None:
    """What the message states wins over the structured fields: sizes, price, rooms, year, floor, extras, types (within
    the same category) and areas (firm, or as guesses when the site lists its own)."""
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
    if draft.source != "notes":
        types = find_types(text)
        if types and (not draft.property_types or category_of(types) == category_of(draft.property_types)):
            specific = [t for t in types if t in draft.property_types]
            draft.property_types = specific or one_category(list(dict.fromkeys(draft.property_types + types)))
        if not draft.summary_line:
            draft.listing_type = find_listing_type(text) or draft.listing_type
    found = find_areas(text)
    if areas_firm:
        draft.areas = list(dict.fromkeys(draft.areas + found))
    else:
        firm = {fold(re.sub(r"\(.*\)", "", a)) for a in draft.areas}
        draft.area_guesses = list(dict.fromkeys(draft.area_guesses + [a for a in found if fold(a) not in firm]))


def _finish(draft: RequestDraft) -> None:
    draft.property_types = one_category(draft.property_types)
    if not draft.property_types:
        draft.property_types = list(DEFAULT_TYPES)
        if "property_types" not in draft.guessed:
            draft.guessed.append("property_types")
    if draft.price_min and draft.price_max and draft.price_min > draft.price_max:
        draft.price_min, draft.price_max = draft.price_max, draft.price_min
    if draft.size_min and draft.size_max and draft.size_min > draft.size_max:
        draft.size_min, draft.size_max = draft.size_max, draft.size_min
    if draft.listing_type == "sale":
        draft.pets = None  # only a rental asks about pets
    if category_of(draft.property_types) != "residential":
        draft.bedrooms_min = draft.bathrooms_min = None
    if "warehouse" in draft.property_types:
        draft.storage = None  # the storage room is what they want, not an extra


SOURCE_NOTE = {"spitogatos": "Ζήτηση από Spitogatos", "notes": "Σημειώσεις", "link": "Ζήτηση"}


def default_notes(draft: RequestDraft, today: Optional[date] = None) -> str:
    """The request's "ΣΗΜΕΙΩΣΕΙΣ ΜΟΥ", the way the office writes them: "28/11/26 Ζήτηση από Spitogatos (κωδ. 520208)",
    the site's fields, the contact hours, then the message."""
    when = date.fromisoformat(draft.submitted) if draft.submitted else (today or date.today())
    head = f"{when.strftime('%d/%m/%y')} {SOURCE_NOTE[draft.source]}"
    if draft.source_code:
        head += f" (κωδ. {draft.source_code})"
    lines = [head]
    if draft.summary_line:
        lines.append(draft.summary_line)
    if draft.contact_hours:
        lines.append(f"Ώρες επικοινωνίας: {draft.contact_hours}")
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
    "category": ("property_types", "types"),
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
    "furnished": ("furnished", "bool"), "pets": ("pets", "bool"), "autonomous_heating": ("autonomous_heating", "bool"),
    "message": ("message", "text"), "notes": ("message", "text"), "comments": ("message", "text"),
    "code": ("source_code", "text"), "request_code": ("source_code", "text"),
    "date": ("submitted", "date"), "submitted": ("submitted", "date"),
    "source": ("source", "text"),
    "crm_request": ("existing_request_id", "int"),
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
            for item in [x for v in raw_values for x in re.split(r"[;|]", v)]:
                item = item.strip()
                keys = [k.strip() for k in item.split(",")]
                if all(k in REQUEST_TYPES for k in keys):
                    types += keys
                    continue
                group = CATEGORY_WORDS.get(fold(keys[0]).replace(".", "")) if keys else None
                found = find_types(", ".join(keys[1:]) if group and len(keys) > 1 else item, form=True)
                types += found or (GENERIC_TYPES[group] if group else [])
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
            draft.areas += [a.strip() for v in raw_values for a in re.split(r"[;|]|,(?![^(]*\))", v) if a.strip()]
        elif kind == "date":
            draft.submitted = _date(raw) or (raw if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw) else None)
    if source:
        draft.source = source
    draft.areas = list(dict.fromkeys(draft.areas))
    if draft.message:  # what the message says fills what the parameters left empty
        filled = draft.model_copy(deep=True)
        apply_message(filled, draft.message, today)
        for field in ("price_min", "price_max", "size_min", "size_max", "bedrooms_min", "bathrooms_min", "year_min",
                      "floor_min", "parking", "elevator", "storage", "furnished", "pets", "autonomous_heating"):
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
# A small model (1.5B) fills every field it is given room for and makes numbers up (a phone number as a price, the
# size as a price). So it lists only the facts it finds, each with the words of the text it comes from ("quote"),
# and a fact counts only when those words are in the text and hold its number (``check_fact``).

NUMBER_FACTS = ("price_min", "price_max", "size_min", "size_max", "bedrooms_min", "bathrooms_min", "year_min", "floor_min")
FLAG_FACTS = ("parking", "elevator", "storage", "furnished", "autonomous_heating")
MAX_FACTS = 10

_SYSTEM = (
    "You read a Greek real-estate buyer's request and list the facts it states, as JSON. "
    "Each fact: field, quote (the exact words of the text it comes from, copied letter by letter), value. "
    "Fields: listing_type (sale = buy, rent), property_type, area (a place name, as written), price_min, price_max "
    "(euros: \"350κ\" = 350000, \"1,2 εκ.\" = 1200000), size_min, size_max (square metres), bedrooms_min "
    "(\"3άρι\" = 2, \"2 έως 3 υπνοδωμάτια\" = 2), bathrooms_min, year_min (oldest construction year accepted), "
    "floor_min (\"όχι ισόγειο\" = 1, \"1ου ορόφου και άνω\" = 1), parking, elevator, storage, furnished, "
    "autonomous_heating (true only). "
    "List only what the text says. Never use the phone number, e-mail or dates of the message. A size is never a price. "
    "If the text states nothing, answer []. property_type is one of: " + ", ".join(REQUEST_TYPES) + "."
)
_EXAMPLE_USER = "Ψάχνει 2άρι για αγορά στη Νέα Σμύρνη, έως 250χιλ, 70-90 τμ, όχι ισόγειο. Νίκος 6900000000"
_EXAMPLE_ANSWER = json.dumps([
    {"field": "listing_type", "quote": "για αγορά", "value": "sale"},
    {"field": "property_type", "quote": "2άρι", "value": "apartment"},
    {"field": "area", "quote": "στη Νέα Σμύρνη", "value": "Νέα Σμύρνη"},
    {"field": "price_max", "quote": "έως 250χιλ", "value": 250000},
    {"field": "size_min", "quote": "70-90 τμ", "value": 70},
    {"field": "size_max", "quote": "70-90 τμ", "value": 90},
    {"field": "floor_min", "quote": "όχι ισόγειο", "value": 1},
], ensure_ascii=False)


def model_text(draft: RequestDraft) -> Optional[str]:
    """What the model reads: the message without the site's own sentences; nothing when it is only the site's generated
    sentence or too short to say anything the rules cannot read."""
    text = clean_message(draft.message)
    if not text or is_template(text) or len(text) < 12:
        return None
    return text[:1200]


def missing_fields(draft: RequestDraft) -> list[str]:
    """What the model looks for: only what the rules left empty (or guessed). Fewer fields, shorter answers."""
    out = [f for f in NUMBER_FACTS + FLAG_FACTS if getattr(draft, f) is None]
    if "property_types" in draft.guessed:
        out.append("property_type")
    if "listing_type" in draft.guessed:
        out.append("listing_type")
    if not draft.areas:
        out.append("area")
    return out


def model_messages(text: str, fields: Optional[list[str]] = None) -> list[dict]:
    system = _SYSTEM
    if fields:
        system += " Look only for these fields: " + ", ".join(fields) + "."
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": _EXAMPLE_USER},
        {"role": "assistant", "content": _EXAMPLE_ANSWER},
        {"role": "user", "content": text},
    ]


def model_grammar(fields: Optional[list[str]] = None) -> str:
    """GBNF: a list of facts, each {"field", "quote", "value"} with the value's kind fixed by the field; only the
    ``fields`` asked for (default: all)."""
    def alt(names):
        return " | ".join(f'"{n}"' for n in names)

    fields = list(fields) if fields else list(NUMBER_FACTS + FLAG_FACTS) + ["property_type", "listing_type", "area"]
    numbers = [f for f in NUMBER_FACTS if f in fields]
    flags = [f for f in FLAG_FACTS if f in fields]
    kinds = ([("numfact", numbers)] if numbers else []) + ([("flagfact", flags)] if flags else []) + \
        [(name, True) for name, field in (("typefact", "property_type"), ("dealfact", "listing_type"), ("areafact", "area"))
         if field in fields]
    if not kinds:
        return 'root ::= "[]"'
    types = " | ".join(f'"\\"{t}\\""' for t in REQUEST_TYPES)
    return "\n".join([
        f'root ::= "[" ( fact ( ", " fact ){{0,{MAX_FACTS - 1}}} )? "]"',
        "fact ::= " + " | ".join(name for name, _ in kinds),
        'numfact ::= "{\\"field\\": \\"" numfield "\\", \\"quote\\": " quote ", \\"value\\": " int "}"',
        f"numfield ::= {alt(numbers or NUMBER_FACTS)}",
        'flagfact ::= "{\\"field\\": \\"" flagfield "\\", \\"quote\\": " quote ", \\"value\\": true}"',
        f"flagfield ::= {alt(flags or FLAG_FACTS)}",
        'typefact ::= "{\\"field\\": \\"property_type\\", \\"quote\\": " quote ", \\"value\\": " type "}"',
        f"type ::= {types}",
        'dealfact ::= "{\\"field\\": \\"listing_type\\", \\"quote\\": " quote ", \\"value\\": " deal "}"',
        'deal ::= "\\"sale\\"" | "\\"rent\\""',
        'areafact ::= "{\\"field\\": \\"area\\", \\"quote\\": " quote ", \\"value\\": " place "}"',
        'quote ::= "\\"" [^"\\\\\\n]{1,48} "\\""',
        'place ::= "\\"" [^"\\\\\\n0-9,()]{2,40} "\\""',
        'int ::= "-1" | "0" | [1-9] [0-9]{0,8}',
    ])


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", fold(text))


def _numbers_in(quote: str) -> set[int]:
    """Every number a quote can mean: "250χιλ" → 250 and 250000, "1,2 εκ." → 1200000, "70-90" → 70 and 90."""
    folded = _folded(quote)
    out: set[int] = set()
    for m in re.finditer(rf"({_NUM})\s*({_MONEY_UNIT})?", folded):
        try:
            out.add(int(_amount(m.group(1))))
            out.add(_money(m.group(1), m.group(2)))
            out.add(_money(m.group(1), "K"))
        except ValueError:
            continue
    for word, value in {**NUMBER_WORDS, **ROOMS_WORDS}.items():
        if re.search(rf"\b{word}\b", folded):
            out |= {value, value + 1}
    m = re.search(r"(\d)\s*-?\s*ΑΡΙ\b", folded)
    if m:
        out.add(int(m.group(1)) - 1)
    return out


_LIMITS = {"bedrooms_min": (0, 9), "bathrooms_min": (1, 9), "year_min": (1950, 2035), "floor_min": (-1, 20),
           "size_min": (10, 100_000), "size_max": (10, 100_000), "price_min": (100, 100_000_000),
           "price_max": (100, 100_000_000)}
_PLACE_WORD = re.compile(r"^(?:[A-ZΑ-ΩΆΈΉΊΌΎΏ][\w'’-]*\.?|[A-ZΑ-ΩΆΈΉΊΌΎΏ]\.)$")


# The word a quote must have for its number to be that field.
_FIELD_WORDS = {
    "bedrooms_min": r"ΥΠΝΟΔΩΜ|Υ/Δ|ΥΔ\b|ΔΩΜΑΤΙ|ΚΡΕΒΑΤΟΚΑΜΑΡ|ΑΡΙ\b|BED|ROOM",
    "bathrooms_min": r"ΜΠΑΝΙ|WC|BATH|ΤΟΥΑΛΕΤ",
    "floor_min": r"ΟΡΟΦ|ΙΣΟΓΕΙ|ΥΠΟΓΕΙ|ΥΠΕΡΥΨΩΜ|FLOOR",
    "year_min": r"ΚΑΤΑΣΚΕΥ|ΧΡΟΝΟΛΟΓ|ΕΤΟΣ|ΕΤΟΥΣ|ΜΕΤΑ|ΑΠΟ|ΝΕΟΤΕΡ|BUILT|AFTER|\+",
}


def _side_ok(field: str, value: int, quote: str) -> bool:
    """A price / size fact agrees with what the rules read in its own quote: "έως 260.000€" is a maximum only."""
    found = find_price(quote) if field.startswith("price") else find_size(quote)
    if found == (None, None):
        return not field.startswith("size")  # a size always has its unit (τ.μ.); a price may be a bare amount
    return value == (found[0] if field.endswith("_min") else found[1])


def check_fact(fact: dict, text: str) -> bool:
    """A fact counts when its quote is in the text and the quote says it: its number (in range, on the right side of a
    range), its sale/rent word, its type word, its extra; a place is capitalised words that are in the text."""
    field, quote, value = fact.get("field"), str(fact.get("quote") or ""), fact.get("value")
    if not quote.strip() or len(_plain(quote)) < 2 or _plain(quote) not in _plain(text):
        return False
    if field in NUMBER_FACTS:
        if not isinstance(value, int) or isinstance(value, bool):
            return False
        low, high = _LIMITS[field]
        if not low <= value <= high or _PHONE.search(quote) or _EMAIL.search(quote):
            return False
        if field == "floor_min" and find_floor(quote) is not None:
            return value == find_floor(quote)
        if field in ("bedrooms_min",) and find_bedrooms(quote) is not None:
            return value == find_bedrooms(quote)
        if field.startswith(("price", "size")) and not _side_ok(field, value, quote):
            return False
        word = _FIELD_WORDS.get(field)
        if word and not re.search(word, _folded(quote)):  # "2 έως 3 υπνοδωμάτια" is no number of bathrooms
            return False
        return value in _numbers_in(quote)
    if field == "area":
        words = value.split() if isinstance(value, str) else []
        return (bool(words) and len(fold(value)) >= 3 and all(_PLACE_WORD.match(w) for w in words)
                and _plain(value) in _plain(text) and fold(value) not in NOT_PLACES)
    if field == "property_type":  # the quote must name it ("2άρι" names an apartment)
        return value in REQUEST_TYPES and value in find_types(quote, form=True)
    if field == "listing_type":  # "ενοικίαση" for rent, "αγορά" / "πώληση" for sale
        return value == find_listing_type(quote)
    return field in FLAG_FACTS and value is True and find_extras(quote).get(field) is True


def parse_facts(raw: str) -> list:
    """The model's answer as a list; an answer cut short (out of tokens) keeps its complete facts."""
    raw = (raw or "").strip()
    try:
        facts = json.loads(raw)
        return facts if isinstance(facts, list) else []
    except json.JSONDecodeError:
        cut = raw.rfind("}")
        try:
            return json.loads(raw[:cut + 1] + "]") if cut > 0 else []
        except json.JSONDecodeError:
            return []


def fill_from_model(draft: RequestDraft, facts: list, text: Optional[str] = None) -> list[dict]:
    """The model's checked facts fill what the rules left empty (or only guessed); its places are added as guesses (the
    CRM checks them). Returns the facts that were not taken (for the log)."""
    text = text if text is not None else (draft.message or "")
    rejected: list[dict] = []
    types: list[str] = []
    for fact in facts if isinstance(facts, list) else []:
        if not isinstance(fact, dict) or not check_fact(fact, text):
            rejected.append(fact)
            continue
        field, value = fact["field"], fact["value"]
        if field == "area":
            known = {fold(re.sub(r"\(.*\)", "", a)) for a in draft.areas + draft.area_guesses}
            if fold(value) not in known and fold(value) not in NOT_PLACES:
                draft.area_guesses.append(value.strip())
                draft.from_model.append("areas")
        elif field == "property_type":
            types.append(value)
        elif field == "listing_type":
            if "listing_type" in draft.guessed:
                draft.listing_type = value
                draft.guessed.remove("listing_type")
                draft.from_model.append(field)
        elif getattr(draft, field) is None:
            setattr(draft, field, value)
            draft.from_model.append(field)
    if types and "property_types" in draft.guessed:
        draft.property_types = one_category(types)
        draft.guessed.remove("property_types")
        draft.from_model.append("property_types")
    draft.from_model = list(dict.fromkeys(draft.from_model))
    _finish(draft)
    return rejected
