import copy

from app.i18n import en
from app.models import Listing
from app.processing.normalize import normalize
from app.processing.photos import crm_photo_url, photo_hash
from app.processing.update import AGENT_KEYS, form_payload, plan_update, read_key, unexpected_changes
from app.processing.vocab import FEATURE_TAGS, TAG

from .fakes import as_details, crm_record


def _listing(spitogatos_raw) -> Listing:
    listing = normalize("spitogatos", spitogatos_raw[0])  # 102 m², 389.000 €
    listing.crm.region_id, listing.crm.county_id, listing.crm.city_id = 2, 11, 1107
    return listing


def test_same_ad_again_is_nothing_new(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    plan = plan_update(crm_record(listing), listing, crm_photo_count=len(listing.images))
    assert plan.empty and plan.payload is None


def test_new_price_and_other_site_link(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    record = crm_record(listing)
    listing.price = 350000
    listing.other_urls = ["https://www.xe.gr/property/d/x/1"]
    listing.other_dates = {"https://www.xe.gr/property/d/x/1": "2026-12-05"}
    plan = plan_update(record, listing)

    assert plan.changed == {"CurrentPrice", "EntrustCust"}
    assert plan.payload["CurrentPrice"] == 350000
    remarks = plan.payload["EntrustCust"]["Comments"]
    # the new ad goes on top, its creation date above its link; what the remarks had stays below
    assert remarks == "05/12/2026\nhttps://www.xe.gr/property/d/x/1\n" + record["EntrustCust"][0]["Comments"]
    assert plan.payload["EntrustCust"]["Entrusmentid"] == 4242  # the existing owner link, not a new one
    # everything else is sent back exactly as the CRM has it, under the names the edit form saves with
    for key, value in plan.payload.items():
        if key in plan.changed or key in AGENT_KEYS:
            continue
        have = record.get(read_key(key))
        assert value == (str(have) if key in ("Latitude", "Longitude", "Distance", "Latitudereal", "Longitudereal")
                         and have is not None else have), key
    assert plan.payload["Street_EL"] == record["StreetGR"] and plan.payload["ItemTypeID"] == record["Itemtypeid"]
    assert "389.000 € → 350.000 €" in en(plan.summary())
    assert "Τιμή: 389.000 € → 350.000 €" in plan.note(listing, photos_added=0)


def test_only_empty_fields_are_filled(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    record = crm_record(listing)
    record["Zipcode"] = None  # the office left it empty
    record["Streetno"] = "99"  # ... and typed its own number
    energy = next(t for t in record["Tags"] if t["ID"] == TAG["energy_class"])
    energy["TagValue"] = "Η"  # ... and its own energy class
    record["Tags"] = [t for t in record["Tags"] if t["ID"] != TAG["bedrooms"]]  # no bedrooms yet
    listing.location.street_no = "12"
    plan = plan_update(record, listing)

    assert plan.payload["Zipcode"] == listing.location.zipcode
    assert plan.payload["Streetno"] == "99"
    tags = {t["ID"]: t["TagValue"] for t in plan.payload["Tags"]}
    assert tags[TAG["energy_class"]] == "Η" and tags[TAG["bedrooms"]] == listing.bedrooms
    assert set(plan.filled) == {"Τ.Κ.", "Υπνοδωμάτια"}


def test_office_defaults_are_not_added_to_an_existing_listing(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    assert "bright" in listing.raw["office_defaults"]  # Φωτεινό is a default for new homes
    record = crm_record(listing)
    record["Tags"] = [t for t in record["Tags"] if t["ID"] != FEATURE_TAGS["bright"]]  # the office unticked it
    plan = plan_update(record, listing)
    assert plan.payload is None


def test_unexpected_changes_are_listed(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    before = crm_record(listing)
    listing.price = 350000
    plan = plan_update(before, listing)
    assert "EntrustCust" not in plan.payload  # the remarks already have the link: the owner link is not sent
    after = {**as_details(plan.payload), "EntrustCust": copy.deepcopy(before["EntrustCust"])}
    assert unexpected_changes(before, after, plan) == []

    after["Statusid"] = 1
    after["Tags"] = after["Tags"][1:]
    problems = unexpected_changes(before, after, plan)
    assert "Statusid: 10 → 1" in problems and any(p.startswith("Tags lost") for p in problems)


def test_photo_hash_and_crm_photo_addresses():
    assert photo_hash(b"not an image") is None
    assert crm_photo_url({"ID": 1, "Url": "https://cdn.example/a.jpg"}, "https://crm.example") == "https://cdn.example/a.jpg"
    assert crm_photo_url({"Path": "/photos/1/a.JPG"}, "https://crm.example") == "https://crm.example/photos/1/a.JPG"
    assert crm_photo_url({"ID": 1, "Name": "a.jpg"}, "https://crm.example") is None  # no path: cannot be fetched
    # The CRM's own records: ImagePath is served under /images/user/ (its compressed copy, not the original).
    assert crm_photo_url({"ID": 7, "ImagePath": "587_ab12.jpg", "Name": "IMG_1.jpg"},
                         "https://crm.example/") == "https://crm.example/images/user/587_ab12.jpg"
    assert crm_photo_url("587_ab12.jpg", "https://crm.example") == "https://crm.example/images/user/587_ab12.jpg"


def test_empty_tags_count_as_missing(spitogatos_raw):
    """ListingDetailsFull lists every tag of the CRM, the empty ones with no value: they are filled like missing
    ones, never sent back, and an empty tag that disappears is not a lost one."""
    listing = _listing(spitogatos_raw)
    record = crm_record(listing)
    bedrooms = next(t for t in record["Tags"] if t["ID"] == TAG["bedrooms"])
    bedrooms["TagValue"] = None  # Υ/Δ listed, but empty
    record["Tags"] += [{"ID": 160, "TypeID": 1, "TagValue": ""}, {"ID": 182, "TypeID": 4, "TagValue": False},
                       {"ID": 48, "TypeID": 3, "TagValue": []}]
    plan = plan_update(record, listing)

    assert "Υπνοδωμάτια" in plan.filled
    sent = plan.payload["Tags"]
    assert [t["TagValue"] for t in sent if t["ID"] == TAG["bedrooms"]] == [listing.bedrooms]  # once, with the value
    assert not {160, 182, 48} & {t["ID"] for t in sent}
    assert all(t["TagValue"] not in (None, "", False, []) for t in form_payload(record)["Tags"])

    after = as_details({**form_payload(record), "EntrustCust": record["EntrustCust"][0]})
    assert not [p for p in unexpected_changes(record, after, plan) if p.startswith("Tags lost")]


def test_new_ad_link_and_date_go_on_top(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    record = crm_record(listing)
    record["EntrustCust"][0]["Comments"] = "01/10/2026\nhttps://www.spitogatos.gr/aggelia/11old\nΠαλιό κείμενο"
    listing.created_at = "2026-12-05"
    plan = plan_update(record, listing)
    assert plan.links == [listing.source_url]
    assert plan.payload["EntrustCust"]["Comments"] == (
        f"05/12/2026\n{listing.source_url}\n01/10/2026\nhttps://www.spitogatos.gr/aggelia/11old\nΠαλιό κείμενο")
    assert "1 ad link" in en(plan.summary())


def test_several_owners_write_into_the_ads_owner(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    record = crm_record(listing)
    mine = {**record["EntrustCust"][0], "Comments": "x"}
    other = {**mine, "Entrusmentid": 5151, "Customerid": 777, "Comments": "y"}
    record["EntrustCust"] = [other, mine]
    assert plan_update(record, listing).lost_links == [listing.source_url]  # which owner? none is touched
    listing.crm.existing_customer_id = mine["Customerid"]
    plan = plan_update(record, listing)
    assert plan.payload["EntrustCust"]["Entrusmentid"] == mine["Entrusmentid"]
    assert plan.payload["EntrustCust"]["Comments"].endswith("\nx")


def test_no_owner_assignment_is_not_reported_as_an_update(spitogatos_raw):
    listing = _listing(spitogatos_raw)
    record = crm_record(listing)
    record["EntrustCust"] = []
    plan = plan_update(record, listing, crm_photo_count=len(listing.images))
    assert plan.empty and plan.lost_links == [listing.source_url]
