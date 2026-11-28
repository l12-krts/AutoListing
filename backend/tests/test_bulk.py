"""Bulk editor (app/bulk.py): search, .xlsx export, preview, and applying only the confirmed batch."""

import io
import time

import pytest

from app.bulk import BulkFilters, BulkOperation, BulkService, export_xlsx, new_price, replace_text
from app.config import Settings
from app.errors import AppError
from app.ledger import Ledger
from app.processing.normalize import normalize

from .fakes import FakeCRM, crm_record


def _crm(xe_raw) -> FakeCRM:
    crm = FakeCRM()
    for i, raw in enumerate(xe_raw):
        listing = normalize("xe", raw)
        listing.location.street = "Ανοίξεως"
        record = crm_record(listing, code=str(24000 + i), listing_id=1 + i, customer_id=70 + i)
        record.update(Statusid=10, OwnerID=115)
        crm.listings[record["ListingCode"]] = record
        crm.grid[record["ListingCode"]] = {"CustID": 70 + i, "CustName": f"@Παπαδόπουλος Γιάννης{i}",
                                           "ListingAddress": "Ανοίξεως 5", "CreateDate": "2026-11-01T00:00:00Z"}
        crm.agents[record["ID"]] = {"ServiceAgent": 150, "PhotosAgent": None, "EntrustOrderAgent": None, "VideoAgent": None}
        crm.contacts[70 + i] = {"Customerid": 70 + i, "Lastname": "@Παπαδόπουλος", "Firstname": f"Γιάννης{i}",
                                "Mobile": "6900000000", "Email": None, "SalutationID": 0, "Status": 1, "LanguageID": "1"}
    return crm


def _wait(service: BulkService):
    for _ in range(200):
        if service.task.state != "running":
            return service.task.snapshot()
        time.sleep(0.01)
    raise AssertionError("bulk task did not finish")


def _run(tmp_path, crm, op, ids=None, dry_run=False):
    service = BulkService()
    found = service.search(crm, BulkFilters())
    ids = ids or [r["_id"] for r in found["rows"]]
    planned = service.preview(ids, op)
    ledger = Ledger(tmp_path / "l.db")
    service.apply(crm, ledger, Settings(dry_run=dry_run), planned["token"], len(planned["changes"]))
    return planned, _wait(service), ledger


def test_search_filters_and_columns(xe_raw):
    crm = _crm(xe_raw)
    found = BulkService().search(crm, BulkFilters(price_min=200000))
    assert found["rows"] and all(r["price"] >= 200000 for r in found["rows"])
    assert {"code", "owner", "agent", "link"} <= set(found["rows"][0])
    assert found["rows"][0]["agent"] == "AUTOLISTING"  # the agent's name, not the id
    assert crm.calls[0] == ("search_listings_page", {"PriceFrom": 200000})


def test_export_xlsx_has_the_chosen_columns(xe_raw):
    from openpyxl import load_workbook

    crm = _crm(xe_raw)
    rows = list(crm.listings.values())
    data = export_xlsx(rows, ["code", "price", "owner"], "el")
    ws = load_workbook(io.BytesIO(data)).active
    assert [c.value for c in ws[1]] == ["Κωδικός", "Τιμή (€)", "Ιδιοκτήτης"]
    assert ws.cell(row=2, column=1).value == "24000" and ws.max_row == len(rows) + 1


def test_price_and_text_helpers():
    assert new_price(400000, BulkOperation(kind="price", price_mode="percent", value=-5)) == 380000
    assert new_price(400000, BulkOperation(kind="price", price_mode="amount", value=-10000)) == 390000
    assert new_price(None, BulkOperation(kind="price", price_mode="set", value=99000)) == 99000
    assert replace_text("Ανοίξεως 5", "ανοιξεως", "Άνοιξης") == "Άνοιξης 5"  # whatever the case and accents


def test_price_change_saves_only_the_price_and_logs_it(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    before = {code: dict(r) for code, r in crm.listings.items()}
    planned, task, ledger = _run(tmp_path, crm, BulkOperation(kind="price", price_mode="percent", value=-10))
    assert task["state"] == "done" and task["failed"] == 0 and task["done"] == len(planned["changes"])
    for code, old in before.items():
        new = crm.listings[code]
        assert new["CurrentPrice"] == round(old["CurrentPrice"] * 0.9)
        assert new["StreetGR"] == old["StreetGR"] and new["Tags"] == old["Tags"]  # nothing else
        assert crm.agents[new["ID"]]["ServiceAgent"] == 150  # agents kept
    log = ledger.bulk_list()
    assert len(log) == len(before) and all(r["status"] == "done" and r["operation"] == "price" for r in log)
    assert '"CurrentPrice"' in log[0]["before"]


def test_street_find_and_replace(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    planned, task, _ = _run(tmp_path, crm, BulkOperation(kind="street", find="ανοιξεως", replace="Άνοιξης"))
    assert planned["changes"][0]["after"] == "Άνοιξης 5"
    assert task["state"] == "done" and all(r["StreetGR"] == "Άνοιξης" for r in crm.listings.values())


def test_status_and_agent_use_the_crms_mass_methods(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    _, task, _ = _run(tmp_path, crm, BulkOperation(kind="status", status_id=2))
    assert task["state"] == "done" and all(r["Statusid"] == 2 for r in crm.listings.values())
    _, task, _ = _run(tmp_path, crm, BulkOperation(kind="owner_agent", agent_id=150))
    assert task["state"] == "done" and all(r["OwnerID"] == 150 for r in crm.listings.values())
    assert not any(c[0].startswith("AdminSvc::SendTo") for c in crm.calls)


def test_contact_names_office_format(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    planned, task, _ = _run(tmp_path, crm, BulkOperation(kind="contact_name", office_format=True))
    assert planned["changes"][0]["after"].startswith("@ΠΑΠΑΔΟΠΟΥΛΟΣ")
    assert task["state"] == "done"
    assert crm.contacts[70]["Lastname"] == "@ΠΑΠΑΔΟΠΟΥΛΟΣ" and crm.contacts[70]["Mobile"] == "6900000000"


def test_delete_and_dry_run(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    _, task, ledger = _run(tmp_path, crm, BulkOperation(kind="delete"), dry_run=True)
    assert task["state"] == "done" and all(r["Statusid"] == 10 for r in crm.listings.values())
    assert all(r["status"] == "dry_run" for r in ledger.bulk_list())
    _, task, _ = _run(tmp_path, crm, BulkOperation(kind="delete"))
    assert all(r["Statusid"] == 3 for r in crm.listings.values())


def test_apply_needs_the_matching_confirmation(xe_raw, tmp_path):
    crm = _crm(xe_raw)
    service = BulkService()
    ids = [r["_id"] for r in service.search(crm, BulkFilters())["rows"]]
    planned = service.preview(ids, BulkOperation(kind="status", status_id=2))
    with pytest.raises(AppError) as err:
        service.apply(crm, Ledger(tmp_path / "l.db"), Settings(), planned["token"], 999)
    assert err.value.code == "BULK_CONFIRM"
    with pytest.raises(AppError):  # a preview is used once
        service.apply(crm, Ledger(tmp_path / "l.db"), Settings(), planned["token"], len(planned["changes"]))
    with pytest.raises(AppError) as err:
        service.preview([123456], BulkOperation(kind="delete"))  # not in the last search
    assert err.value.code == "BULK_STALE"
