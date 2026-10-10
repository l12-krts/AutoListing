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

from ..errors import SiteBlockedError
from ..models import Area, SearchCriteria
from ..processing.vocab import fold
from .base import BaseScraper

BASE = "https://www.spitogatos.gr"
API = f"{BASE}/n_api/v1"

_CATEGORY = {"residential": "residential", "commercial": "commercial", "land": "land"}


def is_private(item: dict) -> bool:
    return not item.get("agent_id") and bool(item.get("enquirerId")) and not item.get("reAgent")


def listing_url(listing_id) -> str:
    return f"{BASE}/aggelia/11{listing_id}"


class SpitogatosScraper(BaseScraper):
    name = "spitogatos"
    label = "spitogatos.gr"
    interval = 1.2

    def open(self) -> None:
        self.browser.bootstrap = self._bootstrap
        self._bootstrap()

    def _bootstrap(self) -> None:
        def passed() -> bool:
            title = self.browser.title
            return bool(title) and "Pardon" not in title and "ERROR" not in title

        for attempt in range(3):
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
        while True:
            self.browser.check_cancel()
            self.throttle()
            res = self.browser.fetch(url, method=method, headers=headers, body=payload)
            if res.ok:
                try:
                    return res.json()
                except ValueError:
                    pass  # the bot-protection page came back instead of JSON
            if res.status == 404:
                return None
            if res.status in (403, 429) or (res.ok and "Pardon" in res.text[:3000]):
                if not self.wait_while_blocked():
                    raise SiteBlockedError("spitogatos.gr", details=f"HTTP {res.status} for {url}")
                self._bootstrap()
                continue
            transient += 1
            self.log.warning("spitogatos.gr returned %s for %s (try %s)", res.status, path, transient)
            if transient >= 3:
                raise SiteBlockedError("spitogatos.gr", details=f"HTTP {res.status} for {url}\n{res.text[:300]}")
            self.browser.pause(2.0 * transient)
            self._bootstrap()

    def resolve_area(self, area: Area) -> Optional[int]:
        """spitogatos geographyId for the area (or None)."""
        for term, want_parent in [(area.name, area.city if area.city != area.name else None), (area.city, None)]:
            if not term:
                continue
            items = self._api("/geographies/autocomplete", method="POST", body={"term": term}) or []
            exact = [i for i in items if fold(i.get("name")) == fold(term)]
            if want_parent:
                in_parent = [i for i in exact if fold(want_parent) in fold((i.get("searchNames") or {}).get("parentName"))]
                if in_parent:
                    return int(in_parent[0]["geographyId"])
            if exact:
                exact.sort(key=lambda i: i.get("level") or 99)
                return int(exact[0]["geographyId"])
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
        params += [("sortBy", "datemodified"), ("sortOrder", "desc"), ("offset", str(offset))]
        return params

    def search(self, criteria: SearchCriteria) -> list[dict]:
        from ..processing.normalize import spitogatos_property_type

        found: dict[str, dict] = {}
        for area in criteria.areas:
            self.browser.check_cancel()
            geography_id = self.resolve_area(area)
            if not geography_id:
                self.report(f"spitogatos.gr does not know the area “{area.label}”, skipping it", None, None)
                continue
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
                    item["_area"] = area.model_dump()
                    found.setdefault(str(item["id"]), item)
                self.report(
                    f"spitogatos.gr · {area.label}: page {page} of {last_page}, {len(found)} private so far",
                    page, last_page,
                )
                if len(found) >= criteria.max_results or not items:
                    break
                page += 1
                offset += per_page
            if len(found) >= criteria.max_results:
                break
        return list(found.values())[: criteria.max_results]

    def details(self, summary: dict) -> dict:
        data = self._api(f"/properties/{summary['id']}") or {}
        detail = data.get("data") if isinstance(data, dict) else None
        return {"summary": summary, "detail": detail or {}}
