"""Common scraper plumbing: progress reporting, polite pacing and back-off when a site
starts refusing requests (both sites rate-limit busy clients for a few minutes)."""

from __future__ import annotations

import logging
import random
import time
from typing import Callable, Optional

from ..browser import BrowserSession
from ..errors import AppError
from ..i18n import L, Text
from ..models import Area, SearchCriteria

# report(message, current, total)
Reporter = Callable[[Text, Optional[int], Optional[int]], None]
# notify(title, message): a notice the user has to act on; notify(None, None) clears it.
Notifier = Callable[[Optional[Text], Optional[Text]], None]


def _noop(message: Text, current: Optional[int] = None, total: Optional[int] = None) -> None:
    pass


def _no_notice(title: Optional[Text], message: Optional[Text]) -> None:
    pass


class BaseScraper:
    name = "base"
    label = "base"
    # Seconds between requests (scaled by the "pace" setting).
    interval = 1.0
    # How long to wait (seconds) each time the site blocks us before giving up.
    block_waits = (60, 120, 240)

    def __init__(self, browser: BrowserSession, report: Reporter = _noop, logger: Optional[logging.Logger] = None,
                 notify: Notifier = _no_notice):
        self.browser = browser
        self.report = report
        self.notify = notify
        self.log = logger or logging.getLogger(f"autolisting.{self.name}")
        self._last_request = 0.0
        self.blocked_waits_used = 0
        # Set when the site stopped answering part-way: search() then returns what it found so far.
        self.stopped_early: Optional[AppError] = None

    # -- pacing -------------------------------------------------------------------------
    def throttle(self) -> None:
        gap = self.interval * self.browser.settings.pace * random.uniform(0.8, 1.4)
        wait = self._last_request + gap - time.time()
        if wait > 0:
            end = time.time() + wait
            while time.time() < end:
                self.browser.check_cancel()
                time.sleep(min(0.1, max(0.0, end - time.time())))
        self._last_request = time.time()

    def wait_while_blocked(self) -> bool:
        """Back off after a block. Returns False when we should give up."""
        if self.blocked_waits_used >= len(self.block_waits):
            return False
        seconds = self.block_waits[self.blocked_waits_used]
        self.blocked_waits_used += 1
        self.log.warning("%s is rate-limiting us, waiting %ss", self.label, seconds)
        end = time.time() + seconds
        while time.time() < end:
            self.browser.check_cancel()
            left = int(end - time.time())
            self.report(L(f"{self.label} asked us to slow down, continuing in {left}s…",
                          f"Το {self.label} ζήτησε πιο αργό ρυθμό, συνέχεια σε {left}s…"), None, None)
            time.sleep(min(5.0, max(0.1, end - time.time())))
        return True

    # -- interface ----------------------------------------------------------------------
    def open(self) -> None:
        """Open the site in the browser (passes bot protection, sets cookies)."""
        raise NotImplementedError

    def resolve_area(self, area: Area):
        raise NotImplementedError

    def search(self, criteria: SearchCriteria) -> list[dict]:
        """Return raw summaries of PRIVATE listings only. Each has ``_area`` set to the
        search Area (as dict) that found it."""
        raise NotImplementedError

    def details(self, summary: dict) -> dict:
        """Return everything needed to normalise one listing."""
        raise NotImplementedError
