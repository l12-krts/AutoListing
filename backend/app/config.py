"""Application settings.

Settings are stored as JSON in the data directory (``~/.autolisting`` by default,
override with ``AUTOLISTING_DATA_DIR``). Credentials can also come from environment
variables or a ``backend/.env`` file so they never have to be committed.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("AUTOLISTING_DATA_DIR") or (Path.home() / ".autolisting"))
SETTINGS_FILE = DATA_DIR / "settings.json"

_ENV_MAP = {
    "AUTOLISTING_CRM_URL": "crm_base_url",
    "AUTOLISTING_CRM_USERNAME": "crm_username",
    "AUTOLISTING_CRM_PASSWORD": "crm_password",
    "AUTOLISTING_CHROME_PATH": "chrome_path",
}


class Settings(BaseModel):
    crm_base_url: str = "https://www.reactestate.gr"
    crm_username: str = ""
    crm_password: str = ""
    # Path to a Chrome/Chromium binary. Empty = auto-detect the installed Google Chrome.
    chrome_path: str = ""
    # Show the automated browser window (useful when debugging). Hidden off-screen otherwise.
    show_browser: bool = False
    # Maximum number of photos uploaded per listing.
    max_photos: int = Field(default=20, ge=0, le=60)
    # Pace multiplier for requests to the listing sites (1 = normal, 2 = twice as slow).
    # The sites rate-limit aggressive clients, so slower is safer for big searches.
    pace: float = Field(default=1.0, ge=0.2, le=5.0)
    # Developer option: build every CRM payload but never send it.
    dry_run: bool = False

    def public(self) -> dict:
        """Settings safe to send to the UI (password masked)."""
        data = self.model_dump()
        data["crm_password_set"] = bool(self.crm_password)
        data["crm_password"] = ""
        return data


def _read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class SettingsStore:
    """Thread-safe settings holder backed by a JSON file."""

    def __init__(self, path: Path = SETTINGS_FILE):
        self._path = path
        self._lock = threading.Lock()
        self._settings = self._load()

    def _load(self) -> Settings:
        data: dict = {}
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
        settings = Settings(**{k: v for k, v in data.items() if k in Settings.model_fields})
        env = {**_read_dotenv(BACKEND_DIR / ".env"), **os.environ}
        overrides = {field: env[var] for var, field in _ENV_MAP.items() if env.get(var)}
        if overrides:
            settings = settings.model_copy(update=overrides)
        return settings

    def get(self) -> Settings:
        with self._lock:
            return self._settings.model_copy()

    def update(self, changes: dict) -> Settings:
        with self._lock:
            clean = {k: v for k, v in changes.items() if k in Settings.model_fields}
            # An empty password from the UI means "keep the current one".
            if clean.get("crm_password", None) == "":
                clean.pop("crm_password")
            self._settings = Settings(**{**self._settings.model_dump(), **clean})
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._settings.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(self._path, 0o600)
            except OSError:
                pass
            return self._settings.model_copy()


settings_store = SettingsStore()
