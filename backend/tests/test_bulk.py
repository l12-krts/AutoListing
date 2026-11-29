"""Bulk editor (app/bulk.py): search, .xlsx export, preview, and applying only the confirmed batch."""

import copy
import io
import json
import time

import pytest

from app.bulk import (NO_CHANGE, BulkFilters, BulkOperation, BulkService, FieldEdit, clip_pair, edit_value, export_xlsx,
                      new_price, plan_fields, replace_text)
from app.config import Settings
from app.errors import AppError
from app.ledger import Ledger
from app.processing import crm_fields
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
    planned = service.preview(ids, op, crm_factory=lambda: crm)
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


# -- field edits (any field, tag or owner-link text) --------------------------------------

HEATING, ELEVATOR, BEDROOMS = "t:4", "t:30", "t:6"


def _tags(record: dict) -> dict:
    return {t["ID"]: t["TagValue"] for t in record.get("Tags") or [] if t.get("TagValue") not in (None, "", False)}


def test_field_catalog():
    fields = {f["key"]: f for f in BulkService().fields()}
    assert fields["code"]["column"] and not fields["code"]["editable"]
    assert fields["f:CurrentPrice"]["kind"] == "number" and fields["f:CurrentPrice"]["editable"]
    assert fields[HEATING]["kind"] == "choice" and {"value": "Αυτόνομη", "label": "Αυτόνομη"} in fields[HEATING]["options"]
    assert fields[ELEVATOR]["kind"] == "bool" and fields[ELEVATOR]["in_row"]
    assert fields["e:Comments"]["kind"] == "longtext" and not fields["e:Comments"]["in_row"]
    assert not fields["d:CreateDate"]["editable"]
    assert "f:ListingCode" not in fields and "f:Tags" not in fields  # structure, never a field


def test_values_read_the_details_of_the_page_only(xe_raw):
    crm = _crm(xe_raw)
    service = BulkService()
    rows = service.search(crm, BulkFilters(columns=["code", "e:Comments", BEDROOMS]))["rows"]
    assert BEDROOMS in rows[0] and "e:Comments" not in rows[0]  # the grid rows have no owner link: read per page
    reads = []
    get_listing = crm.get_listing
    crm.get_listing = lambda code: reads.append(code) or get_listing(code)

    first = rows[0]["_id"]
    values = service.values(lambda: crm, [first], ["code", "e:Comments"])
    assert reads == [rows[0]["code"]]
    assert values[str(first)]["e:Comments"] == crm.listings[rows[0]["code"]]["EntrustCust"][0]["Comments"]
    assert service.reading == {"done": 1, "total": 1}
    service.values(lambda: crm, [first], ["e:Comments"])
    assert len(reads) == 1  # kept until the next search


def test_field_edits_preview_lists_each_field(xe_raw):
    crm = _crm(xe_raw)
    service = BulkService()
    ids = [r["_id"] for r in service.search(crm, BulkFilters())["rows"]]
    record = next(iter(crm.listings.values()))
    heating = next(v for v in ("Κεντρική", "Ατομικός Λέβητας") if v != crm_fields.raw_value(HEATING, record))
    op = BulkOperation(kind="fields", edits=[
        FieldEdit(field="f:CurrentPrice", action="percent", value=-10),
        FieldEdit(field=HEATING, value=heating),
        FieldEdit(field="e:Comments", action="append", value="Ξανά τηλέφωνο"),
    ])
    planned = service.preview(ids, op, lang="el", crm_factory=lambda: crm)
    change = next(c for c in planned["changes"] if c["id"] == record["ID"])
    assert [f["key"] for f in change["fields"]] == ["f:CurrentPrice", HEATING, "e:Comments"]
    price = change["fields"][0]
    assert price["el"] == "Τιμή (€)" and price["after"] == f"{round(record['CurrentPrice'] * 0.9):,} €".replace(",", ".")
    assert change["fields"][1]["after"] == heating
    remarks = change["fields"][2]
    assert remarks["after"].endswith("Ξανά τηλέφωνο") and remarks["after"].startswith("…")  # long: cut where it changes
    assert "Τιμή (€): " in change["before"] and "Θέρμανση: " in change["after"]


def test_field_edits_change_only_those_fields(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    before = {code: copy.deepcopy(r) for code, r in crm.listings.items()}
    op = BulkOperation(kind="fields", edits=[
        FieldEdit(field="f:CurrentPrice", action="add", value=-5000),
        FieldEdit(field=HEATING, value="Ατομικός Λέβητας"),
        FieldEdit(field="e:Comments", action="append", value="Ξανά τηλέφωνο"),
    ])
    planned, task, ledger = _run(tmp_path, crm, op)
    assert task["state"] == "done" and task["failed"] == 0 and task["done"] == len(before)
    for code, old in before.items():
        new = crm.listings[code]
        assert new["CurrentPrice"] == old["CurrentPrice"] - 5000
        assert _tags(new)[4] == "Ατομικός Λέβητας"
        assert {k: v for k, v in _tags(new).items() if k != 4} == {k: v for k, v in _tags(old).items() if k != 4}
        assert new["EntrustCust"][0]["Comments"] == old["EntrustCust"][0]["Comments"] + "\nΞανά τηλέφωνο"
        assert new["EntrustCust"][0]["Customerid"] == old["EntrustCust"][0]["Customerid"]  # same owner
        assert new["StreetGR"] == old["StreetGR"] and new["Size"] == old["Size"]
        assert crm.agents[new["ID"]]["ServiceAgent"] == 150  # agents kept
    sent = [c[1] for c in crm.calls if c[0] == "update_listing"]
    assert len(sent) == len(before)  # one form save per listing
    assert all(t.get("TagValue") not in (None, "", False) for p in sent for t in p["Tags"])
    log = ledger.bulk_list()
    assert len(log) == len(before) and all(r["operation"] == "fields" and r["status"] == "done" for r in log)
    assert json.loads(log[0]["after"])[HEATING] == "Ατομικός Λέβητας"


def test_field_edits_dry_run_send_nothing(tmp_path, xe_raw):
    crm = _crm(xe_raw)
    before = copy.deepcopy(crm.listings)
    _, task, ledger = _run(tmp_path, crm, BulkOperation(kind="fields", edits=[FieldEdit(field="f:Size", value=999)]),
                           dry_run=True)
    assert task["state"] == "done" and crm.listings == before
    assert not any(c[0] == "update_listing" for c in crm.calls)
    assert all(r["status"] == "dry_run" for r in ledger.bulk_list())


def test_edit_value_helpers():
    price, size = crm_fields.field_info("f:CurrentPrice"), crm_fields.field_info("f:ExchangePercentage")
    assert edit_value(price, FieldEdit(field="f:CurrentPrice", action="add", value=-5000), 100000) == 95000
    assert edit_value(price, FieldEdit(field="f:CurrentPrice", action="percent", value=10), 100000) == 110000
    assert edit_value(price, FieldEdit(field="f:CurrentPrice", action="add", value=5), None) is NO_CHANGE
    assert edit_value(size, FieldEdit(field="f:ExchangePercentage", value="12.5"), None) == 12.5  # decimals stay decimals
    remarks = crm_fields.field_info("e:Comments")
    assert edit_value(remarks, FieldEdit(field="e:Comments", action="append", value="β"), "α") == "α\nβ"
    assert edit_value(remarks, FieldEdit(field="e:Comments", action="prepend", value="β"), "") == "β"
    street = crm_fields.field_info("f:Street_EL")
    assert edit_value(street, FieldEdit(field="f:Street_EL", action="prepend", value="Οδός"), "Ανοίξεως") == "Οδός Ανοίξεως"
    assert edit_value(street, FieldEdit(field="f:Street_EL", action="replace", find="ανοιξεως", replace="Άνοιξης"),
                      "Ανοίξεως") == "Άνοιξης"
    assert edit_value(street, FieldEdit(field="f:Street_EL", action="clear"), "Ανοίξεως") is None
    elevator = crm_fields.field_info(ELEVATOR)
    assert edit_value(elevator, FieldEdit(field=ELEVATOR, value="false"), True) is False
    day = crm_fields.field_info("f:AuctionDate")
    assert edit_value(day, FieldEdit(field="f:AuctionDate", value="2026-12-01"), None) == "2026-12-01T00:00:00Z"
    assert edit_value(day, FieldEdit(field="f:AuctionDate", value="1/12"), None) is NO_CHANGE


def test_tags_hidden_for_the_property_type_are_left_alone():
    # Κουζίνα (113) is hidden for shops (HideForItemTypes), so the form would not save it there.
    record = {"Itemtypeid": 5, "CurrentPrice": 1000,
              "Tags": [{"ID": 113, "TypeID": 1, "TagValue": None, "HideForItemTypes": [5, 6]}]}
    edits = [FieldEdit(field="t:113", value=1), FieldEdit(field="f:CurrentPrice", value=2000)]
    assert [key for key, *_ in plan_fields(record, edits)] == ["f:CurrentPrice"]
    record["Itemtypeid"] = 1
    assert [key for key, *_ in plan_fields(record, edits)] == ["t:113", "f:CurrentPrice"]


@pytest.mark.parametrize("edits", [
    [],
    [FieldEdit(field="d:CreateDate", value="2026-01-01")],  # kept by the CRM itself
    [FieldEdit(field="f:CurrentPrice", action="clear")],  # must keep a value
    [FieldEdit(field=ELEVATOR, action="percent", value=5)],  # not an action for yes/no
    [FieldEdit(field="f:CurrentPrice", action="percent", value=-95)],
    [FieldEdit(field="f:Size", value=1), FieldEdit(field="f:Size", value=2)],  # the same field twice
    [FieldEdit(field="f:Street_EL", action="replace", find=" ")],
    [FieldEdit(field="f:Size", value="abc")],
    [FieldEdit(field="f:AuctionDate", value="tomorrow")],
    [FieldEdit(field="t:9999", value=1)],  # no such tag
])
def test_field_edits_are_checked(edits, xe_raw):
    crm = _crm(xe_raw)
    service = BulkService()
    ids = [r["_id"] for r in service.search(crm, BulkFilters())["rows"]]
    with pytest.raises(AppError) as err:
        service.preview(ids, BulkOperation(kind="fields", edits=edits), crm_factory=lambda: crm)
    assert err.value.code == "BULK_INVALID"


def test_clip_pair_shows_where_long_texts_differ():
    long = "α" * 300
    before, after = clip_pair(long, long + "\nνέο")
    assert after.endswith("\nνέο") and before.startswith("…") and len(after) <= 162
    assert clip_pair("short", "shorter") == ("short", "shorter")
    before, after = clip_pair("x" * 100 + "ΠΑΛΙΟ" + "y" * 300, "x" * 100 + "ΝΕΟ" + "y" * 300)
    assert "ΠΑΛΙΟ" in before and "ΝΕΟ" in after


def test_export_keeps_grid_values_the_full_record_leaves_empty(xe_raw):
    """ListingDetailsFull has ListingAddress / ListingRegion / CustName empty: once any detail column is chosen
    the file must still show the grid row's values, as the table does."""
    from openpyxl import load_workbook

    crm = _crm(xe_raw)
    for code, record in crm.listings.items():
        record.update(ListingAddress="", ListingRegion=None, CustName=None)
        crm.grid[code].update(ListingRegion="Αττική")
    service = BulkService()
    service.search(crm, BulkFilters())
    data = service.export([], ["address", "d:ListingRegion", "owner", "e:Comments"], "el", "https://crm.example",
                          lambda: crm)
    ws = load_workbook(io.BytesIO(data)).active
    first = [c.value for c in ws[2]]
    assert first[:3] == ["Ανοίξεως 5", "Αττική", "@Παπαδόπουλος Γιάννης0"]
    assert first[3]  # the detail column is there too


def test_full_export_writes_every_field_and_photo_into_a_password_protected_file(xe_raw, tmp_path):
    import pyzipper

    crm = _crm(xe_raw)
    first = next(iter(crm.listings.values()))
    # GetListingPhotos records as the CRM sends them: an ImagePath served under /images/user/ (its compressed copy).
    paths = {first["ID"]: ["11_aa.jpg", "11_bb.png", "11_gone.jpg"]}
    crm.listing_photos = lambda listing_id: [{"ID": n, "ImagePath": p, "Name": f"IMG_{n}.jpg"}
                                             for n, p in enumerate(paths.get(listing_id, []))]
    placeholder = b"\xff\xd8\xff no photo"
    crm.files.update({"https://crm.example/images/user/11_aa.jpg": b"\xff\xd8\xff photo one",
                      "https://crm.example/images/user/11_bb.png": b"\x89PNG\r\n\x1a\n two",
                      # a path the CRM does not have is answered with its "no photo" image, not 404
                      "https://crm.example/images/user/11_gone.jpg": placeholder,
                      "https://crm.example/images/user/autolisting-no-such-photo.jpg": placeholder})
    crm.notes[first["ID"]] = ["called the owner"]
    service = BulkService()
    service.search(crm, BulkFilters())

    with pytest.raises(AppError):
        service.start_full_export(lambda: crm, [], "abc", "el", "https://crm.example")  # too short
    task = service.start_full_export(lambda: crm, [], "μυστικό-1", "el", "https://crm.example")
    for _ in range(300):
        if task.state != "running":
            break
        time.sleep(0.01)
    snap = task.snapshot()
    assert snap["state"] == "done", snap
    assert snap["done"] == len(crm.listings) and snap["failed"] == 0 and snap["photos"] == 2
    assert task.path.suffix == ".alx" and task.path.exists()

    with pyzipper.AESZipFile(task.path) as zf:
        with pytest.raises(RuntimeError):
            zf.read("manifest.json")  # encrypted: no password, no contents
        zf.setpassword("μυστικό-1".encode())
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["format"] == "autolisting-export" and manifest["listing_count"] == len(crm.listings)
        entry = next(e for e in manifest["listings"] if e["code"] == first["ListingCode"])
        doc = json.loads(zf.read(f"{entry['folder']}/listing.json"))
        assert [p["file"] for p in doc["photos"]] == ["photos/01.jpg", "photos/02.png"]
        assert [p["image_path"] for p in doc["photos"]] == ["11_aa.jpg", "11_bb.png"]
        assert entry["photos"] == 2 and entry["photos_listed"] == 3
        assert any("missing in the CRM" in p for p in entry["problems"])
        assert zf.read(f"{entry['folder']}/photos/01.jpg") == b"\xff\xd8\xff photo one"
        assert doc["crm"]["listing"]["ListingCode"] == first["ListingCode"]  # the CRM's own record, unchanged
        assert doc["values"]["address"] == "Ανοίξεως 5" and doc["values"]["f:CurrentPrice"] == first["CurrentPrice"]
        assert set(manifest_keys := {f["key"] for f in manifest["fields"]}) == set(doc["values"])
        assert BEDROOMS in manifest_keys
        assert doc["owner"]["Firstname"] == "Γιάννης0" and doc["notes"] == [{"Note": "called the owner"}]
        assert doc["agents"]["ServiceAgent"] == {"id": 150, "name": "ΚΑΡΑΤΑΣΙΟΣ"}
        assert "README.txt" in zf.namelist()
    assert not any(c[0].startswith("AdminSvc::Update") for c in crm.calls)  # read-only


def test_full_export_can_be_cancelled(xe_raw):
    crm = _crm(xe_raw)
    service = BulkService()
    service.search(crm, BulkFilters())
    slow = crm.get_listing
    crm.get_listing = lambda code: time.sleep(0.05) or slow(code)
    task = service.start_full_export(lambda: crm, [], "pass1234", "en", "")
    task.cancel.set()
    for _ in range(300):
        if task.state != "running":
            break
        time.sleep(0.01)
    assert task.state == "cancelled" and task.path is None
