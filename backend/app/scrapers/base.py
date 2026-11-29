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
    # A pause of ``rest_seconds`` (min, max) after every ``rest_every`` requests (None: no pauses).
    rest_every: Optional[int] = None
    rest_seconds = (20.0, 35.0)
    # This many answered requests in a row give back the waits used on earlier blocks, so a block during
    # the search does not leave reading the ads themselves without any.
    recover_after = 15

    def __init__(self, browser: BrowserSession, report: Reporter = _noop, logger: Optional[logging.Logger] = None,
                 notify: Notifier = _no_notice):
        self.browser = browser
        self.report = report
        self.notify = notify
        self.log = logger or logging.getLogger(f"autolisting.{self.name}")
        self._last_request = 0.0
        self._requests = 0
        self._ok_streak = 0
        self.blocked_waits_used = 0
        # Set when the site stopped answering part-way: search() then returns what it found so far.
        self.stopped_early: Optional[AppError] = None
        # Ids of found ads that were uploaded before the period and are there only because they changed in it
        # (``include_changed``), when the site's results tell (spitogatos does; xe.gr shows no change date).
        self.changed_ids: set[str] = set()

    # -- pacing -------------------------------------------------------------------------
    def throttle(self) -> None:
        gap = self.interval * self.browser.settings.pace * random.uniform(0.8, 1.4)
        self._requests += 1
        if self.rest_every and self._requests % self.rest_every == 0:
            gap = max(gap, random.uniform(*self.rest_seconds) * self.browser.settings.pace)
            self.log.info("%s: short pause of %.0fs after %s requests", self.label, gap, self._requests)
        wait = self._last_request + gap - time.time()
        if wait > 0:
            end = time.time() + wait
            while time.time() < end:
                self.browser.check_cancel()
                time.sleep(min(0.1, max(0.0, end - time.time())))
        self._last_request = time.time()

    def answered(self) -> None:
        """The site answered a request normally."""
        self._ok_streak += 1
        if self.blocked_waits_used and self._ok_streak >= self.recover_after:
            self.log.info("%s answers normally again", self.label)
            self.blocked_waits_used = 0

    def refused(self) -> None:
        self._ok_streak = 0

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
