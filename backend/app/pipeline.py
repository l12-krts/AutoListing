"""The pipeline: Scraping → Processing → Entry.

A *search job* scrapes the selected sites, keeps only private listings, normalises them
and checks them against the CRM, then waits for the user to review. A *submit* on the
same job creates the selected listings in the CRM. Every step reports progress as
events that the UI streams (``/api/jobs/<id>/events``).
"""

from __future__ import annotations

import collections
import logging
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Optional
from urllib.parse import urlparse

import httpx

from .browser import BrowserSession
from .config import Settings, settings_store
from .entry.crm import CRMClient
from .errors import AppError, CancelledError, CRMAuthError, wrap_exception
from .i18n import L, Text, en, join
from .ledger import Ledger, ledger as default_ledger
from .models import SOURCE_LABELS, Listing, SearchCriteria
from .name_model import name_model
from .processing.enrich import DuplicateChecker, LocationResolver, mark_cross_site_duplicates
from .processing.filters import floor_matches, posted_matches
from .processing.mapping import contact_name, customer_payload, listing_payload, note_text
from .processing.names import has_latin
from .processing.normalize import MISSING_SIZE, normalize
from .scrapers import SCRAPERS

log = logging.getLogger("autolisting.pipeline")

_current = threading.local()
LOG_BUFFER: collections.deque = collections.deque(maxlen=3000)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class _JobLogHandler(logging.Handler):
    """Copies log records into the running job's event stream (shown in developer mode)."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = {"time": _now(), "level": record.levelname, "logger": record.name, "message": record.getMessage()}
            if record.exc_info:
                entry["message"] += "\n" + "".join(traceback.format_exception(*record.exc_info))
            LOG_BUFFER.append(entry)
            job = getattr(_current, "job", None)
            if job is not None:
                job.emit("log", **entry)
        except Exception:  # noqa: BLE001
            pass


_handler = _JobLogHandler()
_handler.setLevel(logging.INFO)
logging.getLogger("autolisting").addHandler(_handler)
logging.getLogger("autolisting").setLevel(logging.INFO)


STEP_LABELS = {
    "connect": L("Connecting to your CRM", "Σύνδεση με το CRM"),
    "browser": L("Starting the search browser", "Εκκίνηση του browser αναζήτησης"),
    "xe": L("Searching xe.gr", "Αναζήτηση στο xe.gr"),
    "spitogatos": L("Searching spitogatos.gr", "Αναζήτηση στο spitogatos.gr"),
    "details": L("Reading each listing", "Ανάγνωση κάθε αγγελίας"),
    "match": L("Matching with your CRM", "Έλεγχος με το CRM"),
    "entry": L("Creating listings in the CRM", "Καταχώρηση ακινήτων στο CRM"),
}


class Job:
    def __init__(self, criteria: SearchCriteria):
        self.id = uuid.uuid4().hex[:12]
        self.created_at = _now()
        self.criteria = criteria
        self.state = "running"  # running → review → submitting → done | error | cancelled
        self.steps: dict[str, dict] = {}
        self.listings: dict[str, Listing] = {}
        self.events: list[dict] = []
        self.error: Optional[dict] = None
        self.warnings: list[dict] = []
        self.cancel = threading.Event()
        self.lock = threading.RLock()
        self.thread: Optional[threading.Thread] = None
        self.summary: dict = {}
        self.test_run = False
        # Something the user has to do now (e.g. answer a site's reCAPTCHA): {"site", "title", "message"}.
        self.attention: Optional[dict] = None

    # -- events -------------------------------------------------------------------------
    def emit(self, type_: str, **data) -> None:
        with self.lock:
            self.events.append({"seq": len(self.events), "time": _now(), "type": type_, **data})

    def step(self, step_id: str, status: str, message: Text = "", current: Optional[int] = None,
             total: Optional[int] = None, error: Optional[dict] = None) -> None:
        with self.lock:
            step = self.steps.setdefault(step_id, {"id": step_id, "label": STEP_LABELS.get(step_id, step_id),
                                                   "status": "pending", "message": "", "current": None, "total": None})
            step["status"] = status
            if message:
                step["message"] = message
            step["current"], step["total"] = current, total
            if status == "running" and "started_at" not in step:
                step["started_at"] = _now()
            if status in ("done", "error", "skipped", "warning"):
                step["finished_at"] = _now()
            if error:
                step["error"] = error
            self.emit("step", step=dict(step))

    def listing_event(self, listing: Listing) -> None:
        self.emit("listing", listing=public_listing(listing))

    def warn(self, err: AppError) -> None:
        data = err.to_dict()
        with self.lock:
            self.warnings.append(data)
        self.emit("warning", warning=data)

    def notice(self, site: str, title: Optional[Text], message: Optional[Text]) -> None:
        """Show (or with ``title=None`` clear) a notice the user has to act on."""
        with self.lock:
            self.attention = {"site": site, "title": title, "message": message} if title else None
        self.emit("attention", attention=self.attention)

    def fail(self, err: AppError) -> None:
        with self.lock:
            self.error = err.to_dict()
            self.state = "cancelled" if isinstance(err, CancelledError) else "error"
        self.emit("error", error=self.error, state=self.state)

    def set_state(self, state: str) -> None:
        with self.lock:
            self.state = state
        self.emit("state", state=state, summary=self.summary)

    def snapshot(self, include_raw: bool = False) -> dict:
        with self.lock:
            return {
                "id": self.id,
                "created_at": self.created_at,
                "state": self.state,
                "criteria": self.criteria.model_dump(),
                "steps": list(self.steps.values()),
                "listings": [public_listing(l, include_raw) for l in self.listings.values()],
                "error": self.error,
                "warnings": self.warnings,
                "summary": self.summary,
                "test_run": self.test_run,
                "attention": self.attention,
                "event_count": len(self.events),
            }


def public_listing(listing: Listing, include_raw: bool = False) -> dict:
    data = listing.model_dump(exclude=None if include_raw else {"raw"})
    data["summary_text"] = listing.summary()
    data["source_label"] = SOURCE_LABELS[listing.source]
    return data


class JobManager:
    def __init__(self, ledger: Ledger = default_ledger):
        self.jobs: dict[str, Job] = {}
        self.ledger = ledger
        self._lock = threading.Lock()

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def active(self) -> Optional[Job]:
        for job in self.jobs.values():
            if job.state in ("running", "submitting"):
                return job
        return None

    def _start_thread(self, job: Job, target, *args) -> None:
        def runner():
            _current.job = job
            try:
                target(job, *args)
            except AppError as err:
                log.error("%s: %s", err.code, en(err.message))
                job.fail(wrap_exception(err))
            except Exception as exc:  # noqa: BLE001
                log.exception("Unexpected error")
                job.fail(wrap_exception(exc, "running the pipeline"))
            finally:
                _current.job = None

        job.thread = threading.Thread(target=runner, name=f"job-{job.id}", daemon=True)
        job.thread.start()

    def start_search(self, criteria: SearchCriteria) -> Job:
        with self._lock:
            if self.active():
                raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                               L("Another search is still running.", "Μια άλλη αναζήτηση βρίσκεται σε εξέλιξη."),
                               L("Wait for it to finish or stop it first.", "Περιμένετε να τελειώσει ή σταματήστε την."))
            job = Job(criteria)
            self.jobs[job.id] = job
            # keep memory bounded
            for old_id in list(self.jobs)[:-20]:
                if self.jobs[old_id].state not in ("running", "submitting"):
                    del self.jobs[old_id]
        self._start_thread(job, run_search, self.ledger)
        return job

    def start_submit(self, job: Job, uids: list[str], test_run: bool = False) -> Job:
        with self._lock:
            if job.state not in ("review", "done"):
                raise AppError("NOT_READY", L("Not ready yet", "Δεν είναι έτοιμο ακόμα"),
                               L("The search has not finished yet.", "Η αναζήτηση δεν έχει τελειώσει ακόμα."))
            if self.active():
                raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                               L("Another task is still running.", "Μια άλλη εργασία βρίσκεται σε εξέλιξη."))
            job.cancel.clear()
            job.test_run = test_run
            job.set_state("submitting")
        self._start_thread(job, run_submit, uids, self.ledger)
        return job

    def cancel(self, job: Job) -> None:
        job.cancel.set()


# --- search ----------------------------------------------------------------------------

def make_crm(settings: Settings) -> CRMClient:
    return CRMClient(settings.crm_base_url, settings.crm_username, settings.crm_password)


def run_search(job: Job, ledger: Ledger) -> None:
    settings = settings_store.get()
    criteria = job.criteria
    if not criteria.areas:
        raise AppError("NO_AREA", L("Choose an area", "Επιλέξτε περιοχή"),
                       L("Pick at least one area to search in.", "Επιλέξτε τουλάχιστον μία περιοχή για αναζήτηση."))
    if not criteria.sources:
        raise AppError("NO_SOURCE", L("Choose a site", "Επιλέξτε site"),
                       L("Pick at least one website to search.", "Επιλέξτε τουλάχιστον ένα site για αναζήτηση."))

    # spitogatos first: xe.gr can block for a long time, and its results should not hold the other site back.
    sources = sorted(criteria.sources, key=lambda source: source == "xe")
    for step_id in ["connect", "browser", *sources, "details", "match"]:
        job.step(step_id, "pending")

    # 1. CRM (needed for locations + duplicate checks)
    job.step("connect", "running", L("Signing in…", "Σύνδεση…"))
    crm = make_crm(settings)
    try:
        info = crm.login()
    except CRMAuthError:
        job.step("connect", "error", L("The CRM rejected the username or password.",
                                       "Το CRM δεν δέχτηκε το όνομα χρήστη ή τον κωδικό."))
        raise
    job.step("connect", "done", L(f"Signed in as {info.get('User')}", f"Συνδεθήκατε ως {info.get('User')}"))

    raw_items: list[tuple[str, dict]] = []
    browser = BrowserSession(settings, cancel=job.cancel)
    try:
        # 2. Browser
        job.step("browser", "running", L("Starting Chrome in the background…", "Εκκίνηση του Chrome στο παρασκήνιο…"))
        browser.start()
        job.step("browser", "done", L("Ready", "Έτοιμο"))

        # 3. Scraping, site by site
        for source in sources:
            job.step(source, "running", L("Opening the website…", "Άνοιγμα του site…"))
            scraper = SCRAPERS[source](browser, _reporter(job, source),
                                       notify=lambda title, message, source=source: job.notice(source, title, message))
            try:
                scraper.open()
                summaries = scraper.search(criteria)
            except CancelledError:
                raise
            except AppError as err:
                job.step(source, "error", err.message, error=err.to_dict())
                job.warn(err)
                continue
            except Exception as exc:  # noqa: BLE001
                err = wrap_exception(exc, f"searching {SOURCE_LABELS[source]}")
                job.step(source, "error", err.message, error=err.to_dict())
                job.warn(err)
                continue
            n = len(summaries)
            found_text = L(f"{n} private listing{'s' if n != 1 else ''} found",
                           f"Βρέθηκ{'ε' if n == 1 else 'αν'} {n} ιδιωτικ{'ή αγγελία' if n == 1 else 'ές αγγελίες'}")
            if scraper.stopped_early:
                # The site stopped answering part-way: keep what was found and say so.
                job.step(source, "warning", join([found_text, L("the site stopped answering, so the search is incomplete",
                                                                "το site σταμάτησε να απαντά, η αναζήτηση είναι ελλιπής")]))
                job.warn(scraper.stopped_early)
            else:
                job.step(source, "done", found_text)

            # 4. Details for this site (while the site is open in the browser)
            for summary in summaries:
                raw_items.append((source, summary))
            _read_details(job, scraper, source, summaries, len(raw_items) - len(summaries), criteria)
    finally:
        browser.close()

    total = len(job.listings)
    job.step("details", "done", L(f"{total} listing{'s' if total != 1 else ''} read",
                                  f"Διαβάστηκ{'ε' if total == 1 else 'αν'} {total} αγγελί{'α' if total == 1 else 'ες'}"))

    # 5. Processing: CRM location + duplicates
    job.step("match", "running", L("Checking locations and duplicates…", "Έλεγχος περιοχών και διπλοεγγραφών…"), 0, total)
    resolver = LocationResolver(crm)
    dupes = DuplicateChecker(crm, ledger)
    listings = list(job.listings.values())
    latin_names = 0
    for i, listing in enumerate(listings, 1):
        job.cancel.is_set() and _raise_cancel()
        if listing.status == "found":
            if not resolver.resolve(listing):
                listing.status = "invalid"
                listing.selected = False
                listing.status_reason = L("Could not match the area to a CRM location.",
                                          "Η περιοχή δεν αντιστοιχεί σε περιοχή του CRM.")
            elif not listing.size_sqm:
                listing.status = "invalid"
                listing.selected = False
                listing.status_reason = MISSING_SIZE
            else:
                dupes.check(listing)
        if not listing.crm.existing_customer_id:
            owner = listing.owner
            name = name_model.owner_name(owner)
            owner.crm_first_name, owner.crm_last_name, owner.gender = name.first, name.last, name.gender
            latin_names += name.source == "rules" and not name.foreign and has_latin(f"{name.first or ''} {name.last}")
            listing.crm.new_contact_name = " ".join(x for x in contact_name(owner) if x)
        job.listing_event(listing)
        job.step("match", "running", L(f"Checked {i} of {total}", f"Ελέγχθηκαν {i} από {total}"), i, total)
    mark_cross_site_duplicates(listings)
    for listing in listings:
        job.listing_event(listing)
    if latin_names and not name_model.is_ready():
        job.warn(AppError(
            "NAME_MODEL_MISSING", L("Owner names in Latin letters", "Ονόματα ιδιοκτητών με λατινικούς χαρακτήρες"),
            L(f"{latin_names} owner name{'s' if latin_names != 1 else ''} will be saved in Latin letters.",
              f"{latin_names} όνομ{'α' if latin_names == 1 else 'ατα'} ιδιοκτητών θα αποθηκευτ{'εί' if latin_names == 1 else 'ούν'} με λατινικούς χαρακτήρες."),
            L("Download the name model in Settings to write them in Greek.",
              "Κατεβάστε το μοντέλο ονομάτων από τις Ρυθμίσεις για να γράφονται στα ελληνικά.")))
    ready = sum(1 for l in listings if l.status == "found")
    job.step("match", "done", L(f"{ready} ready to add", f"{ready} έτοιμ{'ο' if ready == 1 else 'α'} για καταχώρηση"))
    crm.close()

    job.summary = {
        "found": total,
        "ready": ready,
        "duplicates": sum(1 for l in listings if l.status == "duplicate"),
        "invalid": sum(1 for l in listings if l.status == "invalid"),
    }
    job.set_state("review")


def _raise_cancel():
    raise CancelledError()


def _reporter(job: Job, step_id: str):
    def report(message: str, current: Optional[int] = None, total: Optional[int] = None) -> None:
        job.step(step_id, "running", message, current, total)

    return report


def _read_details(job: Job, scraper, source: str, summaries: list[dict], offset: int, criteria: SearchCriteria) -> None:
    label = SOURCE_LABELS[source]
    for i, summary in enumerate(summaries, 1):
        if job.cancel.is_set():
            raise CancelledError()
        job.step("details", "running", L(f"{label}: listing {i} of {len(summaries)}",
                                         f"{label}: αγγελία {i} από {len(summaries)}"), i, len(summaries))
        try:
            raw = scraper.details(summary)
            listing = normalize(source, raw, criteria.transaction, criteria.category)
            # The full ad has the exact floor and creation date: check the filters again.
            if not floor_matches([listing.floor], criteria) or not posted_matches(listing.created_at, criteria):
                log.info("%s does not match the floor / date filters, skipped", listing.uid)
                continue
        except CancelledError:
            raise
        except AppError as err:
            if err.code == "LISTING_GONE":
                log.info("Skipping a %s ad that was taken down: %s", label, err.details)
                continue
            job.warn(err)
            if err.code == "SITE_BLOCKED":
                break
            continue
        except Exception as exc:  # noqa: BLE001
            job.warn(wrap_exception(exc, f"reading a {label} listing"))
            continue
        job.listings[listing.uid] = listing
        job.listing_event(listing)


# --- entry -----------------------------------------------------------------------------

_photo_http = None


def _download(url: str) -> tuple[bytes, str]:
    global _photo_http
    if _photo_http is None:
        _photo_http = httpx.Client(timeout=40, follow_redirects=True,
                                   headers={"User-Agent": "Mozilla/5.0 (AutoListing photo fetch)"})
    res = _photo_http.get(url)
    res.raise_for_status()
    name = PurePosixPath(urlparse(url).path).name or "photo.jpg"
    if "." not in name:
        name += ".jpg"
    return res.content, name


def run_submit(job: Job, uids: list[str], ledger: Ledger) -> None:
    settings = settings_store.get()
    targets = [job.listings[u] for u in uids if u in job.listings and job.listings[u].status in ("found", "failed", "skipped")]
    job.step("entry", "running", L("Signing in to the CRM…", "Σύνδεση στο CRM…"), 0, len(targets))
    crm = make_crm(settings)
    crm.login()

    created = failed = 0
    for i, listing in enumerate(targets, 1):
        if job.cancel.is_set():
            raise CancelledError()
        job.step("entry", "running", L(f"Adding {listing.summary()}", f"Καταχώρηση: {listing.summary()}"),
                 i - 1, len(targets))
        listing.status = "submitting"
        listing.status_reason = ""
        job.listing_event(listing)
        try:
            submit_listing(job, crm, ledger, listing, settings, test_run=job.test_run)
            created += 1 if listing.status == "submitted" else 0
        except CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            err = wrap_exception(exc, "creating a listing in the CRM")
            listing.status = "failed"
            listing.status_reason = err.message
            failed += 1
            job.warn(err)
            log.error("Failed to add %s: %s", listing.uid, en(err.message))
        job.listing_event(listing)

    job.step("entry", "done" if not failed else "warning",
             L(f"{created} added" + (f", {failed} failed" if failed else ""),
               f"{created} καταχωρήθηκ{'ε' if created == 1 else 'αν'}" + (f", {failed} απέτυχ{'ε' if failed == 1 else 'αν'}" if failed else "")),
             len(targets), len(targets))
    crm.close()
    job.summary = {**job.summary, "created": created, "failed": failed, "dry_run": settings.dry_run}
    job.set_state("done")


def submit_listing(job: Job, crm: CRMClient, ledger: Ledger, listing: Listing, settings: Settings,
                   test_run: bool = False) -> None:
    """Create one listing (and its owner contact) in the CRM."""
    if listing.crm.region_id is None or not listing.size_sqm:
        raise AppError("INVALID", L("Missing data", "Λείπουν στοιχεία"),
                       L("This listing is missing its area or location.", "Λείπει το εμβαδόν ή η περιοχή του ακινήτου."))
    if ledger.active_submission(listing.uid):
        listing.status = "duplicate"
        listing.status_reason = L("Already added to the CRM.", "Έχει ήδη καταχωρηθεί στο CRM.")
        return

    if settings.dry_run:
        payload = listing_payload(listing, owner_user_id=crm.user_id, listing_code="(auto)",
                                  customer_id=listing.crm.existing_customer_id)
        listing.raw["crm_payload"] = payload
        listing.raw["crm_customer_payload"] = customer_payload(listing)
        listing.status = "skipped"
        listing.status_reason = L("Dry run: nothing was sent to the CRM.", "Δοκιμαστική εκτέλεση: δεν στάλθηκε τίποτα στο CRM.")
        log.info("Dry run payload built for %s", listing.uid)
        return

    row = ledger.start(uid=listing.uid, source=listing.source, source_url=listing.source_url,
                       summary=listing.summary(), owner=listing.owner.name or listing.owner.phone or "",
                       job_id=job.id, test_run=test_run)
    try:
        # 1) owner contact: reuse an existing one, never modify it
        customer_id = listing.crm.existing_customer_id
        if customer_id:
            listing.crm.customer_created = False
        elif listing.owner.phone or listing.owner.email:
            customer_id = crm.create_customer(customer_payload(listing))
            listing.crm.customer_created = True
            ledger.update(row, crm_customer_id=customer_id, customer_created=1)
            log.info("Created owner contact %s", customer_id)
        listing.crm.customer_id = customer_id
        if customer_id and not listing.crm.customer_created:
            ledger.update(row, crm_customer_id=customer_id, customer_created=0)

        # 2) the listing itself
        code = crm.next_listing_code()
        payload = listing_payload(listing, owner_user_id=crm.user_id, listing_code=code, customer_id=customer_id)
        listing.raw["crm_payload"] = payload
        result = crm.create_listing(payload)
        listing.crm.listing_id = int(result["ID"])
        listing.crm.listing_code = str(result.get("ListingCode") or code or result["ID"])
        listing.crm.url = crm.listing_url(listing.crm.listing_code)
        ledger.update(row, crm_listing_id=listing.crm.listing_id, crm_listing_code=listing.crm.listing_code)
        log.info("Created listing %s (id %s)", listing.crm.listing_code, listing.crm.listing_id)

        # 3) internal note with the source + contact
        try:
            crm.add_listing_note(listing.crm.listing_id, note_text(listing, test_run))
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not add the note: %s", exc)

        # 4) photos
        uploaded = 0
        for url in listing.images[: settings.max_photos]:
            if job.cancel.is_set():
                break
            try:
                content, name = _download(url)
                crm.upload_photo(listing.crm.listing_id, content, name)
                uploaded += 1
                job.step("entry", "running", L(f"Uploading photos for {listing.crm.listing_code} ({uploaded})",
                                               f"Ανέβασμα φωτογραφιών για το {listing.crm.listing_code} ({uploaded})"))
            except Exception as exc:  # noqa: BLE001
                log.warning("Photo %s skipped: %s", url, exc)
            time.sleep(0.2)
        listing.crm.photos_uploaded = uploaded
        ledger.update(row, photos=uploaded, status="submitted")
        listing.status = "submitted"
        listing.status_reason = L(f"Added as {listing.crm.listing_code}", f"Καταχωρήθηκε με κωδικό {listing.crm.listing_code}")
    except Exception as exc:
        ledger.update(row, status="failed", error=str(exc)[:500])
        raise


# --- clean-up of records we created ------------------------------------------------------

def delete_created(row_ids: list[int], ledger: Ledger = default_ledger) -> list[dict]:
    """Delete CRM listings/contacts that AutoListing created (ledger rows only)."""
    settings = settings_store.get()
    crm = make_crm(settings)
    crm.login()
    results = []
    try:
        for row_id in row_ids:
            row = ledger.get(row_id)
            if not row or row.get("deleted_at"):
                results.append({"id": row_id, "ok": False,
                                "message": L("Not found in the local record.", "Δεν βρέθηκε στο τοπικό αρχείο.")})
                continue
            messages = []
            ok = True
            try:
                if row.get("crm_listing_id"):
                    code = str(row.get("crm_listing_code") or "")
                    detail = crm.get_listing(code) if code else {}
                    # Safety: only delete when the CRM record is exactly the one we created.
                    if not detail or int(detail.get("ID") or 0) != int(row["crm_listing_id"]):
                        raise AppError("SAFETY", L("Not deleted", "Δεν διαγράφηκε"),
                                       L("The CRM listing no longer matches our record.",
                                         "Το ακίνητο στο CRM δεν ταιριάζει πια με το αρχείο μας."),
                                       details=f"ledger={row.get('crm_listing_id')}/{code} crm={detail.get('ID')}")
                    if int(detail.get("Statusid") or 0) == 3:
                        messages.append(L(f"listing {code} was already deleted", f"το ακίνητο {code} είχε ήδη διαγραφεί"))
                    else:
                        crm.delete_listing(int(row["crm_listing_id"]), code)
                        messages.append(L(f"listing {code} deleted", f"το ακίνητο {code} διαγράφηκε"))
                if row.get("crm_customer_id") and row.get("customer_created"):
                    customer_id = int(row["crm_customer_id"])
                    others = [
                        item for item in crm.customer_listings(customer_id)
                        if int(item.get("ID") or 0) != int(row.get("crm_listing_id") or 0)
                        and int(item.get("Statusid") or 0) != 3
                    ]
                    if ledger.customer_still_used(customer_id, row_id) or others:
                        messages.append(L("contact kept (it has other listings)", "η επαφή κρατήθηκε (έχει άλλα ακίνητα)"))
                    else:
                        crm.delete_customer(customer_id)
                        messages.append(L("contact deleted", "η επαφή διαγράφηκε"))
                ledger.mark_deleted(row_id)
            except Exception as exc:  # noqa: BLE001
                ok = False
                messages.append(wrap_exception(exc).message)
                log.error("Clean-up of ledger row %s failed: %s", row_id, exc)
            results.append({"id": row_id, "ok": ok, "message": join(messages)})
    finally:
        crm.close()
    return results


manager = JobManager()
