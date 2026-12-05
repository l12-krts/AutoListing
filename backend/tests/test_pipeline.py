import pytest

from app import pipeline
from app.config import Settings
from app.errors import AppError
from app.i18n import en
from app.ledger import Ledger
from app.models import Area, SearchCriteria
from app.processing.normalize import normalize

from .fakes import FakeCRM, crm_record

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
    # the phone is looked up once more just before the contact is created
    assert kinds[:5] == ["find_customers", "find_customers", "create_customer", "create_listing", "add_listing_note"]  # phone, e-mail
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


def test_manual_upload_updates_the_same_property_instead_of_adding_it_twice(tmp_path, monkeypatch, xe_raw,
                                                                            spitogatos_raw):
    from app.processing.links import parse_links

    xe_chalandri, xe_melissia = xe_raw
    spitogatos = spitogatos_raw[0]  # 102 m², 389.000 €, owner 6900000000
    crm = FakeCRM(customers={"6900000000": [{"Customerid": 77, "Lastname": "ΠΑΠΑΣ", "Firstname": "ΝΙΚΟΣ"}]})
    # The spitogatos ad was added once before (code 25000); the CRM still has it at a higher price.
    earlier = normalize("spitogatos", spitogatos)
    crm.listings["25000"] = {**crm_record(earlier, code="25000"), "CurrentPrice": 420000.0}
    ledger = Ledger(tmp_path / "l.db")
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
    updated = by_uid["spitogatos:19781355"]
    assert updated.status == "updated" and updated.crm.listing_code == "25000"
    assert crm.listings["25000"]["CurrentPrice"] == 389000
    assert by_uid[f"xe:{xe_chalandri['summary']['id']}"].status == "submitted"
    gone = by_uid["spitogatos:12345678"]
    assert gone.status == "failed" and "no longer" in en(gone.status_reason)
    melissia = by_uid[f"xe:{xe_melissia['summary']['id']}"]  # not in the fake CRM's locations
    assert melissia.status == "failed" and "CRM location" in en(melissia.status_reason)

    kinds = [c[0] for c in crm.calls]
    assert kinds.count("create_listing") == 1 and kinds.count("update_listing") == 1
    assert job.summary["created"] == 1 and job.summary["updated"] == 1
    assert job.summary["failed"] == 2 and job.summary["read"] == 3
    statuses = [r["status"] for r in ledger.list() if r["uid"] == "spitogatos:19781355"]
    assert len(statuses) == 2  # the earlier creation and this update


def test_manual_upload_needs_a_link():
    with pytest.raises(AppError) as err:
        pipeline.JobManager().start_manual("https://www.google.com/ nothing here")
    assert err.value.code == "NO_LINKS"


# --- one contact per owner, updates of listings already in the CRM -------------------------

def _photo(kind: int) -> bytes:
    """A small JPEG with its own picture (0: dark→light, 1: light→dark, 2: stripes, 3: blocks)."""
    import io

    from PIL import Image

    img = Image.new("L", (180, 120))
    img.putdata([
        (x * 255 // 180) if kind == 0 else (255 - x * 255 // 180) if kind == 1
        else (255 if (x // 20) % 2 else 0) if kind == 2 else (255 if (x // 45 + y // 40) % 2 else 30)
        for y in range(120) for x in range(180)
    ])
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=85)
    return out.getvalue()


@pytest.fixture
def photos(monkeypatch):
    """Ad photo addresses ".../<n>.jpg" download as picture n; "...-small/<n>.jpg" is the same picture smaller."""
    def download(url):
        import io

        from PIL import Image

        n = int(url.rsplit("/", 1)[-1].split(".")[0])
        content = _photo(n)
        if "-small" in url:  # the same picture re-encoded at another size, as another site would serve it
            out = io.BytesIO()
            Image.open(io.BytesIO(content)).resize((90, 60)).save(out, "JPEG", quality=60)
            content = out.getvalue()
        return content, f"{n}.jpg"

    monkeypatch.setattr(pipeline, "_download", download)


def test_one_contact_for_all_listings_of_an_owner(tmp_path, spitogatos_raw):
    """The owner's second listing used to fail: the CRM refuses a second contact with the same phone."""
    first, second = (normalize("spitogatos", raw) for raw in spitogatos_raw)
    for listing in (first, second):
        listing.crm.region_id, listing.crm.county_id, listing.crm.city_id = 2, 11, 1107
    assert first.owner.phone == second.owner.phone
    crm, ledger, job = FakeCRM(), Ledger(tmp_path / "l.db"), _job()
    created, updated, failed = pipeline._create_listings(job, crm, ledger, [first, second], Settings(max_photos=0))

    assert (created, updated, failed) == (2, 0, 0)
    assert [c[0] for c in crm.calls].count("create_customer") == 1
    assert first.crm.customer_id == second.crm.customer_id == 5000
    # both rows own the contact, so clean-up deletes it only with the owner's last listing
    assert [r["customer_created"] for r in ledger.list()] == [1, 1]


def test_a_contact_made_since_the_search_is_linked(tmp_path, ready):
    crm = FakeCRM(customers={"6900000000": [{"Customerid": 88, "Lastname": "@ΙΔΙΩΤΗΣ"}]})
    pipeline.submit_listing(_job(), crm, Ledger(tmp_path / "l.db"), ready, Settings(max_photos=0), contacts={})
    assert "create_customer" not in [c[0] for c in crm.calls]
    assert ready.crm.customer_id == 88 and ready.crm.customer_created is False


def test_newer_ad_updates_the_crm_listing(tmp_path, spitogatos_raw, photos):
    from app.processing.enrich import DuplicateChecker

    crm, ledger = FakeCRM(), Ledger(tmp_path / "l.db")
    old = normalize("spitogatos", spitogatos_raw[0])
    old.crm.region_id, old.crm.county_id, old.crm.city_id = 2, 11, 1107
    old.images = ["https://img.example/0.jpg", "https://img.example/1.jpg"]
    pipeline.submit_listing(_job(), crm, ledger, old, Settings(max_photos=10), contacts={})
    code = old.crm.listing_code
    crm.customers = {"6900000000": [{"Customerid": 5000}]}
    crm._customer_listings = {5000: [{"ID": old.crm.listing_id, "ListingCode": code, "Size": 102,
                                      "ListingTypeDescription": "Πώληση"}]}

    # The owner posts the property again: cheaper, on spitogatos with a new ad id, with one new photo
    # (the other two are the same pictures, served smaller).
    raw = {**spitogatos_raw[0], "detail": {**spitogatos_raw[0]["detail"], "id": 99999999, "price": 350000}}
    new = normalize("spitogatos", raw)
    new.crm.region_id, new.crm.county_id, new.crm.city_id = 2, 11, 1107
    new.images = ["https://img.example-small/0.jpg", "https://img.example-small/1.jpg", "https://img.example/2.jpg"]
    DuplicateChecker(crm, ledger).check(new)
    assert new.status == "found" and new.crm.existing_listing_code == code
    assert "350.000 €" in en(new.status_reason)

    job = _job()
    created, updated, failed = pipeline._create_listings(job, crm, ledger, [new], Settings(max_photos=10))
    assert (created, updated, failed) == (0, 1, 0)
    assert new.status == "updated" and new.crm.listing_code == code
    assert [c[0] for c in crm.calls].count("create_listing") == 1  # no second listing
    record = crm.listings[code]
    assert record["CurrentPrice"] == 350000 and record["Statusid"] == 10
    remarks = record["EntrustCust"][0]["Comments"]
    assert remarks.startswith(f"{new.source_url}\n") or remarks.split("\n")[1] == new.source_url  # new link on top
    assert remarks.endswith(old.description.replace("\n", "  "))  # the earlier remarks kept below
    assert record["EntrustCust"][0]["Customerid"] == 5000
    assert len(crm.photos[old.crm.listing_id]) == 3  # only the new picture was added
    note = [c for c in crm.calls if c[0] == "add_listing_note"][-1][2]
    assert "389.000 € → 350.000 €" in note and "Νέες φωτογραφίες: 1" in note
    row = ledger.list()[0]
    assert row["action"] == "updated" and row["crm_listing_code"] == code and not job.warnings

    # The clean-up never deletes a listing AutoListing only updated.
    monkeypatch_crm = pipeline.make_crm
    try:
        pipeline.make_crm = lambda settings: crm
        result = pipeline.delete_created([row["id"]], ledger=ledger)[0]
    finally:
        pipeline.make_crm = monkeypatch_crm
    assert result["ok"] is False and "only updated" in en(result["message"])
    assert crm.listings[code]["Statusid"] == 10


def test_updates_stop_when_the_crm_changes_more_than_planned(tmp_path, spitogatos_raw):
    crm, ledger = FakeCRM(), Ledger(tmp_path / "l.db")
    listings = []
    for n, code in enumerate(("24000", "24001")):
        listing = normalize("spitogatos", spitogatos_raw[0])
        listing.uid = f"spitogatos:{n}"
        listing.images = []
        crm.listings[code] = crm_record(listing, code=code, listing_id=n + 1)
        listing.price = 300000 + n
        listing.crm.existing_listing_id, listing.crm.existing_listing_code = n + 1, code
        listings.append(listing)
    real_update = crm.update_listing

    def careless_update(payload):  # a CRM that also resets the status
        real_update(payload)
        crm.listings[str(payload["ListingCode"])]["Statusid"] = 1

    crm.update_listing = careless_update
    job = _job()
    created, updated, failed = pipeline._create_listings(job, crm, ledger, listings, Settings(max_photos=0))
    assert (updated, failed) == (1, 1)
    assert job.updates_stopped and job.warnings[0]["code"] == "UPDATE_CHANGED_MORE"
    assert "Statusid: 10 → 1" in job.warnings[0]["details"]
    assert listings[1].status == "failed" and "stopped" in en(listings[1].status_reason)
    assert crm.listings["24001"]["CurrentPrice"] != 300001  # the second listing was not touched


def test_a_newer_ad_with_nothing_new_is_skipped(tmp_path, spitogatos_raw):
    from app.processing.enrich import DuplicateChecker

    listing = normalize("spitogatos", spitogatos_raw[0])
    listing.crm.region_id, listing.crm.county_id, listing.crm.city_id = 2, 11, 1107
    listing.images = []
    crm = FakeCRM(customers={"6900000000": [{"Customerid": 77}]},
                  customer_listings={77: [{"ID": 1, "ListingCode": "24000", "Size": 102}]})
    crm.listings["24000"] = crm_record(listing)
    DuplicateChecker(crm, Ledger(tmp_path / "l.db")).check(listing)
    assert listing.status == "duplicate" and "nothing new" in en(listing.status_reason)
    assert listing.crm.url and listing.crm.existing_listing_id is None
