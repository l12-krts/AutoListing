"""Turn raw scraped data into the common :class:`~app.models.Listing` format."""

from __future__ import annotations

from typing import Optional

from .vocab import DEFAULT_TYPE_FOR_CATEGORY, PROPERTY_TYPES, fold

# --- property types -------------------------------------------------------------------

_XE_TYPES = {
    "APARTMENT": "apartment", "FLOOR_APARTMENT": "floor_apartment", "STUDIO": "studio",
    "DETACHED_HOUSE": "detached_house", "SEMI_DETACHED_HOUSE": "semi_detached", "MAISONETTE": "maisonette",
    "VILLA": "villa", "BUNGALOW": "detached_house", "LOFT": "loft", "BLOCK_OF_FLATS": "building",
    "RESIDENTIAL_COMPLEX": "apartment_complex", "FARM": "other_residential", "AIR_RIGHTS": "other_residential",
    "OFFICE": "office", "STORE": "store", "SHOP": "store", "WAREHOUSE": "warehouse", "INDUSTRIAL_SPACE": "industrial",
    "INDUSTRIAL": "industrial", "CRAFT_SPACE": "craft_space", "HOTEL": "hotel", "HALL": "hall",
    "BUILDING": "commercial_building", "BUSINESS_BUILDING": "commercial_building",
    "PLOT": "plot", "LAND_PLOT": "plot", "PARCEL": "parcel", "AGRICULTURAL_LAND": "parcel", "LAND": "other_land",
}

_TITLE_WORDS = [
    ("ΓΚΑΡΣΟΝΙΕΡΑ", "studio"), ("STUDIO", "studio"), ("ΟΡΟΦΟΔΙΑΜΕΡΙΣΜΑ", "floor_apartment"),
    ("ΔΙΑΜΕΡΙΣΜΑ", "apartment"), ("ΜΕΖΟΝΕΤΑ", "maisonette"), ("ΜΟΝΟΚΑΤΟΙΚΙΑ", "detached_house"),
    ("ΔΙΠΛΟΚΑΤΟΙΚΙΑ", "semi_detached"), ("ΒΙΛΑ", "villa"), ("LOFT", "loft"), ("ΚΤΙΡΙΟ", "building"),
    ("ΓΡΑΦΕΙΟ", "office"), ("ΚΑΤΑΣΤΗΜΑ", "store"), ("ΑΠΟΘΗΚΗ", "warehouse"), ("ΑΙΘΟΥΣΑ", "hall"),
    ("ΟΙΚΟΠΕΔΟ", "plot"), ("ΑΓΡΟΤΕΜΑΧΙΟ", "parcel"),
]

_SPITOGATOS_SUBTYPES = {
    "house": {1: "apartment", 2: "studio", 3: "maisonette", 4: "detached_house", 5: "other_residential",
              6: "building", 7: "apartment_complex", 8: "other_residential", 9: "other_residential",
              10: "villa", 11: "loft", 12: "detached_house"},
    "office": {1: "office", 2: "store", 3: "warehouse", 4: "other_commercial", 5: "industrial",
               6: "craft_space", 7: "hotel", 8: "commercial_building", 9: "hall", 10: "other_commercial"},
    "land": {1: "plot", 2: "parcel", 3: "other_land", 4: "island"},
}
_SPITOGATOS_CATEGORY = {"house": "residential", "office": "commercial", "land": "land"}


def _type_from_title(title: Optional[str]) -> Optional[str]:
    key = fold(title)
    for word, ptype in _TITLE_WORDS:
        if word in key:
            return ptype
    return None


def xe_property_type(xe_type: Optional[str], title: Optional[str], category: str = "residential") -> str:
    ptype = _XE_TYPES.get((xe_type or "").upper()) or _type_from_title(title)
    if ptype == "apartment" and _type_from_title(title) in ("studio", "floor_apartment"):
        ptype = _type_from_title(title)
    if not ptype or PROPERTY_TYPES[ptype][2] != category:
        ptype = _type_from_title(title) if _type_from_title(title) and PROPERTY_TYPES[_type_from_title(title)][2] == category else DEFAULT_TYPE_FOR_CATEGORY[category]
    return ptype


def spitogatos_category(category: Optional[str]) -> str:
    return _SPITOGATOS_CATEGORY.get(category or "", "residential")


def spitogatos_property_type(category: Optional[str], subtype) -> str:
    try:
        sub = int(subtype)
    except (TypeError, ValueError):
        sub = None
    ptype = _SPITOGATOS_SUBTYPES.get(category or "", {}).get(sub) if sub is not None else None
    return ptype or DEFAULT_TYPE_FOR_CATEGORY[spitogatos_category(category)]


# --- generic helpers ------------------------------------------------------------------

import html as _html
import re as _re

from ..i18n import L
from ..models import Listing, Location, Owner
from .defaults import apply_office_defaults
from .vocab import (
    PROPERTY_TYPES as _PT,
    clean_phone,
    floor_from_number,
    match_option,
    normalize_energy_class,
    normalize_floor,
)


def to_int(value) -> Optional[int]:
    """First integer in a value: 2 -> 2, "2 (Master: 1)" -> 2, "390.000 €" -> 390000."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    m = _re.match(r"^\D*?(\d{1,3}(?:[.\s]\d{3})+|\d+)", text)
    if not m:
        return None
    return int(_re.sub(r"[.\s]", "", m.group(1)))


def to_float(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = _re.search(r"\d+(?:[.,]\d+)?", str(value).replace(".", "") if _re.search(r"\d\.\d{3}", str(value)) else str(value))
    return float(m.group(0).replace(",", ".")) if m else None


def truthy(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "yes", "true", "ναι", "y")
    return bool(value)


def clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    t = _re.sub(r"<br\s*/?>", "\n", str(text), flags=_re.I)
    t = _re.sub(r"</p\s*>", "\n", t, flags=_re.I)
    t = _re.sub(r"<[^>]+>", "", t)
    t = _html.unescape(t).replace("\r", "")
    t = _re.sub(r"[ \t]+", " ", t)
    t = _re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


_GREEK_MONTHS = {
    "ΙΑΝΟΥΑΡΙΟΥ": 1, "ΦΕΒΡΟΥΑΡΙΟΥ": 2, "ΜΑΡΤΙΟΥ": 3, "ΑΠΡΙΛΙΟΥ": 4, "ΜΑΙΟΥ": 5, "ΙΟΥΝΙΟΥ": 6,
    "ΙΟΥΛΙΟΥ": 7, "ΑΥΓΟΥΣΤΟΥ": 8, "ΣΕΠΤΕΜΒΡΙΟΥ": 9, "ΟΚΤΩΒΡΙΟΥ": 10, "ΝΟΕΜΒΡΙΟΥ": 11, "ΔΕΚΕΜΒΡΙΟΥ": 12,
}


def parse_date(value) -> Optional[str]:
    """ISO date (YYYY-MM-DD) from '2026-04-27 11:25:33', '2026-10-09T14:34:17Z' or '9 Οκτωβρίου 2026'."""
    if not value or not isinstance(value, str):
        return None
    m = _re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})", value)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = _re.match(r"^\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", value)  # 05/12/2026
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = _re.match(r"^\s*(\d{1,2})\s+(\S+?)\.?,?\s+(\d{4})", value)
    month = _greek_month(m.group(2)) if m else None
    if month:
        return f"{m.group(3)}-{month:02d}-{int(m.group(1)):02d}"
    return None


def _greek_month(word: str) -> Optional[int]:
    """'Δεκεμβρίου', 'Δεκέμβριος' or 'Δεκ' → 12."""
    key = fold(word)
    if key in _GREEK_MONTHS:
        return _GREEK_MONTHS[key]
    if len(key) >= 3:
        hits = {n for name, n in _GREEK_MONTHS.items() if name.startswith(key) or name[:-2] == key[:-2]}
        if len(hits) == 1:
            return hits.pop()
    return None


def xe_context(ld: dict, detail: dict) -> Optional[str]:
    """The wider places of an xe.gr ad: "Περιφερειακή ενότητα Κεντρικού Τομέα Αθηνών", and the formatted
    address ("…, Αθήνα 115 26, Ελλάδα")."""
    address = ((ld.get("mainEntity") or {}).get("address") or {}) if isinstance(ld, dict) else {}
    parts = [address.get("addressRegion"), detail.get("show_formatted_address_for_default_locale")]
    return ", ".join(p for p in parts if isinstance(p, str) and p.strip()) or None


def spitogatos_context(levels: dict) -> Optional[str]:
    """The wider places of a spitogatos.gr ad: the names of its levels above the neighbourhood
    ("Αττική", "Αθήνα - Κέντρο")."""
    names = []
    for level in ("1", "2", "3"):
        item = levels.get(level) or levels.get(int(level)) or {}
        if isinstance(item, dict):
            names += [item.get("name"), (item.get("searchNames") or {}).get("parentName")]
    lvl4 = levels.get("4") or levels.get(4) or {}
    if isinstance(lvl4, dict):
        names.append((lvl4.get("searchNames") or {}).get("parentName"))
    return ", ".join(dict.fromkeys(n for n in names if isinstance(n, str) and n.strip())) or None


def split_area(text: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """'Χαλάνδρι (Άνω Πάτημα)' -> ('Χαλάνδρι', 'Άνω Πάτημα')."""
    if not text:
        return None, None
    m = _re.match(r"^\s*(.*?)\s*\((.*?)\)\s*$", text)
    if m:
        return m.group(1) or None, m.group(2) or None
    return text.strip() or None, None


_ZIP_RE = _re.compile(r"\b(\d{3})\s?(\d{2})\b")


def parse_address(text: Optional[str]) -> dict:
    """'Οδυσσέως 12, 152 38 Χαλάνδρι' / 'Οδυσσέως, 12' / 'Οδυσσέως, 12 152 38 Χαλάνδρι' -> street/no/zip."""
    out: dict = {}
    if not text:
        return out
    zip_m = _ZIP_RE.search(text)
    if zip_m:
        out["zipcode"] = zip_m.group(1) + zip_m.group(2)
    parts = [p.strip() for p in text.split(",")]
    first = parts[0]
    if first and not _re.match(r"^\d{3}\s?\d{2}", first):
        no = _re.search(r"\s(\d+[Α-Ωα-ωA-Za-z]?)$", first)
        if no:
            out["street_no"] = no.group(1)
            first = first[: no.start()].strip()
        elif len(parts) > 1:
            # The number can follow the comma, before the postcode: 'Χίου, 12' / 'Χίου, 12 152 33 Χαλάνδρι'.
            no = _re.match(r"(\d+[Α-Ωα-ωA-Za-z]?)(?=\s|$)", _ZIP_RE.sub("", parts[1]).strip())
            if no:
                out["street_no"] = no.group(1)
        out["street"] = first
    return out


HEATING_SYNONYMS = {
    "ΑΥΤΟΝΟΜ": "Αυτόνομη", "ΚΕΝΤΡΙΚ": "Κεντρική", "ΧΩΡΙΣ": "Xωρίς θέρμανση", "ΑΤΟΜΙΚ": "Ατομικός Λέβητας",
}
MEDIUM_SYNONYMS = {
    "ΠΕΤΡΕΛ": "Πετρέλαιο", "ΦΥΣΙΚ": "Φυσικό αέριο", "ΥΓΡΑΕΡ": "Υγραέριο", "ΗΛΕΚΤΡ": "Ηλεκτρικό Ρεύμα",
    "ΡΕΥΜΑ": "Ηλεκτρικό Ρεύμα", "ΚΛΙΜΑΤ": "Κλιματισμός", "ΣΟΜΠΑ": "Σόμπα", "ΘΕΡΜΟΣΥΣΣ": "Θερμοσυσσωρευτής",
    "ΑΝΤΛΙ": "Αντλία Θερμότητας", "PELLET": "Pellet", "ΥΠΕΡΥΘΡ": "Υπέρυθρες", "FAN": "Fan Coil",
    "ΞΥΛ": "Ξύλα", "ΤΗΛΕΘΕΡΜ": "Τηλεθέρμανση", "ΓΕΩΘΕΡΜ": "Γεωθερμική Ενέργεια",
}
CONDITION_SYNONYMS = {
    "ΠΛΗΡΩΣ ΑΝΑΚΑΙΝ": "Πλήρως Ανακαινισμένο", "ΜΕΡΙΚΩΣ ΑΝΑΚΑΙΝ": "Μερικώς Ανακαινισμένο",
    "ΧΡΗΖΕΙ": "Χρήζει Ανακαίνισης", "ΑΝΑΚΑΙΝΙΣΗΣ": "Χρήζει Ανακαίνισης", "ΑΝΑΚΑΙΝ": "Ανακαινισμένο",
    "ΝΕΟΔΜΗΤ": "Νεόδμητο", "ΚΑΙΝΟΥΡΓ": "Νεόδμητο", "ΥΠΟ ΚΑΤΑΣΚ": "Υπό Κατασκευή", "ΗΜΙΤΕΛ": "Ημιτελές",
    "ΕΤΟΙΜΟΠΑΡΑΔ": "Ετοιμοπαράδοτο", "ΠΟΛΥ ΚΑΛ": "Πολύ Καλή", "ΕΞΑΙΡΕΤ": "Εξαιρετική", "ΚΑΛ": "Καλή",
}
FRAMES_SYNONYMS = {"ΞΥΛ": "Ξύλινα", "ΑΛΟΥΜΙΝ": "Αλουμινίου", "ΣΥΝΘΕΤ": "Συνθετικά", "PVC": "Συνθετικά",
                   "ΘΕΡΜΟΔΙΑΚ": "Ενεργειακά Θερμοδιακοπής", "ΤΖΑΜΑΡ": "Τζαμαρία"}
FLOOR_MATERIALS = [("ΜΑΡΜΑΡ", "Μάρμαρο"), ("ΞΥΛ", "Ξύλο"), ("ΠΑΡΚΕ", "Ξύλο"), ("ΠΕΤΡ", "Πέτρα"), ("ΠΛΑΚΑΚ", "Πλακάκι"),
                   ("ΜΩΣΑΙΚ", "Μωσαϊκό"), ("LAMINATE", "Laminate"), ("ΒΙΟΜΗΧ", "Βιομηχανικό Δάπεδο"),
                   ("ΤΣΙΜΕΝΤ", "Τσιμεντοκονία"), ("ΜΟΚΕΤ", "Μοκέτα"), ("ΜΠΕΤΟΝ", "Μπετόν")]
VIEW_SYNONYMS = {"ΘΑΛΑΣ": "Θάλασσα", "ΒΟΥΝ": "Βουνό", "ΑΚΡΟΠΟΛ": "Ακρόπολη", "ΠΑΝΟΡΑΜ": "Πανοραμική",
                 "ΑΠΕΡΙΟΡ": "Απεριόριστη", "ΑΛΣΟΣ": "Άλσος", "ΠΑΡΚ": "Πάρκο", "ΠΛΑΤΕΙ": "Πλατεία",
                 "ΠΕΖΟΔΡ": "Πεζόδρομος", "ΟΡΙΖΟΝΤ": "Ανοιχτός Ορίζοντας", "ΠΟΛΗ": "Ανοιχτός Ορίζοντας"}
ORIENTATION_WORDS = {"ΒΟΡΕΙΟΑΝΑΤΟΛ": "Βορειοανατολικός", "ΒΟΡΕΙΟΔΥΤ": "Βορειοδυτικός", "ΝΟΤΙΟΑΝΑΤΟΛ": "Νοτιοανατολικός",
                     "ΝΟΤΙΟΔΥΤ": "Νοτιοδυτικός", "ΑΝΑΤΟΛΙΚΟΔΥΤ": "Ανατολικοδυτικός", "ΑΝΑΤΟΛ": "Ανατολικός",
                     "ΔΥΤΙΚ": "Δυτικός", "ΒΟΡΕΙ": "Βόρειος", "ΝΟΤΙ": "Νότιος", "ΜΕΣΗΜΒΡ": "Μεσημβρινός"}


def by_synonym(text: Optional[str], table: dict) -> Optional[str]:
    key = fold(text)
    if not key:
        return None
    for word, label in table.items():
        if word in key:
            return label
    return None


def flooring_from(text: Optional[str]) -> Optional[str]:
    key = fold(text)
    found: list[str] = []
    for word, label in FLOOR_MATERIALS:
        if word in key and label not in found:
            found.append(label)
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    for a in found:
        for b in found:
            combo = match_option("flooring", f"{a} & {b}")
            if combo:
                return combo
    return found[0]


def parking_label(kind: Optional[str], spots: Optional[int]) -> Optional[str]:
    k = fold(kind)
    if "ΠΙΛΟΤ" in k or "PILOT" in k:
        base = "Πιλοτή"
    elif any(w in k for w in ("ΚΛΕΙΣΤ", "ΥΠΟΓΕΙ", "ΓΚΑΡΑΖ", "GARAGE", "CLOSED", "INDOOR", "ENCLOSED",
                                "UNDERGROUND", "BASEMENT")):
        base = "Κλειστό"
    elif any(w in k for w in ("ΑΝΟΙΧΤ", "ΥΠΑΙΘΡ", "ΣΤΕΓΑΣΜ", "OPEN", "OUTDOOR", "COVERED", "UNCOVERED")):
        base = "Ανοιχτό"
    else:
        base = None
    if base is None:
        return None
    if spots:
        return match_option("parking", f"{base},{'3+' if spots >= 3 else spots}") or base
    return base


MISSING_SIZE = L("The ad has no area (τ.μ.), which the CRM requires.",
                 "Η αγγελία δεν έχει εμβαδόν (τ.μ.), που το CRM το απαιτεί.")


def _finish(listing: Listing) -> Listing:
    """Shared clean-up + validation warnings."""
    if listing.property_type in _PT:
        listing.property_type_label = _PT[listing.property_type][1]
    if listing.size_sqm is not None and listing.size_sqm <= 0:
        listing.size_sqm = None
    listing.features = {k: v for k, v in listing.features.items() if v}
    if not listing.title:
        listing.title = listing.summary()
    if not listing.size_sqm:
        listing.warnings.append(MISSING_SIZE)
    if not listing.price:
        listing.warnings.append(L("The ad has no price.", "Η αγγελία δεν έχει τιμή."))
    if not listing.owner.phone:
        listing.warnings.append(L("No owner phone number was published.", "Δεν δημοσιεύτηκε τηλέφωνο ιδιοκτήτη."))
    if not listing.images:
        listing.warnings.append(L("The ad has no photos.", "Η αγγελία δεν έχει φωτογραφίες."))
    return listing


# --- xe.gr ----------------------------------------------------------------------------

_XE_FEATURES = {
    "air_conditioner": "air_conditioning", "storage_space": "storage", "has_elevator": "elevator",
    "elevator": "elevator", "fireplace": "fireplace", "energy_fireplace": "fireplace", "solar_water_heater": "solar_heater",
    "garden": "garden", "balconies": "balcony", "pool": "pool", "secure_door": "secure_door", "alarm": "alarm",
    "pets_allowed": "pets_allowed", "painted": "painted", "playroom": "playroom", "tents": "awnings",
    "private_terrace": "private_terrace", "internal_staircase": "internal_stairs", "semi_open_space": "semi_outdoor",
    "barbecue": "bbq", "insect_screens": "insect_screens", "jacuzzi": "jacuzzi", "security_cameras": "security_cameras",
    "video_intercom": "video_intercom", "satellite_antenna": "satellite", "false_ceiling": "false_ceiling",
    "structured_wiring": "structured_wiring", "price_is_negotiable": "price_negotiable",
}


def _xe_image(url: str) -> str:
    """Thumbnail URL -> original upload ("...-source.jpg")."""
    return url.split("?")[0]


def _xe_images(*galleries) -> list[str]:
    out: list[str] = []
    for gallery in galleries:
        for img in gallery or []:
            url = None
            if isinstance(img, str):
                url = img
            elif isinstance(img, dict):
                for size in ("original", "large", "big", "medium", "small"):
                    v = img.get(size)
                    if isinstance(v, dict):
                        url = v.get("jpeg") or v.get("webp")
                    elif isinstance(v, str):
                        url = v
                    if url:
                        break
            if url and "placeholder" not in url:
                full = _xe_image(url)
                if full not in out:
                    out.append(full)
    return out


def normalize_xe(raw: dict, transaction: str = "sale", category: str = "residential") -> Listing:
    s = raw.get("summary") or {}
    d = raw.get("detail") or {}
    ld = raw.get("ld") or {}
    contact = raw.get("contact") or {}
    merged = {**s, **{k: v for k, v in d.items() if v not in (None, "", [])}}
    chars = {c.get("id"): c.get("value") for c in (d.get("characteristics_list") or []) if isinstance(c, dict)}

    tx = (merged.get("transaction_type") or "").upper()
    transaction = "rent" if tx in ("RENT", "LEASE") else ("sale" if tx == "SALE" else transaction)
    item_type = (merged.get("item_type") or "").lower()
    category = {"residence": "residential", "prof": "commercial", "land": "land"}.get(item_type, category)
    ptype = xe_property_type(merged.get("type"), merged.get("title"), category)

    area, subarea = split_area(merged.get("address"))
    sep = d.get("address_separated") or []
    if sep:
        area = sep[0] or area
        subarea = sep[1] if len(sep) > 1 else subarea

    phones = contact.get("phones") or []
    phone = next((p.get("number") for p in phones if p.get("primary")), None) or (phones[0].get("number") if phones else None)

    # Some owners publish the exact address ("Οδός 12, Χαλάνδρι 152 32, Ελλάδα").
    exact_address = d.get("show_formatted_address_for_default_locale")
    addr = parse_address(exact_address) if exact_address else {}

    levels = merged.get("levels") or []
    floor = normalize_floor(chars.get("unit_floor") or (levels[0] if levels else None))
    size = to_float(merged.get("size_with_square_meter")) or to_float(((ld.get("mainEntity") or {}).get("floorSize") or {}).get("value"))

    listing = Listing(
        uid=f"xe:{merged.get('id')}",
        source="xe",
        source_id=str(merged.get("id")),
        source_url=merged.get("url") or ld.get("url") or "",
        transaction=transaction,
        category=category,
        property_type=ptype,
        title=d.get("ad_meta_title") or merged.get("title") or "",
        description=clean_text(d.get("show_publication_text_html") or d.get("show_publication_text") or ld.get("description")),
        price=to_int(merged.get("price")),
        size_sqm=size,
        bedrooms=to_int(chars.get("bedrooms")) if chars.get("bedrooms") is not None else to_int(merged.get("bedrooms")),
        bathrooms=to_int(chars.get("bathrooms")) if chars.get("bathrooms") is not None else to_int(merged.get("bathrooms")),
        wc=to_int(chars.get("unit_wc")),
        floor=floor,
        levels=len(levels) if len(levels) > 1 else None,
        year_built=to_int(chars.get("construction_year")) or to_int(merged.get("construction_year")),
        renovation_year=to_int(chars.get("renovation_year")),
        energy_class=normalize_energy_class(chars.get("energy_class")),
        heating_type=by_synonym(chars.get("heating_autonomy"), HEATING_SYNONYMS),
        heating_medium=by_synonym(chars.get("main_heating_source"), MEDIUM_SYNONYMS),
        condition=by_synonym(chars.get("condition"), CONDITION_SYNONYMS),
        furnished=("Πλήρως" if chars.get("furnished") is True
                   else "Χωρίς Επίπλωση" if chars.get("furnished") is False else None),
        parking=parking_label(chars.get("parking_type"), to_int(chars.get("parking_spots"))),
        view=by_synonym(chars.get("view"), VIEW_SYNONYMS),
        orientation=by_synonym(chars.get("property_orientation"), ORIENTATION_WORDS),
        frames=by_synonym(chars.get("frames"), FRAMES_SYNONYMS),
        flooring=flooring_from(chars.get("floor_type")),
        plot_area=to_float(chars.get("land_size_sqm")),
        images=_xe_images(d.get("image_gallery"), s.get("image_gallery")),
        owner=Owner(phone=clean_phone(phone)),
        location=Location(
            area=area, subarea=subarea, address=exact_address or merged.get("address"),
            street=addr.get("street"), street_no=addr.get("street_no"), zipcode=addr.get("zipcode"),
            lat=merged.get("geo_lat"), lng=merged.get("geo_lng"), exact=not merged.get("geo_is_address_hidden", True),
            context=xe_context(ld, d),
        ),
        created_at=parse_date(d.get("creation_date")) or parse_date(ld.get("datePosted"))
        or parse_date(d.get("publication_start_date")),
        published_at=ld.get("datePosted") or d.get("publication_start_date"),
        raw=raw,
    )
    feats: dict[str, bool] = {}
    for key, feat in _XE_FEATURES.items():
        if chars.get(key) is True:
            feats[feat] = True
    orient = fold(chars.get("property_orientation"))
    feats["through"] = "ΔΙΑΜΠΕΡ" in orient
    feats["front_facing"] = "ΠΡΟΣΟΨ" in orient
    feats["corner"] = "ΓΩΝΙΑΚ" in orient
    feats["penthouse"] = "ΡΕΤΙΡΕ" in fold(chars.get("apartment_type"))
    feats["luxurious"] = "ΠΟΛΥΤΕΛ" in fold(chars.get("styles"))
    feats["double_glazing"] = "ΔΙΠΛ" in fold(chars.get("glass_type"))
    power = fold(chars.get("electric_power"))
    feats["night_power"] = "ΝΥΧΤΕΡ" in power
    feats["three_phase_power"] = "ΤΡΙΦΑΣ" in power
    feats["underfloor_heating"] = "ΕΝΔΟΔΑΠΕΔ" in fold(chars.get("heating_info_extra_characteristics"))
    suitable = fold(chars.get("suitable_for"))
    feats["commercial_use"] = any(w in suitable for w in ("ΓΡΑΦΕΙ", "ΙΑΤΡΕΙ", "ΕΠΑΓΓΕΛΜ"))
    feats["investment"] = "ΕΠΕΝΔΥ" in suitable
    feats["elevator"] = feats.get("elevator") or chars.get("has_elevator") is True
    listing.features = feats
    if listing.condition in ("Υπό Κατασκευή", "Ημιτελές"):
        listing.under_construction = True
    if listing.year_built and listing.year_built > 2100:
        listing.year_built = None
    if listing.parking:
        listing.features["parking"] = True
    return _finish(listing)


# --- spitogatos.gr --------------------------------------------------------------------

_SP_ENERGY = {1: "Α+", 2: "Α", 3: "Β+", 4: "Β", 5: "Γ", 6: "Δ", 7: "Ε", 8: "Ζ", 9: "Η", 10: "Εξαιρείται", 11: "ΠΕΑ υπό έκδοση"}
_SP_HEATING = {1: "Αυτόνομη", 2: "Κεντρική", 3: "Xωρίς θέρμανση", 4: "Ατομικός Λέβητας"}
_SP_MEDIUM = {1: "Πετρέλαιο", 2: "Φυσικό αέριο", 3: "Υγραέριο", 4: "Ηλεκτρικό Ρεύμα", 5: "Σόμπα", 6: "Θερμοσυσσωρευτής",
              7: "Pellet", 8: "Υπέρυθρες", 9: "Fan Coil", 10: "Ξύλα", 11: "Τηλεθέρμανση", 12: "Γεωθερμική Ενέργεια",
              13: "Αντλία Θερμότητας"}
_SP_FLOOR_LOW = {1: "Υπόγειο", 2: "Ημιυπόγειο", 3: "Ισόγειο", 4: "Ημιόροφος"}
_SP_FEATURES = {
    "elevator": "elevator", "internal_stairs": "internal_stairs", "fireplace": "fireplace",
    "heatingUnderFloor": "underfloor_heating", "AC": "air_conditioning", "storage": "storage", "playroom": "playroom",
    "petsAllowed": "pets_allowed", "secure_door": "secure_door", "alarm": "alarm", "structuredWiring": "structured_wiring",
    "furred_ceiling": "false_ceiling", "doubleGlass": "double_glazing", "pestNet": "insect_screens",
    "luxHome": "luxurious", "bright": "bright", "painted": "painted", "balcony": "balcony", "awning": "awnings",
    "garden": "garden", "pool": "pool", "corner": "corner", "penthouse": "penthouse", "solar_heater": "solar_heater",
    "nightPower": "night_power", "satelite": "satellite", "noAgentFee": "no_agent_fee",
    "negotiablePrice": "price_negotiable", "investment": "investment", "forCommercialUse": "commercial_use",
    "internet": "internet", "builtInBBQ": "bbq", "electricCarChargingFacilities": "ev_charger", "terrace": "private_terrace",
}


def spitogatos_floor(code) -> Optional[str]:
    n = to_int(code)
    if n is None:
        return None
    if n in _SP_FLOOR_LOW:
        return _SP_FLOOR_LOW[n]
    if n > 5:
        return floor_from_number(n - 5)
    return None


def normalize_spitogatos(raw: dict, transaction: str = "sale") -> Listing:
    from ..scrapers.spitogatos import listing_url

    s = raw.get("summary") or {}
    d = {**s, **{k: v for k, v in (raw.get("detail") or {}).items() if v is not None}}
    category = spitogatos_category(d.get("category"))
    ptype = spitogatos_property_type(d.get("category"), d.get("subtype"))
    transaction = "rent" if str(d.get("buy_or_rent")) == "1" else ("sale" if str(d.get("buy_or_rent")) == "0" else transaction)

    levels = d.get("geographiesByLevel") or {}
    lvl4 = levels.get("4") or levels.get(4) or {}
    lvl5 = levels.get("5") or levels.get(5) or {}
    area, subarea = lvl4.get("name"), lvl5.get("name")
    if not area:
        a, b = split_area(d.get("geography"))
        area, subarea = (b, a) if b else (a, None)  # "Πάτημα (Χαλάνδρι)" = district (city)
    addr = parse_address(d.get("streetAddress"))

    enquirer = d.get("enquirer") or {}
    first, last = (enquirer.get("firstName") or "").strip(), (enquirer.get("lastName") or "").strip()

    year = to_int(d.get("year_of_construction"))
    under_construction = bool(year and year > 2100)
    condition = None
    if under_construction:
        condition = "Υπό Κατασκευή"
    elif truthy(d.get("requiresRenovation")):
        condition = "Χρήζει Ανακαίνισης"
    elif truthy(d.get("renovated")):
        condition = "Ανακαινισμένο"
    elif truthy(d.get("newDevelopment")):
        condition = "Νεόδμητο"
    elif truthy(d.get("unfinished")):
        condition = "Ημιτελές"

    images = []
    for img in d.get("images") or []:
        url = img.get("xlarge") or img.get("large") or img.get("medium") if isinstance(img, dict) else img
        if url and url not in images:
            images.append(url)
    if not images:
        for image_id in d.get("imageIds") or []:
            images.append(f"https://m1.spitogatos.gr/{image_id}_1600x1200.jpg")

    closed, open_ = to_int(d.get("closedParkingSpots")), to_int(d.get("openParkingSpots"))
    parking = None
    if closed:
        parking = parking_label("Κλειστό", closed)
    elif open_:
        parking = parking_label("Ανοιχτό", open_)
    elif str(d.get("garage")).lower() in ("yes", "1", "true"):
        parking = "Κλειστό"

    furnished = None
    if truthy(d.get("furnished")):
        furnished = "Πλήρως"
    elif truthy(d.get("equipped")):
        furnished = "Ηλεκτρικές Συσκευές"
    elif str(d.get("furnished") or "").lower() == "no":
        furnished = "Χωρίς Επίπλωση"

    listing = Listing(
        uid=f"spitogatos:{d.get('id')}",
        source="spitogatos",
        source_id=str(d.get("id")),
        source_url=listing_url(d.get("id")),
        transaction=transaction,
        category=category,
        property_type=ptype,
        description=clean_text(d.get("description")),
        price=to_int(d.get("price") or d.get("priceEuro")),
        size_sqm=to_float(d.get("sq_meters")),
        bedrooms=to_int(d.get("rooms")),
        bathrooms=to_int(d.get("no_of_bathrooms")),
        wc=to_int(d.get("no_of_WC")) or None,
        kitchens=to_int(d.get("kitchens")) or None,
        living_rooms=to_int(d.get("livingRooms")) or None,
        floor=spitogatos_floor(d.get("floorNumber")),
        levels=to_int(d.get("levels")) if (to_int(d.get("levels")) or 0) > 1 else None,
        year_built=None if under_construction else year,
        renovation_year=to_int(d.get("renovationYear")),
        under_construction=under_construction,
        energy_class=_SP_ENERGY.get(to_int(d.get("energyClass"))),
        heating_type=_SP_HEATING.get(to_int(d.get("heatingController"))),
        heating_medium=_SP_MEDIUM.get(to_int(d.get("heatingMedium"))),
        condition=condition,
        furnished=furnished,
        parking=parking,
        orientation=by_synonym(d.get("orientation"), ORIENTATION_WORDS) if isinstance(d.get("orientation"), str) else None,
        balcony_area=to_float(d.get("balconyArea")) or None,
        plot_area=to_float(d.get("lotSize")) or None,
        storage_area=to_float(d.get("storageArea")) or None,
        monthly_fees=to_int(d.get("commonExpenses")) or None,
        images=images,
        owner=Owner(
            name=" ".join(x for x in (first, last) if x) or None,
            first_name=first or None,
            last_name=last or None,
            phone=clean_phone(enquirer.get("telephone")),
            email=(enquirer.get("email") or "").strip().lower() or None,
        ),
        location=Location(
            area=area, subarea=subarea, address=d.get("streetAddress"),
            street=addr.get("street"), street_no=addr.get("street_no"), zipcode=addr.get("zipcode"),
            lat=d.get("latitude"), lng=d.get("longitude"), exact=(d.get("geocodeType") == "exact"),
            context=spitogatos_context(levels),
        ),
        created_at=parse_date(d.get("uploaded")) or parse_date(d.get("firstPublishDate")),
        published_at=d.get("firstPublishDate") or d.get("uploaded"),
        updated_at=d.get("modified"),
        raw=raw,
    )
    listing.features = {feat: True for key, feat in _SP_FEATURES.items() if truthy(d.get(key))}
    if parking:
        listing.features["parking"] = True
    return _finish(listing)


def normalize(source: str, raw: dict, transaction: str = "sale", category: str = "residential") -> Listing:
    if source == "xe":
        listing = normalize_xe(raw, transaction, category)
    elif source == "spitogatos":
        listing = normalize_spitogatos(raw, transaction)
    else:
        raise ValueError(f"Unknown source {source}")
    apply_office_defaults(listing)
    return listing
