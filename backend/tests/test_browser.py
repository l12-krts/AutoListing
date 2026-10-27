"""Chrome start-up: driver cache, clean-up of leftover Chrome processes, retry (no network, no Chrome)."""

import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from app import browser as b
from app.config import Settings
from app.errors import BrowserError


def _fake_zip(exe: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("chromedriver-x/LICENSE.chromedriver", "license")
        zf.writestr(f"chromedriver-x/{exe}", b"driver-binary")
    return buf.getvalue()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_driver_is_downloaded_once_and_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "DRIVERS_DIR", tmp_path)
    exe = "chromedriver.exe" if sys.platform == "win32" else "chromedriver"
    plat = b._driver_platform()
    downloads = [{"platform": "other", "url": "https://x/other.zip"}, {"platform": plat, "url": "https://x/driver.zip"}]
    milestones = json.dumps({"milestones": {"147": {"downloads": {"chromedriver": downloads}}}}).encode()
    calls = []

    def urlopen(url, timeout=None):
        calls.append(url)
        assert timeout
        return _Resp(milestones if url.endswith(".json") else _fake_zip(exe))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    path = b.ensure_driver(147)
    assert path == str(tmp_path / "147" / exe)
    assert open(path, "rb").read() == b"driver-binary"
    assert calls[-1] == "https://x/driver.zip"
    assert b.ensure_driver(147) == path and len(calls) == 2  # cached: no new download


def test_driver_download_failure_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "DRIVERS_DIR", tmp_path)

    def urlopen(url, timeout=None):
        raise OSError("offline")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert b.ensure_driver(147) is None
    assert b.ensure_driver(None) is None
    assert not list(tmp_path.rglob("*chromedriver*"))


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script as a fake Chrome")
def test_only_chrome_on_our_profile_is_killed(tmp_path):
    fake = tmp_path / "chromefake"
    fake.write_text("#!/bin/sh\nwhile :; do sleep 1; done\n")
    fake.chmod(0o755)
    profile = tmp_path / "chrome-profile"
    ours = subprocess.Popen([str(fake), f"--user-data-dir={profile}"])
    theirs = subprocess.Popen([str(fake), f"--user-data-dir={tmp_path / 'personal'}"])
    try:
        time.sleep(0.3)
        assert b.kill_leftover_chrome(profile, tmp_path / "drivers") == 1
        assert ours.wait(timeout=5) is not None
        assert theirs.poll() is None
    finally:
        for proc in (ours, theirs):
            proc.kill()
            proc.wait()


class _FakeUC:
    """Stands in for the undetected_chromedriver module."""

    class ChromeOptions:
        def __init__(self):
            self.arguments = []

        def add_argument(self, arg):
            self.arguments.append(arg)

    def __init__(self, failures):
        self.failures = list(failures)
        self.calls = []

    def Chrome(self, **kw):  # noqa: N802
        self.calls.append(kw)
        if self.failures:
            raise Exception(self.failures.pop(0))
        return _FakeDriver()


class _FakeDriver:
    def __getattr__(self, name):
        return lambda *a, **kw: None


def _use_data_dir(monkeypatch, path):
    monkeypatch.setattr(b, "DATA_DIR", path)
    monkeypatch.setattr(b, "PROFILE_DIR", path / "chrome-profile")
    monkeypatch.setattr(b, "_PROFILE_POINTER", path / "chrome-profile.txt")


def _session(monkeypatch, uc, data_dir):
    _use_data_dir(monkeypatch, data_dir)
    monkeypatch.setitem(sys.modules, "undetected_chromedriver", uc)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(b, "find_chrome", lambda custom="": "/opt/chrome")
    monkeypatch.setattr(b, "chrome_major_version", lambda path: 148)
    monkeypatch.setattr(b, "ensure_driver", lambda major: f"/drivers/{major}/chromedriver")
    kills = []
    monkeypatch.setattr(b, "kill_leftover_chrome", lambda *a: kills.append(1) or 0)
    return b.BrowserSession(Settings()), kills


def test_start_retries_with_the_browsers_real_version(monkeypatch, tmp_path):
    uc = _FakeUC(["session not created: This version of ChromeDriver only supports Chrome version 148\n"
                  "Current browser version is 147.0.7727.56 with binary path /opt/chrome"])
    session, kills = _session(monkeypatch, uc, tmp_path)
    session.start()
    assert session.driver is not None and session.chrome_version == 147
    assert {c["user_data_dir"] for c in uc.calls} == {str(tmp_path / "chrome-profile")}  # profile kept
    assert [c["driver_executable_path"] for c in uc.calls] == ["/drivers/148/chromedriver", "/drivers/147/chromedriver"]
    assert uc.calls[0]["options"] is not uc.calls[1]["options"]
    assert len(kills) == 3  # before each try + after the failed one


def test_start_moves_to_a_fresh_profile_then_gives_up(monkeypatch, tmp_path):
    uc = _FakeUC(["cannot connect to chrome at 127.0.0.1:5555", "cannot connect to chrome at 127.0.0.1:5556"])
    session, _ = _session(monkeypatch, uc, tmp_path)
    with pytest.raises(BrowserError) as info:
        session.start()
    assert "5555" in info.value.details and "5556" in info.value.details
    assert session.driver is None and len(uc.calls) == 2
    first, second = (Path(c["user_data_dir"]) for c in uc.calls)
    assert first == tmp_path / "chrome-profile" and second.name.startswith("chrome-profile-")
    assert not first.exists() and second.is_dir()
    assert b.current_profile() == second  # remembered for the next start


def test_fresh_profile_is_used_from_then_on(monkeypatch, tmp_path):
    uc = _FakeUC(["cannot connect to chrome at 127.0.0.1:5555"])
    session, _ = _session(monkeypatch, uc, tmp_path)
    session.start()
    fresh = Path(uc.calls[1]["user_data_dir"])
    session.driver = None
    session.start()
    assert Path(uc.calls[2]["user_data_dir"]) == fresh
    assert [p.name for p in tmp_path.glob("chrome-profile*") if p.is_dir()] == [fresh.name]


def test_profile_pointer_only_names_our_folders(monkeypatch, tmp_path):
    _use_data_dir(monkeypatch, tmp_path)
    assert b.current_profile() == tmp_path / "chrome-profile"
    for bad in ("../elsewhere", "Default", "chrome-profile/../x"):
        (tmp_path / "chrome-profile.txt").write_text(bad)
        assert b.current_profile() == tmp_path / "chrome-profile"


@pytest.mark.skipif(sys.platform == "win32", reason="uses shell scripts as fake Chrome / driver")
def test_launch_stops_waiting_when_chrome_quits_at_once(monkeypatch, tmp_path):
    """Chrome handing over to another Chrome on the profile exits at once; don't wait a minute for it."""
    monkeypatch.setattr(b, "_QUITS_ON_HANDOFF", True)
    _use_data_dir(monkeypatch, tmp_path)
    chrome, driver = tmp_path / "chrome", tmp_path / "chromedriver"
    chrome.write_text("#!/bin/sh\nexit 0\n")
    driver.write_text("#!/bin/sh\nexec sleep 60\n")
    for f in (chrome, driver):
        f.chmod(0o755)

    class UC(_FakeUC):
        def Chrome(self, **kw):  # noqa: N802  (like uc: start Chrome, then the driver, then wait for it)
            subprocess.Popen([str(chrome)])
            proc = subprocess.Popen([str(driver)])
            proc.wait(timeout=30)
            raise Exception("session not created: cannot connect to chrome at 127.0.0.1:9222")

    session = b.BrowserSession(Settings())
    session.chrome_path = str(chrome)
    quit_code: dict = {}
    t = time.time()
    with pytest.raises(Exception, match="cannot connect"):
        session._launch(UC([]), str(driver), tmp_path / "chrome-profile", quit_code)
    assert quit_code == {"browser": 0} and time.time() - t < 10

