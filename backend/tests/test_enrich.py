from app.i18n import en
from app.ledger import Ledger
from app.models import Area
from app.processing.enrich import DuplicateChecker, LocationResolver, mark_cross_site_duplicates
from app.processing.normalize import normalize

from .fakes import FakeCRM

CHALANDRI = Area(label="Χαλάνδρι", name="Χαλάνδρι", city="Χαλάνδρι", crm_location_id=246, region_id=2, county_id=11, city_id=1107)


def _listing(raw, source="xe"):
    raw = dict(raw)
    raw["summary"] = {**raw["summary"], "_area": CHALANDRI.model_dump()}
    return normalize(source, raw)


def test_location_resolves_neighbourhood(xe_raw):
    listing = _listing(xe_raw[0])  # Χαλάνδρι (Αγία Άννα)
    assert LocationResolver(FakeCRM()).resolve(listing)
    assert listing.crm.district_id == 82 and listing.crm.city_id == 1107


def test_location_falls_back_to_search_area(xe_raw):
    listing = _listing(xe_raw[0])
    listing.location.area, listing.location.subarea = "Athina", "Κάπου"
    assert LocationResolver(FakeCRM()).resolve(listing)
    assert listing.crm.city_id == 1107 and listing.crm.district_id is None
    assert any("Placed in" in en(w) for w in listing.warnings)


def test_duplicate_when_owner_already_has_similar_listing(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])  # 78 m², 405.000 €
    crm = FakeCRM(
        customers={"6900000000": [{"Customerid": 77, "Lastname": "ΠΑΠΑΣ", "Firstname": "ΝΙΚΟΣ"}]},
        customer_listings={77: [{"ID": 1, "ListingCode": "24000", "Size": 79, "CurrentPrice": 400000,
                                 "ListingTypeDescription": "Πώληση"}]},
    )
    DuplicateChecker(crm, Ledger(tmp_path / "l.db")).check(listing)
    assert listing.status == "duplicate" and "24000" in en(listing.status_reason)
    assert listing.crm.existing_customer_id == 77


def test_existing_owner_with_different_property_is_not_duplicate(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    crm = FakeCRM(
        customers={"6900000000": [{"Customerid": 77, "Lastname": "ΠΑΠΑΣ"}]},
        customer_listings={77: [
            {"ID": 1, "ListingCode": "24000", "Size": 150, "CurrentPrice": 900000, "ListingTypeDescription": "Πώληση"},
            {"ID": 2, "ListingCode": "24001", "Size": 78, "CurrentPrice": 900, "ListingTypeDescription": "Ενοικίαση"},
        ]},
    )
    DuplicateChecker(crm, Ledger(tmp_path / "l.db")).check(listing)
    assert listing.status == "found"
    assert listing.crm.existing_customer_id == 77  # will be linked, never modified


def test_already_submitted_is_duplicate(tmp_path, xe_raw):
    ledger = Ledger(tmp_path / "l.db")
    listing = _listing(xe_raw[0])
    row = ledger.start(uid=listing.uid, source="xe", source_url="u", summary="s", owner="o", job_id="j", test_run=False)
    ledger.update(row, crm_listing_id=1, crm_listing_code="25000", status="submitted")
    DuplicateChecker(FakeCRM(), ledger).check(listing)
    assert listing.status == "duplicate" and "25000" in en(listing.status_reason)


def test_cross_site_duplicates_keep_richer_ad(xe_raw, spitogatos_raw):
    a = normalize("xe", xe_raw[1])  # 37 m², 128.000 €, 24 photos
    b = normalize("spitogatos", spitogatos_raw[1])
    b.size_sqm, b.price, b.images = 37, 129000, b.images[:2]
    b.owner.phone = a.owner.phone
    mark_cross_site_duplicates([a, b])
    assert a.status == "found" and b.status == "duplicate"
    assert a.owner.email == "owner2@example.com"  # contact details merged into the kept ad
