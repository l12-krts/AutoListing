from app.models import Owner
from app.processing.mapping import (
    build_tags,
    contact_name,
    customer_payload,
    entrust_remarks,
    listing_payload,
    note_text,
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
    # Στοιχεία Ανάθεσης → Παρατηρήσεις: creation date, then the bare ad link
    assert payload["EntrustCust"]["Comments"] == f"27/04/2026\n{listing.source_url}"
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


def test_note_mentions_source_and_test_flag(xe_raw):
    listing = normalize("xe", xe_raw[0])
    text = note_text(listing, test_run=True)
    assert text.startswith("[ΔΟΚΙΜΗ AutoListing]")
    assert listing.source_url in text and "6900000000" in text


def test_entrust_remarks_are_date_then_link(xe_raw):
    listing = normalize("xe", xe_raw[0])
    assert listing.created_at == "2026-10-09"  # "9 Οκτωβρίου 2026"
    assert entrust_remarks(listing) == f"09/10/2026\n{listing.source_url}"
    listing.created_at = None
    assert entrust_remarks(listing) == listing.source_url
