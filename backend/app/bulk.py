"""Bulk editor: find CRM listings with filters, download them as .xlsx, and change many of them at once.

Unlike the search pipeline, this tool changes records the office entered by hand, so it works in three steps:

1. ``search``: the CRM's own listing search (``EstateSvc::SearchRequest``, the panel's grid), read-only.
2. ``preview``: every change it would make, record by record ("before → after"), nothing sent.
3. ``apply``: only the previewed batch, after the user confirmed it with the number of changes. Each record
   is read back afterwards; a listing saved through the edit form that changed more than planned stops the
   batch. Every change is written to the ledger's ``bulk_changes`` table with the value before it.

The operations are the ones the CRM panel offers on its grid (status, responsible agent, service agent,
delete), contact names, and ``fields``: any editable field of the edit form, the owner link's remarks and
directions, and any attribute tag (``processing/crm_fields.py``), several at once, saved in one form save per
listing. The table and the .xlsx file can show any of those fields; the ones the grid rows lack are read with
ListingDetailsFull (several at a time, cached until the next search). It never calls a portal-sync method.
"""

from __future__ import annotations

import copy
import io
import json
import logging
import queue
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Literal, Optional

from pydantic import BaseModel, Field

from .config import Settings
from .entry.crm import CRMClient
from .errors import AppError
from .i18n import L, Text, en
from .ledger import Ledger
from .models import Area
from .processing import crm_fields
from .processing.update import (_TEXT_KEYS, AGENT_KEYS, UpdatePlan, _same, form_payload, has_value, read_key,
                                single_entrustment, unexpected_changes)
from .processing.vocab import CRM_STATUS_DELETED, strip_accents

if TYPE_CHECKING:
    from .full_export import ExportTask

log = logging.getLogger("autolisting.bulk")

# The CRM's listing statuses (the panel's ``ListingStatus`` list, in its order). 3 = deleted is not offered.
STATUSES: list[tuple[int, str]] = [
    (9, "Προσωρινό"), (21, "Αίτημα Ανάθεσης"), (33, "Ενεργό προς Έγκριση"), (1, "Ενεργό (Διαθέσιμο)"),
    (10, "Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)"), (7, "Προκαταβολή"), (14, "Υπό Διαπραγμάτευση"),
    (35, "Προφορική Εκτίμηση"), (18, "Ταλαντευόμενο"), (19, "Κτηματολόγιο"), (37, "Δασικό"), (6, "Σε Αναμονή"),
    (2, "Ανενεργό"), (5, "Ακυρώθηκε/Διπλοεγγραφή"), (34, "Άκυρη Αγγελία/Αίτημα"), (4, "Χάθηκε"),
    (30, "Δεν προσφέρεται"), (36, "Ιδιόχρηση"), (8, "Έκλεισε (Επιτυχής συναλλαγή)"), (27, "Πουλήθηκε"),
    (28, "Μισθώθηκε"), (38, "Από Μετάφορά Ενεργό"), (39, "Από Μετάφορά Ανενεργό"), (15, "Διεκπεραίωση από τρίτους"),
    (11, "Αγγελία"),
]
STATUS_NAMES = dict(STATUSES)

MAX_RESULTS = 10000
PAGE = 200
DETAIL_WORKERS = 6  # ListingDetailsFull reads at a time


def _day(value) -> str:
    return str(value or "")[:10]


def _coord(row: dict, real: str, public: str) -> str:
    return str(row.get(real) or row.get(public) or "")


# Columns of the results table and the .xlsx file: key → (English, Greek, value of a SearchRequest row).
COLUMNS: dict[str, tuple[str, str, Callable[[dict, dict], object]]] = {
    "code": ("Code", "Κωδικός", lambda r, _: r.get("ListingCode")),
    "status": ("Status", "Κατάσταση", lambda r, _: STATUS_NAMES.get(r.get("Statusid"), r.get("Statusid"))),
    "transaction": ("Sale/Rent", "Σκοπός", lambda r, _: r.get("ListingTypeDescription")),
    "type": ("Property type", "Τύπος ακινήτου", lambda r, _: r.get("ItemTypeDescription")),
    "price": ("Price (€)", "Τιμή (€)", lambda r, _: r.get("CurrentPrice")),
    "size": ("Size (m²)", "Εμβαδόν (τ.μ.)", lambda r, _: r.get("Size")),
    "price_sqm": ("Price per m² (€)", "Τιμή ανά τ.μ. (€)",
                  lambda r, _: round(r["PricePerSqm"]) if isinstance(r.get("PricePerSqm"), (int, float)) else None),
    "county": ("County", "Νομός", lambda r, _: r.get("ListingCounty")),
    "city": ("Municipality", "Δήμος", lambda r, _: r.get("ListingCity")),
    "district": ("Neighbourhood", "Περιοχή", lambda r, _: r.get("ListingDistrict")),
    "address": ("Address", "Διεύθυνση", lambda r, _: r.get("ListingAddress")),
    "owner": ("Owner", "Ιδιοκτήτης", lambda r, _: r.get("CustName")),
    "owner_phone": ("Owner's mobile", "Κινητό ιδιοκτήτη", lambda r, _: r.get("CustMobile")),
    "agent": ("Responsible agent", "Υπεύθυνος", lambda r, ctx: ctx.get("agents", {}).get(r.get("OwnerID"), r.get("OwnerID"))),
    "created": ("Created", "Καταχώρηση", lambda r, _: _day(r.get("CreateDate"))),
    "modified": ("Last change", "Τελευταία αλλαγή", lambda r, _: _day(r.get("LastModifiedDate"))),
    "last_contact": ("Last contact", "Τελευταία επικοινωνία", lambda r, _: _day(r.get("LastContactDate"))),
    "lat": ("Latitude", "Γεωγρ. πλάτος", lambda r, _: _coord(r, "Latitudereal", "Latitude")),
    "lng": ("Longitude", "Γεωγρ. μήκος", lambda r, _: _coord(r, "Longitudereal", "Longitude")),
    "link": ("CRM link", "Σύνδεσμος CRM", lambda r, ctx: f"{ctx.get('base_url', '')}/panel/edit/{r.get('ListingCode')}"),
}
DEFAULT_COLUMNS = ["code", "status", "transaction", "type", "price", "size", "city", "district", "address", "owner",
                   "owner_phone", "agent", "created"]


def known_column(key: str) -> bool:
    return key in COLUMNS or (":" in key and crm_fields.field_info(key) is not None)


def column_label(key: str, lang: str) -> str:
    if key in COLUMNS:
        return COLUMNS[key][1 if lang == "el" else 0]
    info = crm_fields.field_info(key) or {}
    return info.get("el" if lang == "el" else "en") or key


def column_value(key: str, record: dict, context: dict, lang: str = "el"):
    """The value of a column (computed column or catalog field) for a record, as the table and file show it."""
    if key in COLUMNS:
        return COLUMNS[key][2](record, context)
    if ":" in key:
        return crm_fields.display(key, crm_fields.raw_value(key, record), lang, context)
    return None


def field_catalog() -> list[dict]:
    return crm_fields.catalog({k: (v[0], v[1]) for k, v in COLUMNS.items()})


class BulkFilters(BaseModel):
    transaction: Optional[int] = None  # 1 sale, 2 rent
    statuses: list[int] = Field(default_factory=list)
    areas: list[Area] = Field(default_factory=list)
    price_min: Optional[float] = None
    price_max: Optional[float] = None
    size_min: Optional[float] = None
    size_max: Optional[float] = None
    agent_id: Optional[int] = None  # Υπεύθυνος
    created_from: Optional[str] = None  # YYYY-MM-DD
    created_to: Optional[str] = None
    address: Optional[str] = None
    owner: Optional[str] = None  # owner name or phone contains
    limit: int = 1000
    columns: list[str] = Field(default_factory=list)  # the columns the answer's rows carry (default: COLUMNS)
    lang: str = "el"


OperationKind = Literal["price", "status", "owner_agent", "service_agent", "street", "contact_name", "delete", "fields"]
EditAction = Literal["set", "clear", "replace", "prepend", "append", "add", "percent"]

# What each kind of field can do.
ACTIONS: dict[str, tuple[str, ...]] = {
    "number": ("set", "add", "percent", "clear"), "decimal": ("set", "add", "percent", "clear"),
    "text": ("set", "replace", "prepend", "append", "clear"), "longtext": ("set", "replace", "prepend", "append", "clear"),
    "bool": ("set",), "choice": ("set", "clear"), "date": ("set", "clear"),
}
# Fields that must keep a value.
_REQUIRED = {"f:CurrentPrice", "f:ListingTypeID"}
# Read-only values the CRM works out again when a field changes (so they may change with it).
_DERIVED = {
    "ListingTypeID": {"ListingTypeDescription", "ListingType", "ListingUrl"},
    **{k: {"ListingAddress", "LocDescription", "LocDescriptionShort", "ListingUrl"}
       for k in ("Street_EL", "Street_EN", "Streetno", "Zipcode", "PublicStreet")},
}


class FieldEdit(BaseModel):
    field: str  # a catalog key: f:<form key>, e:<owner link key>, t:<tag id>
    action: EditAction = "set"
    value: Any = None
    find: str = ""
    replace: str = ""


class BulkOperation(BaseModel):
    kind: OperationKind
    price_mode: Literal["set", "percent", "amount"] = "percent"
    value: Optional[float] = None  # the new price, a % (−10 = 10% less) or an amount (−5000)
    status_id: Optional[int] = None
    agent_id: Optional[int] = None
    find: str = ""
    replace: str = ""
    office_format: bool = False  # contact names: capitals without accents, as the office writes them
    edits: list[FieldEdit] = Field(default_factory=list)  # kind "fields"


def search_filters(f: BulkFilters) -> dict:
    """The panel grid's filter payload for these filters."""
    q: dict = {}
    if f.transaction:
        q["ListingTypeID"] = f.transaction
    if f.statuses:
        q["SpecificStatuses"] = sorted(set(f.statuses))
    for key, ids in (("Regions", "region_id"), ("Counties", "county_id"), ("Cities", "city_id"), ("Districts", "district_id")):
        values = sorted({getattr(a, ids) for a in f.areas if _area_level(a) == ids and getattr(a, ids)})
        if values:
            q[key] = values
    if f.price_min:
        q["PriceFrom"] = f.price_min
    if f.price_max:
        q["PriceTo"] = f.price_max
    if f.size_min:
        q["SizeFrom"] = int(f.size_min)
    if f.size_max:
        q["SizeTo"] = int(f.size_max)
    if f.agent_id:
        q["AgentID"] = f.agent_id
    if f.created_from:
        q["FromDate"] = f"{f.created_from}T12:00:00.000Z"
    if f.created_to:
        q["ToDate"] = f"{f.created_to}T12:00:00.000Z"
    if f.address:
        q["Address"] = f.address
    return q


def _area_level(area: Area) -> str:
    """The most specific CRM level an area is (the panel filters a neighbourhood by district, a town by city)."""
    for level in ("district_id", "city_id", "county_id", "region_id"):
        if getattr(area, level):
            return level
    return ""


def _fold(text) -> str:
    return strip_accents(str(text or "")).lower()


def matches(row: dict, f: BulkFilters) -> bool:
    """The same filters checked on a row (the CRM's answer is checked too, and some are only checked here)."""
    if _int(row.get("Statusid")) == CRM_STATUS_DELETED:
        return False
    if f.transaction and _int(row.get("Listingtypeid")) not in (None, f.transaction):
        return False
    if f.statuses and _int(row.get("Statusid")) not in f.statuses:
        return False
    price, size = _num(row.get("CurrentPrice")), _num(row.get("Size"))
    if f.price_min and (price is None or price < f.price_min) or f.price_max and (price is None or price > f.price_max):
        return False
    if f.size_min and (size is None or size < f.size_min) or f.size_max and (size is None or size > f.size_max):
        return False
    created = _day(row.get("CreateDate"))
    if f.created_from and created and created < f.created_from or f.created_to and created and created > f.created_to:
        return False
    if f.agent_id and _int(row.get("OwnerID")) not in (None, f.agent_id):
        return False
    if f.owner:
        needle = _fold(f.owner)
        digits = re.sub(r"\D", "", f.owner)
        if needle not in _fold(row.get("CustName")) and not (digits and digits in re.sub(r"\D", "", str(row.get("CustMobile") or ""))):
            return False
    return True


def search(crm: CRMClient, f: BulkFilters, progress: Optional[Callable[[int, Optional[int]], None]] = None) -> dict:
    """The CRM listings matching ``f`` (read-only): {"rows": [...], "total": n, "truncated": bool}."""
    limit = max(1, min(f.limit or 1000, MAX_RESULTS))
    query = search_filters(f)
    rows: list[dict] = []
    seen: set = set()
    offset, total = 0, None
    while len(rows) < limit:
        page = crm.search_listings_page(query, offset=offset, limit=PAGE)
        items = page.get("Listings") or []
        total = page.get("TotalCount") if total is None else total
        for row in items:
            if row.get("ID") in seen or not matches(row, f):
                continue
            seen.add(row.get("ID"))
            rows.append(row)
        offset += len(items)
        if progress:
            progress(offset, total)
        if not items or not page.get("HasMore") or (total is not None and offset >= total):
            break
    truncated = len(rows) >= limit and (total or 0) > offset
    return {"rows": rows[:limit], "total": total if total is not None else len(rows), "truncated": truncated}


def agents_by_id(crm: CRMClient) -> dict[int, str]:
    try:
        items = crm.call("AdminSvc::GetAgents", http="GET", params={"all": "true"}) or []
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read the CRM agents: %s", exc)
        return {}
    return {int(a["UserID"]): " ".join(str(a.get("Name") or "").split()) for a in items if a.get("UserID") is not None}


def export_xlsx(rows: list[dict], columns: list[str], lang: str = "el", context: Optional[dict] = None) -> bytes:
    """The rows as an .xlsx file with the chosen columns, in the order given."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    columns = [c for c in dict.fromkeys(columns) if known_column(c)] or DEFAULT_COLUMNS
    context = context or {}
    wb = Workbook()
    ws = wb.active
    ws.title = "Ακίνητα" if lang == "el" else "Listings"
    ws.append([column_label(c, lang) for c in columns])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        values = []
        for c in columns:
            value = column_value(c, row, context, lang)
            values.append(value if isinstance(value, (int, float)) or value is None else _cell_text(value))
        ws.append(values)
    for i, c in enumerate(columns, 1):
        width = max([len(str(ws.cell(row=1, column=i).value))] +
                    [len(str(ws.cell(row=r, column=i).value or "")) for r in range(2, min(ws.max_row, 300) + 1)])
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(8, width + 2))
        if c == "link":
            for r in range(2, ws.max_row + 1):
                cell = ws.cell(row=r, column=i)
                if cell.value:
                    cell.hyperlink = cell.value
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _cell_text(value) -> str:
    """Text for a cell: no control characters (openpyxl refuses them), at most Excel's 32,767 characters."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value))
    return text[:32767]


# -- field edits -------------------------------------------------------------------------

class _NoChange:
    pass


NO_CHANGE = _NoChange()


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "ναι")
    return bool(value)


def edit_value(info: dict, edit: FieldEdit, current):
    """The new value of a field after ``edit`` (``NO_CHANGE`` when the edit does not apply to this listing)."""
    kind, action = info["kind"], edit.action
    if isinstance(current, list):
        current = current[0] if current else None
    if action == "clear":
        return None
    if kind in ("number", "decimal"):
        if action == "set":
            value = _num(edit.value)
        else:
            old, by = _num(current), _num(edit.value)
            if old is None or by is None:
                return NO_CHANGE
            value = old + by if action == "add" else old * (1 + by / 100)
        if value is None:
            return NO_CHANGE
        return int(round(value)) if kind == "number" else round(value, 4)
    if kind == "bool":
        return _as_bool(edit.value)
    if kind == "date":
        day = str(edit.value or "")[:10]
        return f"{day}T00:00:00Z" if re.fullmatch(r"\d{4}-\d\d-\d\d", day) else NO_CHANGE
    text = "" if current is None else str(current)
    value = "" if edit.value is None else str(edit.value)
    if action == "replace":
        return replace_text(text, edit.find, edit.replace) if edit.find else NO_CHANGE
    if action in ("prepend", "append"):
        if not value:
            return NO_CHANGE
        sep = "\n" if kind == "longtext" else " "
        if not text:
            return value
        return f"{value}{sep}{text}" if action == "prepend" else f"{text}{sep}{value}"
    return value


def same_value(info: dict, a, b) -> bool:
    if isinstance(a, list):
        a = a[0] if a else None
    if isinstance(b, list):
        b = b[0] if b else None
    if info["kind"] == "bool":
        return _as_bool(a) == _as_bool(b)
    if info["kind"] == "date":
        return str(a or "")[:10] == str(b or "")[:10]
    return _same(a, b)


def tag_hidden(record: dict, tag_id: int) -> bool:
    """Whether the CRM hides this tag for the listing's property type (its ``HideForItemTypes``)."""
    item = _int(record.get("Itemtypeid"))
    for tag in record.get("Tags") or []:
        if isinstance(tag, dict) and _int(tag.get("ID")) == tag_id:
            return item is not None and item in (tag.get("HideForItemTypes") or [])
    return False


def plan_fields(record: dict, edits: list[FieldEdit]) -> list[tuple[str, dict, Any, Any]]:
    """The fields ``edits`` change on a listing: [(key, field info, old value, new value)]."""
    planned = []
    for edit in edits:
        info = crm_fields.field_info(edit.field)
        if not info or not info["editable"]:
            continue
        if edit.field.startswith("t:") and tag_hidden(record, int(edit.field[2:])):
            continue
        if edit.field.startswith("e:") and single_entrustment(record) is None and "EntrustCust" in record:
            continue
        old = crm_fields.raw_value(edit.field, record)
        new = edit_value(info, edit, old)
        if new is NO_CHANGE or same_value(info, old, new):
            continue
        if edit.field in _REQUIRED and new in (None, "") or edit.field == "f:CurrentPrice" and (_num(new) or 0) <= 0:
            continue
        planned.append((edit.field, info, old, new))
    return planned


def _show(key: str, value, lang: str) -> str:
    if key == "f:CurrentPrice":
        return _money(_num(value)) if value not in (None, "") else "—"
    shown = crm_fields.display(key, value, lang)
    if shown is None and key.startswith("t:") and crm_fields.field_info(key)["kind"] == "bool":
        shown = "Όχι" if lang == "el" else "No"
    if isinstance(shown, float) and shown.is_integer():
        shown = int(shown)
    return "—" if shown in (None, "") else str(shown)


def clip_pair(before: str, after: str, limit: int = 160, context: int = 40) -> tuple[str, str]:
    """Long texts cut to ``limit`` around where they differ, so the preview shows an append to long remarks, or a
    replacement deep inside a description, instead of the same first characters twice."""
    if len(before) <= limit and len(after) <= limit:
        return before, after
    same = 0
    while same < min(len(before), len(after)) and before[same] == after[same]:
        same += 1
    start = max(0, same - context)

    def cut(text: str) -> str:
        piece = text[start:start + limit]
        return ("…" if start else "") + piece + ("…" if start + limit < len(text) else "")

    return cut(before), cut(after)


def _set_tag(payload: dict, tag_id: int, info: dict, value) -> None:
    tags = payload.get("Tags") or []
    existing = next((t for t in tags if _int(t.get("ID")) == tag_id), None)
    tags = [t for t in tags if _int(t.get("ID")) != tag_id]
    if value not in (None, "", False):
        kind = info["kind"]
        tag = {"ID": tag_id, "TypeID": crm_fields.TYPE_IDS[kind],
               "TagValue": True if kind == "bool" else value if kind in ("number", "decimal") else str(value)}
        if tag_id == crm_fields.FLOOR_TAG:
            tag["ExtraData"] = (existing or {}).get("ExtraData") or {
                k: None for k in ("Size", "Height", "Depth", "Price", "Bedroom", "Diningroom", "Livingroom", "Kitchen",
                                  "Bathroom", "WC", "Playroom", "FreeText")}
        tags.append(tag)
    payload["Tags"] = tags


def _form_value(name: str, value):
    if value is None or value == "":
        return None
    if name in _TEXT_KEYS:
        return str(value)
    if name == "ListingTypeID":
        return int(value)
    return value


# -- preview ---------------------------------------------------------------------------

def replace_text(text: Optional[str], find: str, replace: str) -> str:
    """``find`` replaced by ``replace`` in ``text``, whatever the case and accents of ``find`` there."""
    text = text or ""
    if not find:
        return text
    folded = _fold(text)
    needle = _fold(find)
    out, i = [], 0
    while True:
        j = folded.find(needle, i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        out.append(replace)
        i = j + len(needle)


def office_caps(text: Optional[str]) -> str:
    """Capitals without accents, as the office writes contact names (the leading "@" is kept)."""
    return " ".join(strip_accents(text or "").upper().split())


def new_price(old: Optional[float], op: BulkOperation) -> Optional[int]:
    if op.value is None:
        return None
    if op.price_mode == "set":
        value = op.value
    elif old is None:
        return None
    elif op.price_mode == "percent":
        value = old * (1 + op.value / 100)
    else:
        value = old + op.value
    value = int(round(value))
    return value if value > 0 else None


def _money(value) -> str:
    return f"{int(value):,} €".replace(",", ".") if isinstance(value, (int, float)) else "—"


def _label(row: dict) -> str:
    return " · ".join(str(x) for x in (row.get("ListingCode"), row.get("ItemTypeDescription"),
                                       row.get("LocDescriptionShort") or row.get("ListingCity"), row.get("CustName")) if x)


def preview(rows: list[dict], op: BulkOperation, agents: dict[int, str], lang: str = "el") -> list[dict]:
    """Every change ``op`` would make to ``rows``: [{target, id, code, label, before, after}], nothing sent.
    Rows the operation would leave as they are are left out. Field edits also list each field:
    ``fields: [{key, en, el, before, after}]``."""
    changes: list[dict] = []
    if op.kind == "fields":
        for row in rows:
            planned = plan_fields(row, op.edits)
            if not planned:
                continue
            fields = []
            for key, info, old, new in planned:
                before, after = clip_pair(_show(key, old, lang), _show(key, new, lang))
                fields.append({"key": key, "en": info["en"], "el": info["el"], "before": before, "after": after})
            name = "el" if lang == "el" else "en"
            changes.append({"target": "listing", "id": _int(row.get("ID")), "code": str(row.get("ListingCode") or ""),
                            "label": _label(row), "fields": fields,
                            "before": "; ".join(f"{f[name]}: {f['before']}" for f in fields),
                            "after": "; ".join(f"{f[name]}: {f['after']}" for f in fields)})
        return changes
    if op.kind == "contact_name":
        seen: set = set()
        for row in rows:
            cust = _int(row.get("CustID"))
            if not cust or cust in seen:
                continue
            seen.add(cust)
            before = str(row.get("CustName") or "")
            after = office_caps(before) if op.office_format else before
            after = replace_text(after, op.find, op.replace) if op.find else after
            if after != before:
                changes.append({"target": "contact", "id": cust, "code": row.get("ListingCode"),
                                "label": before, "before": before, "after": after})
        return changes
    for row in rows:
        code, lid = str(row.get("ListingCode") or ""), _int(row.get("ID"))
        change = {"target": "listing", "id": lid, "code": code, "label": _label(row)}
        if op.kind == "price":
            old = _num(row.get("CurrentPrice"))
            price = new_price(old, op)
            if price is None or price == old:
                continue
            change.update(before=_money(old), after=_money(price), value=price)
        elif op.kind == "status":
            if not op.status_id or op.status_id == CRM_STATUS_DELETED or _int(row.get("Statusid")) == op.status_id:
                continue
            change.update(before=STATUS_NAMES.get(row.get("Statusid"), str(row.get("Statusid"))),
                          after=STATUS_NAMES.get(op.status_id, str(op.status_id)))
        elif op.kind == "owner_agent":
            if not op.agent_id or _int(row.get("OwnerID")) == op.agent_id:
                continue
            change.update(before=agents.get(_int(row.get("OwnerID")) or -1, str(row.get("OwnerID") or "—")),
                          after=agents.get(op.agent_id, str(op.agent_id)))
        elif op.kind == "service_agent":
            if not op.agent_id:
                continue
            change.update(before="", after=agents.get(op.agent_id, str(op.agent_id)))
        elif op.kind == "street":
            before = str(row.get("ListingAddress") or "")
            after = replace_text(before, op.find, op.replace)
            if not op.find or after == before:
                continue
            change.update(before=before, after=after)
        elif op.kind == "delete":
            change.update(before=STATUS_NAMES.get(row.get("Statusid"), ""), after="")
        changes.append(change)
    return changes


# -- apply -----------------------------------------------------------------------------

class BulkTask:
    def __init__(self, op: BulkOperation, changes: list[dict]):
        self.id = uuid.uuid4().hex[:12]
        self.op = op
        self.changes = changes
        self.state = "running"  # running | done | stopped | error
        self.done = 0
        self.failed = 0
        self.results: list[dict] = []
        self.message: Optional[Text] = None
        self.started_at = datetime.now().isoformat(timespec="seconds")
        self.lock = threading.Lock()

    def result(self, change: dict, status: str, error: Optional[Text] = None) -> None:
        with self.lock:
            self.done += 1
            if status == "failed":
                self.failed += 1
            self.results.append({"id": change["id"], "code": change.get("code"), "label": change.get("label"),
                                 "status": status, "error": error})

    def snapshot(self) -> dict:
        with self.lock:
            return {"id": self.id, "kind": self.op.kind, "state": self.state, "total": len(self.changes),
                    "done": self.done, "failed": self.failed, "results": list(self.results), "message": self.message}


class StopBatch(Exception):
    pass


class BulkRunner:
    """Applies one previewed batch. Listing edits go through the CRM's edit form payload (``form_payload``)."""

    def __init__(self, crm: CRMClient, ledger: Ledger, settings: Settings, task: BulkTask,
                 on_saved: Optional[Callable[[int, dict], None]] = None):
        self.crm, self.ledger, self.settings, self.task = crm, ledger, settings, task
        self.op = task.op
        self.on_saved = on_saved or (lambda _id, _detail: None)  # a listing as the CRM has it after a save

    def log(self, change: dict, status: str, before, after, error: Optional[str] = None) -> None:
        self.ledger.log_bulk(batch_id=self.task.id, operation=self.op.kind, target=change["target"],
                             crm_id=change["id"], crm_code=change.get("code"),
                             before=json.dumps(before, ensure_ascii=False, default=str),
                             after=json.dumps(after, ensure_ascii=False, default=str), status=status, error=error)

    def run(self) -> None:
        kind = self.op.kind
        try:
            if kind in ("price", "street"):
                for change in self.task.changes:
                    self._one(change, self._form_edit)
            elif kind == "fields":
                for change in self.task.changes:
                    self._one(change, self._fields_edit)
            elif kind == "contact_name":
                for change in self.task.changes:
                    self._one(change, self._contact)
            elif kind == "delete":
                for change in self.task.changes:
                    self._one(change, self._delete)
            else:
                self._mass()
            self.task.state = "done"
        except StopBatch as exc:
            self.task.state = "stopped"
            self.task.message = exc.args[0] if exc.args else None
        except Exception as exc:  # noqa: BLE001
            log.exception("Bulk change failed")
            self.task.state = "error"
            self.task.message = L(f"The bulk change stopped: {exc}", f"Η ομαδική αλλαγή σταμάτησε: {exc}")

    def _one(self, change: dict, fn) -> None:
        try:
            fn(change)
        except StopBatch:
            raise
        except AppError as exc:
            self.task.result(change, "failed", exc.message)
        except Exception as exc:  # noqa: BLE001
            log.warning("Bulk %s of %s failed: %s", self.op.kind, change.get("code"), exc)
            self.task.result(change, "failed", L(str(exc), str(exc)))

    def _dry(self, change: dict, before, after) -> bool:
        if not self.settings.dry_run:
            return False
        self.log(change, "dry_run", before, after)
        self.task.result(change, "dry_run")
        return True

    def _read_listing(self, change: dict) -> dict:
        detail = self.crm.get_listing(str(change["code"]))
        if _int(detail.get("ID")) != change["id"] or _int(detail.get("Statusid")) == CRM_STATUS_DELETED:
            raise AppError("BULK_TARGET_GONE", L("Not changed", "Δεν άλλαξε"),
                           L(f"Listing {change['code']} is no longer there.", f"Το ακίνητο {change['code']} δεν υπάρχει πια."))
        return detail

    def _form_edit(self, change: dict) -> None:
        """Price or street: the listing saved as the edit form would save it, with only that value changed."""
        detail = self._read_listing(change)
        agents = self.crm.listing_agent_info(change["id"])  # saving without them could clear them
        payload = form_payload(detail, agents)
        if self.op.kind == "price":
            key, value = "CurrentPrice", change["value"]
        else:
            key = "Street_EL"
            value = replace_text(detail.get(read_key(key)), self.op.find, self.op.replace)
        old = detail.get(read_key(key))
        if str(old or "") == str(value or ""):
            self.task.result(change, "unchanged")
            return
        if self._dry(change, {key: old}, {key: value}):
            return
        payload[key] = value
        self.crm.update_listing(payload)
        after = self.crm.get_listing(str(change["code"]))
        problems = unexpected_changes(detail, after, UpdatePlan(payload=payload, changed={key}))
        if str(after.get(read_key(key)) or "") != str(value or "") and not (
                key == "CurrentPrice" and _num(after.get(key)) == _num(value)):
            problems.append(f"{key}: expected {value!r}, CRM has {after.get(read_key(key))!r}")
        problems += self._agent_problems(change, agents)
        self._finish(change, after, {key: old}, {key: value}, problems)

    def _agent_problems(self, change: dict, agents: dict) -> list[str]:
        try:
            agents_after = self.crm.listing_agent_info(change["id"])
        except Exception as exc:  # noqa: BLE001
            return [f"agents could not be read back: {exc!r}"]
        return [f"{k}: {agents.get(k)!r} → {agents_after.get(k)!r}" for k in AGENT_KEYS
                if str(agents.get(k) or "") != str(agents_after.get(k) or "")]

    def _finish(self, change: dict, after: dict, before_values: dict, after_values: dict, problems: list[str]) -> None:
        """Log a saved listing; stop the batch when it changed more (or other) than planned."""
        self.log(change, "failed" if problems else "done", before_values, after_values, "; ".join(problems) or None)
        self.on_saved(change["id"], after)
        if problems:
            self.task.result(change, "failed", L("Changed more than planned: " + "; ".join(problems),
                                                 "Άλλαξαν περισσότερα από όσα έπρεπε: " + "; ".join(problems)))
            raise StopBatch(L(f"Listing {change['code']} changed more than planned, so the batch stopped. Check it in the CRM.",
                              f"Το ακίνητο {change['code']} άλλαξε περισσότερα από όσα έπρεπε, οπότε η αλλαγή σταμάτησε. Ελέγξτε το στο CRM."))
        self.task.result(change, "done")

    def _fields_edit(self, change: dict) -> None:
        """Any fields, tags and owner-link texts: one save as the edit form would save the listing, with only
        those values changed (worked out again on the listing as the CRM has it now)."""
        detail = self._read_listing(change)
        planned = plan_fields(detail, self.op.edits)
        if not planned:
            self.task.result(change, "unchanged")
            return
        before = {key: old for key, _, old, _ in planned}
        after_values = {key: new for key, _, _, new in planned}
        if self._dry(change, before, after_values):
            return
        agents = self.crm.listing_agent_info(change["id"])  # saving without them could clear them
        payload = form_payload(detail, agents)
        changed: set[str] = set()
        tags_changed: set[int] = set()
        for key, info, _, new in planned:
            kind_of, name = key[0], key[2:]
            if kind_of == "f":
                payload[name] = _form_value(name, new)
                changed |= {name, *_DERIVED.get(name, ())}
            elif kind_of == "t":
                _set_tag(payload, int(name), info, new)
                tags_changed.add(int(name))
            elif kind_of == "e":
                entrust = payload.get("EntrustCust") or copy.deepcopy(single_entrustment(detail))
                if not entrust:
                    raise AppError("BULK_NO_OWNER_LINK", L("Not changed", "Δεν άλλαξε"),
                                   L("The listing has no single owner assignment to write into.",
                                     "Το ακίνητο δεν έχει μία ανάθεση ιδιοκτήτη για να γραφτεί."))
                entrust[name] = new
                payload["EntrustCust"] = entrust
        if detail.get("AutoBuild"):
            changed.add("PartAutoDescription")
        self.crm.update_listing(payload)
        after = self.crm.get_listing(str(change["code"]))
        problems = unexpected_changes(detail, after, UpdatePlan(payload=payload, changed=changed, tags_changed=tags_changed))
        for key, info, _, new in planned:
            actual = crm_fields.raw_value(key, after)
            if not same_value(info, actual, new):
                problems.append(f"{key}: expected {new!r}, CRM has {actual!r}")
        problems += self._agent_problems(change, agents)
        self._finish(change, after, before, after_values, problems)

    def _contact(self, change: dict) -> None:
        records = self.crm.call("AdminSvc::CustomerDetails", http="GET", params={"id": str(change["id"])}) or []
        record = records[0] if isinstance(records, list) and records else records if isinstance(records, dict) else {}
        if _int(record.get("Customerid")) != change["id"]:
            raise AppError("BULK_TARGET_GONE", L("Not changed", "Δεν άλλαξε"),
                           L(f"Contact {change['id']} could not be read.", f"Η επαφή {change['id']} δεν διαβάστηκε."))
        before = {"Lastname": record.get("Lastname"), "Firstname": record.get("Firstname")}
        after = {}
        for key, old in before.items():
            value = office_caps(old) if self.op.office_format else (old or "")
            value = replace_text(value, self.op.find, self.op.replace) if self.op.find else value
            after[key] = value.strip() or None
        if not after.get("Lastname"):
            raise AppError("BULK_EMPTY_NAME", L("Not changed", "Δεν άλλαξε"),
                           L("The surname would be empty.", "Το επώνυμο θα έμενε κενό."))
        if after == {k: (v or None) for k, v in before.items()}:
            self.task.result(change, "unchanged")
            return
        if self._dry(change, before, after):
            return
        payload = {**record, **after}
        if payload.get("LanguageID") not in (None, ""):
            payload["LanguageID"] = int(payload["LanguageID"])
        self.crm.call("AdminSvc::UpdateCustomer", payload, retries=0)
        check = self.crm.call("AdminSvc::CustomerDetails", http="GET", params={"id": str(change["id"])}) or []
        check = check[0] if isinstance(check, list) and check else check if isinstance(check, dict) else {}
        problems = [f"{k}: {record.get(k)!r} → {check.get(k)!r}" for k in ("Mobile", "Phones", "Email", "SalutationID", "Status")
                    if str(record.get(k) or "") != str(check.get(k) or "")]
        problems += [f"{k}: expected {v!r}, CRM has {check.get(k)!r}" for k, v in after.items() if (check.get(k) or None) != v]
        self.log(change, "failed" if problems else "done", before, after, "; ".join(problems) or None)
        if problems:
            self.task.result(change, "failed", L("Changed more than planned: " + "; ".join(problems),
                                                 "Άλλαξαν περισσότερα από όσα έπρεπε: " + "; ".join(problems)))
            raise StopBatch(L(f"Contact {change['label']} changed more than planned, so the batch stopped.",
                              f"Η επαφή {change['label']} άλλαξε περισσότερα από όσα έπρεπε, οπότε η αλλαγή σταμάτησε."))
        self.task.result(change, "done")

    def _delete(self, change: dict) -> None:
        detail = self._read_listing(change)
        before = {"Statusid": detail.get("Statusid")}
        if self._dry(change, before, {"Statusid": CRM_STATUS_DELETED}):
            return
        self.crm.delete_listing(change["id"], str(change["code"]))
        self.ledger.mark_listing_deleted(change["id"])
        self.log(change, "done", before, {"Statusid": CRM_STATUS_DELETED})
        self.task.result(change, "done")

    def _mass(self) -> None:
        """Status, responsible agent, service agent: the panel's own mass methods, 50 listings at a time."""
        kind, changes = self.op.kind, self.task.changes
        for start in range(0, len(changes), 50):
            chunk = changes[start:start + 50]
            ids = [c["id"] for c in chunk]
            if self.settings.dry_run:
                for c in chunk:
                    self._dry(c, c.get("before"), c.get("after"))
                continue
            if kind == "status":
                self.crm.call("AdminSvc::UpdateMassListingStatus", {"NewStatusID": self.op.status_id, "ListingIDs": ids},
                              retries=0)
            elif kind == "owner_agent":
                self.crm.call("AdminSvc::TransferListingOwnership", {"Listings": ids, "ToUserID": self.op.agent_id}, retries=0)
            else:
                answer = self.crm.call("AdminSvc::MassServiceAgentUpdate", {"Listings": ids, "ToUserID": self.op.agent_id},
                                       retries=0)
                if isinstance(answer, dict) and answer.get("ListingsNotUpdated"):
                    log.warning("Service agent not changed on some listings: %s", answer.get("ListingsNotUpdated"))
            for c in chunk:
                status, error = "done", None
                if kind in ("status", "owner_agent"):
                    try:
                        after = self.crm.get_listing(str(c["code"]))
                        key, want = ("Statusid", self.op.status_id) if kind == "status" else ("OwnerID", self.op.agent_id)
                        if key in after and _int(after.get(key)) != want:
                            status, error = "failed", f"{key} is {after.get(key)!r}"
                    except Exception as exc:  # noqa: BLE001
                        status, error = "failed", f"could not be read back: {exc!r}"
                self.log(c, status, c.get("before"), c.get("after"), error)
                self.task.result(c, status, L(error, error) if error else None)


class BulkService:
    """The bulk editor's state: the last search's rows, the last preview and the running batch."""

    def __init__(self):
        self._rows: dict[int, dict] = {}
        self._details: dict[int, dict] = {}  # ListingDetailsFull of rows read so far (until the next search)
        self.reading: dict = {"done": 0, "total": 0}  # progress of the current detail reads
        self._agents: dict[int, str] = {}
        self._previews: dict[str, tuple[BulkOperation, list[dict]]] = {}
        self.task: Optional[BulkTask] = None
        self.full_export: Optional["ExportTask"] = None  # the latest full export (.alx), app/full_export.py
        self._lock = threading.Lock()

    def busy(self) -> bool:
        return bool(self.task and self.task.state == "running")

    def search(self, crm: CRMClient, f: BulkFilters) -> dict:
        found = search(crm, f)
        self._agents = agents_by_id(crm) or self._agents
        self._rows = {int(r["ID"]): r for r in found["rows"] if r.get("ID") is not None}
        self._details = {}
        self._base_url = crm.base_url
        columns = [c for c in dict.fromkeys(f.columns) if known_column(c)] or list(COLUMNS)
        # Columns the grid rows lack are left out: the table asks for them page by page (``values``).
        in_row = [c for c in columns if not crm_fields.needs_detail([c])]
        found["rows"] = [self._project(r, in_row, f.lang) for r in found["rows"]]
        return found

    def _context(self) -> dict:
        return {"agents": self._agents, "base_url": getattr(self, "_base_url", "")}

    def _project(self, record: dict, columns: list[str], lang: str) -> dict:
        context = self._context()
        return {"_id": record.get("ID"), **{c: _plain(column_value(c, record, context, lang)) for c in columns}}

    def record(self, listing_id: int, fill: bool = True) -> dict:
        """A listing's grid row with its ListingDetailsFull merged in, when that was read. The record wins, but
        with ``fill`` a value it leaves empty keeps the grid row's (it has ``ListingAddress``, ``ListingRegion``,
        ``CustName``… empty or not at all, so they went missing from the file once any detail column was read)."""
        row = self._rows[listing_id]
        detail = self._details.get(listing_id)
        return merge_record(row, detail, fill) if detail else row

    def load_details(self, crm_factory: Optional[Callable[[], CRMClient]], ids: list[int]) -> None:
        """Read ListingDetailsFull of these listings (those not read yet), several at a time."""
        missing = [i for i in dict.fromkeys(ids) if i in self._rows and i not in self._details]
        if not missing:
            return
        if crm_factory is None:
            raise AppError("BULK_NO_CRM", L("Not read", "Δεν διαβάστηκε"),
                           L("The listings' details could not be read.", "Τα στοιχεία των ακινήτων δεν διαβάστηκαν."))
        crm = crm_factory()
        clients = [crm]
        if len(missing) > 1 and hasattr(crm, "clone"):
            clients += [crm.clone() for _ in range(min(DETAIL_WORKERS, len(missing)) - 1)]
        pool: "queue.Queue[CRMClient]" = queue.Queue()
        for client in clients:
            pool.put(client)
        self.reading = {"done": 0, "total": len(missing)}
        failed: list[str] = []

        def read(listing_id: int):
            client = pool.get()
            code = str(self._rows[listing_id].get("ListingCode") or "")
            try:
                detail = client.get_listing(code)
                if _int(detail.get("ID")) == listing_id:
                    self._details[listing_id] = detail
                else:
                    failed.append(code)
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not read listing %s: %s", code, exc)
                failed.append(code)
            finally:
                pool.put(client)
                self.reading = {"done": self.reading["done"] + 1, "total": len(missing)}

        try:
            with ThreadPoolExecutor(max_workers=len(clients), thread_name_prefix="bulk-read") as ex:
                list(ex.map(read, missing))
        finally:
            for client in clients:
                client.close()
        if failed:
            log.warning("Bulk editor: %d listing(s) could not be read: %s", len(failed), ", ".join(failed[:20]))

    def values(self, crm_factory: Optional[Callable[[], CRMClient]], ids: list[int], columns: list[str],
               lang: str = "el") -> dict:
        """{id: {column: value}} for these listings (the table's visible page), reading details when needed."""
        columns = [c for c in dict.fromkeys(columns) if known_column(c)]
        ids = [i for i in ids if i in self._rows]
        if crm_fields.needs_detail(columns):
            self.load_details(crm_factory, ids)
        return {str(i): self._project(self.record(i), columns, lang) for i in ids}

    def fields(self) -> list[dict]:
        return field_catalog()

    def agents(self, crm: CRMClient) -> list[dict]:
        self._agents = agents_by_id(crm) or self._agents
        return [{"id": k, "name": v} for k, v in sorted(self._agents.items(), key=lambda kv: kv[1])]

    def rows(self, ids: list[int]) -> list[dict]:
        missing = [i for i in ids if i not in self._rows]
        if missing:
            raise AppError("BULK_STALE", L("Search again", "Νέα αναζήτηση"),
                           L("Some selected listings are not in the last search. Search again and select them.",
                             "Κάποια επιλεγμένα ακίνητα δεν είναι στην τελευταία αναζήτηση. Αναζητήστε ξανά και επιλέξτε τα."))
        return [self._rows[i] for i in ids]

    def export(self, ids: list[int], columns: list[str], lang: str, base_url: str,
               crm_factory: Optional[Callable[[], CRMClient]] = None) -> bytes:
        ids = [r["ID"] for r in self.rows(ids)] if ids else list(self._rows)
        if crm_fields.needs_detail([c for c in columns if known_column(c)]):
            self.load_details(crm_factory, ids)
        rows = [self.record(i) for i in ids]
        return export_xlsx(rows, columns, lang, {"agents": self._agents, "base_url": base_url})

    def start_full_export(self, crm_factory: Callable[[], CRMClient], ids: list[int], password: str, lang: str,
                          base_url: str) -> "ExportTask":
        """Start writing every field and photo of these listings (all of the last search when empty) into a
        password-protected .alx file, in the background (read-only)."""
        from .full_export import ExportTask, FullExporter, check_password, clear_old_exports

        check_password(password)
        rows = self.rows(ids) if ids else list(self._rows.values())
        if not rows:
            raise AppError("BULK_NOTHING", L("Nothing to export", "Τίποτα για εξαγωγή"),
                           L("Search and select the listings to export.", "Αναζητήστε και επιλέξτε τα ακίνητα για εξαγωγή."))
        with self._lock:
            if self.full_export and self.full_export.state == "running":
                raise AppError("BUSY", L("Already exporting", "Εξάγεται ήδη"),
                               L("A full export is still running.", "Μια πλήρης εξαγωγή εκτελείται ακόμη."))
            clear_old_exports()
            task = ExportTask(len(rows), lang)
            self.full_export = task
        exporter = FullExporter(task, rows, dict(self._details), dict(self._agents), crm_factory, password, base_url)
        threading.Thread(target=exporter.run, name="full-export", daemon=True).start()
        return task

    def preview(self, ids: list[int], op: BulkOperation, lang: str = "el",
                crm_factory: Optional[Callable[[], CRMClient]] = None) -> dict:
        _check_operation(op)
        rows = self.rows(ids)
        if op.kind == "fields":
            # Tags need the listing's property type, other fields may not be in the grid rows.
            if any(e.field.startswith("t:") for e in op.edits) or crm_fields.needs_detail([e.field for e in op.edits]):
                self.load_details(crm_factory, ids)
            rows = [self.record(int(r["ID"]), fill=False) for r in rows]
        changes = preview(rows, op, self._agents, lang)
        token = uuid.uuid4().hex
        with self._lock:
            self._previews = {token: (op, changes)}  # only the latest preview can be applied
        return {"token": token, "changes": changes}

    def apply(self, crm: CRMClient, ledger: Ledger, settings: Settings, token: str, confirm: int) -> BulkTask:
        with self._lock:
            if self.busy():
                raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                               L("A bulk change is still running.", "Μια ομαδική αλλαγή εκτελείται ακόμη."))
            planned = self._previews.pop(token, None)
            if not planned:
                raise AppError("BULK_STALE", L("Preview again", "Νέα προεπισκόπηση"),
                               L("This preview is no longer valid. Preview the changes again.",
                                 "Αυτή η προεπισκόπηση δεν ισχύει πια. Δείτε ξανά τις αλλαγές."))
            op, changes = planned
            if confirm != len(changes) or not changes:
                raise AppError("BULK_CONFIRM", L("Not confirmed", "Δεν επιβεβαιώθηκε"),
                               L("The number confirmed does not match the number of changes.",
                                 "Ο αριθμός που επιβεβαιώθηκε δεν ταιριάζει με τον αριθμό των αλλαγών."))
            task = self.task = BulkTask(op, changes)
        log.info("Bulk %s on %d record(s) (batch %s, dry run %s)", op.kind, len(changes), task.id, settings.dry_run)

        def work():
            try:
                crm.ensure_login()
                BulkRunner(crm, ledger, settings, task, on_saved=self._saved).run()
            finally:
                crm.close()
                log.info("Bulk batch %s %s: %d done, %d failed", task.id, task.state, task.done - task.failed, task.failed)
                if task.message:
                    log.warning("Bulk batch %s: %s", task.id, en(task.message))

        threading.Thread(target=work, name=f"bulk-{task.id}", daemon=True).start()
        return task

    def _saved(self, listing_id: int, detail: dict) -> None:
        """Keep the cached row and details in step with a listing the batch saved."""
        self._details[listing_id] = detail
        row = self._rows.get(listing_id)
        if row is not None:
            for key in list(row):
                if key in detail and key != "Tags":
                    row[key] = detail[key]
            row["Tags"] = [t for t in detail.get("Tags") or [] if isinstance(t, dict) and has_value(t)]


def _check_operation(op: BulkOperation) -> None:
    def bad(en_text: str, el_text: str):
        raise AppError("BULK_INVALID", L("Check the change", "Ελέγξτε την αλλαγή"), L(en_text, el_text))

    if op.kind == "price" and op.value is None:
        bad("Enter the new price or the change.", "Συμπληρώστε τη νέα τιμή ή τη μεταβολή.")
    if op.kind == "price" and op.price_mode == "percent" and not -90 <= (op.value or 0) <= 300:
        bad("A percentage change must be between −90% and +300%.", "Η ποσοστιαία μεταβολή πρέπει να είναι από −90% έως +300%.")
    if op.kind == "status" and (not op.status_id or op.status_id not in STATUS_NAMES):
        bad("Choose the new status.", "Επιλέξτε τη νέα κατάσταση.")
    if op.kind in ("owner_agent", "service_agent") and not op.agent_id:
        bad("Choose the agent.", "Επιλέξτε συνεργάτη.")
    if op.kind == "street" and not op.find.strip():
        bad("Enter the text to find.", "Συμπληρώστε το κείμενο που θα αντικατασταθεί.")
    if op.kind == "contact_name" and not op.find.strip() and not op.office_format:
        bad("Enter the text to find, or choose the office format.",
            "Συμπληρώστε το κείμενο που θα αντικατασταθεί ή επιλέξτε τη μορφή του γραφείου.")
    if op.kind == "fields":
        if not op.edits:
            bad("Add at least one change.", "Προσθέστε τουλάχιστον μία αλλαγή.")
        seen: set = set()
        for edit in op.edits:
            info = crm_fields.field_info(edit.field)
            if not info or not info["editable"]:
                bad(f"{edit.field} cannot be changed here.", f"Το πεδίο {edit.field} δεν αλλάζει από εδώ.")
            name_en, name_el = info["en"], info["el"]
            if edit.field in seen:
                bad(f"{name_en} is changed twice.", f"Το πεδίο «{name_el}» αλλάζει δύο φορές.")
            seen.add(edit.field)
            if edit.action not in ACTIONS[info["kind"]]:
                bad(f"{name_en}: this change does not fit the field.", f"«{name_el}»: η αλλαγή δεν ταιριάζει στο πεδίο.")
            if edit.field in _REQUIRED and edit.action == "clear":
                bad(f"{name_en} cannot be emptied.", f"Το πεδίο «{name_el}» δεν μπορεί να μείνει κενό.")
            if edit.action == "replace" and not edit.find.strip():
                bad(f"{name_en}: enter the text to find.", f"«{name_el}»: συμπληρώστε το κείμενο που θα αντικατασταθεί.")
            if edit.action in ("set", "add", "percent", "prepend", "append") and info["kind"] != "bool" and (
                    edit.value is None or str(edit.value).strip() == ""):
                bad(f"{name_en}: enter the value.", f"«{name_el}»: συμπληρώστε την τιμή.")
            if info["kind"] in ("number", "decimal") and edit.action != "clear" and _num(edit.value) is None:
                bad(f"{name_en}: enter a number.", f"«{name_el}»: συμπληρώστε αριθμό.")
            if edit.action == "percent" and not -90 <= (_num(edit.value) or 0) <= 300:
                bad("A percentage change must be between −90% and +300%.",
                    "Η ποσοστιαία μεταβολή πρέπει να είναι από −90% έως +300%.")
            if info["kind"] == "date" and edit.action == "set" and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(edit.value or "")[:10]):
                bad(f"{name_en}: choose a date.", f"«{name_el}»: επιλέξτε ημερομηνία.")
            if info["kind"] == "choice" and edit.action == "set" and info.get("options") and \
                    str(edit.value) not in {o["value"] for o in info["options"]} and edit.field == "f:ListingTypeID":
                bad(f"{name_en}: choose one of the values.", f"«{name_el}»: επιλέξτε μία από τις τιμές.")


def _empty(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def merge_record(row: dict, detail: dict, fill: bool = True) -> dict:
    """A grid row with a ListingDetailsFull record over it; with ``fill`` the row's values stay where the
    record's are empty (the table shows the row's value, the file must show the same)."""
    merged = {**row, **detail}
    if fill:
        for key, value in row.items():
            if not _empty(value) and _empty(detail.get(key)):
                merged[key] = value
    return merged


def _plain(value):
    return value if isinstance(value, (int, float, str)) or value is None else str(value)


def _int(value) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


bulk = BulkService()
