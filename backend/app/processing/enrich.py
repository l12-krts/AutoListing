"""Second half of processing: match listings to CRM locations and find duplicates."""

from __future__ import annotations

import logging
from typing import Optional

from ..entry.crm import CRMClient
from ..ledger import Ledger
from ..i18n import L
from ..models import SOURCE_LABELS, Area, Listing
from .vocab import fold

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


def _similar(a: Listing, size, price) -> bool:
    size = _num(size)
    if not a.size_sqm or not size:
        return False
    if abs(a.size_sqm - size) > 3:
        return False
    price = _num(price)
    if a.price and price:
        return abs(a.price - price) <= max(a.price, price) * 0.15
    return True


class DuplicateChecker:
    def __init__(self, crm: CRMClient, ledger: Ledger):
        self.crm = crm
        self.ledger = ledger
        self._customers: dict[str, list[dict]] = {}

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

    def check(self, listing: Listing) -> None:
        """Sets listing.status = "duplicate" (with a reason) when it should not be added again."""
        done = self.ledger.active_submission(listing.uid)
        if done:
            listing.status = "duplicate"
            listing.selected = False
            listing.crm.listing_id = done.get("crm_listing_id")
            listing.crm.listing_code = done.get("crm_listing_code")
            code = done.get("crm_listing_code")
            listing.status_reason = L(f"Already added to the CRM (code {code}).",
                                      f"Έχει ήδη καταχωρηθεί στο CRM (κωδικός {code}).")
            return
        customers = self.link_owner(listing)
        for cust in customers[:3]:
            try:
                existing = self.crm.customer_listings(int(cust["Customerid"]))
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not read listings of customer %s: %s", cust.get("Customerid"), exc)
                continue
            for item in existing or []:
                kind = fold(item.get("ListingTypeDescription"))
                if kind and kind != fold("Πώληση" if listing.transaction == "sale" else "Ενοικίαση"):
                    continue
                if _similar(listing, item.get("Size"), item.get("CurrentPrice") or item.get("Price")):
                    listing.status = "duplicate"
                    listing.selected = False
                    code = item.get("ListingCode") or item.get("Code") or item.get("ID")
                    listing.status_reason = L(
                        f"The owner is already in the CRM with a similar property (code {code}).",
                        f"Ο ιδιοκτήτης υπάρχει ήδη στο CRM με παρόμοιο ακίνητο (κωδικός {code}).")
                    return


def mark_cross_site_duplicates(listings: list[Listing]) -> None:
    """The same private seller often posts on both sites: keep the richer ad."""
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
            twin = next((k for k in kept if k.source != candidate.source and _similar(k, candidate.size_sqm, candidate.price)), None)
            if twin:
                candidate.status = "duplicate"
                candidate.selected = False
                site = SOURCE_LABELS.get(twin.source, twin.source)
                candidate.status_reason = L(f"Same property as the {site} ad, which has more details.",
                                            f"Ίδιο ακίνητο με την αγγελία του {site}, που έχει περισσότερα στοιχεία.")
                # Keep any contact detail the richer ad is missing.
                twin.owner.name = twin.owner.name or candidate.owner.name
                twin.owner.first_name = twin.owner.first_name or candidate.owner.first_name
                twin.owner.last_name = twin.owner.last_name or candidate.owner.last_name
                twin.owner.email = twin.owner.email or candidate.owner.email
            else:
                kept.append(candidate)
