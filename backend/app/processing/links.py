"""Ad links pasted by the user for a manual upload: which site and which ad each one is.

* xe.gr: ``https://www.xe.gr/property/d/<category>/<id>/<slug>``, the id is a UUID (older ads: a
  number). An ``/en/`` locale prefix is dropped so the ad is read in Greek.
* spitogatos.gr: ``https://www.spitogatos.gr/aggelia/11<id>`` (also ``en.spitogatos.gr/property/11<id>``).
  The number in the link is the property id with ``11`` in front (see ``scrapers.spitogatos.listing_url``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from ..models import Source


@dataclass(frozen=True)
class AdLink:
    source: Source
    id: str  # the site's ad id, as the scrapers use it
    url: str  # the ad's page, cleaned up (no tracking parameters)

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.id}"


_XE_PATH = re.compile(
    r"^/(?:[a-z]{2}/)?(property/d/[^/]+/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\d{5,}))(/[^/]*)?/?$", re.I)
_SPITOGATOS_PATH = re.compile(r"^/(?:[a-z]{2}/)?(?:aggelia|property|ad|listing)/(?:[^/]*\D)?(\d{7,})/?$", re.I)
# Text that is meant to be a link (anything else pasted along with the links, like a word, is ignored).
_LINKISH = re.compile(r"^(?:https?://|www\.)|^[\w.-]+\.[a-z]{2,}/", re.I)


def _host(url: str) -> tuple[str, str]:
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parts = urlsplit(url)
    return (parts.hostname or "").lower(), parts.path


def parse_link(text: str) -> Optional[AdLink]:
    """The ad a link points to, or None when it is not an xe.gr / spitogatos.gr ad."""
    text = text.strip().strip("<>\"'()[]")
    try:
        host, path = _host(text)
    except ValueError:
        return None
    if host == "xe.gr" or host.endswith(".xe.gr"):
        m = _XE_PATH.match(path)
        if m:
            return AdLink("xe", m.group(2).lower(), f"https://www.xe.gr/{m.group(1)}{(m.group(3) or '').rstrip('/')}")
    elif host == "spitogatos.gr" or host.endswith(".spitogatos.gr"):
        m = _SPITOGATOS_PATH.match(path)
        if m:
            number = m.group(1)
            ad_id = number[2:] if number.startswith("11") else number
            return AdLink("spitogatos", ad_id, f"https://www.spitogatos.gr/aggelia/11{ad_id}")
    return None


def parse_links(text: str) -> tuple[list[AdLink], list[str]]:
    """All ad links in pasted text, in order and each once, plus the links that are not an ad
    of either site. Links can be separated by new lines, spaces, commas or semicolons."""
    links: list[AdLink] = []
    rejected: list[str] = []
    seen: set[str] = set()
    for token in re.split(r"[\s,;]+", text or ""):
        token = token.strip().strip("<>\"'()[]")
        if not token or not _LINKISH.search(token):
            continue
        link = parse_link(token)
        if link is None:
            if token not in rejected:
                rejected.append(token)
        elif link.uid not in seen:
            seen.add(link.uid)
            links.append(link)
    return links, rejected
