"""Second half of processing: match listings to CRM locations and find the same property again.

"The same property" (``same_property`` between two ads, ``same_as_crm`` against a CRM listing): same
sale/rent, same property type, size within 3 m², the same floor when both give one and the same area.
The price does not count: a property re-posted cheaper is still the same property.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from ..entry.crm import CRMClient
from ..ledger import Ledger
from ..i18n import L
from ..models import SOURCE_LABELS, Area, Listing
from .places import context_score, name_matches
from .update import crm_floor, plan_update
from .vocab import CRM_LISTING_TYPE, CRM_STATUS_DELETED, PROPERTY_TYPES, fold

log = logging.getLogger("autolisting.enrich")


class LocationResolver:
    """Finds the CRM location (region/county/city/district ids) for a listing."""

    def __init__(self, crm: CRMClient):
        self.crm = crm
        self._cache: dict[str, list[dict]] = {}

    def _search(self, term: str) -> list[dict]:
        key = fold(term)
        if key not in self._cache:
            try:
                self._cache[key] = self.crm.search_locations(term)
            except Exception as exc:  # noqa: BLE001
                log.warning("Location search failed for %s: %s", term, exc)
                self._cache[key] = []
        return self._cache[key]

    def resolve(self, listing: Listing) -> bool:
        """Set ``listing.crm``'s location. The neighbourhood inside its city first, then the city, then the
        neighbourhood as a city (central Athens: "Αθήνα - Κέντρο (Κολωνάκι)" is the CRM city Κολωνάκι); names
        may be one part of a combined name ("Αμπελόκηποι - Πεντάγωνο"). Places with the same name in different
        parts of Greece are told apart by the ad's wider places and the searched area's county. Without a
        match, the area the user searched in (with a warning)."""
        area_info = (listing.raw.get("summary") or {}).get("_area") or {}
        search_area = Area(**area_info) if area_info else None
        city = listing.location.area
        district = listing.location.subarea
        context = [c for c in (listing.location.context, listing.location.address) if c]

        def rank(loc: dict) -> tuple:
            score = context_score(context, f"{loc.get('Description') or ''} {loc.get('CountyDescription') or ''}",
                                  loc.get("DistrictDescription") or loc.get("CityDescription"))
            in_search = bool(search_area and search_area.county_id and loc.get("County") == search_area.county_id)
            return (-score, not in_search)

        def city_of(loc: dict) -> bool:
            if not city:
                return True
            if name_matches(city, loc.get("CityDescription")) or name_matches(loc.get("CityDescription"), city):
                return True
            return bool(search_area and search_area.city_id and loc.get("City") == search_area.city_id)

        match: Optional[dict] = None
        # 1) neighbourhood inside the city, e.g. "Άνω Πάτημα" in "Χαλάνδρι"
        if district:
            found = [loc for loc in self._search(district)
                     if loc.get("District") and name_matches(loc.get("DistrictDescription"), district) == 2 and city_of(loc)]
            match = min(found, key=rank) if found else None
        # 2) the city itself, also one part of a combined name ("Αμπελόκηποι - Πεντάγωνο")
        # 3) the neighbourhood as a city ("Αθήνα - Κέντρο (Κολωνάκι)")
        for term in self._city_terms(city) + self._city_terms(district):
            if match is not None:
                break
            found = [loc for loc in self._search(term)
                     if not loc.get("District") and loc.get("City") and name_matches(loc.get("CityDescription"), term) == 2]
            match = min(found, key=rank) if found else None
        if match is not None:
            self._apply(listing, match.get("ID"), match.get("Description"), match.get("Region"), match.get("County"),
                        match.get("City"), match.get("District"))
            return True
        # 4) fall back to the area the user searched in
        if search_area and search_area.region_id:
            self._apply(listing, search_area.crm_location_id, search_area.label, search_area.region_id,
                        search_area.county_id, search_area.city_id, search_area.district_id)
            listing.warnings.append(L(f"Placed in “{search_area.label}” (the exact neighbourhood was not found in the CRM).",
                                      f"Τοποθετήθηκε στο «{search_area.label}» (η ακριβής γειτονιά δεν βρέθηκε στο CRM)."))
            return True
        return False

    @staticmethod
    def _city_terms(name: Optional[str]) -> list[str]:
        """``name`` and, for a combined name ("Αμπελόκηποι - Πεντάγωνο"), each of its parts."""
        if not name:
            return []
        parts = [p.strip() for p in re.split(r"\s+-\s+|/", name) if p.strip()]
        return list(dict.fromkeys([name, *parts]))

    @staticmethod
    def _apply(listing: Listing, loc_id, label, region, county, city, district) -> None:
        listing.crm.location_id = loc_id
        listing.crm.location_label = label
        listing.crm.region_id = region
        listing.crm.county_id = county
        listing.crm.city_id = city
        listing.crm.district_id = district


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value) -> Optional[int]:
    number = _num(value)
    return int(number) if number is not None else None


def _deleted(item: dict) -> bool:
    return _int(item.get("Statusid")) == CRM_STATUS_DELETED


def _similar(a: Listing, size, price) -> bool:
    """The old rule (size within 3 m², price within 15%), only used when a CRM listing cannot be read."""
    size = _num(size)
    if not a.size_sqm or not size:
        return False
    if abs(a.size_sqm - size) > 3:
        return False
    price = _num(price)
    if a.price and price:
        return abs(a.price - price) <= max(a.price, price) * 0.15
    return True


# Property types an owner may file under either name on the two sites (spitogatos "Studio" is xe "Διαμέρισμα").
TYPE_FAMILIES = [
    {"apartment", "studio", "floor_apartment", "loft"},
    {"maisonette", "detached_house", "semi_detached", "villa"},
    {"building", "apartment_complex", "commercial_building"},
    {"office", "hall", "other_commercial"},
    {"warehouse", "industrial", "craft_space"},
    {"plot", "parcel", "other_land"},
]
_TYPE_BY_ID = {item_id: name for name, (item_id, _label, _category) in PROPERTY_TYPES.items()}
_TYPE_BY_LABEL = {(fold(label), category): name for name, (_id, label, category) in PROPERTY_TYPES.items()}
_CATEGORY_BY_ID = {1: "residential", 2: "commercial", 3: "land"}
# How far apart two map points of the same property can be: an ad's point may be the street, not the
# building, and a CRM listing without its exact point only has the public point (up to 200 m away).
NEAR_M = 400


def field(detail: dict, *keys: str):
    """The first of ``keys`` the CRM record has a value for (ListingDetailsFull says "Listingtypeid" and
    "Itemtypeid" where the form says "ListingTypeID" and "ItemTypeID")."""
    for key in keys:
        if detail.get(key) not in (None, ""):
            return detail.get(key)
    return None


def same_kind(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False
    return a == b or any(a in family and b in family for family in TYPE_FAMILIES)


def crm_property_type(detail: dict) -> Optional[str]:
    """The normalised property type of a CRM listing (full record or search row)."""
    item_type = _int(field(detail, "ItemTypeID", "Itemtypeid"))
    if item_type in _TYPE_BY_ID:
        return _TYPE_BY_ID[item_type]
    category = _CATEGORY_BY_ID.get(_int(field(detail, "Itemcategoryid", "ItemCategoryID")) or 0)
    label = fold(detail.get("ItemTypeDescription"))
    return _TYPE_BY_LABEL.get((label, category)) or next(
        (name for (lbl, _cat), name in _TYPE_BY_LABEL.items() if lbl == label), None)


def sizes_match(a, b) -> bool:
    """Sizes of the same property: within 3 m², or 4% for big ones (owners round differently on each site)."""
    a, b = _num(a), _num(b)
    return bool(a and b) and abs(a - b) <= max(3.0, 0.04 * max(a, b))


def distance_between(a_lat, a_lng, b_lat, b_lng) -> Optional[float]:
    from .mapping import distance_m

    points = [_num(v) for v in (a_lat, a_lng, b_lat, b_lng)]
    if any(v is None or v == 0 for v in points):
        return None
    return distance_m(*points)


def ad_distance(a: Listing, b: Listing) -> Optional[float]:
    """Metres between two ads' map points, when both are exact (a hidden address is only roughly placed)."""
    if not (a.location.exact and b.location.exact):
        return None
    return distance_between(a.location.lat, a.location.lng, b.location.lat, b.location.lng)


def crm_point(detail: dict) -> tuple:
    """A CRM listing's exact point, else its public point."""
    if _num(detail.get("Latitudereal")) and _num(detail.get("Longitudereal")):
        return detail.get("Latitudereal"), detail.get("Longitudereal")
    return detail.get("Latitude"), detail.get("Longitude")


def _same_place(city_a, district_a, city_b, district_b, distance: Optional[float]) -> bool:
    """Same CRM city; different neighbourhoods only when the map points say it is the same spot (the two
    sites often name the neighbourhood differently)."""
    if city_a and city_b and city_a != city_b:
        return False
    if district_a and district_b and district_a != district_b:
        return distance is not None and distance <= NEAR_M
    return True


def readable(detail: dict) -> bool:
    """The CRM record has what ``same_as_crm`` compares."""
    return (field(detail, "ListingTypeID", "Listingtypeid") is not None and crm_property_type(detail) is not None
            and detail.get("Size") is not None)


def same_property(a: Listing, b: Listing, same_owner: bool = False) -> bool:
    """Two ads of the same property (any price). ``same_owner``: both ads have the owner's phone (or e-mail),
    so the sizes may differ a little more (one site counts the balconies, the other rounds) and the two sites
    may name the neighbourhood differently inside the same city."""
    if a.transaction != b.transaction or not same_kind(a.property_type, b.property_type):
        return False
    if not sizes_match(a.size_sqm, b.size_sqm):
        size_a, size_b = _num(a.size_sqm), _num(b.size_sqm)
        if not (same_owner and size_a and size_b and abs(size_a - size_b) <= max(5.0, 0.08 * max(size_a, size_b))):
            return False
    if a.floor and b.floor and fold(a.floor) != fold(b.floor):
        return False
    distance = ad_distance(a, b)
    if distance is not None and distance > 2 * NEAR_M:
        return False
    if a.crm.city_id and b.crm.city_id:
        if same_owner:
            return a.crm.city_id == b.crm.city_id
        return _same_place(a.crm.city_id, a.crm.district_id, b.crm.city_id, b.crm.district_id, distance)
    if same_owner:
        return not (a.location.area and b.location.area and fold(a.location.area) != fold(b.location.area))
    if a.location.area and b.location.area and fold(a.location.area) != fold(b.location.area):
        return False
    if a.location.subarea and b.location.subarea and fold(a.location.subarea) != fold(b.location.subarea):
        return distance is not None and distance <= NEAR_M
    return True


def same_as_crm(listing: Listing, detail: dict) -> bool:
    """The ad is the property of this CRM listing (a ``ListingDetailsFull`` record or a ``SearchRequest``
    row), any price."""
    if _int(field(detail, "ListingTypeID", "Listingtypeid")) != CRM_LISTING_TYPE[listing.transaction]:
        return False
    if not same_kind(crm_property_type(detail), listing.property_type):
        return False
    if not sizes_match(detail.get("Size"), listing.size_sqm):
        return False
    floor = crm_floor(detail)
    if floor and listing.floor and fold(floor) != fold(listing.floor):
        return False
    distance = distance_between(listing.location.lat, listing.location.lng, *crm_point(detail)) if listing.location.exact else None
    if distance is not None and distance > 2 * NEAR_M:
        return False
    city = _int(field(detail, "CityID", "ListingCityID"))
    district = _int(field(detail, "DistrictID", "ListingDistrictID"))
    return _same_place(city, district, listing.crm.city_id, listing.crm.district_id, distance)


def owner_keys(listing: Listing) -> list[str]:
    """What the owner's CRM contact can be found by: the phone, then the e-mail."""
    return [k for k in (listing.owner.phone, (listing.owner.email or "").strip().lower()) if k]


class DuplicateChecker:
    """Finds the CRM listing of the same property: the same ad added before (ledger), the owner's own
    listing of it (their contact found by phone), or a listing of it in the same place (the CRM's own
    listing search: same sale/rent, type, size and place, plus the owner's phone or the same map point;
    this also finds listings entered by hand under another contact, and the other site's ad added in an
    earlier run). A newer ad with something new (price, details, link, photos) becomes an update of that
    listing; with nothing new it is skipped."""

    def __init__(self, crm: CRMClient, ledger: Ledger, max_photos: Optional[int] = None):
        self.crm = crm
        self.ledger = ledger
        self.max_photos = max_photos
        self._customers: dict[str, list[dict]] = {}
        self._details: dict[str, dict] = {}
        self._rows: dict[str, list[dict]] = {}

    def customers_for(self, phone: str) -> list[dict]:
        if phone not in self._customers:
            try:
                self._customers[phone] = self.crm.find_customers(phone)
            except Exception as exc:  # noqa: BLE001
                log.warning("Customer lookup failed: %s", exc)
                self._customers[phone] = []
        return self._customers[phone]

    def link_owner(self, listing: Listing) -> list[dict]:
        """Finds the owner's contact by phone (then by e-mail: the CRM refuses a second contact with the
        same e-mail too), so it is linked to the listing (never modified) instead of being created twice.
        Returns every contact found."""
        customers = []
        for key in owner_keys(listing):
            customers = self.customers_for(key)
            if customers:
                break
        if customers:
            customer = customers[0]
            listing.crm.existing_customer_id = customer.get("Customerid")
            listing.crm.existing_customer_name = " ".join(
                x for x in [customer.get("Lastname"), customer.get("Firstname")] if x
            ) or None
        return customers

    def listing_detail(self, code: str) -> dict:
        """The CRM listing with this code (raises when it cannot be read)."""
        if code not in self._details:
            self._details[code] = self.crm.get_listing(code) or {}
        return self._details[code]

    def check(self, listing: Listing) -> None:
        customers = self.link_owner(listing)
        done = self.ledger.active_submission(listing.uid)
        target = self._ledger_target(listing, done) if done else None
        if target is None and done and listing.status == "duplicate":
            return  # added before, and the CRM could not be read: never add it twice
        if target is None:
            target = self._owner_target(listing, customers)
        if target is None and listing.status == "found":
            target = self._area_target(listing)
        if target:
            self._plan(listing, target)

    def _ledger_target(self, listing: Listing, done: dict) -> Optional[dict]:
        """The CRM listing made (or updated) from this very ad in an earlier run."""
        code = str(done.get("crm_listing_code") or "")
        try:
            detail = self.listing_detail(code) if code else {}
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not read CRM listing %s: %s", code, exc)
            listing.status = "duplicate"
            listing.selected = False
            listing.crm.listing_id, listing.crm.listing_code = done.get("crm_listing_id"), code
            listing.status_reason = L(f"Already added to the CRM (code {code}).",
                                      f"Έχει ήδη καταχωρηθεί στο CRM (κωδικός {code}).")
            return None
        if detail and _int(detail.get("ID")) == _int(done.get("crm_listing_id")) and not _deleted(detail):
            return detail
        log.info("CRM listing %s (from %s) is gone; the ad can be added again", code, listing.uid)
        return None

    def _owner_target(self, listing: Listing, customers: list[dict]) -> Optional[dict]:
        """The owner's CRM listing of this property, if any."""
        sale = listing.transaction == "sale"
        for cust in customers[:3]:
            try:
                items = self.crm.customer_listings(int(cust["Customerid"]))
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not read listings of customer %s: %s", cust.get("Customerid"), exc)
                continue
            for item in items or []:
                if _deleted(item):
                    continue
                kind = fold(item.get("ListingTypeDescription"))
                if kind and kind != fold("Πώληση" if sale else "Ενοικίαση"):
                    continue
                size = _num(item.get("Size"))
                if size and listing.size_sqm and abs(size - listing.size_sqm) > 3:
                    continue
                code = str(item.get("ListingCode") or item.get("Code") or "")
                try:
                    detail = self.listing_detail(code) if code else {}
                except Exception as exc:  # noqa: BLE001
                    log.warning("Could not read CRM listing %s: %s", code, exc)
                    detail = {}
                if detail and readable(detail):
                    if same_as_crm(listing, detail):
                        return detail
                elif _similar(listing, item.get("Size"), item.get("CurrentPrice") or item.get("Price")):
                    # Cannot be read or compared, so it cannot be updated: skip the ad as before, never add it twice.
                    ref = code or item.get("ID")
                    listing.status = "duplicate"
                    listing.selected = False
                    listing.status_reason = L(
                        f"The owner is already in the CRM with a similar property (code {ref}).",
                        f"Ο ιδιοκτήτης υπάρχει ήδη στο CRM με παρόμοιο ακίνητο (κωδικός {ref}).")
                    return None
        return None

    def _area_target(self, listing: Listing) -> Optional[dict]:
        """A CRM listing of this property found with the CRM's listing search (same city, sale/rent and
        size), when it is surely the same: the owner's phone, or the same map point (exact points close
        together, or any points close with the same floor or price within 10%)."""
        if not listing.crm.city_id or not listing.size_sqm:
            return None
        rows = self._search_rows(listing)
        for row in rows:
            if _deleted(row) or not same_as_crm(listing, row):
                continue
            if not self._surely_same(listing, row):
                continue
            code = str(row.get("ListingCode") or "")
            try:
                detail = self.listing_detail(code) if code else {}
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not read CRM listing %s: %s", code, exc)
                continue
            if detail and readable(detail) and not _deleted(detail) and same_as_crm(listing, detail):
                log.info("%s is the property of CRM listing %s (found by place)", listing.uid, code)
                return detail
        return None

    def _search_rows(self, listing: Listing) -> list[dict]:
        size = float(listing.size_sqm or 0)
        margin = max(3.0, 0.04 * size)
        query = {
            "ListingTypeID": CRM_LISTING_TYPE[listing.transaction],
            "RegionID": listing.crm.region_id, "CountyID": listing.crm.county_id, "CityID": listing.crm.city_id,
            "SizeFrom": max(1, int(size - margin)), "SizeTo": int(size + margin + 1),
        }
        key = repr(sorted(query.items()))
        if key not in self._rows:
            try:
                self._rows[key] = self.crm.search_listings(query, limit=100)
            except Exception as exc:  # noqa: BLE001
                log.warning("CRM listing search failed: %s", exc)
                self._rows[key] = []
        return self._rows[key]

    @staticmethod
    def _surely_same(listing: Listing, row: dict) -> bool:
        phones = {re.sub(r"\D", "", str(row.get(k) or ""))[-10:] for k in ("CustMobile", "CustPhone", "CustPhones")}
        if listing.owner.phone and listing.owner.phone[-10:] in phones:
            return True
        distance = distance_between(listing.location.lat, listing.location.lng, *crm_point(row))
        if distance is None:
            return False
        exact_both = listing.location.exact and _num(row.get("Latitudereal"))
        if exact_both and distance <= 60:
            return True
        floor = crm_floor(row)
        same_floor = bool(floor and listing.floor and fold(floor) == fold(listing.floor))
        price = _num(row.get("CurrentPrice"))
        close_price = bool(price and listing.price and abs(price - listing.price) <= 0.10 * max(price, listing.price))
        return distance <= (150 if exact_both else NEAR_M) and (same_floor or close_price)

    def _plan(self, listing: Listing, detail: dict) -> None:
        code, listing_id = str(detail.get("ListingCode") or ""), _int(detail.get("ID"))
        try:
            photo_count: Optional[int] = len(self.crm.listing_photos(listing_id))
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not count the photos of CRM listing %s: %s", code, exc)
            photo_count = None
        plan = plan_update(detail, listing, photo_count, max_photos=self.max_photos)
        listing.crm.url = self.crm.listing_url(code)
        if plan.lost_links:
            listing.warnings.append(L(
                f"CRM listing {code} has no single owner assignment (Στοιχεία Ανάθεσης) to hold the ad's link, so the link is not added.",
                f"Το ακίνητο {code} δεν έχει μία ανάθεση ιδιοκτήτη (Στοιχεία Ανάθεσης) για τον σύνδεσμο της αγγελίας, οπότε ο σύνδεσμος δεν προστίθεται."))
        if plan.empty:
            listing.status = "duplicate"
            listing.selected = False
            listing.crm.listing_id, listing.crm.listing_code = listing_id, code
            listing.status_reason = L(f"Already in the CRM (code {code}), with nothing new.",
                                      f"Υπάρχει ήδη στο CRM (κωδικός {code}), χωρίς κάτι νέο.")
            return
        listing.crm.existing_listing_id, listing.crm.existing_listing_code = listing_id, code
        summary = plan.summary()
        listing.status_reason = L(f"Already in the CRM as {code}: adding it updates that listing ({summary['en']}).",
                                  f"Υπάρχει ήδη στο CRM ως {code}: η καταχώρηση ενημερώνει εκείνο το ακίνητο ({summary['el']}).")


# Fields a merged twin can fill on the ad that is kept.
_MERGE_FIELDS = ("bedrooms", "bathrooms", "wc", "kitchens", "living_rooms", "floor", "levels", "year_built",
                 "renovation_year", "energy_class", "heating_type", "heating_medium", "condition", "furnished",
                 "parking", "view", "orientation", "frames", "flooring", "balcony_area", "garden_area", "plot_area",
                 "storage_area", "monthly_fees", "description", "created_at")


def merge_into(kept: Listing, twin: Listing) -> None:
    """Add what ``twin`` (the same property's other ad) has and ``kept`` lacks: its link and creation date (for
    the remarks), empty fields, the longer description, amenities, photos (duplicates are dropped at upload)
    and contact details."""
    dates = {twin.source_url: twin.created_at, **twin.other_dates}
    for url in [twin.source_url, *twin.other_urls]:
        if url and url != kept.source_url and url not in kept.other_urls:
            kept.other_urls.append(url)
        if url and dates.get(url) and url != kept.source_url:
            kept.other_dates.setdefault(url, dates[url])
    guessed = set(kept.raw.get("office_defaults") or [])  # office defaults give way to the ad's own values
    for name in _MERGE_FIELDS:
        mine, theirs = getattr(kept, name), getattr(twin, name)
        if theirs not in (None, "", 0) and (mine in (None, "", 0) or f"{name}={mine}" in guessed):
            setattr(kept, name, theirs)
    if len(twin.description or "") > len(kept.description or ""):
        kept.description = twin.description  # one text in the remarks: the one that says more
    for name, on in twin.features.items():
        if on:
            kept.features[name] = True
    kept.images += [url for url in twin.images if url not in kept.images]
    loc, other = kept.location, twin.location
    for name in ("street", "street_no", "zipcode"):
        if not getattr(loc, name) and getattr(other, name):
            setattr(loc, name, getattr(other, name))
    if (loc.lat is None or not loc.exact) and other.lat is not None and (other.exact or loc.lat is None):
        loc.lat, loc.lng, loc.exact = other.lat, other.lng, other.exact
    kept.owner.name = kept.owner.name or twin.owner.name
    kept.owner.first_name = kept.owner.first_name or twin.owner.first_name
    kept.owner.last_name = kept.owner.last_name or twin.owner.last_name
    kept.owner.email = kept.owner.email or twin.owner.email
    kept.owner.phone = kept.owner.phone or twin.owner.phone
    if not kept.crm.existing_customer_id and twin.crm.existing_customer_id:
        kept.crm.existing_customer_id, kept.crm.existing_customer_name = twin.crm.existing_customer_id, twin.crm.existing_customer_name
    if twin.crm.existing_listing_id and not kept.crm.existing_listing_id:
        kept.crm.existing_listing_id, kept.crm.existing_listing_code = twin.crm.existing_listing_id, twin.crm.existing_listing_code
        kept.crm.url = twin.crm.url
        kept.status_reason = twin.status_reason


def mark_cross_site_duplicates(listings: list[Listing]) -> None:
    """The same private seller often posts the same property on both sites: keep the richer ad and
    merge the other one into it (its link and date go into the remarks, its extra details fill the gaps),
    so the property becomes one CRM listing. Ads of the same owner (phone or e-mail) are compared, and ads
    where one site hides the phone when the property, price and spot agree too (``_twins``). Two ads on
    the same site are only merged when both update the same CRM listing; otherwise they are the owner's
    different properties."""
    group = [l for l in listings if l.status == "found"]
    group.sort(key=lambda l: (len(l.images), len(l.description), len(l.features)), reverse=True)
    kept: list[Listing] = []
    for candidate in group:
        twin = next((k for k in kept if _twins(k, candidate)), None)
        if twin:
            candidate.status = "duplicate"
            candidate.selected = False
            site = SOURCE_LABELS.get(twin.source, twin.source)
            candidate.status_reason = L(
                f"Same property as the {site} ad: its link and extra details are added to that one.",
                f"Ίδιο ακίνητο με την αγγελία του {site}: ο σύνδεσμος και τα επιπλέον στοιχεία της προστίθενται σε εκείνη.")
            merge_into(twin, candidate)
            log.info("%s is the same property as %s: merged into it", candidate.uid, twin.uid)
        else:
            kept.append(candidate)


def _phone(listing: Listing) -> str:
    return (listing.owner.phone or "")[-10:]


def _twins(a: Listing, b: Listing) -> bool:
    target_a, target_b = a.crm.existing_listing_id, b.crm.existing_listing_id
    if target_a and target_b and target_a != target_b:
        return False  # two different CRM listings
    if target_a and target_a == target_b:
        return same_property(a, b)
    if a.source == b.source:
        return False
    email_a, email_b = (a.owner.email or "").strip().lower(), (b.owner.email or "").strip().lower()
    if _phone(a) and _phone(b):
        return _phone(a) == _phone(b) and same_property(a, b, same_owner=True)
    if email_a and email_a == email_b:
        return same_property(a, b, same_owner=True)
    # One site hides the owner's phone (xe.gr does for some ads): the same property only when the price and
    # the spot or the layout agree too.
    return same_property(a, b) and _alike(a, b)


def _alike(a: Listing, b: Listing) -> bool:
    """Two ads of the same kind and size (``same_property``) that also agree on what an owner keeps the same:
    the price within 10% and the same spot on the map, or the same floor and bedrooms."""
    if not (a.price and b.price) or abs(a.price - b.price) > 0.10 * max(a.price, b.price):
        return False
    distance = ad_distance(a, b)
    if distance is not None and distance <= 150:
        return True
    floors = bool(a.floor and b.floor)  # same_property already refused different floors
    rooms = a.bedrooms is not None and a.bedrooms == b.bedrooms
    return floors and rooms
