"""The small local language model that writes owner names in Greek (see ``processing/names.py``).

The model (Qwen2.5 1.5B Instruct, 4-bit, ~990 MB, Apache-2.0) is not shipped with the app: the user downloads
it from Settings into ``~/.autolisting/models/``. It runs on the CPU through llama.cpp (``llama-cpp-python``),
is loaded on first use and unloaded after a few idle minutes. Until it is downloaded, or if it fails, names
fall back to ``names.rule_based``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from typing import Optional

import httpx

from .config import DATA_DIR
from .i18n import L
from .models import Owner
from .processing import names

log = logging.getLogger("autolisting.names")

MODEL_LABEL = "Qwen2.5 1.5B Instruct (Q4_K_M)"
MODEL_URL = ("https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF/resolve/"
             "9eadc66189c7641e1ddd226b8267a9119b2ce2d4/Qwen2.5-1.5B-Instruct-Q4_K_M.gguf")
MODEL_SIZE = 986_048_768
MODEL_SHA256 = "1adf0b11065d8ad2e8123ea110d1ec956dab4ab038eab665614adba04b6c3370"
MODEL_DIR = DATA_DIR / "models"
MODEL_PATH = MODEL_DIR / "Qwen2.5-1.5B-Instruct-Q4_K_M.gguf"
IDLE_UNLOAD_SECONDS = 300


class DownloadCancelled(Exception):
    pass


def runtime_ready() -> bool:
    """True when llama.cpp imports here (reported by /api/health, checked on the packaged app)."""
    try:
        import llama_cpp  # noqa: F401
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("The name model cannot run here: %r", exc)
        return False


class NameModel:
    def __init__(self) -> None:
        self._lock = threading.RLock()  # guards the state below
        self._run_lock = threading.Lock()  # one inference at a time
        self._llm = None
        self._unload_timer: Optional[threading.Timer] = None
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._downloaded = 0
        self._verifying = False
        self._error: Optional[dict] = None

    # -- download -----------------------------------------------------------------------
    @property
    def part_path(self):
        return MODEL_PATH.with_name(MODEL_PATH.name + ".part")

    def is_ready(self) -> bool:
        return MODEL_PATH.is_file()

    def status(self) -> dict:
        with self._lock:
            downloading = bool(self._thread and self._thread.is_alive())
            if self.is_ready():
                state = "ready"
            elif downloading:
                state = "verifying" if self._verifying else "downloading"
            elif self._error:
                state = "error"
            else:
                state = "missing"
            done = MODEL_SIZE if state == "ready" else self._downloaded if downloading else self._part_size()
            return {"state": state, "model": MODEL_LABEL, "size": MODEL_SIZE, "downloaded": done,
                    "error": self._error if state == "error" else None}

    def _part_size(self) -> int:
        try:
            return self.part_path.stat().st_size
        except OSError:
            return 0

    def start_download(self) -> dict:
        with self._lock:
            if not self.is_ready() and not (self._thread and self._thread.is_alive()):
                self._cancel.clear()
                self._error = None
                self._downloaded = self._part_size()
                self._thread = threading.Thread(target=self._download, name="name-model-download", daemon=True)
                self._thread.start()
        return self.status()

    def _download(self) -> None:
        try:
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            have = self._part_size()
            if have > MODEL_SIZE:
                self.part_path.unlink()
                have = 0
            if have < MODEL_SIZE:
                headers = {"Range": f"bytes={have}-"} if have else {}
                with httpx.stream("GET", MODEL_URL, headers=headers, follow_redirects=True,
                                  timeout=httpx.Timeout(30.0, read=60.0)) as res:
                    if res.status_code not in (200, 206):
                        raise RuntimeError(f"HTTP {res.status_code} from {MODEL_URL}")
                    if res.status_code == 200:  # the server ignored the range: start over
                        have = 0
                    with open(self.part_path, "ab" if have else "wb") as out:
                        self._downloaded = have
                        for chunk in res.iter_bytes(1 << 20):
                            if self._cancel.is_set():
                                raise DownloadCancelled()
                            out.write(chunk)
                            self._downloaded += len(chunk)
            self._verifying = True
            digest = hashlib.sha256()
            with open(self.part_path, "rb") as f:
                for block in iter(lambda: f.read(1 << 22), b""):
                    if self._cancel.is_set():
                        raise DownloadCancelled()
                    digest.update(block)
            if digest.hexdigest() != MODEL_SHA256:
                self.part_path.unlink(missing_ok=True)
                raise RuntimeError(f"Checksum mismatch: got {digest.hexdigest()}, expected {MODEL_SHA256}")
            os.replace(self.part_path, MODEL_PATH)
            log.info("Name model downloaded to %s", MODEL_PATH)
        except DownloadCancelled:
            log.info("Name model download cancelled")
        except Exception as exc:  # noqa: BLE001
            log.warning("Name model download failed: %r", exc)
            with self._lock:
                self._error = {
                    "message": L("The name model could not be downloaded.", "Δεν ήταν δυνατή η λήψη του μοντέλου ονομάτων."),
                    "hint": L("Check the internet connection and try again. The download continues where it stopped.",
                              "Ελέγξτε τη σύνδεση στο internet και δοκιμάστε ξανά. Η λήψη συνεχίζει από εκεί που σταμάτησε."),
                    "details": repr(exc),
                }
        finally:
            self._verifying = False

    def remove(self) -> dict:
        """Stop a download in progress and delete the model (and any partial download)."""
        self._cancel.set()
        thread = self._thread
        if thread:
            thread.join(timeout=30)
        with self._run_lock, self._lock:
            self._unload()
            for path in (MODEL_PATH, self.part_path):
                path.unlink(missing_ok=True)
            self._error = None
            self._downloaded = 0
        return self.status()

    # -- inference ----------------------------------------------------------------------
    def _load(self):
        if self._llm is None:
            from llama_cpp import Llama

            threads = max(1, min(8, (os.cpu_count() or 2) // 2))
            self._llm = Llama(model_path=str(MODEL_PATH), n_ctx=2048, n_threads=threads, verbose=False)
            log.info("Name model loaded (%d threads)", threads)
        return self._llm

    def _unload(self) -> None:
        if self._unload_timer:
            self._unload_timer.cancel()
            self._unload_timer = None
        if self._llm is not None:
            self._llm.close()
            self._llm = None
            log.info("Name model unloaded")

    def _idle_unload(self) -> None:
        with self._run_lock, self._lock:
            self._unload()

    def ask(self, first: list[str], last: list[str]) -> names.OwnerName:
        """Ask the model (raises if it is missing or fails)."""
        return names.parse_answer(self.complete(names.messages(first, last), names.grammar(first, last), 96))

    def read_json(self, messages: list[dict], grammar: str, max_tokens: int = 320) -> dict:
        """The model's answer as JSON, written under a GBNF grammar (AutoRequest reads a buyer's message with it)."""
        return json.loads(self.complete(messages, grammar, max_tokens))

    def complete(self, messages: list[dict], grammar: str, max_tokens: int) -> str:
        """One chat completion under a GBNF grammar (raises if the model is missing or fails)."""
        from llama_cpp import LlamaGrammar

        with self._run_lock:
            with self._lock:
                if self._unload_timer:
                    self._unload_timer.cancel()
                llm = self._load()
            try:
                compiled = LlamaGrammar.from_string(grammar, verbose=False)
                res = llm.create_chat_completion(messages, temperature=0, max_tokens=max_tokens, grammar=compiled)
                return res["choices"][0]["message"]["content"]
            finally:
                with self._lock:
                    self._unload_timer = threading.Timer(IDLE_UNLOAD_SECONDS, self._idle_unload)
                    self._unload_timer.daemon = True
                    self._unload_timer.start()

    def owner_name(self, owner: Owner) -> names.OwnerName:
        """The owner's name for a new CRM contact: from the model when it is downloaded, else by the rules."""
        first, last = names.owner_words(owner)
        if not first and not last:
            return names.OwnerName(first=None, last=names.PRIVATE_OWNER, gender=None, source="none")
        if self.is_ready():
            try:
                result = self.ask(first, last)
                if result.first and result.first.split()[0] not in names.GENDER and not result.foreign:
                    # a first name the list does not know: how Greek names end beats the model's guess
                    result.gender = names.guess_gender(result.first, result.last) or result.gender
                log.info("Name model: %r → %s", " ".join(first + last), result.as_json())
                return result
            except Exception as exc:  # noqa: BLE001
                log.warning("Name model failed for %r, using the rules: %r", " ".join(first + last), exc)
        return names.rule_based(first, last)


name_model = NameModel()
