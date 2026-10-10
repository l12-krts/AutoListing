"""Office defaults for homes, from the office's old CRM import extension."""

from app.models import Listing
from app.processing import defaults
from app.processing.defaults import NEVER, apply_office_defaults
from app.processing.mapping import build_tags
from app.processing.normalize import normalize, normalize_spitogatos
from app.processing.vocab import FEATURE_TAGS, TAG


def _home(**fields) -> Listing:
    base = dict(uid="xe:1", source="xe", source_id="1", source_url="https://www.xe.gr/property/d/x/1",
                property_type="apartment")
    return Listing(**{**base, **fields})


def test_apartment_after_1980_on_an_upper_floor():
    listing = _home(year_built=1985, floor="2ος")
    apply_office_defaults(listing)
    assert (listing.kitchens, listing.living_rooms) == (1, 1)
    for name in ("bright", "quiet", "through", "night_power", "double_glazing", "video_intercom", "secure_door",
                 "elevator", "balcony"):
        assert listing.features.get(name), name
    assert listing.frames is None  # 1985: no frames rule
    assert "kitchens=1" in listing.raw["office_defaults"]


def test_frames_by_year_and_the_ad_wins():
    assert (lambda l: (apply_office_defaults(l), l.frames)[1])(_home(year_built=1995)) == "Αλουμινίου"
    assert (lambda l: (apply_office_defaults(l), l.frames)[1])(_home(year_built=2015)) == "Αλουμινίου"
    assert (lambda l: (apply_office_defaults(l), l.frames)[1])(_home(year_built=2016)) == "Ενεργειακά Θερμοδιακοπής"
    listing = _home(year_built=2016, frames="Ξύλινα", kitchens=2)
    apply_office_defaults(listing)
    assert listing.frames == "Ξύλινα" and listing.kitchens == 2


def test_house_gets_no_elevator_and_ground_floor_no_balcony():
    listing = _home(property_type="detached_house", year_built=2005, floor="Ισόγειο")
    apply_office_defaults(listing)
    assert listing.features.get("secure_door") and not listing.features.get("elevator")
    assert not listing.features.get("balcony")
    listing = _home(year_built=1975, floor="Ημιόροφος")
    apply_office_defaults(listing)
    assert not listing.features.get("elevator") and not listing.features.get("balcony")


def test_only_homes():
    for fields in (dict(category="commercial", property_type="office"), dict(category="land", property_type="plot"),
                   dict(property_type="building")):
        listing = _home(year_built=2000, floor="3ος", **fields)
        assert apply_office_defaults(listing) == []
        assert listing.kitchens is None and not listing.features


def test_never_features_are_off_whatever_the_ad_says():
    assert "no_agent_fee" in NEVER
    for fields in (dict(), dict(category="commercial", property_type="office"), dict(category="land", property_type="plot"),
                   dict(property_type="building")):
        listing = _home(features={"no_agent_fee": True, "pool": True}, **fields)
        apply_office_defaults(listing)
        assert "no_agent_fee" not in listing.features, fields
        assert listing.features["pool"]  # the other amenities of the ad stay
        assert listing.raw["office_forced_off"] == ["no_agent_fee"]
        assert FEATURE_TAGS["no_agent_fee"] not in {t["ID"] for t in build_tags(listing)}


def test_nothing_in_never_is_nothing_to_report():
    listing = _home(features={"pool": True})
    apply_office_defaults(listing)
    assert "office_forced_off" not in listing.raw


def test_never_beats_the_office_defaults(monkeypatch):
    monkeypatch.setattr(defaults, "NEVER", ("bright", "balcony"))
    listing = _home(year_built=1985, floor="2ος", features={"balcony": True})
    added = apply_office_defaults(listing)
    assert not listing.features.get("bright") and not listing.features.get("balcony")
    assert "bright" not in added and "balcony" not in added
    assert listing.features.get("quiet")  # the rest of the defaults still apply
    assert listing.raw["office_forced_off"] == ["bright", "balcony"]


def test_spitogatos_no_agent_fee_never_reaches_the_crm(spitogatos_raw):
    raw = {**spitogatos_raw[0], "detail": {**spitogatos_raw[0]["detail"], "noAgentFee": True}}
    assert normalize_spitogatos(raw).features.get("no_agent_fee")  # the ad does say it
    listing = normalize("spitogatos", raw)
    assert "no_agent_fee" not in listing.features
    assert FEATURE_TAGS["no_agent_fee"] not in {t["ID"] for t in build_tags(listing)}


def test_defaults_reach_the_crm_tags(spitogatos_raw):
    listing = normalize("spitogatos", spitogatos_raw[0])
    tags = {t["ID"]: t for t in build_tags(listing)}
    assert tags[TAG["kitchens"]]["TypeID"] == 1 and tags[TAG["kitchens"]]["TagValue"] >= 1
    assert tags[TAG["living_rooms"]]["TagValue"] >= 1
    for name in ("bright", "quiet", "through", "night_power"):
        assert tags[FEATURE_TAGS[name]] == {"ID": FEATURE_TAGS[name], "TypeID": 4, "TagValue": True}


def test_explicitly_unfurnished(spitogatos_raw):
    raw = {**spitogatos_raw[0], "detail": {**spitogatos_raw[0]["detail"], "furnished": "no"}}
    assert normalize("spitogatos", raw).furnished == "Χωρίς Επίπλωση"
