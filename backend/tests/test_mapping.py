from app.models import Owner
from app.processing.mapping import (
    map_point,
    build_tags,
    contact_name,
    customer_payload,
    distance_m,
    entrust_remarks,
    listing_payload,
    note_text,
    public_circle_center,
)
from app.processing.normalize import normalize
from app.processing.vocab import CRM_OPTIONS

# Keys of the payload the CRM's own "Νέο Ακίνητο" form sends to AdminSvc::UpdateListing
# (captured from the form without saving). Our payload must contain every one of them.
FORM_KEYS = {
    "ID", "Guests", "Rentalperiod", "Vacationrental", "RentalDescr", "OwnerID", "ExternalPartnerID",
    "AdditionalExternalPartnerIDs", "UIPreferences", "CurrentPrice", "Description", "Description_en", "PublicStreet",
    "FlatNo", "ExchangePercentage", "Size", "ListingCode", "LocationID", "SizeBuildable", "PricePerBuildableSqm",
    "RegionID", "CountyID", "CityID", "DistrictID", "Confidential", "Statusid", "Street_EL", "Street_EN", "Streetno",
    "Zipcode", "Longitude", "Latitude", "Distance", "Longitudereal", "Latitudereal", "Latitudemeet", "Longitudemeet",
    "Addressmeet", "Youtubeurl", "Vt360url", "EnergyPerformanceCertificate", "ItemTypeID", "ListingTypeID", "Adfooter",
    "AutoDescription", "MissingxeDescription", "AutoBuild", "GenerateDescEn", "PlaceAttrID", "ExternalUrl",
    "U_String_Field_1", "ForceSelfOwner", "BuildingManager", "PublicServicesInfo", "Maintenance", "HidePrice",
    "Auction", "AuctionID", "AuctionInitialPrice", "AuctionUrl", "AuctionDate", "AuctionInfo", "U_Timestamp_Field_1",
    "U_Int_Field_1", "Tags", "ItemTypeIDs", "Title_el", "Title_en", "RecordType", "AttrIDs", "ManagementStartDate",
    "ManagementEndDate", "AnnualPayment", "ManagedRenovation", "Allow_Info_Disclosure", "CadastreCheckStatus",
    "CadastreCheckDate", "CadastreCheckAgent", "CadastreCheckRemarks",
}


def _ready_listing(raw, source):
    listing = normalize(source, raw)
    listing.crm.region_id, listing.crm.county_id, listing.crm.city_id = 2, 11, 1107
    return listing


def test_listing_payload_matches_crm_form(spitogatos_raw):
    listing = _ready_listing(spitogatos_raw[0], "spitogatos")
    payload = listing_payload(listing, owner_user_id=115, listing_code="25600", customer_id=999)
    assert FORM_KEYS <= set(payload)
    assert payload["ID"] == -1
    assert payload["Statusid"] == 10  # Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)
    assert payload["ItemTypeID"] == 7 and payload["ListingTypeID"] == 1
    assert payload["Size"] == 102 and payload["CurrentPrice"] == 389000
    assert (payload["RegionID"], payload["CountyID"], payload["CityID"]) == (2, 11, 1107)
    assert payload["Zipcode"] == "15238"
    assert payload["EntrustCust"]["Customerid"] == 999
    # Στοιχεία Ανάθεσης → Παρατηρήσεις: creation date, the bare ad link, then the description
    assert listing.description
    flat = listing.description.replace("\n", "  ")
    point = f"{listing.location.lat}, {listing.location.lng}"
    assert payload["EntrustCust"]["Comments"] == f"27/04/2026\n{listing.source_url}\n{flat}"
    assert payload["EntrustCust"]["Instructions"] == point
    assert payload["Description"] is None  # the description goes only into Παρατηρήσεις
    assert payload["ExternalUrl"] is None  # never point the public site at the source ad
    assert payload["OwnerID"] == 115 and payload["ListingCode"] == "25600"


def test_tags_only_use_valid_crm_values(xe_raw, spitogatos_raw):
    for raw, source in [(xe_raw[0], "xe"), (xe_raw[1], "xe"), (spitogatos_raw[0], "spitogatos"), (spitogatos_raw[1], "spitogatos")]:
        tags = build_tags(normalize(source, raw))
        ids = [t["ID"] for t in tags]
        assert len(ids) == len(set(ids)), "tag ids must be unique"
        for tag in tags:
            assert tag["TypeID"] in (1, 2, 4, 5)
            if tag["TypeID"] == 1:
                assert isinstance(tag["TagValue"], int) and tag["TagValue"] > 0
            if tag["TypeID"] == 4:
                assert tag["TagValue"] is True
        text_values = {t["TagValue"] for t in tags if t["TypeID"] == 2 and t["ID"] not in (5, 120)}
        allowed = {v for options in CRM_OPTIONS.values() for v in options}
        assert text_values <= allowed
        assert {"ID": 120, "TypeID": 2, "TagValue": "Οικιστική"} in tags


def test_floor_tag_has_details_block(xe_raw):
    tags = build_tags(normalize("xe", xe_raw[0]))
    floor = next(t for t in tags if t["ID"] == 5)
    assert floor["TagValue"] == "2ος" and "ExtraData" in floor


def test_customer_payload_mobile_vs_landline(spitogatos_raw):
    listing = normalize("spitogatos", spitogatos_raw[0])
    payload = customer_payload(listing)
    assert payload["Lastname"] == "@ΠΑΠΑΔΟΠΟΥΛΟΣ" and payload["Firstname"] == "ΓΙΑΝΝΗΣ"
    assert payload["Mobile"] == "6900000000" and payload["Phones"] is None
    assert payload["SourceID"] == 30  # "Spitogatos" lead source
    listing.owner.phone = "2101234567"
    payload = customer_payload(listing)
    assert payload["Phones"] == "2101234567" and payload["Mobile"] is None


def test_customer_payload_without_name(xe_raw):
    listing = normalize("xe", xe_raw[0])
    payload = customer_payload(listing)
    assert (payload["Lastname"], payload["Firstname"]) == ("@ΙΔΙΩΤΗΣ", None)
    assert payload["SourceID"] == 20  # "Χρυσή Ευκαιρία" = xe.gr


def test_new_contact_names_follow_the_office_convention():
    # "@" = not contacted yet; capitals without accents; the CRM shows "Lastname Firstname"
    assert contact_name(Owner(first_name="Γιάννης", last_name="Παπαδόπουλος")) == ("@ΠΑΠΑΔΟΠΟΥΛΟΣ", "ΓΙΑΝΝΗΣ")
    assert contact_name(Owner(first_name="Μαρία")) == ("@ΙΔΙΩΤΗΣ", "ΜΑΡΙΑ")
    assert contact_name(Owner(name="Νίκος")) == ("@ΙΔΙΩΤΗΣ", "ΝΙΚΟΣ")
    assert contact_name(Owner(name="Anna  Smith")) == ("@SMITH", "ANNA")
    assert contact_name(Owner(first_name="Άννα Μαρία")) == ("@ΙΔΙΩΤΗΣ", "ΑΝΝΑ ΜΑΡΙΑ")  # no surname given
    assert contact_name(Owner(last_name="Κωνσταντίνου")) == ("@ΚΩΝΣΤΑΝΤΙΝΟΥ", None)
    assert contact_name(Owner(first_name="Ιδιώτης")) == ("@ΙΔΙΩΤΗΣ", None)
    assert contact_name(Owner(phone="6900000000")) == ("@ΙΔΙΩΤΗΣ", None)


def test_no_history_note_on_new_listings(xe_raw):
    # The office asked for no internal note: the ad link is in Παρατηρήσεις, the point in Οδηγίες.
    assert note_text(normalize("xe", xe_raw[0]), test_run=True) == ""


def test_entrust_remarks_are_date_links_description_and_the_point_goes_to_instructions(xe_raw):
    listing = normalize("xe", xe_raw[0])
    assert listing.created_at == "2026-10-09"  # "9 Οκτωβρίου 2026"
    point = f"{listing.location.lat}, {listing.location.lng}"
    listing.description = "Πρώτη γραμμή.\nΔεύτερη γραμμή."
    assert entrust_remarks(listing) == f"09/10/2026\n{listing.source_url}\nΠρώτη γραμμή.  Δεύτερη γραμμή."
    assert map_point(listing) == point
    entrust = listing_payload(listing, owner_user_id=115, listing_code="1", customer_id=9)["EntrustCust"]
    assert entrust["Instructions"] == point  # Στοιχεία Ανάθεσης → Οδηγίες
    # the same property's ad on the other site goes right after the ad's own link
    listing.other_urls = ["https://www.spitogatos.gr/aggelia/1100000001"]
    listing.description = None
    assert entrust_remarks(listing) == f"09/10/2026\n{listing.source_url}\nhttps://www.spitogatos.gr/aggelia/1100000001"
    listing.other_urls, listing.created_at, listing.location.lat = [], None, None
    assert entrust_remarks(listing) == listing.source_url


def test_public_circle_contains_the_point_near_its_edge():
    import random

    rng = random.Random(7)
    bearings = set()
    for lat, lng in [(38.0262, 23.8208), (37.9838, 23.7275), (40.6401, 22.9444), (35.3387, 25.1442)]:
        for _ in range(500):
            c_lat, c_lng = public_circle_center(lat, lng, rng)
            d = distance_m(lat, lng, float(f"{c_lat:.7f}"), float(f"{c_lng:.7f}"))
            assert 180 <= d < 200  # inside the 200 m circle, at most 20 m from its edge
            bearings.add(round((c_lat - lat) > 0) * 2 + round((c_lng - lng) > 0))
    assert bearings == {0, 1, 2, 3}  # every direction occurs


def test_payload_has_the_public_circle(spitogatos_raw):
    listing = _ready_listing(spitogatos_raw[0], "spitogatos")
    listing.location.lat, listing.location.lng, listing.location.exact = 38.0262, 23.8208, True
    payload = listing_payload(listing, owner_user_id=115, listing_code="25600", customer_id=999)
    assert payload["Distance"] == "0.2"  # km
    assert (payload["Latitudereal"], payload["Longitudereal"]) == ("38.0262", "23.8208")  # exact point unchanged
    d = distance_m(38.0262, 23.8208, float(payload["Latitude"]), float(payload["Longitude"]))
    assert 180 <= d < 200
    listing.location.lat = listing.location.lng = None
    payload = listing_payload(listing, owner_user_id=115, listing_code="25600", customer_id=999)
    assert payload["Latitude"] is None and payload["Distance"] is None  # no point, no circle


def test_owners_get_the_at_sign_buyers_never_do():
    """Listings: a new owner contact starts with "@" (not contacted yet). Requests: a buyer contact never does,
    even when the name was typed with one."""
    from app.autorequest import SaveRequest, buyer_payload
    from app.processing.request_text import RequestDraft

    assert contact_name(Owner(first_name="Γιάννης", last_name="Παπαδόπουλος"))[0] == "@ΠΑΠΑΔΟΠΟΥΛΟΣ"
    body = SaveRequest(draft=RequestDraft(phone="6900000000"), locations=[], last_name="@Παπαδόπουλος", first_name="Γιάννης")
    assert (buyer_payload(body)["Lastname"], buyer_payload(body)["Firstname"]) == ("ΠΑΠΑΔΟΠΟΥΛΟΣ", "ΓΙΑΝΝΗΣ")
    assert buyer_payload(SaveRequest(draft=RequestDraft(), locations=[]))["Lastname"] == "ΙΔΙΩΤΗΣ"
