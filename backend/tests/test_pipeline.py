import pytest

from app import pipeline
from app.config import Settings
from app.errors import AppError
from app.i18n import en
from app.ledger import Ledger
from app.models import Area, SearchCriteria
from app.processing.normalize import normalize

from .fakes import FakeCRM

CHALANDRI = Area(label="Χαλάνδρι", name="Χαλάνδρι", city="Χαλάνδρι", crm_location_id=246, region_id=2, county_id=11, city_id=1107)


@pytest.fixture
def ready(spitogatos_raw):
    listing = normalize("spitogatos", spitogatos_raw[0])
    listing.crm.region_id, listing.crm.county_id, listing.crm.city_id = 2, 11, 1107
    return listing


@pytest.fixture(autouse=True)
def no_downloads(monkeypatch):
    monkeypatch.setattr(pipeline, "_download", lambda url: (b"jpeg-bytes", url.rsplit("/", 1)[-1]))


def _job():
    return pipeline.Job(SearchCriteria(areas=[CHALANDRI]))


def test_submit_creates_contact_listing_note_and_photos(tmp_path, ready):
    crm, ledger = FakeCRM(), Ledger(tmp_path / "l.db")
    pipeline.submit_listing(_job(), crm, ledger, ready, Settings(max_photos=3), test_run=True)

    kinds = [c[0] for c in crm.calls]
    assert kinds[:3] == ["create_customer", "create_listing", "add_listing_note"]
    assert kinds.count("upload_photo") == 3
    payload = next(c[1] for c in crm.calls if c[0] == "create_listing")
    assert payload["Statusid"] == 10 and payload["ListingCode"] == "25589"
    assert payload["EntrustCust"]["Customerid"] == 5000
    assert ready.status == "submitted" and ready.crm.listing_code == "25589" and ready.crm.photos_uploaded == 3

    row = ledger.list()[0]
    assert row["crm_listing_code"] == "25589" and row["customer_created"] == 1 and row["test_run"] == 1


def test_existing_contact_is_reused_not_created(tmp_path, ready):
    crm = FakeCRM()
    ready.crm.existing_customer_id = 42
    pipeline.submit_listing(_job(), crm, Ledger(tmp_path / "l.db"), ready, Settings(max_photos=0))
    assert "create_customer" not in [c[0] for c in crm.calls]
    payload = next(c[1] for c in crm.calls if c[0] == "create_listing")
    assert payload["EntrustCust"]["Customerid"] == 42


def test_dry_run_sends_nothing(tmp_path, ready):
    crm = FakeCRM()
    pipeline.submit_listing(_job(), crm, Ledger(tmp_path / "l.db"), ready, Settings(dry_run=True))
    assert crm.calls == []
    assert ready.status == "skipped" and "crm_payload" in ready.raw


def test_missing_size_is_refused(tmp_path, ready):
    ready.size_sqm = None
    with pytest.raises(AppError):
        pipeline.submit_listing(_job(), FakeCRM(), Ledger(tmp_path / "l.db"), ready, Settings())


def test_delete_only_touches_ledger_records(tmp_path, ready, monkeypatch):
    crm, ledger = FakeCRM(), Ledger(tmp_path / "l.db")
    pipeline.submit_listing(_job(), crm, ledger, ready, Settings(max_photos=0))
    monkeypatch.setattr(pipeline, "make_crm", lambda settings: crm)
    row_id = ledger.list()[0]["id"]

    results = pipeline.delete_created([row_id, 9999], ledger=ledger)
    assert results[0]["ok"] and "deleted" in en(results[0]["message"])
    assert results[1]["ok"] is False  # unknown id: nothing is touched
    assert crm.listings["25589"]["Statusid"] == 3
    assert crm.deleted_customers == [5000]
    assert ledger.get(row_id)["deleted_at"]


def test_delete_refuses_when_crm_record_changed(tmp_path, ready, monkeypatch):
    crm, ledger = FakeCRM(), Ledger(tmp_path / "l.db")
    pipeline.submit_listing(_job(), crm, ledger, ready, Settings(max_photos=0))
    crm.listings["25589"]["ID"] = 123  # the code now belongs to a different listing
    monkeypatch.setattr(pipeline, "make_crm", lambda settings: crm)
    result = pipeline.delete_created([ledger.list()[0]["id"]], ledger=ledger)[0]
    assert result["ok"] is False
    assert not any(c[0] == "delete_listing" for c in crm.calls)


def test_delete_keeps_contact_with_other_listings(tmp_path, ready, monkeypatch):
    crm, ledger = FakeCRM(), Ledger(tmp_path / "l.db")
    pipeline.submit_listing(_job(), crm, ledger, ready, Settings(max_photos=0))
    crm._customer_listings[5000] = [{"ID": 777, "Statusid": 1}]  # the office added another listing to this contact
    monkeypatch.setattr(pipeline, "make_crm", lambda settings: crm)
    result = pipeline.delete_created([ledger.list()[0]["id"]], ledger=ledger)[0]
    assert result["ok"] and "contact kept" in en(result["message"])
    assert crm.deleted_customers == []
