"""FastAPI application. Run with ``python run.py`` (the Electron app does this for you)."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from . import __version__, autorequest
from .browser import chrome_major_version, find_chrome
from .bulk import COLUMNS, DEFAULT_COLUMNS, STATUSES, BulkFilters, BulkOperation, bulk
from .captcha import solver_ready
from .config import settings_store
from .entry.crm import CRMClient
from .errors import AppError, wrap_exception
from .i18n import L
from .ledger import ledger
from .models import Owner, SearchCriteria
from .name_model import name_model, runtime_ready
from .pipeline import LOG_BUFFER, delete_created, make_crm, manager
from .processing import crm_fields, request_text
from .processing.links import parse_links
from .processing.vocab import FEATURE_LABELS, PROPERTY_TYPES, SEARCHABLE_TYPES

log = logging.getLogger("autolisting.api")

app = FastAPI(title="AutoListing", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # the API only listens on 127.0.0.1
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, err: AppError):
    status = 401 if err.code == "CRM_AUTH" else 409 if err.code in ("BUSY", "NOT_READY") else 400
    return JSONResponse(status_code=status, content={"error": err.to_dict()})


@app.exception_handler(Exception)
async def unexpected_error_handler(_: Request, exc: Exception):
    log.exception("Unhandled API error")
    return JSONResponse(status_code=500, content={"error": wrap_exception(exc, "talking to the backend").to_dict()})


# --- meta ------------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "captcha_solver": solver_ready(), "name_model_runtime": runtime_ready()}


@app.get("/api/meta")
def meta():
    return {
        "version": __version__,
        "property_types": {
            category: [{"value": t, "label": PROPERTY_TYPES[t][1]} for t in types]
            for category, types in SEARCHABLE_TYPES.items()
        },
        "feature_labels": FEATURE_LABELS,
        "default_areas": ["Χαλάνδρι", "Βριλήσσια", "Μαρούσι", "Αγία Παρασκευή", "Χολαργός", "Μελίσσια"],
    }


# --- settings --------------------------------------------------------------------------

@app.get("/api/settings")
def get_settings():
    return settings_store.get().public()


@app.put("/api/settings")
def put_settings(changes: dict):
    return settings_store.update(changes).public()


@app.post("/api/settings/test")
def test_settings():
    """Checks the CRM login and that Chrome can be found."""
    settings = settings_store.get()
    result: dict = {"crm": {"ok": False}, "chrome": {"ok": False}}
    crm = CRMClient(settings.crm_base_url, settings.crm_username, settings.crm_password)
    try:
        info = crm.login()
        result["crm"] = {"ok": True, "user": info.get("User"), "user_id": info.get("UserID")}
    except AppError as err:
        result["crm"] = {"ok": False, "error": err.to_dict()}
    finally:
        crm.close()
    try:
        path = find_chrome(settings.chrome_path)
        result["chrome"] = {"ok": True, "path": path, "version": chrome_major_version(path)}
    except AppError as err:
        result["chrome"] = {"ok": False, "error": err.to_dict()}
    return result


# --- owner-name model (downloaded from Settings) -----------------------------------------

@app.get("/api/name-model")
def name_model_status():
    return name_model.status()


@app.post("/api/name-model/download")
def name_model_download():
    if not runtime_ready():
        raise AppError("NAME_MODEL_RUNTIME", L("The name model cannot run here", "Το μοντέλο ονομάτων δεν μπορεί να τρέξει εδώ"),
                       L("This installation is missing the part that runs the model.",
                         "Σε αυτή την εγκατάσταση λείπει το κομμάτι που εκτελεί το μοντέλο."),
                       L("Reinstall the app.", "Εγκαταστήστε ξανά την εφαρμογή."))
    return name_model.start_download()


@app.delete("/api/name-model")
def name_model_remove():
    return name_model.remove()


class NameTry(BaseModel):
    name: str


@app.post("/api/name-model/try")
def name_model_try(body: NameTry):
    """What a new contact would be called for this owner name (the model if downloaded, else the rules)."""
    result = name_model.owner_name(Owner(name=body.name))
    return {**result.as_json(), "source": result.source}


# --- areas (from the CRM's own location list) ------------------------------------------

@app.get("/api/locations")
def locations(q: str):
    settings = settings_store.get()
    crm = CRMClient(settings.crm_base_url, settings.crm_username, settings.crm_password)
    try:
        items = crm.search_locations(q)
    finally:
        crm.close()
    out = []
    for item in items[:40]:
        district = item.get("DistrictDescription")
        city = item.get("CityDescription")
        name = district or city or item.get("CountyDescription") or ""
        out.append({
            "label": f"{district} ({city})" if district and city else name,
            "name": name,
            "city": city,
            "county": item.get("CountyDescription"),
            "crm_location_id": item.get("ID"),
            "region_id": item.get("Region"),
            "county_id": item.get("County"),
            "city_id": item.get("City"),
            "district_id": item.get("District"),
            "path": item.get("Description"),
        })
    # Cities first, then their neighbourhoods
    out.sort(key=lambda a: (a["district_id"] is not None, a["label"]))
    return out


# --- jobs ------------------------------------------------------------------------------

class SubmitRequest(BaseModel):
    uids: list[str]
    test_run: bool = False


def _job_or_404(job_id: str):
    job = manager.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.post("/api/jobs")
def start_job(criteria: SearchCriteria):
    job = manager.start_search(criteria)
    return job.snapshot()


@app.get("/api/jobs")
def list_jobs():
    return [
        {"id": j.id, "state": j.state, "created_at": j.created_at, "summary": j.summary}
        for j in reversed(list(manager.jobs.values()))
    ]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, raw: bool = False):
    return _job_or_404(job_id).snapshot(include_raw=raw)


@app.get("/api/jobs/{job_id}/listings/{uid}")
def get_listing(job_id: str, uid: str):
    job = _job_or_404(job_id)
    listing = job.listings.get(uid)
    if not listing:
        raise HTTPException(404, "Listing not found")
    return listing.model_dump()


@app.post("/api/jobs/{job_id}/submit")
def submit_job(job_id: str, body: SubmitRequest):
    job = _job_or_404(job_id)
    manager.start_submit(job, body.uids, test_run=body.test_run)
    return job.snapshot()


# --- manual upload: pasted ad links, created in the CRM straight away -----------------------

class ManualLinks(BaseModel):
    text: str


class ManualRequest(ManualLinks):
    test_run: bool = False


@app.post("/api/manual/links")
def manual_links(body: ManualLinks):
    """Which ads the pasted text links to (shown before uploading)."""
    links, rejected = parse_links(body.text)
    return {"links": [{"source": l.source, "id": l.id, "url": l.url} for l in links], "rejected": rejected}


@app.post("/api/manual")
def start_manual(body: ManualRequest):
    job = manager.start_manual(body.text, test_run=body.test_run)
    return job.snapshot()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = _job_or_404(job_id)
    manager.cancel(job)
    return {"ok": True}


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request, after: int = -1):
    """Server-Sent Events stream of everything that happens in a job."""
    job = _job_or_404(job_id)

    async def stream():
        cursor = after + 1
        idle = 0.0
        while True:
            if await request.is_disconnected():
                return
            with job.lock:
                new = job.events[cursor:]
            for event in new:
                yield f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            cursor += len(new)
            if new:
                idle = 0.0
            else:
                idle += 0.25
                if idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
            await asyncio.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --- bulk editor: find CRM listings, export them, change many at once (app/bulk.py) ------

def _bulk_crm() -> CRMClient:
    crm = make_crm(settings_store.get())
    crm.login()
    return crm


@app.get("/api/bulk/meta")
def bulk_meta():
    crm = _bulk_crm()
    try:
        agents = bulk.agents(crm)
    finally:
        crm.close()
    return {
        "statuses": [{"id": i, "name": name} for i, name in STATUSES],
        "agents": agents,
        "columns": [{"key": k, "en": v[0], "el": v[1]} for k, v in COLUMNS.items()],
        "fields": bulk.fields(),
        "groups": {k: {"en": en_label, "el": el_label} for k, (en_label, el_label) in crm_fields.GROUPS.items()},
        "default_columns": DEFAULT_COLUMNS,
        "dry_run": settings_store.get().dry_run,
    }


@app.post("/api/bulk/search")
def bulk_search(body: BulkFilters):
    crm = _bulk_crm()
    try:
        return bulk.search(crm, body)
    finally:
        crm.close()


class BulkValuesRequest(BaseModel):
    ids: list[int]
    columns: list[str]
    lang: str = "el"


@app.post("/api/bulk/values")
def bulk_values(body: BulkValuesRequest):
    return bulk.values(_bulk_crm, body.ids, body.columns, body.lang)


@app.get("/api/bulk/reading")
def bulk_reading():
    return bulk.reading


class BulkExportRequest(BaseModel):
    ids: list[int] = []
    columns: list[str] = []
    lang: str = "el"


@app.post("/api/bulk/export")
def bulk_export(body: BulkExportRequest):
    content = bulk.export(body.ids, body.columns, body.lang, settings_store.get().crm_base_url.rstrip("/"), _bulk_crm)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="listings.xlsx"'})


class FullExportRequest(BaseModel):
    ids: list[int] = []
    password: str
    lang: str = "el"


@app.post("/api/bulk/full-export")
def bulk_full_export(body: FullExportRequest):
    """Start a full export (every field, the owner contact, agents, notes and photos) into a password-protected
    .alx file; poll GET /api/bulk/full-export, then download /api/bulk/full-export/file."""
    task = bulk.start_full_export(_bulk_crm, body.ids, body.password, body.lang,
                                  settings_store.get().crm_base_url.rstrip("/"))
    return task.snapshot()


@app.get("/api/bulk/full-export")
def bulk_full_export_state():
    return bulk.full_export.snapshot() if bulk.full_export else None


@app.post("/api/bulk/full-export/cancel")
def bulk_full_export_cancel():
    if bulk.full_export and bulk.full_export.state == "running":
        bulk.full_export.cancel.set()
    return bulk.full_export.snapshot() if bulk.full_export else None


@app.api_route("/api/bulk/full-export/file", methods=["GET", "HEAD"])
def bulk_full_export_file():
    task = bulk.full_export
    if not task or task.state != "done" or not task.path or not task.path.exists():
        raise AppError("EXPORT_GONE", L("No file", "Δεν υπάρχει αρχείο"),
                       L("The export file is no longer there. Export again.", "Το αρχείο της εξαγωγής δεν υπάρχει πια. Εξάγετε ξανά."))
    return FileResponse(task.path, media_type="application/octet-stream", filename=task.file_name)


class BulkPreviewRequest(BaseModel):
    ids: list[int]
    operation: BulkOperation
    lang: str = "el"


@app.post("/api/bulk/preview")
def bulk_preview(body: BulkPreviewRequest):
    return bulk.preview(body.ids, body.operation, body.lang, _bulk_crm)


class BulkApplyRequest(BaseModel):
    token: str
    confirm: int  # the number of changes the user confirmed


@app.post("/api/bulk/apply")
def bulk_apply(body: BulkApplyRequest):
    if manager.active():
        raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                       L("Wait for the current task to finish first.", "Περιμένετε πρώτα να τελειώσει η τρέχουσα εργασία."))
    task = bulk.apply(_bulk_crm(), ledger, settings_store.get(), body.token, body.confirm)
    return task.snapshot()


@app.get("/api/bulk/task")
def bulk_task():
    return bulk.task.snapshot() if bulk.task else None


@app.get("/api/bulk/log")
def bulk_log(limit: int = 500):
    return ledger.bulk_list(limit)


# --- AutoRequest: buyer requests (Ζητήσεις) from text or autorequest: links (app/autorequest.py) ---

class RequestTextBody(BaseModel):
    text: str


class RequestLinkBody(BaseModel):
    kind: str  # "details" | "freeform"
    params: dict[str, list[str] | str]


class PrepareBody(BaseModel):
    draft: request_text.RequestDraft
    agent: Optional[str] = None  # a link's agent= (name or CRM user id)
    unknown_params: list[str] = []


def _prepared_reply(prepared: autorequest.Prepared) -> dict:
    """The prepared request, and whether a link may save it straight away (an area, the size an active home request
    needs, not saved before; the agent is chosen automatically unless the link names one)."""
    reply = prepared.model_dump()
    reply["ready"] = False
    if not prepared.duplicate and not prepared.agent_unknown:
        try:
            autorequest._check(autorequest.SaveRequest(draft=prepared.draft, locations=prepared.locations,
                                                       agent_id=prepared.agent_id))
            reply["ready"] = True
        except AppError:
            pass
    return reply


@app.get("/api/autorequest/meta")
def autorequest_meta():
    crm = _bulk_crm()
    try:
        return autorequest.meta(crm, settings_store.get())
    finally:
        crm.close()


@app.post("/api/autorequest/parse")
def autorequest_parse(body: RequestTextBody):
    """Every request in a pasted text, read by the rules (quick; ``/prepare`` does the CRM and the name model)."""
    drafts = request_text.parse_requests(body.text)
    if not drafts:
        raise AppError("INVALID", L("Nothing to read", "Δεν υπάρχει κείμενο"),
                       L("Paste the request text first.", "Επικολλήστε πρώτα το κείμενο της ζήτησης."))
    return {"drafts": [d.model_dump() for d in drafts]}


@app.post("/api/autorequest/link")
def autorequest_link(body: RequestLinkBody):
    """An ``autorequest:details?…`` / ``autorequest:freeform?text=…`` link (see docs/AUTOREQUEST_LINKS.md): its
    requests, the agent it names and the fields it has that AutoRequest does not know."""
    params = {k.lower(): v for k, v in body.params.items()}
    agent = params.pop("agent", None)
    agent = (agent[0] if isinstance(agent, list) and agent else agent) or None
    if body.kind == "freeform":
        text = params.get("text")
        text = "\n".join(text) if isinstance(text, list) else (text or "")
        return {"drafts": [d.model_dump() for d in request_text.parse_requests(text)], "agent": agent, "unknown_params": []}
    draft, unknown, _ = request_text.from_params(params)
    return {"drafts": [draft.model_dump()], "agent": agent, "unknown_params": unknown}


@app.post("/api/autorequest/prepare")
def autorequest_prepare(body: PrepareBody):
    """One request: the name model's reading, its places in the CRM, the buyer's contact, saved before or not."""
    crm = _bulk_crm()
    try:
        return _prepared_reply(autorequest.prepare(crm, ledger, body.draft, agent=body.agent,
                                                   unknown_params=body.unknown_params))
    finally:
        crm.close()


@app.post("/api/autorequest/save")
def autorequest_save(body: autorequest.SaveRequest):
    crm = _bulk_crm()
    try:
        return autorequest.save(crm, ledger, settings_store.get(), body)
    finally:
        crm.close()


@app.get("/api/autorequest/matches/{request_id}")
def autorequest_matches(request_id: int):
    crm = _bulk_crm()
    try:
        return autorequest.matches(crm, request_id)
    finally:
        crm.close()


@app.post("/api/autorequest/{request_id}/delete")
def autorequest_delete(request_id: int):
    crm = _bulk_crm()
    try:
        return autorequest.delete(crm, ledger, request_id)
    finally:
        crm.close()


# --- ledger / developer tools ----------------------------------------------------------

class DeleteRequest(BaseModel):
    ids: list[int]


@app.get("/api/ledger")
def get_ledger(include_deleted: bool = False):
    return ledger.list(include_deleted=include_deleted)


@app.post("/api/ledger/delete")
def delete_ledger_records(body: DeleteRequest):
    """Delete CRM records that this app created (and only those)."""
    if manager.active():
        raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                       L("Wait for the current task to finish first.", "Περιμένετε πρώτα να τελειώσει η τρέχουσα εργασία."))
    return delete_created(body.ids)


@app.get("/api/logs")
def logs(limit: int = 500, level: Optional[str] = None):
    items = list(LOG_BUFFER)
    if level:
        items = [i for i in items if i["level"] == level.upper()]
    return items[-limit:]
