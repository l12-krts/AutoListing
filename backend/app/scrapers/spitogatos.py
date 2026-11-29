"""spitogatos.gr scraper.

How it works (see METHOD.md):
* The site is protected by an Imperva/Reese84 challenge, so we first open the home page
  in the real browser and then switch to the tiny ``/robots.txt`` page. The challenge
  cookie stays, and the site's JSON API (``/n_api/v1/...``) can be called with fetch().
* Search results: ``/n_api/v1/properties/search-results`` (30 per page).
* A listing is private when it has no ``agent_id`` but an ``enquirerId`` (the person who
  posted it). spitogatos has no "private only" filter, so we filter ourselves.
* Details incl. the owner's name/phone/email: ``/n_api/v1/properties/<id>``.
"""

from __future__ import annotations

import json
from typing import Optional
from urllib.parse import urlencode

from ..errors import SiteBlockedError, SiteError
from ..i18n import L
from ..models import Area, SearchCriteria
from ..processing.filters import floor_matches, posted_matches
from ..processing.places import area_context, best_place
from ..processing.vocab import fold
from .base import BaseScraper

BASE = "https://www.spitogatos.gr"
API = f"{BASE}/n_api/v1"

_CATEGORY = {"residential": "residential", "commercial": "commercial", "land": "land"}


# The site's own "uploaded within" choices, in days.
_UPLOADED_TOKENS = [(1, "24hours"), (3, "3days"), (7, "1week"), (30, "1month"), (90, "3months"),
                    (180, "6months"), (365, "1year")]


def uploaded_after_token(days: Optional[int]) -> Optional[str]:
    """Smallest site choice that covers ``days`` (the exact cut is applied afterwards)."""
    if not days:
        return None
    return next((token for limit, token in _UPLOADED_TOKENS if days <= limit), None)


def floor_token(floor: Optional[int], low: bool) -> Optional[str]:
    """The site's floor choice for our floor number (-1 basement, 0 ground, 12 = 12th and above).
    The site offers 1-10, then 15, 20…, so 11+ maps to the nearest wider choice."""
    if floor is None:
        return None
    if floor <= -1:
        return "basement"
    if floor == 0:
        return "ground_floor"
    if floor <= 10:
        return str(floor)
    if low:
        return "10"
    return None if floor >= 12 else "15"


def _is_challenge(text: str) -> bool:
    """A bot-protection page instead of the API's JSON."""
    head = (text or "")[:3000]
    return "Pardon" in head or "<html" in head.lower() or "reese84" in head.lower() or "incapsula" in head.lower()


def is_private(item: dict) -> bool:
    return not item.get("agent_id") and bool(item.get("enquirerId")) and not item.get("reAgent")


def listing_url(listing_id) -> str:
    return f"{BASE}/aggelia/11{listing_id}"


class SpitogatosScraper(BaseScraper):
    name = "spitogatos"
    label = "spitogatos.gr"
    # The site's bot protection (Imperva) blocks a client that asks too fast for too long: at 1.2 s per
    # request a long search was blocked part-way, and the flagged token kept later runs blocked too.
    # 3 s with a pause every 30 requests reads 40+ pages in a row without a block.
    interval = 3.0
    rest_every = 30

    def open(self) -> None:
        self.browser.bootstrap = self._bootstrap
        self._bootstrap()

    def _bootstrap(self, fresh: bool = False) -> None:
        def passed() -> bool:
            title = self.browser.title
            return bool(title) and "Pardon" not in title and "ERROR" not in title

        for attempt in range(3):
            if fresh or attempt:
                self.browser.clear_cookies("spitogatos.gr")
            try:
                self.browser.goto(f"{BASE}/", ready=passed, timeout=40)
                break
            except TimeoutError:
                self.log.warning("spitogatos.gr challenge not passed yet (attempt %s)", attempt + 1)
                self.browser.pause(3 + attempt * 3)
        else:
            raise SiteBlockedError("spitogatos.gr", details=f"Title: {self.browser.title}")
        # A tiny same-origin page: keeps the cookies without running the heavy app.
        self.browser.goto(f"{BASE}/robots.txt")

    def _api(self, path: str, params: Optional[list[tuple[str, str]]] = None, method: str = "GET",
             body: Optional[dict] = None):
        url = f"{API}{path}"
        if params:
            url += "?" + urlencode(params)
        headers = {"Accept": "application/json, text/plain, */*", "Accept-Language": "el"}
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body, ensure_ascii=False)
        transient = 0
        fresh_token = False
        while True:
            self.browser.check_cancel()
            self.throttle()
            res = self.browser.fetch(url, method=method, headers=headers, body=payload)
            if res.ok:
                try:
                    data = res.json()
                    self.answered()
                    return data
                except ValueError:
                    pass  # the bot-protection page came back instead of JSON
            if res.status == 404:
                self.answered()
                return None
            challenged = res.status in (403, 429) or (res.ok and _is_challenge(res.text))
            if challenged:
                self.refused()
                if not fresh_token:
                    # First, a fresh bot-protection token: a flagged one keeps every request refused.
                    fresh_token = True
                    self.log.warning("spitogatos.gr refused %s (HTTP %s): starting over with fresh cookies", path, res.status)
                    self._bootstrap(fresh=True)
                    continue
                if not self.wait_while_blocked():
                    raise SiteBlockedError("spitogatos.gr", details=f"HTTP {res.status} for {url}")
                self._bootstrap(fresh=True)
                continue
            transient += 1
            self.log.warning("spitogatos.gr returned %s for %s (try %s)", res.status, path, transient)
            if transient >= 3:
                raise SiteError("spitogatos.gr", details=f"HTTP {res.status} for {url}\n{res.text[:300]}")
            self.browser.pause(2.0 * transient)
            self._bootstrap()

    def resolve_area(self, area: Area) -> Optional[int]:
        """spitogatos geographyId for the area (or None). Places with the same name (Αμπελόκηποι in Athens
        and in Thessaloniki) are told apart by the CRM county and city (``places.best_place``)."""
        context = area_context(area)
        for term in dict.fromkeys(t for t in (area.name, area.city) if t):
            items = self._api("/geographies/autocomplete", method="POST", body={"term": term}) or []
            best = best_place(items, term, context, name=lambda i: i.get("name"),
                              parent=lambda i: f"{(i.get('searchNames') or {}).get('parentName') or ''} {i.get('fullName') or ''} {i.get('parentSlug') or ''}",
                              tiebreak=lambda i: i.get("level") or 99)
            if best:
                return int(best["geographyId"])
        return None

    def _search_params(self, criteria: SearchCriteria, geography_id: int, offset: int) -> list[tuple[str, str]]:
        params: list[tuple[str, str]] = [
            ("listingType", criteria.transaction),
            ("category", _CATEGORY[criteria.category]),
            ("areaIDs[]", str(geography_id)),
        ]
        pairs = [
            ("priceLow", criteria.price_min), ("priceHigh", criteria.price_max),
            ("livingAreaLow", criteria.size_min), ("livingAreaHigh", criteria.size_max),
        ]
        if criteria.category != "land":
            pairs += [("roomsLow", criteria.bedrooms_min), ("roomsHigh", criteria.bedrooms_max),
                      ("constructionYearLow", criteria.year_min)]
        params += [(k, str(v)) for k, v in pairs if v not in (None, "", 0)]
        if criteria.category != "land":
            params += [(k, v) for k, v in (("floorNumberLow", floor_token(criteria.floor_min, low=True)),
                                           ("floorNumberHigh", floor_token(criteria.floor_max, low=False))) if v]
        # The site filters on the upload date only. To also see older ads that changed in the period
        # (``include_changed``), the scan goes by last change instead and stops at the period's start.
        uploaded = None if criteria.include_changed else uploaded_after_token(criteria.posted_within_days)
        if uploaded:
            params.append(("dateUploadedAfter", uploaded))
        params += [("sortBy", "datemodified"), ("sortOrder", "desc"), ("offset", str(offset))]
        return params

    def search(self, criteria: SearchCriteria) -> list[dict]:
        from ..processing.normalize import spitogatos_property_type

        found: dict[str, dict] = {}
        try:
            for area in criteria.areas:
                self.browser.check_cancel()
                geography_id = self.resolve_area(area)
                if not geography_id:
                    self.report(L(f"spitogatos.gr does not know the area “{area.label}”, skipping it",
                                  f"Το spitogatos.gr δεν γνωρίζει την περιοχή «{area.label}», παραλείπεται"), None, None)
                    continue
                self._search_area(criteria, area, geography_id, found, spitogatos_property_type)
                if len(found) >= criteria.max_results:
                    break
        except (SiteBlockedError, SiteError) as err:
            if not found:
                raise
            # Keep what was found before spitogatos.gr stopped answering.
            self.stopped_early = err
        return list(found.values())[: criteria.max_results]

    def _search_area(self, criteria: SearchCriteria, area: Area, geography_id: int, found: dict,
                     spitogatos_property_type) -> None:
        from ..processing.normalize import spitogatos_floor

        offset = 0
        page = 1
        last_page = None
        while page <= criteria.max_pages and (last_page is None or page <= last_page):
            data = self._api("/properties/search-results", self._search_params(criteria, geography_id, offset)) or {}
            items = data.get("data") or []
            if isinstance(items, dict):
                items = items.get("properties") or []
            pagination = data.get("pagination") or {}
            last_page = pagination.get("lastPage") or last_page or 1
            per_page = pagination.get("perPage") or 30
            for item in items:
                if not is_private(item):
                    continue
                if criteria.bathrooms_min and (item.get("no_of_bathrooms") or 0) < criteria.bathrooms_min:
                    continue
                if criteria.property_types:
                    ptype = spitogatos_property_type(item.get("category"), item.get("subtype"))
                    if ptype not in criteria.property_types:
                        continue
                if not floor_matches([spitogatos_floor(item.get("floorNumber"))], criteria):
                    continue
                posted = item.get("modified") if criteria.include_changed else None
                if not posted_matches(posted or item.get("uploaded") or item.get("firstPublishDate"), criteria):
                    continue
                item["_area"] = area.model_dump()
                found.setdefault(str(item["id"]), item)
                if posted and not posted_matches(item.get("uploaded") or item.get("firstPublishDate"), criteria):
                    self.changed_ids.add(str(item["id"]))
            self.report(
                L(f"spitogatos.gr · {area.label}: page {page} of {last_page}, {len(found)} private so far",
                  f"spitogatos.gr · {area.label}: σελίδα {page} από {last_page}, {len(found)} ιδιωτικές μέχρι τώρα"),
                page, last_page,
            )
            if len(found) >= criteria.max_results or not items:
                return
            # Sorted by last change, and an ad changes only after it was uploaded: once the last ad
            # on a page was last changed before the "ad posted" limit, every later one is older too.
            if not posted_matches(items[-1].get("modified"), criteria):
                return
            page += 1
            offset += per_page

    def details(self, summary: dict) -> dict:
        data = self._api(f"/properties/{summary['id']}") or {}
        detail = data.get("data") if isinstance(data, dict) else None
        return {"summary": summary, "detail": detail or {}}
