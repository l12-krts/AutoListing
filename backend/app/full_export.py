"""Full export of CRM listings (bulk editor): every field, the owner contact, agents, notes and every photo of
the chosen listings in one password-protected ``.alx`` file.

An ``.alx`` file is a zip archive (AES-256, the WinZip "AE-2" scheme that 7-Zip, WinRAR, pyzipper and most zip
libraries read) made for moving the listings to another system::

    manifest.json                 format, version, when, the CRM, the field catalog, one entry per listing
    README.txt                    this layout in English and Greek
    listings/<code>/listing.json  "values" (every catalog field, readable), "photos", "crm" (the CRM's own records)
    listings/<code>/photos/01.jpg the photos in the CRM's order: the compressed copies the CRM serves
                                  (``/images/user/<ImagePath>``), not the originals uploaded to it

Zip encryption covers the contents, not the file names (listing codes and photo numbers). JSON is deflated,
photos are stored as they are (JPEG does not compress further). It is read-only: nothing in the CRM changes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .config import DATA_DIR
from .entry.crm import CRMClient
from .errors import AppError
from .i18n import L, Text
from .processing import crm_fields
from .processing.photos import crm_photo_url, crm_placeholder_url

log = logging.getLogger(__name__)

FORMAT = "autolisting-export"
VERSION = 1
EXTENSION = ".alx"
MIN_PASSWORD = 4
WORKERS = 6  # listings read at a time (each with its own CRM session)
MAX_PROBLEMS = 500  # problems kept for the UI (all of them go into the manifest)
AGENT_KEYS = ("ServiceAgent", "PhotosAgent", "EntrustOrderAgent", "VideoAgent")

README = """AutoListing full export (.alx)
==============================

A zip archive (AES-256 encryption) with every field and photo of the exported CRM listings.

  manifest.json                  format, version, export time, source CRM, field catalog ("fields":
                                 key -> English / Greek label and group) and one entry per listing
  listings/<code>/listing.json   one listing:
                                   "values"  every field of the catalog, as the app shows it (null = empty)
                                   "agents"  the listing's agents with their names
                                   "owner"   the owner contact (CustomerDetails)
                                   "notes"   the listing's internal notes
                                   "photos"  the photo files in order, with size and SHA-256
                                   "crm"     the CRM's own records, unchanged: "listing" (ListingDetailsFull),
                                             "grid_row" (SearchRequest row), "agents" (GetListingAgentInfo),
                                             "photos" (GetListingPhotos)
  listings/<code>/photos/NN.ext  the photos in the CRM's order, the compressed copies the CRM serves
                                 (/images/user/<ImagePath>), not the uploaded originals

Field keys: f:<Key> edit-form field, d:<Key> value the CRM keeps by itself, t:<ID> attribute tag,
e:<Key> owner assignment (Στοιχεία Ανάθεσης), plain keys are computed columns (code, status, address...).

-----

Πλήρης εξαγωγή AutoListing (.alx)

Αρχείο zip (κρυπτογράφηση AES-256) με όλα τα πεδία και τις φωτογραφίες των ακινήτων που εξήχθησαν.
manifest.json: μορφή, έκδοση, ώρα, CRM, κατάλογος πεδίων και ένα στοιχείο ανά ακίνητο.
listings/<κωδικός>/listing.json: όλα τα πεδία ("values"), συνεργάτες, ιδιοκτήτης, σημειώσεις, φωτογραφίες
και οι εγγραφές του CRM όπως είναι ("crm"). listings/<κωδικός>/photos/: οι φωτογραφίες.
"""


def exports_dir() -> Path:
    path = DATA_DIR / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def photo_extension(content: bytes, url: str = "") -> str:
    if content[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    tail = url.split("?")[0].rsplit(".", 1)
    return f".{tail[1].lower()}" if len(tail) == 2 and 2 <= len(tail[1]) <= 4 and tail[1].isalnum() else ".bin"


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _int(value) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _folder(code: str, listing_id: int, used: set[str]) -> str:
    name = "".join(ch for ch in str(code or "") if ch.isalnum() or ch in "-_") or f"id-{listing_id}"
    if name in used:
        name = f"{name}-{listing_id}"
    used.add(name)
    return name


class ExportTask:
    """One full export: its progress, and the finished file."""

    def __init__(self, total: int, lang: str):
        self.id = uuid.uuid4().hex[:12]
        self.state = "running"  # running | done | cancelled | error
        self.total = total
        self.done = 0
        self.failed = 0
        self.photos = 0
        self.bytes = 0
        self.lang = lang
        self.problems: list[dict] = []  # {code, error}: a listing not exported, or a part of one missing
        self.message: Optional[Text] = None
        self.path: Optional[Path] = None
        self.file_name = ""
        self.size = 0
        self.started_at = datetime.now().isoformat(timespec="seconds")
        self.cancel = threading.Event()
        self.lock = threading.Lock()

    def problem(self, code: str, error: Text) -> None:
        with self.lock:
            if len(self.problems) < MAX_PROBLEMS:
                self.problems.append({"code": code, "error": error})

    def snapshot(self) -> dict:
        with self.lock:
            return {"id": self.id, "state": self.state, "total": self.total, "done": self.done, "failed": self.failed,
                    "photos": self.photos, "bytes": self.bytes, "problems": list(self.problems),
                    "message": self.message, "file_name": self.file_name, "size": self.size,
                    "started_at": self.started_at}


class FullExporter:
    """Reads each listing's records and photos (``WORKERS`` at a time) and writes them into the ``.alx`` file."""

    def __init__(self, task: ExportTask, rows: list[dict], details: dict[int, dict], agents: dict[int, str],
                 crm_factory: Callable[[], CRMClient], password: str, base_url: str):
        self.task, self.rows, self.details, self.agents = task, rows, details, agents
        self.crm_factory, self.password, self.base_url = crm_factory, password, base_url
        self.context = {"agents": agents, "base_url": base_url}
        self.placeholder: Optional[str] = None  # SHA-256 of the CRM's "no photo" image (answer to a missing path)

    # -- reading one listing -------------------------------------------------------------
    def gather(self, crm: CRMClient, row: dict) -> dict:
        """Everything about one listing; raises when its record cannot be read (it is then left out)."""
        from .bulk import merge_record

        listing_id = _int(row.get("ID"))
        code = str(row.get("ListingCode") or "")
        detail = self.details.get(listing_id) if listing_id is not None else None
        if detail is None:
            detail = crm.get_listing(code)
            if _int(detail.get("ID")) != listing_id:
                raise LookupError(f"listing {code} read back with ID {detail.get('ID')}, expected {listing_id}")
        record = merge_record(row, detail)
        out: dict = {"id": listing_id, "code": code, "row": row, "detail": detail, "record": record, "problems": []}

        def part(name: str, fn, default):
            try:
                return fn()
            except Exception as exc:  # noqa: BLE001
                log.warning("Full export: %s of listing %s not read: %s", name, code, exc)
                out["problems"].append(L(f"{name} not read: {exc}", f"{_EL_PART.get(name, name)}: δεν διαβάστηκε ({exc})"))
                return default

        out["agents"] = part("Agents", lambda: crm.listing_agent_info(listing_id) or {}, {})
        customer_id = _int(record.get("CustID"))
        out["owner"] = part("Owner contact", lambda: self._customer(crm, customer_id), None) if customer_id else None
        out["notes"] = part("Notes", lambda: crm.listing_notes(listing_id) or [], [])
        items = part("Photos", lambda: crm.listing_photos(listing_id) or [], [])
        if not items and detail.get("Images"):  # the record lists the photo paths too
            items = [{"ImagePath": p} for p in detail["Images"] if isinstance(p, str) and p.strip()]
        out["photo_records"] = items
        photos = []
        for i, item in enumerate(items, 1):
            url = crm_photo_url(item, crm.base_url or self.base_url)
            if not url:
                out["problems"].append(L(f"Photo {i} has no address", f"Η φωτογραφία {i} δεν έχει διεύθυνση"))
                continue
            try:
                content = crm.download(url)
            except Exception as exc:  # noqa: BLE001
                log.warning("Full export: photo %s of listing %s not downloaded: %s", url, code, exc)
                out["problems"].append(L(f"Photo {i} not downloaded: {exc}", f"Η φωτογραφία {i} δεν κατέβηκε: {exc}"))
                continue
            if self.placeholder and hashlib.sha256(content).hexdigest() == self.placeholder:
                out["problems"].append(L(f"Photo {i} is missing in the CRM", f"Η φωτογραφία {i} λείπει από το CRM"))
                continue
            photos.append({"n": i, "url": url, "content": content, "record": item})
            if self.task.cancel.is_set():
                break
        out["photos"] = photos
        return out

    def _placeholder(self, crm: CRMClient) -> Optional[str]:
        """The CRM answers a photo path it does not have with a "no photo" image: its hash, to leave those out."""
        try:
            return hashlib.sha256(crm.download(crm_placeholder_url(crm.base_url or self.base_url))).hexdigest()
        except Exception:  # noqa: BLE001 - a 404 here means missing photos are 404s too
            return None

    @staticmethod
    def _customer(crm: CRMClient, customer_id: int) -> Optional[dict]:
        records = crm.call("AdminSvc::CustomerDetails", http="GET", params={"id": str(customer_id)}) or []
        record = records[0] if isinstance(records, list) and records else records if isinstance(records, dict) else None
        return record or None

    # -- writing ------------------------------------------------------------------------
    def listing_document(self, item: dict, photo_files: list[dict]) -> dict:
        from .bulk import column_value, field_catalog

        record, lang = item["record"], self.task.lang
        values = {}
        for field in field_catalog():
            try:
                value = column_value(field["key"], record, self.context, lang)
            except Exception:  # noqa: BLE001 - one odd value must not stop the export
                value = None
            values[field["key"]] = value
        agents = {}
        for key in AGENT_KEYS:
            agent_id = _int((item["agents"] or {}).get(key))
            agents[key] = {"id": agent_id, "name": self.agents.get(agent_id) if agent_id else None}
        owner_id = _int(record.get("OwnerID"))
        agents["OwnerID"] = {"id": owner_id, "name": self.agents.get(owner_id) if owner_id else None}
        return {
            "format": FORMAT, "version": VERSION, "id": item["id"], "code": item["code"],
            "link": f"{self.base_url}/panel/edit/{item['code']}" if self.base_url else None,
            "values": values, "agents": agents, "owner": item["owner"], "notes": item["notes"], "photos": photo_files,
            "crm": {"listing": item["detail"], "grid_row": item["row"], "agents": item["agents"],
                    "photos": item["photo_records"]},
        }

    def run(self) -> None:
        task = self.task
        directory = exports_dir()
        part_path = directory / f"{task.id}.part"
        try:
            import pyzipper

            crm = self.crm_factory()
            self.placeholder = self._placeholder(crm)
            clients = [crm] + [crm.clone() for _ in range(min(WORKERS, len(self.rows)) - 1) if hasattr(crm, "clone")]
            pool: "queue.Queue[CRMClient]" = queue.Queue()
            for client in clients:
                pool.put(client)

            def read(row: dict):
                if task.cancel.is_set():
                    return row, None
                client = pool.get()
                try:
                    return row, self.gather(client, row)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Full export: listing %s not read: %s", row.get("ListingCode"), exc)
                    return row, exc
                finally:
                    pool.put(client)

            entries, failed, used = [], [], set()
            photo_count = 0
            with pyzipper.AESZipFile(part_path, "w", compression=pyzipper.ZIP_DEFLATED,
                                     encryption=pyzipper.WZ_AES) as zf:
                zf.setpassword(self.password.encode("utf-8"))
                zf.setencryption(pyzipper.WZ_AES, nbits=256)
                zf.writestr("README.txt", README.encode("utf-8"))
                try:
                    with ThreadPoolExecutor(max_workers=len(clients), thread_name_prefix="full-export") as ex:
                        # In chunks, so photos waiting to be written stay a few listings' worth.
                        step = len(clients) * 2
                        for start in range(0, len(self.rows), step):
                            if task.cancel.is_set():
                                break
                            for row, item in ex.map(read, self.rows[start:start + step]):
                                if task.cancel.is_set() or item is None:
                                    break
                                code = str(row.get("ListingCode") or "")
                                if isinstance(item, Exception):
                                    error = L(f"Not exported: {item}", f"Δεν εξήχθη: {item}")
                                    failed.append({"code": code, "id": _int(row.get("ID")), "error": str(item)})
                                    task.problem(code, error)
                                    with task.lock:
                                        task.done += 1
                                        task.failed += 1
                                    continue
                                folder = _folder(code, item["id"], used)
                                photo_files = []
                                for photo in item["photos"]:
                                    name = f"photos/{photo['n']:02d}{photo_extension(photo['content'], photo['url'])}"
                                    zf.writestr(f"listings/{folder}/{name}", photo["content"],
                                                compress_type=pyzipper.ZIP_STORED)
                                    image_path = photo["record"].get("ImagePath") if isinstance(photo["record"], dict) else None
                                    photo_files.append({"file": name, "source": photo["url"], "image_path": image_path,
                                                        "size": len(photo["content"]),
                                                        "sha256": hashlib.sha256(photo["content"]).hexdigest()})
                                    with task.lock:
                                        task.photos += 1
                                        task.bytes += len(photo["content"])
                                doc = self.listing_document(item, photo_files)
                                zf.writestr(f"listings/{folder}/listing.json", _json(doc))
                                photo_count += len(photo_files)
                                for problem in item["problems"]:
                                    task.problem(code, problem)
                                record = item["record"]
                                entries.append({
                                    "code": code, "id": item["id"], "folder": f"listings/{folder}",
                                    "address": record.get("ListingAddress"), "price": record.get("CurrentPrice"),
                                    "photos": len(photo_files), "photos_listed": len(item["photo_records"]),
                                    "problems": [p["en"] if isinstance(p, dict) else p for p in item["problems"]],
                                })
                                with task.lock:
                                    task.done += 1
                finally:
                    for client in clients:
                        client.close()
                if task.cancel.is_set():
                    raise _Cancelled()
                from .bulk import field_catalog

                manifest = {
                    "format": FORMAT, "version": VERSION, "app": _app_version(),
                    "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "source": {"crm": self.base_url}, "language": task.lang,
                    "listing_count": len(entries), "photo_count": photo_count,
                    "listings": entries, "failed": failed,
                    "fields": [{"key": f["key"], "en": f["en"], "el": f["el"], "group": f["group"]} for f in field_catalog()],
                    "agents": {str(k): v for k, v in self.agents.items()},
                }
                zf.writestr("manifest.json", _json(manifest))
            final = directory / f"AutoListing-{datetime.now():%Y-%m-%d-%H%M}-{len(entries)}{EXTENSION}"
            part_path.replace(final)
            with task.lock:
                task.path, task.file_name, task.size = final, final.name, final.stat().st_size
                task.state = "done"
            log.info("Full export: %d listing(s), %d photo(s), %d failed → %s (%d bytes)",
                     len(entries), photo_count, len(failed), final, task.size)
        except _Cancelled:
            part_path.unlink(missing_ok=True)
            task.state = "cancelled"
        except Exception as exc:  # noqa: BLE001
            log.exception("Full export failed")
            part_path.unlink(missing_ok=True)
            task.message = L(f"The export stopped: {exc}", f"Η εξαγωγή σταμάτησε: {exc}")
            task.state = "error"


_EL_PART = {"Agents": "Συνεργάτες", "Owner contact": "Επαφή ιδιοκτήτη", "Notes": "Σημειώσεις", "Photos": "Φωτογραφίες"}


class _Cancelled(Exception):
    pass


def _app_version() -> str:
    from . import __version__
    return __version__


def check_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AppError("EXPORT_PASSWORD", L("Password too short", "Πολύ μικρός κωδικός"),
                       L(f"Choose a password of at least {MIN_PASSWORD} characters for the file.",
                         f"Επιλέξτε κωδικό για το αρχείο με τουλάχιστον {MIN_PASSWORD} χαρακτήρες."))


def clear_old_exports(keep: Optional[Path] = None) -> None:
    """Delete earlier export files (only the latest one is offered for download)."""
    for path in exports_dir().iterdir():
        if path.suffix in (EXTENSION, ".part") and path != keep:
            try:
                path.unlink()
            except OSError as exc:
                log.warning("Could not delete the old export %s: %s", path, exc)
