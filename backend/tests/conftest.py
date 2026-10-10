"""Test setup: every test run uses a throw-away data directory, never the real one."""

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["AUTOLISTING_DATA_DIR"] = tempfile.mkdtemp(prefix="autolisting-tests-")
for var in ("AUTOLISTING_CRM_USERNAME", "AUTOLISTING_CRM_PASSWORD", "AUTOLISTING_CRM_URL"):
    os.environ.pop(var, None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def xe_raw():
    return load_fixture("xe_listings.json")


@pytest.fixture
def spitogatos_raw():
    return load_fixture("spitogatos_listings.json")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: talks to the real websites and CRM (opt-in with AUTOLISTING_LIVE=1)")
