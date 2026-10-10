"""Shared vocabulary: normalised values and how they map to the CRM.

The CRM (FORTE Systems "estatesrv" used by reactestate.gr) stores most listing
attributes as "tags": ``{"ID": <tag id>, "TypeID": <value type>, "TagValue": <value>}``.
TypeID 1 = integer, 2 = text from a fixed list, 4 = boolean, 5 = decimal.
All IDs and dropdown values below were read from the CRM's own listing form.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

# --- Listing purpose / category / type -------------------------------------------------

CRM_LISTING_TYPE = {"sale": 1, "rent": 2}
CRM_CATEGORY = {"residential": 1, "commercial": 2, "land": 3}

# normalised property type -> (CRM ItemTypeID, Greek label, category)
PROPERTY_TYPES: dict[str, tuple[int, str, str]] = {
    "apartment": (1, "Διαμέρισμα", "residential"),
    "floor_apartment": (3, "Οροφοδιαμέρισμα", "residential"),
    "studio": (9, "Studio", "residential"),
    "detached_house": (5, "Μονοκατοικία", "residential"),
    "semi_detached": (6, "Διπλοκατοικία", "residential"),
    "maisonette": (7, "Μεζονέτα", "residential"),
    "villa": (8, "Βίλα", "residential"),
    "loft": (19, "Loft", "residential"),
    "building": (11, "Κτίριο", "residential"),
    "apartment_complex": (42, "Συγκρότημα Κατοικιών", "residential"),
    "other_residential": (21, "Άλλο", "residential"),
    "office": (22, "Γραφείο", "commercial"),
    "store": (24, "Κατάστημα", "commercial"),
    "warehouse": (26, "Αποθήκη", "commercial"),
    "industrial": (27, "Βιομηχανικός Χώρος", "commercial"),
    "craft_space": (28, "Βιοτεχνικός Χώρος", "commercial"),
    "hotel": (29, "Ξενοδοχείο", "commercial"),
    "commercial_building": (23, "Κτίριο", "commercial"),
    "hall": (25, "Αίθουσα", "commercial"),
    "other_commercial": (36, "Άλλο", "commercial"),
    "plot": (37, "Οικόπεδο", "land"),
    "parcel": (38, "Αγροτεμάχιο", "land"),
    "island": (41, "Νησί", "land"),
    "other_land": (40, "Έκταση", "land"),
}

DEFAULT_TYPE_FOR_CATEGORY = {
    "residential": "other_residential",
    "commercial": "other_commercial",
    "land": "other_land",
}

# Types offered in the search form, per category.
SEARCHABLE_TYPES = {
    "residential": ["apartment", "studio", "maisonette", "detached_house", "villa", "loft", "building"],
    "commercial": ["office", "store", "warehouse", "industrial", "hall", "commercial_building"],
    "land": ["plot", "parcel"],
}

# --- CRM tag ids ----------------------------------------------------------------------

TAG = {
    "bedrooms": 6,
    "bathrooms": 50,
    "wc": 51,
    "kitchens": 113,  # Κουζίνα
    "living_rooms": 112,  # Σαλόνι
    "year_built": 10,
    "renovation_year": 100,
    "levels": 47,
    "floor": 5,
    "energy_class": 90,
    "heating_type": 4,
    "heating_medium": 116,
    "condition": 11,
    "furnished": 16,
    "parking": 7,
    "with_parking": 93,
    "view": 9,
    "orientation": 121,
    "frames": 117,
    "flooring": 119,
    "zone": 120,
    "balcony_area": 97,
    "garden_area": 96,
    "plot_area": 95,
    "storage_area": 148,
    "monthly_fees": 145,
}

# Integer-valued tags (TypeID 1).
INT_TAGS = {"bedrooms", "bathrooms", "wc", "kitchens", "living_rooms", "year_built", "renovation_year", "levels",
            "balcony_area", "garden_area", "plot_area", "storage_area", "monthly_fees"}
# Text tags chosen from a fixed list (TypeID 2).
TEXT_TAGS = {"energy_class", "heating_type", "heating_medium", "condition", "furnished", "parking", "view",
             "orientation", "frames", "flooring"}

# Boolean amenity -> CRM tag id (TypeID 4).
FEATURE_TAGS: dict[str, int] = {
    "storage": 1,
    "solar_heater": 2,
    "secure_door": 3,
    "balcony": 8,
    "corner": 12,
    "front_facing": 13,
    "pool": 18,
    "bright": 19,
    "quiet": 20,
    "luxurious": 22,
    "through": 29,  # διαμπερές
    "elevator": 30,
    "pets_allowed": 44,
    "playroom": 45,
    "fireplace": 49,
    "price_negotiable": 53,
    "penthouse": 55,
    "boiler": 56,
    "video_intercom": 57,
    "awnings": 58,
    "garden": 59,
    "private_terrace": 60,
    "thermal_facade": 61,
    "double_glazing": 62,
    "three_phase_power": 65,
    "alarm": 66,
    "air_conditioning": 67,
    "structured_wiring": 69,
    "electric_shutters": 72,
    "underfloor_heating": 80,
    "bbq": 81,
    "jacuzzi": 82,
    "satellite": 87,
    "internet": 94,
    "insect_screens": 101,
    "security_cameras": 102,
    "semi_outdoor": 103,
    "night_power": 105,
    "internal_stairs": 106,
    "painted": 107,
    "false_ceiling": 108,
    "commercial_use": 109,
    "investment": 104,
    "ev_charger": 181,
    "no_agent_fee": 115,
    "renovated": None,
}
FEATURE_TAGS = {k: v for k, v in FEATURE_TAGS.items() if v is not None}

FEATURE_LABELS = {
    "storage": "Αποθήκη", "solar_heater": "Ηλιακός", "secure_door": "Πόρτα ασφαλείας", "balcony": "Βεράντες",
    "corner": "Γωνιακό", "front_facing": "Πρόσοψης", "pool": "Πισίνα", "bright": "Φωτεινό", "quiet": "Ήσυχο",
    "luxurious": "Πολυτελές", "through": "Διαμπερές", "elevator": "Ασανσέρ", "pets_allowed": "Κατοικίδια",
    "playroom": "Playroom", "fireplace": "Τζάκι", "price_negotiable": "Τιμή συζητήσιμη", "penthouse": "Ρετιρέ",
    "boiler": "Boiler", "video_intercom": "Θυροτηλεόραση", "awnings": "Τέντες", "garden": "Κήπος",
    "private_terrace": "Ιδιόκτητη ταράτσα", "thermal_facade": "Θερμοπρόσοψη", "double_glazing": "Διπλά τζάμια",
    "alarm": "Συναγερμός", "air_conditioning": "Κλιματισμός", "structured_wiring": "Δομημένη καλωδίωση",
    "electric_shutters": "Ηλεκτρικά ρολά", "underfloor_heating": "Ενδοδαπέδια θέρμανση", "bbq": "Barbeque",
    "jacuzzi": "Jacuzzi", "satellite": "Δορυφορική", "internet": "Internet", "insect_screens": "Σίτες",
    "security_cameras": "Κάμερες", "semi_outdoor": "Ημιυπαίθριοι", "night_power": "Νυχτερινό ρεύμα",
    "internal_stairs": "Εσωτερική σκάλα", "painted": "Βαμμένο", "false_ceiling": "Ψευδοροφή",
    "ev_charger": "Φορτιστής Αυτοκινήτου", "no_agent_fee": "Χωρίς μεσιτική αμοιβή",
    "three_phase_power": "Τριφασικό ρεύμα", "commercial_use": "Για επαγγελματική στέγη", "investment": "Επενδυτικό",
}

# --- Allowed dropdown values (exactly as in the CRM form) -------------------------------

CRM_OPTIONS: dict[str, list[str]] = {
    "heating_type": ["Xωρίς θέρμανση", "Αυτόνομη", "Κεντρική", "Ατομικός Λέβητας"],
    "heating_medium": ["Πετρέλαιο", "Φυσικό αέριο", "Υγραέριο", "Ηλεκτρικό Ρεύμα", "Κλιματισμός", "Σόμπα",
                       "Θερμοσυσσωρευτής", "Αντλία Θερμότητας", "Pellet", "Υπέρυθρες", "Fan Coil", "Ξύλα",
                       "Τηλεθέρμανση", "Γεωθερμική Ενέργεια"],
    "energy_class": ["Α++", "Α+", "Α", "Β", "Β+", "Γ", "Δ", "Ε", "Ζ", "Η", "Εξαιρείται", "ΠΕΑ υπό έκδοση"],
    "condition": ["Καλή", "Πολύ Καλή", "Εξαιρετική", "Νεόδμητο", "Ετοιμοπαράδοτο", "Ημιτελές", "Υπό Κατασκευή",
                  "Ανακαινισμένο", "Πλήρως Ανακαινισμένο", "Μερικώς Ανακαινισμένο", "Χρήζει Ανακαίνισης"],
    "furnished": ["Μερικώς", "Πλήρως", "Ηλεκτρικές Συσκευές", "Χωρίς Επίπλωση"],
    "parking": ["Ανοιχτό", "Κλειστό", "Πιλοτή", "Κλειστό,1", "Κλειστό,2", "Κλειστό,3+", "Ανοιχτό,1", "Ανοιχτό,2",
                "Ανοιχτό,3+", "Ανοιχτό,1+Κλειστό,1", "Πιλοτή,1", "Πιλοτή,2", "Πιλοτή,3+", "Πιλοτή,1+Κλειστό,1"],
    "view": ["Απεριόριστη", "Πανοραμική", "Ανοιχτός Ορίζοντας", "Θάλασσα", "Βουνό", "Άλσος", "Πάρκο", "Πλατεία",
             "Πεζόδρομος", "Ιστορικά Μνημεία", "Ακρόπολη"],
    "frames": ["Ξύλινα", "Αλουμινίου", "Συνθετικά", "Τζαμαρία", "Υαλοπέτασμα", "Ενεργειακά Θερμοδιακοπής"],
    "flooring": ["Μάρμαρο", "Ξύλο", "Πέτρα", "Πλακάκι", "Μωσαϊκό", "Laminate", "Μάρμαρο & Ξύλο", "Μάρμαρο & Πλακάκι",
                 "Πέτρα & Ξύλο", "Πέτρα & Μάρμαρο", "Πλακάκι & Ξύλο", "Μωσαϊκό & Ξύλο", "Βιομηχανικό Δάπεδο",
                 "Τσιμεντοκονία", "Μοκέτα", "Μπετόν"],
    "orientation": ["Ανατολικός", "Βόρειος", "Δυτικός", "Νότιος", "Ανατολικοδυτικός", "Ανατολικομεσημβρινός",
                    "Βορειοανατολικός", "Βορειοδυτικός", "Δυτικομεσημβρινός", "Μεσημβρινός", "Νοτιοανατολικός",
                    "Νοτιοδυτικός"],
}

CRM_FLOORS = ["Υπόγειο", "Ημιυπόγειο", "Ισόγειο", "Ημιόροφος", "1ος", "2ος", "3ος", "4ος", "5ος", "6ος", "7ος",
              "8ος", "9ος", "10ος", "11ος", "12+", "Σοφίτα", "Δώμα", "Υπερυψωμένο Ισόγειο", "Υπερυψωμένος 1ος",
              "Πατάρι", "-1ος"]

# CRM lead sources used for the owner contact.
CRM_LEAD_SOURCE = {"xe": 20, "spitogatos": 30}  # 20 = "Χρυσή Ευκαιρία" (xe.gr), 30 = "Spitogatos"

CRM_STATUS_PRIVATE_CONFIDENTIAL = 10  # "Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)"
CRM_STATUS_DELETED = 3


# --- Text helpers ---------------------------------------------------------------------

def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def fold(text: Optional[str]) -> str:
    """Case/accent-insensitive comparison key (Greek friendly)."""
    if not text:
        return ""
    t = strip_accents(text).upper()
    t = re.sub(r"[^\w]+", " ", t)
    return " ".join(t.split())


# Latin letters that look like Greek ones (sites mix them up, e.g. energy class "B").
_LATIN_TO_GREEK = str.maketrans({"A": "Α", "B": "Β", "E": "Ε", "Z": "Ζ", "H": "Η", "C": "Γ", "D": "Δ", "F": "Ζ", "G": "Η"})


def normalize_energy_class(value) -> Optional[str]:
    if value is None:
        return None
    v = str(value).strip().upper().replace(" ", "")
    if not v:
        return None
    if "ΕΞΑΙΡ" in v or "EXEMPT" in v:
        return "Εξαιρείται"
    if "ΥΠΟ" in v or "ΕΚΔΟΣΗ" in v or "PENDING" in v:
        return "ΠΕΑ υπό έκδοση"
    v = v.translate(_LATIN_TO_GREEK)
    v = v.replace("ΠΛΗΝ", "")
    return v if v in CRM_OPTIONS["energy_class"] else None


_FLOOR_WORDS = {
    "ΥΠΟΓΕΙΟ": "Υπόγειο", "ΥΠ": "Υπόγειο", "BASEMENT": "Υπόγειο",
    "ΗΜΙΥΠΟΓΕΙΟ": "Ημιυπόγειο", "ΗΜ ΥΠ": "Ημιυπόγειο", "ΗΜΙΥΠ": "Ημιυπόγειο",
    "ΙΣΟΓΕΙΟ": "Ισόγειο", "ΙΣΟΓ": "Ισόγειο", "ΙΣ": "Ισόγειο", "GROUND": "Ισόγειο",
    "ΗΜΙΟΡΟΦΟΣ": "Ημιόροφος", "ΗΜΙΟΡ": "Ημιόροφος", "ΗΜ": "Ημιόροφος",
    "ΥΠΕΡΥΨΩΜΕΝΟ ΙΣΟΓΕΙΟ": "Υπερυψωμένο Ισόγειο", "ΥΠΕΡΥΨ": "Υπερυψωμένο Ισόγειο", "ΥΠΕΡΥΨΩΜΕΝΟ": "Υπερυψωμένο Ισόγειο",
    "ΣΟΦΙΤΑ": "Σοφίτα", "ΔΩΜΑ": "Δώμα", "ΠΑΤΑΡΙ": "Πατάρι",
}


def floor_from_number(n: Optional[int]) -> Optional[str]:
    if n is None:
        return None
    if n < -1:
        return "Υπόγειο"
    if n == -1:
        return "-1ος"
    if n == 0:
        return "Ισόγειο"
    if n >= 12:
        return "12+"
    return f"{n}ος"


def normalize_floor(value) -> Optional[str]:
    """Map any floor text ("3ος", "Ισόγ.", "Υπερυψ.", 2) to a CRM floor label."""
    if value is None:
        return None
    if isinstance(value, int):
        return floor_from_number(value)
    text = str(value).strip()
    if not text:
        return None
    if text in CRM_FLOORS:
        return text
    key = fold(text)
    m = re.match(r"^(-?\d+)", key)
    if m:
        return floor_from_number(int(m.group(1)))
    for word, label in sorted(_FLOOR_WORDS.items(), key=lambda kv: -len(kv[0])):
        if key == word or key.startswith(word + " ") or key.startswith(word):
            return label
    return None


def match_option(field: str, text: Optional[str]) -> Optional[str]:
    """Return the CRM dropdown value that matches ``text`` (accent/case-insensitive)."""
    if not text:
        return None
    key = fold(text)
    for option in CRM_OPTIONS.get(field, []):
        if fold(option) == key:
            return option
    return None


def clean_phone(phone: Optional[str]) -> Optional[str]:
    """Digits only; Greek numbers lose the +30/0030 prefix, foreign ones keep 00<cc>."""
    if not phone:
        return None
    p = str(phone).strip()
    plus = p.startswith("+")
    digits = re.sub(r"\D", "", p)
    if not digits:
        return None
    if plus:
        digits = "00" + digits
    if digits.startswith("0030"):
        digits = digits[4:]
    elif digits.startswith("30") and len(digits) == 12:
        digits = digits[2:]
    return digits
