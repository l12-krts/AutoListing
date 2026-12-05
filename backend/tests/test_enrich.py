from app.i18n import en
from app.ledger import Ledger
from app.models import Area
from app.processing.enrich import DuplicateChecker, LocationResolver, mark_cross_site_duplicates
from app.processing.normalize import normalize

from .fakes import FakeCRM, crm_record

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


def _owner_crm(record: dict, **summary) -> FakeCRM:
    crm = FakeCRM(
        customers={"6900000000": [{"Customerid": 77, "Lastname": "ΠΑΠΑΣ", "Firstname": "ΝΙΚΟΣ"}]},
        customer_listings={77: [{"ID": record["ID"], "ListingCode": record["ListingCode"], "Size": record["Size"],
                                 "ListingTypeDescription": "Πώληση", **summary}]},
    )
    crm.listings[record["ListingCode"]] = record
    return crm


def test_same_property_cheaper_updates_the_owners_crm_listing(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])  # 78 m², 2nd floor, 405.000 €
    record = crm_record(listing)  # the office has it at 450.000 €: 10% more, any price counts
    record["CurrentPrice"] = 450000.0
    DuplicateChecker(_owner_crm(record), Ledger(tmp_path / "l.db")).check(listing)
    assert listing.status == "found" and listing.crm.existing_listing_code == "24000"
    assert listing.crm.existing_customer_id == 77
    assert "updates that listing" in en(listing.status_reason) and "450.000 € → 405.000 €" in en(listing.status_reason)


def test_same_owner_other_floor_is_another_property(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    record = crm_record(listing)
    for tag in record["Tags"]:
        if tag["ID"] == 5:  # Όροφος
            tag["TagValue"] = "4ος"
    DuplicateChecker(_owner_crm(record), Ledger(tmp_path / "l.db")).check(listing)
    assert listing.status == "found" and listing.crm.existing_listing_id is None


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
    assert listing.status == "found" and listing.crm.existing_listing_id is None
    assert listing.crm.existing_customer_id == 77  # will be linked, never modified


def test_unreadable_crm_listing_falls_back_to_skipping(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])  # 78 m², 405.000 €
    crm = FakeCRM(customers={"6900000000": [{"Customerid": 77}]},
                  customer_listings={77: [{"ID": 1, "ListingCode": "24000", "Size": 79, "CurrentPrice": 400000,
                                           "ListingTypeDescription": "Πώληση"}]})  # 24000 cannot be read
    DuplicateChecker(crm, Ledger(tmp_path / "l.db")).check(listing)
    assert listing.status == "duplicate" and "24000" in en(listing.status_reason)


def _added_before(tmp_path, listing) -> Ledger:
    ledger = Ledger(tmp_path / "l.db")
    row = ledger.start(uid=listing.uid, source="xe", source_url="u", summary="s", owner="o", job_id="j", test_run=False)
    ledger.update(row, crm_listing_id=1, crm_listing_code="25000", status="submitted")
    return ledger


def test_already_submitted_with_nothing_new_is_duplicate(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    crm = FakeCRM()
    crm.listings["25000"] = crm_record(listing, code="25000")
    DuplicateChecker(crm, _added_before(tmp_path, listing)).check(listing)
    assert listing.status == "duplicate" and "25000" in en(listing.status_reason)


def test_already_submitted_with_a_new_price_is_an_update(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    crm = FakeCRM()
    crm.listings["25000"] = crm_record(listing, code="25000")
    listing.price = 380000
    DuplicateChecker(crm, _added_before(tmp_path, listing)).check(listing)
    assert listing.status == "found" and listing.crm.existing_listing_code == "25000"


def test_already_submitted_but_deleted_in_the_crm_is_added_again(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    crm = FakeCRM()
    crm.listings["25000"] = {**crm_record(listing, code="25000"), "Statusid": 3}
    DuplicateChecker(crm, _added_before(tmp_path, listing)).check(listing)
    assert listing.status == "found" and listing.crm.existing_listing_id is None


def test_already_submitted_and_crm_unreachable_is_never_added_twice(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    DuplicateChecker(FakeCRM(), _added_before(tmp_path, listing)).check(listing)  # 25000 cannot be read
    assert listing.status == "duplicate" and "25000" in en(listing.status_reason)


def test_cross_site_duplicates_merge_into_richer_ad(xe_raw, spitogatos_raw):
    a = normalize("xe", xe_raw[1])  # 37 m², 128.000 €, 24 photos
    b = normalize("spitogatos", spitogatos_raw[1])
    b.size_sqm, b.price, b.images = 37, 119000, b.images[:2]  # the same flat, cheaper on spitogatos
    b.property_type, b.floor = a.property_type, a.floor
    b.location.area, b.location.subarea = a.location.area, a.location.subarea
    b.location.lat, b.location.lng = a.location.lat + 0.0005, a.location.lng  # ~55 m apart on the map
    b.owner.phone = a.owner.phone
    a.energy_class, b.energy_class = None, "Β"
    mark_cross_site_duplicates([a, b])
    assert a.status == "found" and b.status == "duplicate"
    assert a.other_urls == [b.source_url]  # goes into the remarks
    assert a.energy_class == "Β"  # a detail only the other ad had
    assert set(b.images) <= set(a.images)  # its photos too (the same pictures are dropped at upload)
    assert a.owner.email == "owner2@example.com"  # contact details merged into the kept ad


def test_owners_different_properties_are_kept(xe_raw, spitogatos_raw):
    a = normalize("xe", xe_raw[1])
    b = normalize("spitogatos", spitogatos_raw[1])  # 112 m² in Χαλάνδρι: another property of the same owner
    b.owner.phone = a.owner.phone
    mark_cross_site_duplicates([a, b])
    assert a.status == b.status == "found" and not a.other_urls


def test_owner_found_by_email_when_the_phone_is_new(tmp_path, xe_raw):
    listing = _listing(xe_raw[0])
    listing.owner.email = "Owner@Example.com"  # the CRM refuses a second contact with the same e-mail
    crm = FakeCRM(customers={"owner@example.com": [{"Customerid": 88, "Lastname": "ΠΑΠΑΣ"}]})
    DuplicateChecker(crm, Ledger(tmp_path / "l.db")).check(listing)
    assert listing.crm.existing_customer_id == 88


def _twin_pair(xe_raw, spitogatos_raw):
    a = normalize("xe", xe_raw[1])
    b = normalize("spitogatos", spitogatos_raw[1])
    b.size_sqm, b.price, b.images = a.size_sqm, a.price, b.images[:2]
    b.property_type, b.floor, b.bedrooms = a.property_type, a.floor, a.bedrooms
    b.location.area, b.location.subarea = a.location.area, a.location.subarea
    b.location.lat, b.location.lng = a.location.lat, a.location.lng
    a.created_at, b.created_at = "2026-12-05", "2026-12-04"
    return a, b


def test_new_property_on_both_sites_becomes_one_listing_with_both_links(xe_raw, spitogatos_raw):
    """The sites name the neighbourhood differently and round the size differently: the same owner's phone
    still makes it one property, and the remarks get both ads, each with its date."""
    from app.processing.mapping import entrust_remarks

    a, b = _twin_pair(xe_raw, spitogatos_raw)
    b.owner.phone = a.owner.phone
    b.size_sqm = a.size_sqm + 3  # 37 vs 40 m²: more than 4% apart
    a.crm.city_id = b.crm.city_id = 1107
    a.crm.district_id, b.crm.district_id = 1, 2  # "Άνω Χαλάνδρι" on one site, "Κέντρο" on the other
    a.location.exact = b.location.exact = False  # neither shows the exact spot
    b.description = a.description + " Και αποθήκη στο υπόγειο."
    mark_cross_site_duplicates([b, a])
    kept, dup = (a, b) if a.status == "found" else (b, a)
    assert dup.status == "duplicate" and kept.other_urls == [dup.source_url]
    remarks = entrust_remarks(kept).split("\n")
    assert remarks[:4] == ["05/12/2026" if kept is a else "04/12/2026", kept.source_url,
                           "04/12/2026" if kept is a else "05/12/2026", dup.source_url]
    assert remarks[4] == b.description.replace("\n", "  ")  # the text that says more


def test_twin_with_a_hidden_phone_is_merged_when_price_and_layout_agree(xe_raw, spitogatos_raw):
    a, b = _twin_pair(xe_raw, spitogatos_raw)
    a.owner.phone = None  # xe hides the phone of some ads
    a.location.exact = b.location.exact = False
    mark_cross_site_duplicates([a, b])
    assert {a.status, b.status} == {"found", "duplicate"}
    kept = a if a.status == "found" else b
    assert kept.owner.phone == b.owner.phone  # the contact comes from the ad that shows it


def test_twin_with_a_hidden_phone_and_another_price_is_kept_apart(xe_raw, spitogatos_raw):
    a, b = _twin_pair(xe_raw, spitogatos_raw)
    a.owner.phone = None
    b.price = int(a.price * 1.3)
    mark_cross_site_duplicates([a, b])
    assert a.status == b.status == "found"


def test_different_owners_phones_are_never_merged(xe_raw, spitogatos_raw):
    a, b = _twin_pair(xe_raw, spitogatos_raw)
    a.owner.phone, b.owner.phone = "6900000001", "6900000002"
    mark_cross_site_duplicates([a, b])
    assert a.status == b.status == "found"
