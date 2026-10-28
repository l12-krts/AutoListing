from app.i18n import en
from app.processing.normalize import (
    normalize,
    parse_address,
    spitogatos_floor,
    spitogatos_property_type,
    split_area,
    to_float,
    to_int,
    xe_property_type,
)


def test_number_parsing():
    assert to_int("390.000 €") == 390000
    assert to_int("2 (Master: 1)") == 2
    assert to_int("1.380.000 €") == 1380000
    assert to_int(True) is None
    assert to_float("68 τ.μ.") == 68.0
    assert to_float("1.250 τ.μ.") == 1250.0


def test_area_and_address_parsing():
    assert split_area("Χαλάνδρι (Άνω Πάτημα)") == ("Χαλάνδρι", "Άνω Πάτημα")
    assert split_area("Μαρούσι") == ("Μαρούσι", None)
    assert parse_address("Οδυσσέως 12, 152 38 Χαλάνδρι") == {"zipcode": "15238", "street": "Οδυσσέως", "street_no": "12"}
    assert parse_address("Χίου, 12") == {"street": "Χίου", "street_no": "12"}
    assert parse_address("Χίου, 12Α 152 33 Χαλάνδρι") == {"zipcode": "15233", "street": "Χίου", "street_no": "12Α"}
    assert parse_address("Χίου, 152 33 Χαλάνδρι") == {"zipcode": "15233", "street": "Χίου"}
    assert parse_address("Χίου, Χαλάνδρι 152 32, Ελλάδα") == {"zipcode": "15232", "street": "Χίου"}


def test_property_types():
    assert xe_property_type("APARTMENT", "Διαμέρισμα 68 τ.μ.") == "apartment"
    assert xe_property_type("APARTMENT", "Γκαρσονιέρα 30 τ.μ.") == "studio"
    assert xe_property_type("MAISONETTE", "") == "maisonette"
    assert xe_property_type("UNKNOWN", "Κάτι άλλο") == "other_residential"
    assert spitogatos_property_type("house", 3) == "maisonette"
    assert spitogatos_property_type("office", 2) == "store"
    assert spitogatos_property_type("land", "1") == "plot"


def test_spitogatos_floor_codes():
    assert spitogatos_floor(1) == "Υπόγειο"
    assert spitogatos_floor(3) == "Ισόγειο"
    assert spitogatos_floor(6) == "1ος"
    assert spitogatos_floor(7) == "2ος"
    assert spitogatos_floor(5) is None


def test_normalize_xe_rich_listing(xe_raw):
    listing = normalize("xe", xe_raw[0])
    assert listing.uid.startswith("xe:")
    assert listing.source_url.startswith("https://www.xe.gr/property/d/")
    assert (listing.transaction, listing.category, listing.property_type) == ("sale", "residential", "apartment")
    assert listing.price == 405000 and listing.size_sqm == 78
    assert listing.bedrooms == 2 and listing.bathrooms == 1
    assert listing.floor == "2ος"
    assert listing.energy_class == "Α+"
    assert listing.heating_type == "Αυτόνομη" and listing.heating_medium == "Φυσικό αέριο"
    assert listing.condition == "Ανακαινισμένο" and listing.renovation_year == 2025
    assert listing.parking == "Ανοιχτό,2"
    assert listing.flooring == "Μάρμαρο & Πλακάκι"
    assert listing.plot_area == 622
    assert listing.features["elevator"] and listing.features["corner"] and listing.features["underfloor_heating"]
    assert listing.owner.phone == "6900000000"
    assert listing.location.area == "Χαλάνδρι" and listing.location.subarea == "Αγία Άννα"
    assert listing.location.zipcode == "15232" and listing.location.street == "Οδός Δοκιμής"
    assert "The ad has no photos." in [en(w) for w in listing.warnings]


def test_normalize_xe_photos_are_full_size(xe_raw):
    listing = normalize("xe", xe_raw[1])
    assert len(listing.images) == 24
    assert all("?" not in url and url.endswith("-source.jpg") for url in listing.images)
    assert listing.features["penthouse"] and listing.view == "Βουνό"


def test_normalize_spitogatos_with_owner(spitogatos_raw):
    listing = normalize("spitogatos", spitogatos_raw[0])
    assert listing.source_url.endswith("/aggelia/1119781355")
    assert listing.property_type == "maisonette"
    assert listing.under_construction and listing.year_built is None and listing.condition == "Υπό Κατασκευή"
    assert listing.floor == "1ος" and listing.levels == 2
    assert listing.energy_class == "Α+"
    assert listing.owner.first_name == "ΓΙΑΝΝΗΣ" and listing.owner.last_name == "ΠΑΠΑΔΟΠΟΥΛΟΣ"
    assert listing.owner.email == "owner1@example.com"
    assert listing.location.area == "Χαλάνδρι" and listing.location.zipcode == "15238"
    assert all("_1600x1200" in url for url in listing.images)
    assert "no_agent_fee" not in listing.features  # the ad ticks it, the office never does (defaults.NEVER)


def test_normalize_spitogatos_parking_and_furnished(spitogatos_raw):
    listing = normalize("spitogatos", spitogatos_raw[1])
    assert listing.furnished == "Πλήρως"
    assert listing.parking == "Κλειστό"
    assert listing.monthly_fees == 50
    assert listing.heating_type == "Αυτόνομη" and listing.heating_medium == "Φυσικό αέριο"
