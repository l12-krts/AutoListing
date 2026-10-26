"""Automated Chrome session built on undetected-chromedriver.

Both listing sites sit behind bot protection, so pages are opened in a real (but hidden)
Chrome window. After the first page load, data requests are made with ``fetch()`` from
inside that page, so they carry the browser's cookies and fingerprint and look like the
site's own requests. If Chrome dies, the session restarts itself and retries.
"""

from __future__ import annotations

import contextlib
import logging
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .config import DATA_DIR, Settings

from .errors import BrowserError
from .i18n import L

log = logging.getLogger("autolisting.browser")

# Third-party noise that slows pages down and is never needed for scraping.
BLOCKED_URL_PATTERNS = [
    "*googlesyndication.com*", "*doubleclick.net*", "*google-analytics.com*", "*googletagmanager.com*",
    "*googleadservices.com*", "*facebook.net*", "*facebook.com/tr*", "*analytics.tiktok.com*", "*hotjar*",
    "*criteo*", "*adnxs.com*", "*pubmatic.com*", "*rubiconproject.com*", "*openx.net*", "*amazon-adsystem*",
    "*taboola*", "*outbrain*", "*clarity.ms*", "*cmp.inmobi.com*", "*onesignal*", "*smartadserver*",
    "*.jpg*", "*.jpeg*", "*.png*", "*.webp*", "*.gif*", "*.woff*", "*.woff2*", "*.mp4*",
    "*tiles*", "*maptiler*", "*openstreetmap*",
]

_FETCH_JS = """
const cb = arguments[arguments.length - 1];
const [url, method, headers, body, timeoutMs] = arguments;
const ctrl = new AbortController();
const timer = setTimeout(() => ctrl.abort(), timeoutMs);
const opts = {method, headers: headers || {}, credentials: 'include', signal: ctrl.signal};
if (body !== null && body !== undefined) opts.body = body;
fetch(url, opts)
  .then(r => r.text().then(text => { clearTimeout(timer); cb({status: r.status, text: text, url: r.url}); }))
  .catch(e => { clearTimeout(timer); cb({status: 0, text: String(e), url: url}); });
"""

_CRASH_MARKERS = ("invalid session id", "disconnected", "not connected to devtools", "chrome not reachable",
                  "no such window", "target window already closed", "session deleted", "tab crashed",
                  "connection refused", "max retries exceeded", "web view not found")


def _is_crash(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _CRASH_MARKERS)


# --- Chrome discovery -----------------------------------------------------------------

def _candidate_paths() -> list[str]:
    system = platform.system()
    if system == "Windows":
        roots = [os.environ.get(v, "") for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        return [str(Path(r) / "Google" / "Chrome" / "Application" / "chrome.exe") for r in roots if r]
    if system == "Darwin":
        return [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    names = ["google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser"]
    return [p for p in (shutil.which(n) for n in names) if p]


def find_chrome(custom: str = "") -> str:
    for path in [custom, os.environ.get("AUTOLISTING_CHROME_PATH", ""), *_candidate_paths()]:
        if path and Path(path).exists():
            return path
    raise BrowserError(
        L("Google Chrome was not found on this computer.", "Το Google Chrome δεν βρέθηκε σε αυτόν τον υπολογιστή."),
        hint=L("Install Google Chrome, or set its location in Settings → Advanced.",
               "Εγκαταστήστε το Google Chrome ή ορίστε τη θέση του στις Ρυθμίσεις → Για προχωρημένους."),
    )


def _windows_file_major_version(path: str) -> Optional[int]:
    """Major version from the .exe's version resource (Windows API, no subprocess)."""
    import ctypes
    from ctypes import wintypes

    class _FixedFileInfo(ctypes.Structure):
        _fields_ = [("dwSignature", wintypes.DWORD), ("dwStrucVersion", wintypes.DWORD),
                    ("dwFileVersionMS", wintypes.DWORD), ("dwFileVersionLS", wintypes.DWORD),
                    ("dwProductVersionMS", wintypes.DWORD), ("dwProductVersionLS", wintypes.DWORD)]

    api = ctypes.WinDLL("version")
    api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    api.GetFileVersionInfoW.restype = wintypes.BOOL
    api.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.POINTER(wintypes.UINT)]
    api.VerQueryValueW.restype = wintypes.BOOL

    size = api.GetFileVersionInfoSizeW(path, None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(path, 0, size, buf):
        return None
    ptr, length = ctypes.c_void_p(), wintypes.UINT()
    if not api.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) or not ptr.value:
        return None
    info = ctypes.cast(ptr, ctypes.POINTER(_FixedFileInfo)).contents
    return (info.dwProductVersionMS >> 16) or None


def chrome_major_version(path: str) -> Optional[int]:
    """Best-effort detection of Chrome's major version (needed to pick the right driver)."""
    if platform.system() == "Windows":
        # The .exe itself first: while Chrome has an update waiting for a restart, the Application
        # folder already holds the new version's folder but chrome.exe is still the old version.
        try:
            major = _windows_file_major_version(path)
            if major:
                return major
        except Exception:  # noqa: BLE001
            log.debug("Reading chrome.exe's version failed", exc_info=True)
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"(Get-Item '{path}').VersionInfo.ProductVersion"],
                capture_output=True, text=True, timeout=15,
            ).stdout
            m = re.search(r"(\d+)\.", out)
            if m:
                return int(m.group(1))
        except Exception:  # noqa: BLE001
            pass
        app_dir = Path(path).parent
        versions = [p.name for p in app_dir.iterdir() if re.match(r"^\d+\.\d+\.\d+\.\d+$", p.name)] if app_dir.exists() else []
        if versions:
            return int(sorted(versions, key=lambda v: [int(x) for x in v.split(".")])[-1].split(".")[0])
        return None
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20).stdout
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r"(\d+)\.\d+\.\d+", out)
    return int(m.group(1)) if m else None


# --- ChromeDriver ------------------------------------------------------------------------

DRIVERS_DIR = DATA_DIR / "chromedriver"
PROFILE_DIR = DATA_DIR / "chrome-profile"
_CFT_MILESTONES = ("https://googlechromelabs.github.io/chrome-for-testing/"
                   "latest-versions-per-milestone-with-downloads.json")
_DRIVER_LOCK = threading.Lock()


def _driver_platform() -> str:
    system = platform.system()
    if system == "Windows":
        return "win64" if platform.machine().endswith("64") else "win32"
    if system == "Darwin":
        return "mac-arm64" if platform.machine().lower() in ("arm64", "aarch64") else "mac-x64"
    return "linux64"


def ensure_driver(major: Optional[int]) -> Optional[str]:
    """A ChromeDriver for Chrome ``major``, downloaded once and kept in the data folder.

    Left alone, undetected-chromedriver deletes, re-downloads (with no timeout) and re-patches its
    driver on every start. On Windows that is slow and fragile: antivirus scans the new .exe each
    time, and a driver left running by an earlier run keeps the file locked. A driver kept here is
    patched by undetected-chromedriver on first use and reused afterwards.
    Returns None (= let undetected-chromedriver fetch one itself) when it cannot be downloaded.
    """
    if not major:
        return None
    exe = "chromedriver.exe" if platform.system() == "Windows" else "chromedriver"
    target = DRIVERS_DIR / str(major) / exe
    with _DRIVER_LOCK:
        if target.is_file():
            return str(target)
        import io
        import json
        import urllib.request
        import zipfile

        plat = _driver_platform()
        try:
            log.info("Downloading ChromeDriver %s (%s)", major, plat)
            with urllib.request.urlopen(_CFT_MILESTONES, timeout=30) as resp:
                milestones = json.load(resp)["milestones"]
            downloads = milestones[str(major)]["downloads"]["chromedriver"]
            url = next(d["url"] for d in downloads if d["platform"] == plat)
            with urllib.request.urlopen(url, timeout=180) as resp:
                blob = resp.read()
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                member = next(n for n in zf.namelist() if n.rsplit("/", 1)[-1] == exe)
                content = zf.read(member)
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            part.write_bytes(content)
            part.chmod(0o755)
            os.replace(part, target)
            return str(target)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not download ChromeDriver %s: %r", major, exc)
            return None


def kill_leftover_chrome(profile: Path = PROFILE_DIR, drivers: Path = DRIVERS_DIR) -> int:
    """Kill Chrome processes still running on our profile, and drivers started from our folder.

    Chrome allows one browser per profile folder. If one is left over (a start that failed half-way,
    a crashed backend), every new launch hands its window to that old process and exits, so the
    driver waits a minute for a DevTools port that never opens and fails with "cannot connect to
    chrome". The user's own Chrome uses another profile and is never touched.
    """
    try:
        import psutil
    except ImportError:
        log.warning("psutil is not installed; cannot clean up leftover Chrome processes")
        return 0
    profile_key = os.path.normcase(str(profile))
    drivers_key = os.path.normcase(str(drivers))
    victims = []
    for proc in psutil.process_iter(["name"]):
        try:
            if proc.pid == os.getpid() or "chrom" not in (proc.info["name"] or "").lower():
                continue
            cmdline = os.path.normcase(" ".join(proc.cmdline()))
            exe = os.path.normcase(proc.exe() or "")
        except psutil.Error:
            continue
        if profile_key in cmdline or exe.startswith(drivers_key):
            victims.append(proc)
    for proc in victims:
        with contextlib.suppress(psutil.Error):
            proc.kill()
    if victims:
        psutil.wait_procs(victims, timeout=8)
    return len(victims)


# --- Virtual display (Linux without a desktop) ------------------------------------------

class _VirtualDisplay:
    def __init__(self):
        self.proc: Optional[subprocess.Popen] = None
        self.previous: Optional[str] = None

    def start(self) -> None:
        xvfb = shutil.which("Xvfb")
        if not xvfb:
            raise BrowserError(
                L("No screen is available for the browser and Xvfb is not installed.",
                  "Δεν υπάρχει οθόνη για τον browser και το Xvfb δεν είναι εγκατεστημένο."),
                hint=L("Install Xvfb (apt install xvfb) or run the app on a desktop.",
                       "Εγκαταστήστε το Xvfb (apt install xvfb) ή τρέξτε την εφαρμογή σε υπολογιστή με οθόνη."),
            )
        for num in range(91, 120):
            if Path(f"/tmp/.X{num}-lock").exists():
                continue
            proc = subprocess.Popen([xvfb, f":{num}", "-screen", "0", "1920x1080x24", "-nolisten", "tcp"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.8)
            if proc.poll() is None:
                self.proc = proc
                self.previous = os.environ.get("DISPLAY")
                os.environ["DISPLAY"] = f":{num}"
                log.info("Started virtual display :%s", num)
                return
        raise BrowserError(L("Could not start a virtual display for the browser.",
                             "Δεν ξεκίνησε η εικονική οθόνη για τον browser."))

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(Exception):
                self.proc.wait(timeout=5)
        self.proc = None
        if self.previous is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = self.previous


_POPEN_LOCK = threading.Lock()


@contextlib.contextmanager
def _chrome_output_to(log_path: Path):
    """undetected-chromedriver starts Chrome with stdout/stderr piped and never reads the
    pipes. Redirect them to a log file instead so a chatty Chrome can never block."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    original = subprocess.Popen
    handle = open(log_path, "ab")

    class _Popen(original):  # type: ignore[misc, valid-type]
        def __init__(self, args, *a, **kw):
            if isinstance(args, (list, tuple)) and args and "chrom" in Path(str(args[0])).name.lower():
                kw["stdin"] = subprocess.DEVNULL
                kw["stdout"] = handle
                kw["stderr"] = handle
            super().__init__(args, *a, **kw)

    with _POPEN_LOCK:
        subprocess.Popen = _Popen  # type: ignore[misc]
        try:
            yield
        finally:
            subprocess.Popen = original  # type: ignore[misc]
            handle.close()


class FetchResult:
    def __init__(self, status: int, text: str, url: str):
        self.status = status
        self.text = text
        self.url = url

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self):
        import json

        return json.loads(self.text)

    def __repr__(self) -> str:
        return f"<FetchResult {self.status} {self.url} {len(self.text)}b>"


class BrowserSession:
    """One hidden Chrome window shared by the scrapers of a run (used from one thread)."""

    def __init__(self, settings: Settings, cancel: Optional[threading.Event] = None):
        self.settings = settings
        self.cancel = cancel or threading.Event()
        self.driver = None
        self.display: Optional[_VirtualDisplay] = None
        self.bootstrap: Optional[Callable[[], None]] = None  # re-opens the current site after a restart
        self.restarts = 0
        self.chrome_path = ""
        self.chrome_version: Optional[int] = None

    # -- lifecycle --
    def start(self) -> None:
        if self.driver is not None:
            return
        try:
            import undetected_chromedriver as uc
        except ImportError as exc:  # pragma: no cover
            raise BrowserError(L("The browser automation package is missing.",
                                 "Λείπει το πακέτο αυτοματισμού του browser."), details=str(exc)) from exc

        self.chrome_path = find_chrome(self.settings.chrome_path)
        self.chrome_version = chrome_major_version(self.chrome_path)
        system = platform.system()
        if system == "Linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            self.display = _VirtualDisplay()
            self.display.start()

        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        last: Optional[BaseException] = None
        for attempt in range(1, 3):
            self.check_cancel()
            leftover = kill_leftover_chrome()
            if leftover:
                log.warning("Closed %s Chrome process(es) left over on the AutoListing profile", leftover)
            driver_path = ensure_driver(self.chrome_version)
            log.info("Starting Chrome %s (%s), driver %s, attempt %s", self.chrome_version or "?", self.chrome_path,
                     driver_path or "from undetected-chromedriver", attempt)
            try:
                with _chrome_output_to(DATA_DIR / "logs" / "chrome.log"):
                    self.driver = uc.Chrome(
                        options=self._options(uc),
                        browser_executable_path=self.chrome_path,
                        driver_executable_path=driver_path,
                        version_main=self.chrome_version,
                        user_data_dir=str(PROFILE_DIR),
                        use_subprocess=True,
                    )
                break
            except Exception as exc:  # noqa: BLE001
                self.driver = None
                last = exc
                log.warning("Chrome did not start: %s", str(exc).strip().splitlines()[0] if str(exc).strip() else repr(exc))
                # The Chrome it launched is still running and would hold the profile for the next try.
                kill_leftover_chrome()
                m = re.search(r"Current browser version is (\d+)", str(exc))
                if m:
                    self.chrome_version = int(m.group(1))
        else:
            raise BrowserError(
                L("Chrome could not be started for searching.", "Το Chrome δεν ξεκίνησε για την αναζήτηση."),
                details=f"chrome={self.chrome_path} version={self.chrome_version}\n{last!r}",
                hint=L("Close the app, wait a few seconds and try again. If it keeps happening, copy this error "
                       "and the file chrome.log from the AutoListing logs folder.",
                       "Κλείστε την εφαρμογή, περιμένετε λίγα δευτερόλεπτα και δοκιμάστε ξανά. Αν συνεχίζει, "
                       "αντιγράψτε αυτό το σφάλμα και το αρχείο chrome.log από τον φάκελο logs του AutoListing."),
            ) from last

        self.driver.set_page_load_timeout(60)
        self.driver.set_script_timeout(90)
        if not self.settings.show_browser and system == "Darwin":
            with contextlib.suppress(Exception):
                self.driver.minimize_window()
        with contextlib.suppress(Exception):
            self.driver.execute_cdp_cmd("Network.enable", {})
        self.set_resource_blocking(True)

    def _options(self, uc):
        """Fresh options for each launch (undetected-chromedriver refuses to reuse them)."""
        system = platform.system()
        opts = uc.ChromeOptions()
        args = [
            "--lang=el-GR", "--no-first-run", "--no-default-browser-check", "--window-size=1366,900",
            "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows", "--disable-features=Translate,OptimizationHints",
        ]
        if system == "Linux" and hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")
        if not self.settings.show_browser and system != "Darwin" and self.display is None:
            args.append("--window-position=-32000,-32000")
        for a in args:
            opts.add_argument(a)
        return opts

    def set_resource_blocking(self, on: bool) -> None:
        """Skip ads, trackers and images (on by default). Off while a page needs them, e.g. a reCAPTCHA."""
        with contextlib.suppress(Exception):
            self.driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": BLOCKED_URL_PATTERNS if on else []})

    # -- window (normally hidden) --
    @property
    def can_show_window(self) -> bool:
        """False when Chrome runs on the invisible virtual display (Linux without a desktop)."""
        return self.driver is not None and self.display is None

    def show_window(self) -> None:
        """Bring the window on screen and to the front, for something only a person can do."""
        steps = [
            lambda: self.driver.set_window_rect(x=60, y=40, width=1100, height=820),
            lambda: self.driver.execute_cdp_cmd("Page.bringToFront", {}),
        ]
        if platform.system() != "Darwin":
            # Restoring a minimised window is what brings it in front of other apps on Windows.
            steps.insert(0, self.driver.minimize_window)
        for step in steps:  # each on its own: one failing (e.g. no window manager) must not skip the rest
            try:
                step()
            except Exception as exc:  # noqa: BLE001
                log.debug("Window step failed: %s", exc)

    def hide_window(self) -> None:
        if self.settings.show_browser or self.display is not None:
            return
        with contextlib.suppress(Exception):
            if platform.system() == "Darwin":
                self.driver.minimize_window()
            else:
                self.driver.set_window_rect(x=-32000, y=-32000, width=1366, height=900)

    def _quit(self) -> None:
        if self.driver is not None:
            with contextlib.suppress(Exception):
                self.driver.quit()
        self.driver = None
        # quit() only signals the main Chrome process; make sure it is gone (and the profile free)
        # before anything starts Chrome on it again.
        with contextlib.suppress(Exception):
            kill_leftover_chrome()

    def close(self) -> None:
        self._quit()
        if self.display is not None:
            self.display.stop()
            self.display = None

    def restart(self) -> None:
        self.restarts += 1
        if self.restarts > 6:
            raise BrowserError(L("Chrome kept closing unexpectedly.", "Το Chrome έκλεινε συνέχεια απροσδόκητα."),
                               hint=L("Restart the app and try again.", "Επανεκκινήστε την εφαρμογή και δοκιμάστε ξανά."))
        log.warning("Restarting Chrome (restart #%s)", self.restarts)
        keep_display = self.display
        self._quit()
        self.display = None
        try:
            self.start()
        finally:
            if keep_display is not None:
                if self.display is None:
                    self.display = keep_display
                else:
                    keep_display.stop()
        if self.bootstrap:
            self.bootstrap()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- helpers --
    def check_cancel(self) -> None:
        if self.cancel.is_set():
            from .errors import CancelledError

            raise CancelledError()

    def pause(self, seconds: float, jitter: bool = True) -> None:
        """Sleep (cancellable). ``seconds`` is scaled by the user's pace setting."""
        delay = seconds * self.settings.pace * (random.uniform(0.8, 1.4) if jitter else 1.0)
        end = time.time() + max(0.0, delay)
        while time.time() < end:
            self.check_cancel()
            time.sleep(0.1)

    def _with_restart(self, func: Callable, *args, attempts: int = 3, **kwargs):
        last: Optional[BaseException] = None
        for _ in range(attempts):
            self.check_cancel()
            if self.driver is None:
                self.start()
            try:
                return func(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                if not _is_crash(exc):
                    raise
                last = exc
                log.warning("Chrome connection lost: %s", str(exc).splitlines()[0])
                self.restart()
        raise BrowserError(L("Chrome kept closing unexpectedly.", "Το Chrome έκλεινε συνέχεια απροσδόκητα."),
                           details=repr(last))

    # -- navigation / requests --
    def goto(self, url: str, ready: Optional[Callable[[], bool]] = None, timeout: float = 45) -> None:
        def _go():
            self.driver.get(url)
            deadline = time.time() + timeout
            while time.time() < deadline:
                self.check_cancel()
                try:
                    state = self.driver.execute_script("return document.readyState")
                    if state == "complete" and (ready is None or ready()):
                        return
                except Exception as exc:  # noqa: BLE001
                    if _is_crash(exc):
                        raise
                time.sleep(0.4)
            if ready is not None and not ready():
                raise TimeoutError(f"Page did not become ready: {url}")

        self._with_restart(_go)

    @property
    def title(self) -> str:
        try:
            return self.driver.title or ""
        except Exception:  # noqa: BLE001
            return ""

    @property
    def current_url(self) -> str:
        try:
            return self.driver.current_url or ""
        except Exception:  # noqa: BLE001
            return ""

    def execute(self, script: str, *args):
        return self._with_restart(lambda: self.driver.execute_script(script, *args))

    def fetch(self, url: str, method: str = "GET", headers: Optional[dict] = None, body: Optional[str] = None,
              timeout: float = 45) -> FetchResult:
        """``fetch()`` from inside the current page (same origin, browser cookies)."""

        def _do():
            res = self.driver.execute_async_script(_FETCH_JS, url, method, headers or {}, body, int(timeout * 1000))
            return FetchResult(int(res.get("status") or 0), res.get("text") or "", res.get("url") or url)

        return self._with_restart(_do)
