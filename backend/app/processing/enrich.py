"""Second half of processing: match listings to CRM locations and find the same property again.

"The same property" (``same_property`` between two ads, ``same_as_crm`` against a CRM listing): same
sale/rent, same property type, size within 3 m², the same floor when both give one and the same area.
The price does not count: a property re-posted cheaper is still the same property.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..entry.crm import CRMClient
from ..ledger import Ledger
from ..i18n import L
from ..models import SOURCE_LABELS, Area, Listing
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
        area_info = (listing.raw.get("summary") or {}).get("_area") or {}
        search_area = Area(**area_info) if area_info else None
        city = listing.location.area
        district = listing.location.subarea

        match: Optional[dict] = None
        # 1) neighbourhood inside the city, e.g. "Άνω Πάτημα" in "Χαλάνδρι"
        if district:
            for loc in self._search(district):
                if loc.get("District") and fold(loc.get("DistrictDescription")) == fold(district):
                    if not city or fold(loc.get("CityDescription")) == fold(city) or (
                        search_area and loc.get("City") == search_area.city_id
                    ):
                        match = loc
                        break
        # 2) the city itself
        if match is None and city:
            candidates = [loc for loc in self._search(city)
                          if not loc.get("District") and fold(loc.get("CityDescription")) == fold(city)]
            if search_area and search_area.county_id:
                candidates.sort(key=lambda loc: loc.get("County") != search_area.county_id)
            match = candidates[0] if candidates else None
        if match is not None:
            self._apply(listing, match.get("ID"), match.get("Description"), match.get("Region"), match.get("County"),
                        match.get("City"), match.get("District"))
            return True
        # 3) fall back to the area the user searched in
        if search_area and search_area.region_id:
            self._apply(listing, search_area.crm_location_id, search_area.label, search_area.region_id,
                        search_area.county_id, search_area.city_id, search_area.district_id)
            listing.warnings.append(L(f"Placed in “{search_area.label}” (the exact neighbourhood was not found in the CRM).",
                                      f"Τοποθετήθηκε στο «{search_area.label}» (η ακριβής γειτονιά δεν βρέθηκε στο CRM)."))
            return True
        return False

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


def same_property(a: Listing, b: Listing) -> bool:
    """Two ads of the same property (any price)."""
    if a.transaction != b.transaction or a.property_type != b.property_type:
        return False
    if not a.size_sqm or not b.size_sqm or abs(a.size_sqm - b.size_sqm) > 3:
        return False
    if a.floor and b.floor and fold(a.floor) != fold(b.floor):
        return False
    if a.crm.city_id and b.crm.city_id:
        if a.crm.city_id != b.crm.city_id:
            return False
        return not (a.crm.district_id and b.crm.district_id and a.crm.district_id != b.crm.district_id)
    if a.location.area and b.location.area and fold(a.location.area) != fold(b.location.area):
        return False
    return not (a.location.subarea and b.location.subarea and fold(a.location.subarea) != fold(b.location.subarea))


def same_as_crm(listing: Listing, detail: dict) -> bool:
    """The ad is the property of this CRM listing (``ListingDetailsFull``), any price."""
    if _int(detail.get("ListingTypeID")) != CRM_LISTING_TYPE[listing.transaction]:
        return False
    if _int(detail.get("ItemTypeID")) != PROPERTY_TYPES[listing.property_type][0]:
        return False
    size = _num(detail.get("Size"))
    if not size or not listing.size_sqm or abs(size - listing.size_sqm) > 3:
        return False
    floor = crm_floor(detail)
    if floor and listing.floor and fold(floor) != fold(listing.floor):
        return False
    city, district = _int(detail.get("CityID")), _int(detail.get("DistrictID"))
    if city and listing.crm.city_id and city != listing.crm.city_id:
        return False
    return not (district and listing.crm.district_id and district != listing.crm.district_id)


class DuplicateChecker:
    """Finds the CRM listing of the same property: the same ad added before (ledger), or the owner's
    own listing of it (any CRM listing, also one entered by hand). A newer ad with something new
    (price, details, link, photos) becomes an update of that listing; with nothing new it is skipped."""

    def __init__(self, crm: CRMClient, ledger: Ledger):
        self.crm = crm
        self.ledger = ledger
        self._customers: dict[str, list[dict]] = {}
        self._details: dict[str, dict] = {}

    def customers_for(self, phone: str) -> list[dict]:
        if phone not in self._customers:
            try:
                self._customers[phone] = self.crm.find_customers(phone)
            except Exception as exc:  # noqa: BLE001
                log.warning("Customer lookup failed: %s", exc)
                self._customers[phone] = []
        return self._customers[phone]

    def link_owner(self, listing: Listing) -> list[dict]:
        """Finds the owner's contact by phone, so it is linked to the listing (never modified)
        instead of being created twice. Returns every contact with that phone."""
        phone = listing.owner.phone
        if not phone:
            return []
        customers = self.customers_for(phone)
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
                if detail and {"ListingTypeID", "ItemTypeID", "Size"} <= detail.keys():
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

    def _plan(self, listing: Listing, detail: dict) -> None:
        code, listing_id = str(detail.get("ListingCode") or ""), _int(detail.get("ID"))
        try:
            photo_count: Optional[int] = len(self.crm.listing_photos(listing_id))
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not count the photos of CRM listing %s: %s", code, exc)
            photo_count = None
        plan = plan_update(detail, listing, photo_count)
        listing.crm.url = self.crm.listing_url(code)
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
    """Add what ``twin`` (the same property's other ad) has and ``kept`` lacks: its link (for the remarks),
    empty fields, amenities, photos (duplicates are dropped at upload) and contact details."""
    for url in [twin.source_url, *twin.other_urls]:
        if url and url != kept.source_url and url not in kept.other_urls:
            kept.other_urls.append(url)
    guessed = set(kept.raw.get("office_defaults") or [])  # office defaults give way to the ad's own values
    for name in _MERGE_FIELDS:
        mine, theirs = getattr(kept, name), getattr(twin, name)
        if theirs not in (None, "", 0) and (mine in (None, "", 0) or f"{name}={mine}" in guessed):
            setattr(kept, name, theirs)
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
    if twin.crm.existing_listing_id and not kept.crm.existing_listing_id:
        kept.crm.existing_listing_id, kept.crm.existing_listing_code = twin.crm.existing_listing_id, twin.crm.existing_listing_code
        kept.crm.url = twin.crm.url
        kept.status_reason = twin.status_reason


def mark_cross_site_duplicates(listings: list[Listing]) -> None:
    """The same private seller often posts the same property on both sites: keep the richer ad and
    merge the other one into it (its link goes into the remarks, its extra details fill the gaps).
    Two ads on the same site are only merged when both update the same CRM listing; otherwise they
    are the owner's different properties."""
    by_phone: dict[str, list[Listing]] = {}
    for listing in listings:
        if listing.owner.phone and listing.status == "found":
            by_phone.setdefault(listing.owner.phone, []).append(listing)
    for group in by_phone.values():
        if len(group) < 2:
            continue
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
            else:
                kept.append(candidate)


def _twins(a: Listing, b: Listing) -> bool:
    target_a, target_b = a.crm.existing_listing_id, b.crm.existing_listing_id
    if target_a and target_b and target_a != target_b:
        return False  # two different CRM listings
    if a.source == b.source and not (target_a and target_a == target_b):
        return False
    return same_property(a, b)
