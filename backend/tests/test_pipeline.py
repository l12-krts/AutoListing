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


# --- manual upload ----------------------------------------------------------------------

class _FakeBrowser:
    def __init__(self, settings, cancel=None):
        self.closed = False

    def start(self):
        pass

    def close(self):
        self.closed = True


def _fake_scraper(raws: dict):
    class FakeScraper:
        def __init__(self, browser, report=None, notify=None):
            pass

        def open(self):
            pass

        def details(self, summary):
            # Like spitogatos.gr, an unknown ad comes back empty.
            return raws.get(summary["id"]) or {"summary": summary, "detail": {}}

    return FakeScraper


def test_manual_upload_skips_every_duplicate_check(tmp_path, monkeypatch, xe_raw, spitogatos_raw):
    from app.processing.links import parse_links

    xe_chalandri, xe_melissia = xe_raw
    spitogatos = spitogatos_raw[0]  # 102 m², 389.000 €, owner 6900000000
    crm = FakeCRM(
        customers={"6900000000": [{"Customerid": 77, "Lastname": "ΠΑΠΑΣ", "Firstname": "ΝΙΚΟΣ"}]},
        # A search would skip the spitogatos ad: its owner already has this property in the CRM.
        customer_listings={77: [{"ID": 1, "ListingCode": "24000", "Size": 102, "CurrentPrice": 389000,
                                 "ListingTypeDescription": "Πώληση"}]},
    )
    ledger = Ledger(tmp_path / "l.db")
    # ... and it was added once before.
    row = ledger.start(uid="spitogatos:19781355", source="spitogatos", source_url="u", summary="s", owner="o",
                       job_id="old", test_run=False)
    ledger.update(row, crm_listing_id=1, crm_listing_code="25000", status="submitted")

    monkeypatch.setattr(pipeline, "BrowserSession", _FakeBrowser)
    monkeypatch.setattr(pipeline, "make_crm", lambda settings: crm)
    monkeypatch.setattr(pipeline, "settings_store", type("S", (), {"get": staticmethod(lambda: Settings(max_photos=1))}))
    monkeypatch.setattr(pipeline, "SCRAPERS", {
        "xe": _fake_scraper({r["summary"]["id"]: r for r in xe_raw}),
        "spitogatos": _fake_scraper({str(spitogatos["summary"]["id"]): spitogatos}),
    })

    links, rejected = parse_links(f"""
        {xe_chalandri["summary"]["url"]}
        https://www.spitogatos.gr/aggelia/1119781355
        https://www.spitogatos.gr/aggelia/1112345678
        {xe_melissia["summary"]["url"]}
    """)
    job = pipeline.Job(SearchCriteria(), kind="manual", links=[l.url for l in links])
    pipeline.run_manual(job, links, rejected, ledger)

    assert job.state == "done"
    by_uid = {l.uid: l for l in job.listings.values()}
    added = by_uid["spitogatos:19781355"]
    assert added.status == "submitted" and added.crm.customer_id == 77  # existing contact linked
    assert by_uid[f"xe:{xe_chalandri['summary']['id']}"].status == "submitted"
    gone = by_uid["spitogatos:12345678"]
    assert gone.status == "failed" and "no longer" in en(gone.status_reason)
    melissia = by_uid[f"xe:{xe_melissia['summary']['id']}"]  # not in the fake CRM's locations
    assert melissia.status == "failed" and "CRM location" in en(melissia.status_reason)

    kinds = [c[0] for c in crm.calls]
    assert kinds.count("create_listing") == 2 and "create_customer" not in kinds
    assert job.summary == {"links": 4, "read": 3, "created": 2, "failed": 2, "dry_run": False}
    assert [s["status"] for s in job.steps.values()] == ["done", "done", "warning", "warning", "done"]
    assert len([r for r in ledger.list() if r["uid"] == "spitogatos:19781355"]) == 2


def test_manual_upload_needs_a_link():
    with pytest.raises(AppError) as err:
        pipeline.JobManager().start_manual("https://www.google.com/ nothing here")
    assert err.value.code == "NO_LINKS"
