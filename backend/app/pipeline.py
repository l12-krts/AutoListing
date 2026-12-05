"""The pipeline: Scraping → Processing → Entry.

A *search job* scrapes the selected sites, keeps only private listings, normalises them
and checks them against the CRM, then waits for the user to review. A *submit* on the
same job creates the selected listings in the CRM. A *manual job* reads ads from links the
user pasted and creates them in the CRM straight away (``run_manual``). Every step reports
progress as events that the UI streams (``/api/jobs/<id>/events``).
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
from .errors import AppError, CancelledError, CRMAuthError, ListingGoneError, wrap_exception
from .i18n import L, Text, en, join
from .ledger import Ledger, ledger as default_ledger
from .models import SOURCE_LABELS, Area, Listing, SearchCriteria
from .name_model import name_model
from .processing.enrich import DuplicateChecker, LocationResolver, mark_cross_site_duplicates, owner_keys
from .processing.filters import floor_matches, posted_matches
from .processing.links import AdLink, parse_links
from .processing.mapping import contact_name, customer_payload, listing_payload, note_text
from .processing.names import has_latin
from .processing.normalize import MISSING_SIZE, normalize
from .processing.photos import crm_photo_url, is_known, photo_hash
from .processing.update import AGENT_KEYS, plan_update, unexpected_changes
from .processing.vocab import CRM_STATUS_DELETED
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
    def __init__(self, criteria: SearchCriteria, kind: str = "search", links: Optional[list[str]] = None):
        self.id = uuid.uuid4().hex[:12]
        self.created_at = _now()
        self.criteria = criteria
        # "search": search → review → submit. "manual": pasted ad links, created in the CRM straight away.
        self.kind = kind
        self.links = links or []
        self.state = "running"  # running → review → submitting → done | error | cancelled
        self.steps: dict[str, dict] = {}
        self.listings: dict[str, Listing] = {}
        # Older ads that changed in the search period, until the match step keeps the ones in the CRM.
        self.older: dict[str, Listing] = {}
        self.events: list[dict] = []
        self.error: Optional[dict] = None
        self.warnings: list[dict] = []
        self.cancel = threading.Event()
        self.lock = threading.RLock()
        self.thread: Optional[threading.Thread] = None
        self.summary: dict = {}
        self.test_run = False
        # Set when an update changed more than planned: no more CRM listings are updated in this run.
        self.updates_stopped = False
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
                "kind": self.kind,
                "links": self.links,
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
            if self.active() or _bulk_busy():
                raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                               L("Another search is still running.", "Μια άλλη αναζήτηση βρίσκεται σε εξέλιξη."),
                               L("Wait for it to finish or stop it first.", "Περιμένετε να τελειώσει ή σταματήστε την."))
            job = Job(criteria)
            self._add(job)
        self._start_thread(job, run_search, self.ledger)
        return job

    def start_manual(self, text: str, test_run: bool = False) -> Job:
        """Upload the ads behind pasted links (see ``run_manual``)."""
        links, rejected = parse_links(text)
        if not links:
            raise AppError("NO_LINKS", L("No ad links", "Δεν βρέθηκαν σύνδεσμοι αγγελιών"),
                           L("Paste at least one link to an xe.gr or spitogatos.gr ad.",
                             "Επικολλήστε τουλάχιστον έναν σύνδεσμο αγγελίας από το xe.gr ή το spitogatos.gr."),
                           details="\n".join(rejected))
        with self._lock:
            if self.active() or _bulk_busy():
                raise AppError("BUSY", L("Already working", "Εκτελείται ήδη"),
                               L("Another task is still running.", "Μια άλλη εργασία βρίσκεται σε εξέλιξη."),
                               L("Wait for it to finish or stop it first.", "Περιμένετε να τελειώσει ή σταματήστε την."))
            job = Job(SearchCriteria(sources=sorted({link.source for link in links})), kind="manual",
                      links=[link.url for link in links])
            job.test_run = test_run
            self._add(job)
        self._start_thread(job, run_manual, links, rejected, self.ledger)
        return job

    def _add(self, job: Job) -> None:
        self.jobs[job.id] = job
        # keep memory bounded
        for old_id in list(self.jobs)[:-20]:
            if self.jobs[old_id].state not in ("running", "submitting"):
                del self.jobs[old_id]

    def start_submit(self, job: Job, uids: list[str], test_run: bool = False) -> Job:
        with self._lock:
            if job.state not in ("review", "done"):
                raise AppError("NOT_READY", L("Not ready yet", "Δεν είναι έτοιμο ακόμα"),
                               L("The search has not finished yet.", "Η αναζήτηση δεν έχει τελειώσει ακόμα."))
            if self.active() or _bulk_busy():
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


def _sign_in(job: Job, settings: Settings) -> CRMClient:
    job.step("connect", "running", L("Signing in…", "Σύνδεση…"))
    crm = make_crm(settings)
    try:
        info = crm.login()
    except CRMAuthError:
        job.step("connect", "error", L("The CRM rejected the username or password.",
                                       "Το CRM δεν δέχτηκε το όνομα χρήστη ή τον κωδικό."))
        raise
    job.step("connect", "done", L(f"Signed in as {info.get('User')}", f"Συνδεθήκατε ως {info.get('User')}"))
    return crm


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
    crm = _sign_in(job, settings)
    _fill_area_counties(crm, criteria.areas)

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
            changed = len(getattr(scraper, "changed_ids", set()) & {str(s.get("id")) for s in summaries})
            if changed:
                # Older ads that only changed in the period count here too, but are kept only to update the
                # CRM listing they match (the other site may not show changes at all, so it finds fewer).
                found_text = join([found_text, L(f"{changed} of them older ads that changed",
                                                 f"{changed} από αυτές παλαιότερες αγγελίες που άλλαξαν")], " · ")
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
    older = list(job.older.values())
    job.step("match", "running", L("Checking locations and duplicates…", "Έλεγχος περιοχών και διπλοεγγραφών…"), 0, total)
    resolver = LocationResolver(crm)
    dupes = DuplicateChecker(crm, ledger, max_photos=settings.max_photos)
    listings = list(job.listings.values())
    for i, listing in enumerate(listings, 1):
        job.cancel.is_set() and _raise_cancel()
        if listing.status == "found":
            _match_listing(listing, resolver, dupes)
        job.listing_event(listing)
        job.step("match", "running", L(f"Checked {i} of {total}", f"Ελέγχθηκαν {i} από {total}"), i, total)

    # Older ads that changed in the period: kept only when they update a CRM listing.
    kept_older = 0
    for i, listing in enumerate(older, 1):
        job.cancel.is_set() and _raise_cancel()
        job.step("match", "running", L(f"Older ads that changed: {i} of {len(older)}",
                                       f"Παλαιότερες αγγελίες που άλλαξαν: {i} από {len(older)}"), i, len(older))
        _match_listing(listing, resolver, dupes)
        if not (listing.crm.existing_listing_id or listing.crm.listing_code):
            log.info("%s is an older ad with no CRM listing, left out", listing.uid)
            continue
        kept_older += 1
        job.listings[listing.uid] = listing
        listings.append(listing)
        job.listing_event(listing)

    mark_cross_site_duplicates(listings)
    latin_names = 0
    for listing in listings:
        if listing.status == "found" and not listing.crm.existing_customer_id and not listing.crm.existing_listing_id:
            latin_names += _name_new_contact(listing)
        job.listing_event(listing)
    _warn_latin_names(job, latin_names)
    ready = sum(1 for l in listings if l.status == "found")
    message = L(f"{ready} ready to add", f"{ready} έτοιμ{'ο' if ready == 1 else 'α'} για καταχώρηση")
    if older:
        message = join([message, L(f"{kept_older} of {len(older)} older ads that changed are in the CRM",
                                   f"{kept_older} από {len(older)} παλαιότερες αγγελίες που άλλαξαν υπάρχουν στο CRM")])
    job.step("match", "done", message)
    crm.close()

    job.summary = {
        "found": len(listings),
        "ready": ready,
        "updates": sum(1 for l in listings if l.status == "found" and l.crm.existing_listing_id),
        "duplicates": sum(1 for l in listings if l.status == "duplicate"),
        "invalid": sum(1 for l in listings if l.status == "invalid"),
        "older_checked": len(older),
    }
    job.set_state("review")


def _match_listing(listing: Listing, resolver: LocationResolver, dupes: DuplicateChecker,
                   check_area: bool = True) -> None:
    """CRM location, then the CRM listing of the same property (``DuplicateChecker.check``)."""
    if not resolver.resolve(listing):
        listing.status = "invalid"
        listing.selected = False
        listing.status_reason = L("Could not match the area to a CRM location.",
                                  "Η περιοχή δεν αντιστοιχεί σε περιοχή του CRM.")
    elif check_area and _outside_search(listing):
        listing.status = "invalid"
        listing.selected = False
        listing.status_reason = L(f"Outside the area searched (in {listing.crm.location_label}).",
                                  f"Εκτός της περιοχής αναζήτησης (στο {listing.crm.location_label}).")
    elif not listing.size_sqm:
        listing.status = "invalid"
        listing.selected = False
        listing.status_reason = MISSING_SIZE
    else:
        dupes.check(listing)
    if listing.older_ad and listing.crm.existing_listing_id:
        listing.status_reason = join([L("Older ad that changed in the period", "Παλαιότερη αγγελία που άλλαξε μέσα στο διάστημα"),
                                      listing.status_reason], ": ")


def _outside_search(listing: Listing) -> bool:
    """The ad's CRM place is in another region than the area searched (a place of the same name elsewhere)."""
    area = (listing.raw.get("summary") or {}).get("_area") or {}
    region = area.get("region_id")
    return bool(region and listing.crm.region_id and listing.crm.region_id != region)


def _raise_cancel():
    raise CancelledError()


def _fill_area_counties(crm: CRMClient, areas: list[Area]) -> None:
    """Areas saved before the county was kept get it from the CRM: the sites have places with the same name in
    other counties (Αμπελόκηποι Αθήνας / Θεσσαλονίκης), and the county tells which one was meant."""
    for area in areas:
        if area.county or not area.crm_location_id:
            continue
        try:
            items = crm.search_locations(area.name)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not look up the county of %s: %s", area.label, exc)
            continue
        for item in items or []:
            if item.get("ID") == area.crm_location_id:
                area.county = item.get("CountyDescription") or None
                break


def _name_new_contact(listing: Listing) -> bool:
    """Name the owner's new CRM contact. True when a Greeklish name was spelled in Greek by the rules
    (no name model): the spelling is the most likely one, not always the owner's."""
    owner = listing.owner
    name = name_model.owner_name(owner)
    owner.crm_first_name, owner.crm_last_name, owner.gender = name.first, name.last, name.gender
    listing.crm.new_contact_name = " ".join(x for x in contact_name(owner) if x)
    return name.source == "rules" and not name.foreign and has_latin(f"{owner.first_name or ''} {owner.last_name or ''} {owner.name or ''}")


def _warn_latin_names(job: Job, latin_names: int) -> None:
    if latin_names and not name_model.is_ready():
        job.warn(AppError(
            "NAME_MODEL_MISSING", L("Owner names spelled letter by letter", "Ονόματα ιδιοκτητών γραμμένα γράμμα-γράμμα"),
            L(f"{latin_names} owner name{'s' if latin_names != 1 else ''} typed in Latin letters "
              f"{'were' if latin_names != 1 else 'was'} written in Greek letter by letter; check the spelling.",
              f"{latin_names} όνομ{'α' if latin_names == 1 else 'ατα'} ιδιοκτητών με λατινικούς χαρακτήρες "
              f"γράφτηκ{'ε' if latin_names == 1 else 'αν'} στα ελληνικά γράμμα-γράμμα· ελέγξτε την ορθογραφία."),
            L("Download the name model in Settings for better spelling.",
              "Κατεβάστε το μοντέλο ονομάτων από τις Ρυθμίσεις για καλύτερη ορθογραφία.")))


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
            if not floor_matches([listing.floor], criteria):
                log.info("%s does not match the floor filter, skipped", listing.uid)
                continue
            if not posted_matches(listing.created_at, criteria):
                if not criteria.include_changed:
                    log.info("%s was created before the period, skipped", listing.uid)
                    continue
                # Created earlier but changed in the period: checked against the CRM, kept only to update it.
                log.info("%s was created on %s, before the period: kept only if it updates a CRM listing",
                         listing.uid, listing.created_at)
                listing.older_ad = True
                job.older[listing.uid] = listing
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


# --- manual upload ---------------------------------------------------------------------

def run_manual(job: Job, links: list[AdLink], rejected: list[str], ledger: Ledger) -> None:
    """Manual upload: read each pasted ad and add it to the CRM straight away.

    No search, no private-owner filter and no review. Like a search, an ad of a property the CRM already
    has (the same ad added before, the owner's listing, or a listing in the same place) updates that
    listing instead of creating a second one, and the same property pasted from both sites becomes one
    listing with both links. The CRM location, office defaults and the owner contact (an existing contact
    with the same phone is linked, never modified or created twice) work as in a search.
    """
    settings = settings_store.get()
    for step_id in ["connect", "browser", "details", "match", "entry"]:
        job.step(step_id, "pending")
    if rejected:
        n = len(rejected)
        job.warn(AppError(
            "LINKS_IGNORED", L("Some links were ignored", "Κάποιοι σύνδεσμοι αγνοήθηκαν"),
            L(f"{n} link{'s are' if n != 1 else ' is'} not an xe.gr or spitogatos.gr ad.",
              f"{n} σύνδεσμ{'οι δεν είναι αγγελίες' if n != 1 else 'ος δεν είναι αγγελία'} του xe.gr ή του spitogatos.gr."),
            details="\n".join(rejected)))

    crm = _sign_in(job, settings)
    try:
        unread = _read_links(job, links, settings)

        # Processing: the CRM location and owner contact; an ad of a property the CRM already has updates
        # that listing, and the same property pasted from both sites becomes one listing with both links.
        ready = [l for l in job.listings.values() if l.status == "found"]
        job.step("match", "running", L("Finding the CRM area, the owner's contact and the same property…",
                                       "Εύρεση περιοχής στο CRM, επαφής ιδιοκτήτη και ίδιου ακινήτου…"), 0, len(ready))
        resolver = LocationResolver(crm)
        owners = DuplicateChecker(crm, ledger, max_photos=settings.max_photos)
        for i, listing in enumerate(ready, 1):
            job.cancel.is_set() and _raise_cancel()
            _match_listing(listing, resolver, owners, check_area=False)
            if listing.status == "invalid":
                listing.status = "failed"
            job.listing_event(listing)
            job.step("match", "running", L(f"Checked {i} of {len(ready)}", f"Ελέγχθηκαν {i} από {len(ready)}"),
                     i, len(ready))
        mark_cross_site_duplicates(ready)
        latin_names = 0
        for listing in ready:
            if listing.status == "found" and not listing.crm.existing_customer_id and not listing.crm.existing_listing_id:
                latin_names += _name_new_contact(listing)
            job.listing_event(listing)
        _warn_latin_names(job, latin_names)
        targets = [l for l in ready if l.status == "found"]
        unusable = sum(1 for l in ready if l.status == "failed")
        job.step("match", "warning" if unusable else "done",
                 L(f"{len(targets)} ready to add", f"{len(targets)} έτοιμ{'ο' if len(targets) == 1 else 'α'} για καταχώρηση"))

        # Entry
        job.step("entry", "running", L("Creating listings…", "Καταχώρηση ακινήτων…"), 0, len(targets))
        created, updated, _ = _create_listings(job, crm, ledger, targets, settings, check_ledger=False)
    finally:
        crm.close()
    job.summary = {
        "links": len(links),
        "read": len(links) - unread,
        "created": created,
        "updated": updated,
        "duplicates": sum(1 for l in job.listings.values() if l.status == "duplicate"),
        "failed": sum(1 for l in job.listings.values() if l.status == "failed"),
        "dry_run": settings.dry_run,
    }
    job.set_state("done")


def _read_links(job: Job, links: list[AdLink], settings: Settings) -> int:
    """Read each pasted ad into ``job.listings`` (spitogatos.gr first, like a search). An ad that
    cannot be read is listed as failed, with the reason. Returns how many could not be read."""
    total = len(links)
    by_source: dict[str, list[AdLink]] = {}
    for link in links:
        by_source.setdefault(link.source, []).append(link)
    done = unread = 0

    def give_up(rest: list[AdLink], reason: Text) -> None:
        nonlocal done, unread
        for link in rest:
            _link_failed(job, link, reason)
        done += len(rest)
        unread += len(rest)

    browser = BrowserSession(settings, cancel=job.cancel)
    try:
        job.step("browser", "running", L("Starting Chrome in the background…", "Εκκίνηση του Chrome στο παρασκήνιο…"))
        browser.start()
        job.step("browser", "done", L("Ready", "Έτοιμο"))

        for source in sorted(by_source, key=lambda s: s == "xe"):
            label, site_links = SOURCE_LABELS[source], by_source[source]
            job.step("details", "running", L(f"Opening {label}…", f"Άνοιγμα του {label}…"), done, total)
            scraper = SCRAPERS[source](browser, _reporter(job, "details"),
                                       notify=lambda title, message, source=source: job.notice(source, title, message))
            try:
                scraper.open()
            except CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                err = wrap_exception(exc, f"opening {label}")
                job.warn(err)
                give_up(site_links, err.message)
                continue
            for n, link in enumerate(site_links):
                job.cancel.is_set() and _raise_cancel()
                job.step("details", "running", L(f"{label}: ad {done + 1} of {total}", f"{label}: αγγελία {done + 1} από {total}"),
                         done, total)
                try:
                    listing = _read_link(scraper, link)
                except CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    err = wrap_exception(exc, f"reading {link.url}")
                    if err.code == "LISTING_GONE":
                        log.info("The %s ad %s is gone", label, link.url)
                    else:
                        log.warning("Could not read %s: %s", link.url, en(err.message))
                        job.warn(err)
                    if err.code == "SITE_BLOCKED":  # the site stopped answering: the rest would fail the same way
                        give_up(site_links[n:], err.message)
                        break
                    give_up([link], err.message)
                    continue
                done += 1
                job.listings[listing.uid] = listing
                job.listing_event(listing)
    finally:
        browser.close()

    read = total - unread
    job.step("details", "done" if not unread else "warning",
             L(f"{read} of {total} ad{'s' if total != 1 else ''} read",
               f"Διαβάστηκ{'ε' if read == 1 else 'αν'} {read} από {total} αγγελί{'α' if total == 1 else 'ες'}"),
             total, total)
    return unread


def _read_link(scraper, link: AdLink) -> Listing:
    summary: dict = {"id": link.id, "url": link.url} if link.source == "xe" else {"id": link.id}
    raw = scraper.details(summary)
    if not raw.get("detail"):  # spitogatos.gr answers an unknown or removed ad with nothing
        raise ListingGoneError(SOURCE_LABELS[link.source], link.url)
    return normalize(link.source, raw)


def _link_failed(job: Job, link: AdLink, reason: Text) -> None:
    """A pasted link whose ad could not be read: shown with the others, as failed."""
    listing = Listing(uid=link.uid, source=link.source, source_id=link.id, source_url=link.url,
                      property_type_label="", title=link.url, status="failed", status_reason=reason, selected=False)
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
    created, updated, failed = _create_listings(job, crm, ledger, targets, settings)
    crm.close()
    job.summary = {**job.summary, "created": created, "updated": updated, "failed": failed, "dry_run": settings.dry_run}
    job.set_state("done")


def _create_listings(job: Job, crm: CRMClient, ledger: Ledger, targets: list[Listing], settings: Settings,
                     check_ledger: bool = True) -> tuple[int, int, int]:
    """The "entry" step: create each listing in the CRM, or update the CRM listing of the same
    property (``crm.existing_listing_id``). Returns (created, updated, failed)."""
    created = updated = failed = 0
    contacts: dict[str, int] = {}  # owner phone / e-mail → the contact created for them in this run
    for i, listing in enumerate(targets, 1):
        if job.cancel.is_set():
            raise CancelledError()
        code = listing.crm.existing_listing_code
        job.step("entry", "running",
                 L(f"Updating {code} from {listing.summary()}", f"Ενημέρωση του {code}: {listing.summary()}") if code
                 else L(f"Adding {listing.summary()}", f"Καταχώρηση: {listing.summary()}"),
                 i - 1, len(targets))
        listing.status = "submitting"
        listing.status_reason = ""
        job.listing_event(listing)
        try:
            if listing.crm.existing_listing_id:
                update_listing(job, crm, ledger, listing, settings, test_run=job.test_run)
            else:
                submit_listing(job, crm, ledger, listing, settings, test_run=job.test_run, check_ledger=check_ledger,
                               contacts=contacts)
            created += listing.status == "submitted"
            updated += listing.status == "updated"
        except CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            err = wrap_exception(exc, "updating a listing in the CRM" if code else "creating a listing in the CRM")
            listing.status = "failed"
            listing.status_reason = err.message
            failed += 1
            job.warn(err)
            log.error("Failed to %s %s: %s", "update" if code else "add", listing.uid, en(err.message))
        job.listing_event(listing)

    parts_en = [f"{created} added"] + ([f"{updated} updated"] if updated else []) + ([f"{failed} failed"] if failed else [])
    parts_el = ([f"{created} καταχωρήθηκ{'ε' if created == 1 else 'αν'}"]
                + ([f"{updated} ενημερώθηκ{'ε' if updated == 1 else 'αν'}"] if updated else [])
                + ([f"{failed} απέτυχ{'ε' if failed == 1 else 'αν'}"] if failed else []))
    job.step("entry", "done" if not failed else "warning", L(", ".join(parts_en), ", ".join(parts_el)),
             len(targets), len(targets))
    return created, updated, failed


def _owner_contact(crm: CRMClient, listing: Listing, contacts: dict[str, int]) -> tuple[Optional[int], bool]:
    """The owner's CRM contact: the existing one, the one made for their earlier listing in this run, one
    that appeared since the search, or a new one. Returns (contact id, created by AutoListing)."""
    if listing.crm.existing_customer_id:
        return listing.crm.existing_customer_id, False
    keys = owner_keys(listing)
    if not keys:
        return None, False
    for key in keys:
        if key in contacts:  # the same owner's other listing in this run: one contact for all of them
            return contacts[key], True
    found = []
    for key in keys:  # by phone, then by e-mail: the CRM refuses a second contact with either
        try:
            found = crm.find_customers(key)
        except Exception as exc:  # noqa: BLE001
            log.warning("Contact lookup failed before creating one: %s", exc)
        if found:
            break
    if found:
        customer = found[0]
        listing.crm.existing_customer_id = int(customer["Customerid"])
        listing.crm.existing_customer_name = " ".join(
            x for x in [customer.get("Lastname"), customer.get("Firstname")] if x) or None
        return listing.crm.existing_customer_id, False
    customer_id = crm.create_customer(customer_payload(listing))
    for key in keys:
        contacts[key] = customer_id
    log.info("Created owner contact %s", customer_id)
    return customer_id, True


def submit_listing(job: Job, crm: CRMClient, ledger: Ledger, listing: Listing, settings: Settings,
                   test_run: bool = False, check_ledger: bool = True, contacts: Optional[dict[str, int]] = None) -> None:
    """Create one listing (and its owner contact) in the CRM. ``check_ledger=False`` (manual
    upload) creates it even when the same ad was added before."""
    if listing.crm.region_id is None or not listing.size_sqm:
        raise AppError("INVALID", L("Missing data", "Λείπουν στοιχεία"),
                       L("This listing is missing its area or location.", "Λείπει το εμβαδόν ή η περιοχή του ακινήτου."))
    if check_ledger and ledger.active_submission(listing.uid):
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
        # 1) owner contact: reuse an existing one (never modify it), one contact per owner
        customer_id, created_contact = _owner_contact(crm, listing, contacts if contacts is not None else {})
        listing.crm.customer_id = customer_id
        listing.crm.customer_created = created_contact
        if customer_id:
            ledger.update(row, crm_customer_id=customer_id, customer_created=int(created_contact))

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

        # 4) photos (a picture the ad shows twice, or that its twin on the other site also has, only once)
        uploaded = _upload_photos(job, crm, listing, settings.max_photos, known=[])
        listing.crm.photos_uploaded = uploaded
        ledger.update(row, photos=uploaded, status="submitted")
        listing.status = "submitted"
        listing.status_reason = L(f"Added as {listing.crm.listing_code}", f"Καταχωρήθηκε με κωδικό {listing.crm.listing_code}")
    except Exception as exc:
        ledger.update(row, status="failed", error=str(exc)[:500])
        raise


def _upload_photos(job: Job, crm: CRMClient, listing: Listing, limit: int, known: list[int], strict: bool = False) -> int:
    """Upload the ad's photos to ``listing.crm.listing_id`` until ``limit`` were added, skipping a photo
    that is the same picture as one in ``known`` (perceptual hashes, extended as photos are added).
    ``strict``: the listing already has photos, so a photo that cannot be compared is skipped too."""
    uploaded = 0
    for url in listing.images:
        if uploaded >= limit or job.cancel.is_set():
            break
        try:
            content, name = _download(url)
            digest = photo_hash(content)
            if digest is None and strict:
                log.info("Photo %s cannot be compared with the listing's photos, skipped", url)
                continue
            if is_known(digest, known):
                log.info("Photo %s is already on listing %s", url, listing.crm.listing_code)
                continue
            crm.upload_photo(listing.crm.listing_id, content, name)
            uploaded += 1
            if digest is not None:
                known.append(digest)
            job.step("entry", "running", L(f"Uploading photos for {listing.crm.listing_code} ({uploaded})",
                                           f"Ανέβασμα φωτογραφιών για το {listing.crm.listing_code} ({uploaded})"))
        except Exception as exc:  # noqa: BLE001
            log.warning("Photo %s skipped: %s", url, exc)
        time.sleep(0.2)
    return uploaded


def _crm_photo_hashes(crm: CRMClient, listing_id: int) -> Optional[list[int]]:
    """Perceptual hashes of the photos a CRM listing has, or None when they cannot all be read (then
    new photos cannot be told apart from the ones it has, and none are added)."""
    try:
        items = crm.listing_photos(listing_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read the photos of listing %s: %s", listing_id, exc)
        return None
    hashes = []
    for item in items or []:
        url = crm_photo_url(item, crm.base_url)
        if not url:
            log.warning("Listing %s: no address in this photo record, keys %s", listing_id,
                        sorted(item) if isinstance(item, dict) else type(item).__name__)
            return None
        try:
            digest = photo_hash(crm.download(url))
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not download photo %s: %s", url, exc)
            return None
        if digest is None:
            log.warning("Photo %s is not an image that can be compared", url)
            return None
        hashes.append(digest)
    return hashes


def update_listing(job: Job, crm: CRMClient, ledger: Ledger, listing: Listing, settings: Settings,
                   test_run: bool = False) -> None:
    """Update the CRM listing of the same property (``listing.crm.existing_listing_id``) from this newer
    ad: price, empty fields, missing tags, the ad's link in the remarks, new photos and a history note
    (see ``processing/update.py``). The listing is read back to check nothing else changed."""
    code, listing_id = str(listing.crm.existing_listing_code or ""), listing.crm.existing_listing_id
    if job.updates_stopped:
        raise AppError("UPDATES_STOPPED", L("Not updated", "Δεν ενημερώθηκε"),
                       L("Updates were stopped in this run: an earlier update changed more than planned.",
                         "Οι ενημερώσεις σταμάτησαν σε αυτή την εκτέλεση: μια προηγούμενη ενημέρωση άλλαξε περισσότερα από όσα έπρεπε."))
    before = crm.get_listing(code)
    if _as_int(before.get("ID")) != listing_id or _as_int(before.get("Statusid")) == CRM_STATUS_DELETED:
        raise AppError("UPDATE_TARGET_GONE", L("Not updated", "Δεν ενημερώθηκε"),
                       L(f"CRM listing {code} is no longer there.", f"Το ακίνητο {code} δεν υπάρχει πια στο CRM."),
                       details=f"expected id {listing_id}, CRM has {before.get('ID')} / status {before.get('Statusid')}")
    try:
        agents = crm.listing_agent_info(listing_id)
    except Exception as exc:  # noqa: BLE001
        # Saving without them could clear the listing's agents: do not update at all.
        raise AppError("UPDATE_AGENTS_UNREADABLE", L("Not updated", "Δεν ενημερώθηκε"),
                       L(f"The agents of CRM listing {code} could not be read, so it was left as it is.",
                         f"Οι συνεργάτες του ακινήτου {code} δεν διαβάστηκαν, οπότε έμεινε όπως ήταν."),
                       details=repr(exc)) from exc
    plan = plan_update(before, listing, agents=agents, max_photos=settings.max_photos)
    listing.raw["crm_update_payload"] = plan.payload
    if settings.dry_run:
        listing.status = "skipped"
        listing.status_reason = L("Dry run: nothing was sent to the CRM.", "Δοκιμαστική εκτέλεση: δεν στάλθηκε τίποτα στο CRM.")
        return

    row = ledger.start(uid=listing.uid, source=listing.source, source_url=listing.source_url,
                       summary=listing.summary(), owner=listing.owner.name or listing.owner.phone or "",
                       job_id=job.id, test_run=test_run, action="updated")
    listing.crm.listing_id, listing.crm.listing_code, listing.crm.url = listing_id, code, crm.listing_url(code)
    try:
        # 1) price, empty fields, missing tags, remarks; then check that nothing else changed
        if plan.payload:
            crm.update_listing(plan.payload)
            log.info("Updated listing %s: %s", code, en(plan.summary()))
            problems = unexpected_changes(before, crm.get_listing(code), plan)
            problems += _agent_changes(agents, crm, listing_id)
            if problems:
                job.updates_stopped = True
                log.error("Updating %s changed more than planned: %s", code, "; ".join(problems))
                job.warn(AppError(
                    "UPDATE_CHANGED_MORE", L("Check an updated listing", "Ελέγξτε ένα ενημερωμένο ακίνητο"),
                    L(f"Updating {code} changed more than planned, so no more listings are updated in this run.",
                      f"Η ενημέρωση του {code} άλλαξε περισσότερα από όσα έπρεπε, οπότε δεν ενημερώνονται άλλα ακίνητα σε αυτή την εκτέλεση."),
                    L("Open it in the CRM and check it. The details list each change with the value before the update.",
                      "Ανοίξτε το στο CRM και ελέγξτε το. Οι λεπτομέρειες δείχνουν κάθε αλλαγή με την τιμή πριν την ενημέρωση."),
                    details="\n".join(problems)))

        # 2) photos it does not have yet
        uploaded = 0
        known = _crm_photo_hashes(crm, listing_id)
        if known is not None:
            uploaded = _upload_photos(job, crm, listing, max(0, settings.max_photos - len(known)), known, strict=bool(known))
        listing.crm.photos_uploaded = uploaded

        if not plan.payload and not uploaded:
            ledger.update(row, crm_listing_id=listing_id, crm_listing_code=code, status="unchanged")
            listing.status = "duplicate"
            listing.status_reason = L(f"Already in the CRM (code {code}), with nothing new.",
                                      f"Υπάρχει ήδη στο CRM (κωδικός {code}), χωρίς κάτι νέο.")
            return

        # 3) a history note saying what changed
        try:
            crm.add_listing_note(listing_id, plan.note(listing, uploaded, test_run))
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not add the note: %s", exc)
        ledger.update(row, crm_listing_id=listing_id, crm_listing_code=code, photos=uploaded, status="updated")
        listing.status = "updated"
        details = [plan.summary()] if plan.summary()["en"] else []
        if uploaded:
            details.append(L(f"{uploaded} new photo{'s' if uploaded != 1 else ''}",
                             f"{uploaded} νέ{'α φωτογραφία' if uploaded == 1 else 'ες φωτογραφίες'}"))
        head = L(f"Updated {code}", f"Ενημερώθηκε το {code}")
        listing.status_reason = join([head, join(details, ", ")], ": ") if details else head
    except Exception as exc:
        ledger.update(row, status="failed", error=str(exc)[:500])
        raise


def _agent_changes(before: dict, crm: CRMClient, listing_id: int) -> list[str]:
    """The listing's agents that an update changed (read again after it)."""
    try:
        after = crm.listing_agent_info(listing_id)
    except Exception as exc:  # noqa: BLE001
        return [f"agents could not be read back: {exc!r}"]
    return [f"{key}: {before.get(key)!r} → {after.get(key)!r}" for key in AGENT_KEYS
            if str(before.get(key) or "") != str(after.get(key) or "")]


def _bulk_busy() -> bool:
    """A bulk change (app/bulk.py) is running: searches and uploads wait for it."""
    from .bulk import bulk

    return bulk.busy()


def _as_int(value) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


# --- clean-up of records we created ------------------------------------------------------

def delete_created(row_ids: list[int], ledger: Ledger = default_ledger) -> list[dict]:
    """Delete CRM listings/contacts that AutoListing created (ledger rows only). A row that records an
    update of a listing AutoListing did not create is never deleted from the CRM."""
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
            if (row.get("action") or "created") != "created":
                results.append({"id": row_id, "ok": False,
                                "message": L("AutoListing only updated this listing, so it is not deleted.",
                                             "Το AutoListing μόνο ενημέρωσε αυτό το ακίνητο, οπότε δεν διαγράφεται.")})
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
                    ledger.mark_listing_deleted(int(row["crm_listing_id"]))  # and the rows of its updates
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
