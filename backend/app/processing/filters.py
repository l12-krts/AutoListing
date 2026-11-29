"""Floor and "ad posted" filters.

The sites only partly support these filters (and xe.gr's own versions could not be
verified), so they are applied here: first on the search results (so ads that don't match
are never opened, which saves requests) and again on the full ad, where the exact floor and
creation date are known. A listing whose floor or date is unknown is kept, so a lead is
never lost because a site left a field empty.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

from ..models import SearchCriteria
from .vocab import fold, normalize_floor

# Order of the CRM floor labels; "12+" is the top of the range filter.
_FLOOR_RANK = {
    "Υπόγειο": -1, "-1ος": -1, "Ημιυπόγειο": -0.5, "Ισόγειο": 0, "Υπερυψωμένο Ισόγειο": 0.25,
    "Ημιόροφος": 0.5, "Πατάρι": 0.5, "Υπερυψωμένος 1ος": 1, "12+": 12, "Σοφίτα": 100, "Δώμα": 100,
}
TOP_FLOOR = 12  # floor_max = 12 means "12th and above"


def floor_rank(value) -> Optional[float]:
    label = normalize_floor(value)
    if label is None:
        return None
    if label in _FLOOR_RANK:
        return _FLOOR_RANK[label]
    m = re.match(r"^(\d+)ος$", label)
    return float(m.group(1)) if m else None


def floor_matches(values: Iterable, criteria: SearchCriteria) -> bool:
    """True if any of the floors (a maisonette has several) is in range, or none is known."""
    if criteria.floor_min is None and criteria.floor_max is None:
        return True
    ranks = [r for r in (floor_rank(v) for v in values if v not in (None, "")) if r is not None]
    if not ranks:
        return True
    low = criteria.floor_min if criteria.floor_min is not None else float("-inf")
    high = criteria.floor_max if criteria.floor_max is not None and criteria.floor_max < TOP_FLOOR else float("inf")
    return any(low <= r <= high for r in ranks)


def posted_cutoff(criteria: SearchCriteria, today: Optional[date] = None) -> Optional[date]:
    """The oldest creation date that is still wanted (None = any date)."""
    if not criteria.posted_within_days:
        return None
    return (today or date.today()) - timedelta(days=criteria.posted_within_days)


def posted_matches(created: Optional[str], criteria: SearchCriteria, today: Optional[date] = None) -> bool:
    """``created`` is an ISO date or date-time ('2026-10-09' / '2026-04-27 11:25:33')."""
    cutoff = posted_cutoff(criteria, today)
    if cutoff is None or not created:
        return True
    try:
        return date.fromisoformat(created[:10]) >= cutoff
    except ValueError:
        return True


_AGE_UNITS = [  # (folded word start, days); checked in order
    ("ΔΕΥΤΕΡΟΛΕΠΤ", 0.0), ("ΛΕΠΤ", 1 / 1440), ("ΩΡ", 1 / 24), ("ΗΜΕΡ", 1.0), ("ΕΒΔΟΜΑΔ", 7.0),
    ("ΜΗΝ", 28.0), ("ΧΡΟΝ", 360.0), ("ΕΤ", 360.0),
]
_WORD_NUMBERS = {"ΕΝΑ": 1, "ΕΝΑΝ": 1, "ΜΙΑ": 1, "ΜΙΑΝ": 1, "ΔΥΟ": 2, "ΤΡΙΑ": 3, "ΤΡΕΙΣ": 3}


def relative_age_days(text: Optional[str]) -> Optional[float]:
    """Smallest age in days that xe's 'πριν από 3 ημέρες' / 'Πριν 42 λεπτά' can mean.

    xe shows the time since the ad was (re)published, which is never before it was created,
    so an ad that is older than the cutoff by this measure is certainly too old."""
    key = fold(text)
    if not key:
        return None
    if "ΧΘΕΣ" in key or "ΣΗΜΕΡΑ" in key:
        return 0.0
    m = re.search(r"(\d+|[Α-Ω]+)\s+([Α-Ω]+)", key.replace("ΠΡΙΝ ΑΠΟ ", "").replace("ΠΡΙΝ ", ""))
    if not m:
        return None
    number = int(m.group(1)) if m.group(1).isdigit() else _WORD_NUMBERS.get(m.group(1))
    if number is None:
        return None
    for word, days in _AGE_UNITS:
        if m.group(2).startswith(word):
            return max(0.0, number - 0.5) * days
    return None


def period_days(criteria: SearchCriteria, now: Optional[datetime] = None) -> Optional[float]:
    """How many days back the "ad posted" period reaches right now: it starts at 00:00 of the day N days
    ago (``posted_cutoff``), so "24 h" at 20:00 reaches 1.83 days back, not 1."""
    if not criteria.posted_within_days:
        return None
    now = now or datetime.now()
    since_midnight = now - now.replace(hour=0, minute=0, second=0, microsecond=0)
    return criteria.posted_within_days + since_midnight.total_seconds() / 86400


def too_old(age_days: Optional[float], criteria: SearchCriteria, now: Optional[datetime] = None) -> bool:
    """Whether an ad of this (smallest possible) age is certainly before the period. Compared with the
    period as it reaches back now, not with N days: xe's "πριν από 2 ημέρες" (1.5 days or more) can be
    yesterday morning, which "24 h" includes."""
    limit = period_days(criteria, now)
    return limit is not None and age_days is not None and age_days > limit
