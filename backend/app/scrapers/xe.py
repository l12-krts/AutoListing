"""xe.gr (Χρυσή Ευκαιρία) scraper.

How it works (see METHOD.md for the research notes):
* Result pages embed their data as JSON in a ``data-json-data`` attribute.
* Every result has ``is_commercial``: ``false`` means the ad was posted by a private
  individual. xe's own "private only" filter is paywalled, so we filter ourselves.
* Detail pages embed the full ad (characteristics, description, photos) the same way.
* The owner's phone comes from ``/services/property_contact_details/<id>`` (the call the
  site makes when "Προβολή τηλεφώνου" is clicked).
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Optional
from urllib.parse import urlencode

from ..captcha import HumanCheck
from ..errors import AppError, ListingGoneError, SiteBlockedError, SiteError
from ..i18n import L
from ..models import Area, SearchCriteria
from ..processing.places import area_context, best_place
from ..processing.filters import floor_matches, relative_age_days, too_old
from ..processing.vocab import fold
from .base import BaseScraper

BASE = "https://www.xe.gr"

_TRANSACTION = {"sale": "buy", "rent": "rent"}
_ITEM_TYPE = {"residential": "re_residence", "commercial": "re_prof", "land": "re_land"}

_JSON_ATTR = re.compile(r'data-json-data="([^"]{200,})"')
_CSRF = re.compile(r'<meta name="csrf-token" content="([^"]+)"')
_LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def extract_page_data(page_html: str) -> Optional[dict]:
    """Return the JSON object xe embeds in its pages (results and details)."""
    best = None
    for match in _JSON_ATTR.finditer(page_html):
        try:
            data = json.loads(html_lib.unescape(match.group(1)))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and ("results" in data or "result" in data):
            if best is None or len(match.group(1)) > best[0]:
                best = (len(match.group(1)), data)
    return best[1] if best else None


def _names_place(address: str, name: str) -> bool:
    """The folded ``address`` names the place ``name``, maybe with its first words abbreviated: "ΝΕΑ ΣΜΥΡΝΗ"
    is found in "Ν ΣΜΥΡΝΗ ΚΕΝΤΡΟ" ("Ν. Σμύρνη (Κέντρο)" folded), "ΑΓΙΑ ΠΑΡΑΣΚΕΥΗ" in "ΑΓ ΠΑΡΑΣΚΕΥΗ"."""
    words = fold(name).split()
    if not words:
        return False
    if " ".join(words) in address:
        return True
    parts = ["(?:" + "|".join(re.escape(w[:k]) for k in range(len(w), 0, -1) if k == len(w) or k <= 4) + ")"
             for w in words[:-1]] + [re.escape(words[-1])]
    return re.search(r"\b" + r"\s+".join(parts), address) is not None


def _age(item: dict) -> Optional[float]:
    """The smallest age xe gives a result ("πριν από 8 ώρες" and "Πριν 7 ώρες" can differ: the youngest
    counts, so an ad is never dropped on the older reading)."""
    ages = [a for a in (relative_age_days(item.get(k)) for k in ("date", "active_time_literal")) if a is not None]
    return min(ages) if ages else None


def _total_pages(data: dict) -> Optional[int]:
    """How many result pages xe has (None when it does not say)."""
    paging = data.get("paging") or (data.get("selected_values") or {}).get("pagination") or {}
    if not isinstance(paging, dict):
        return None
    for key in ("total_pages", "last_page", "pages"):
        try:
            if int(paging.get(key) or 0) > 0:
                return int(paging[key])
        except (TypeError, ValueError):
            pass
    try:
        total, per_page = int(paging.get("total_results") or paging.get("total") or 0), int(paging.get("per_page") or 0)
    except (TypeError, ValueError):
        return None
    return -(-total // per_page) if total and per_page else None


def extract_ld_listing(page_html: str) -> Optional[dict]:
    for match in _LD_JSON.finditer(page_html):
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "RealEstateListing":
            return data
    return None


class XeScraper(BaseScraper):
    name = "xe"
    label = "xe.gr"
    # xe's firewall blocks busy clients for 10+ minutes, sometimes after only ~100 requests,
    # so xe is read slowly and waits longer before giving up.
    interval = 4.0
    block_waits = (60, 120, 240, 300)

    def open(self) -> None:
        self.human_check = HumanCheck(self.browser, self.label, self.report, self.notify, self.log)
        self.browser.bootstrap = self._bootstrap
        self._bootstrap()

    def _bootstrap(self) -> None:
        self.browser.goto(f"{BASE}/property/", ready=lambda: "xe.gr" in self.browser.current_url)

    # -- helpers ------------------------------------------------------------------------
    def _request(self, url: str, headers: dict, accept) -> Optional["object"]:
        """Paced request with retries. ``accept(res)`` decides if a response is usable.
        403/429 means xe's firewall is rate-limiting us: pass its "are you a person?" check if it
        shows one, otherwise wait it out, then continue."""
        transient = 0
        while True:
            self.browser.check_cancel()
            self.throttle()
            res = self.browser.fetch(url, headers=headers)
            if accept(res):
                self.answered()
                return res
            if res.status in (403, 429):
                self.refused()
                if self._pass_human_check(url):
                    continue
                if not self.wait_while_blocked():
                    raise SiteBlockedError("xe.gr", details=f"HTTP {res.status} for {url}")
                self._bootstrap()
                continue
            transient += 1
            self.log.warning("xe.gr returned %s for %s (try %s)", res.status, url, transient)
            if transient >= 3:
                return None
            self.browser.pause(2.0 * transient)

    def _pass_human_check(self, url: str) -> bool:
        """Open the refused page in the window: when xe shows its reCAPTCHA check there, answer it
        (automatically, else by the user) and return True so the request is retried."""
        human = getattr(self, "human_check", None)
        if human is None or human.attempts >= human.max_attempts:
            return False
        page = url.replace("/property/results/map_search?", "/property/results?", 1)
        if "/services/" in page:  # JSON services have no page of their own
            page = f"{BASE}/property/"
        try:
            self.browser.goto(page)
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001 (the page did not load: treat it as a plain block)
            self.log.warning("Could not open %s to look for a check: %s", page, str(exc).splitlines()[0] if str(exc) else repr(exc))
            return False
        return human.pass_check()

    def _get_html(self, url: str, ad: bool = False) -> str:
        """A page with xe's embedded JSON. ``ad=True`` is one ad's page: a removed ad or one
        page that will not load only skips that ad instead of stopping the whole site."""
        res = self._request(url, {"Accept": "text/html,application/xhtml+xml"},
                            lambda r: (r.ok and "data-json-data" in r.text) or (ad and r.status in (404, 410)))
        if ad and res is not None and res.status in (404, 410):
            raise ListingGoneError("xe.gr", url)
        if res is None and ad:
            raise AppError("LISTING_UNREADABLE", L("An ad could not be read", "Μια αγγελία δεν διαβάστηκε"),
                           L("One xe.gr ad did not load, so it was skipped.",
                             "Μια αγγελία του xe.gr δεν φόρτωσε και παραλείφθηκε."), "", f"No usable page for {url}")
        if res is None:
            raise SiteError("xe.gr", details=f"No usable page for {url}")
        return res.text

    def _get_results(self, url: str) -> dict:
        """One page of search results. Uses the site's JSON endpoint, falls back to HTML."""
        json_url = url.replace("/property/results?", "/property/results/map_search?", 1)

        def usable(r) -> bool:
            if not r.ok:
                return False
            try:
                data = r.json()
            except ValueError:
                return False
            return isinstance(data, dict) and "results" in data

        res = self._request(json_url, {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}, usable)
        if res is not None:
            return res.json()
        return extract_page_data(self._get_html(url)) or {}

    def resolve_area(self, area: Area) -> Optional[str]:
        """Google place id used by xe for this area (or None). Places with the same name ("Αμπελόκηποι,
        Αθήνα" and "Αμπελόκηποι, Ελλάδα" in Thessaloniki) are told apart by the CRM county and city
        (``places.best_place``); with nothing to tell them apart, the plain "…, Ελλάδα" row wins."""
        context = area_context(area)
        for term in dict.fromkeys(t for t in (area.name, area.city) if t):
            res = self._request(f"{BASE}/services/places/autocomplete?{urlencode({'query': term})}",
                                {"Accept": "application/json"}, lambda r: r.ok)
            if res is None:
                continue
            try:
                items = res.json()
            except ValueError:
                continue
            best = best_place(items if isinstance(items, list) else [], term, context,
                              name=lambda i: i.get("main_text"), parent=lambda i: i.get("secondary_text"),
                              tiebreak=lambda i: fold(i.get("secondary_text")) not in ("ΕΛΛΑΔΑ", "GREECE"))
            if best:
                return best["place_id"]
        return None

    def build_url(self, criteria: SearchCriteria, place_id: str, page: int) -> str:
        params: list[tuple[str, str]] = [
            ("transaction_name", _TRANSACTION[criteria.transaction]),
            ("item_type", _ITEM_TYPE[criteria.category]),
            ("geo_place_ids[]", place_id),
        ]
        pairs = [
            ("minimum_price", criteria.price_min), ("maximum_price", criteria.price_max),
            ("minimum_size", criteria.size_min), ("maximum_size", criteria.size_max),
        ]
        if criteria.category == "residential":
            pairs += [
                ("minimum_bedrooms", criteria.bedrooms_min), ("maximum_bedrooms", criteria.bedrooms_max),
                ("minimum_bathrooms", criteria.bathrooms_min),
            ]
        if criteria.category != "land":
            pairs.append(("minimum_construction_year", criteria.year_min))
        params += [(k, str(v)) for k, v in pairs if v not in (None, "", 0)]
        if criteria.posted_within_days:
            # xe's "Ηλικία αγγελίας" filter (any number of days). It counts from the ad's last
            # publication, which is never before its creation, so it never drops a wanted ad; the
            # exact creation date is checked on each ad afterwards. It counts whole 24 h periods back
            # from now, but the app's period starts at 00:00 of the day N days ago (``posted_cutoff``,
            # as on spitogatos): N + 1 covers it ("24 h" = N 1 alone missed yesterday morning's ads),
            # and ``too_old`` / the creation date leave out what is older.
            params.append(("publication_age", str(criteria.posted_within_days + 1)))
        # Newest first: the most useful ads come first, and "ad posted" searches can stop early.
        params += [("sorting", "create_desc"), ("page", str(page))]
        return f"{BASE}/property/results?{urlencode(params)}"

    @staticmethod
    def in_area(item: dict, area: Area) -> bool:
        """xe also returns neighbouring places; keep only listings whose address names the area (or its city,
        for a city-wide area), also abbreviated ("Ν. Σμύρνη", "Αγ. Παρασκευή")."""
        address = fold(item.get("address"))
        names = {area.name}
        if area.city and area.city != area.name and not area.district_id:
            names.add(area.city)
        return any(_names_place(address, name) for name in names if name)

    # -- search -------------------------------------------------------------------------
    def search(self, criteria: SearchCriteria) -> list[dict]:
        from ..processing.normalize import xe_property_type  # local import avoids a cycle

        found: dict[str, dict] = {}
        try:
            for area in criteria.areas:
                self.browser.check_cancel()
                place_id = self.resolve_area(area)
                if not place_id:
                    self.report(L(f"xe.gr does not know the area “{area.label}”, skipping it",
                                  f"Το xe.gr δεν γνωρίζει την περιοχή «{area.label}», παραλείπεται"), None, None)
                    continue
                self._search_area(criteria, area, place_id, found, xe_property_type)
                if len(found) >= criteria.max_results:
                    break
        except (SiteBlockedError, SiteError) as err:
            if not found:
                raise
            # Keep what was found before xe.gr stopped answering.
            self.stopped_early = err
        return list(found.values())[: criteria.max_results]

    def _search_area(self, criteria: SearchCriteria, area: Area, place_id: str, found: dict, xe_property_type) -> None:
        total_pages = None
        page = 1
        while page <= criteria.max_pages and (total_pages is None or page <= total_pages):
            self.browser.check_cancel()
            data = self._get_results(self.build_url(criteria, place_id, page))
            total_pages = _total_pages(data) or total_pages  # None: read on until a page comes back empty
            regular = list(data.get("results") or [])
            results = list(regular)
            groups = data.get("unique_group_results")
            if isinstance(groups, list):
                results += [g for g in groups if isinstance(g, dict) and "is_commercial" in g]
            for item in results:
                if item.get("is_commercial") is not False or not item.get("id"):
                    continue
                if not self.in_area(item, area):
                    self.log.info("xe.gr ad %s (%s) is outside %s, skipped", item.get("id"), item.get("address"), area.label)
                    continue
                if criteria.property_types:
                    ptype = xe_property_type(item.get("type"), item.get("title"), criteria.category)
                    if ptype not in criteria.property_types:
                        self.log.info("xe.gr ad %s is a %s, not a type searched, skipped", item.get("id"), ptype)
                        continue
                if not floor_matches(item.get("levels") or [], criteria):
                    self.log.info("xe.gr ad %s is on floor %s, skipped", item.get("id"), item.get("levels"))
                    continue
                if too_old(_age(item), criteria):
                    self.log.info("xe.gr ad %s was posted %r, before the period, skipped", item.get("id"), item.get("date"))
                    continue
                item["_area"] = area.model_dump()
                found.setdefault(str(item["id"]), item)
            shown = total_pages or "?"
            self.report(
                L(f"xe.gr · {area.label}: page {page} of {shown}, {len(found)} private so far",
                  f"xe.gr · {area.label}: σελίδα {page} από {shown}, {len(found)} ιδιωτικές μέχρι τώρα"),
                page, total_pages,
            )
            if len(found) >= criteria.max_results or not results:
                return
            # Results are sorted newest first, so once a whole page is older than the "ad posted" limit,
            # every later page is too. The whole page, not its last ad: promoted ads are not in date order.
            ordered = [r for r in regular if not (r.get("promoted") or r.get("sponsored"))]
            if ordered and all(too_old(_age(r), criteria) for r in ordered):
                return
            page += 1

    # -- details ------------------------------------------------------------------------
    def details(self, summary: dict) -> dict:
        url = summary.get("url") or f"{BASE}/property/d/x/{summary['id']}"
        page_html = self._get_html(url, ad=True)
        data = extract_page_data(page_html) or {}
        detail = data.get("result") or {}
        if not detail:  # removed ads redirect to a results page
            raise ListingGoneError("xe.gr", url)
        ld = extract_ld_listing(page_html) or {}
        contact = self._contact(summary["id"], page_html) if not detail.get("is_phone_hidden") else {}
        return {"summary": summary, "detail": detail, "ld": ld, "contact": contact}

    def _contact(self, listing_id: str, page_html: str) -> dict:
        token = _CSRF.search(page_html)
        headers = {"Accept": "application/json, text/plain, */*", "X-Requested-With": "XMLHttpRequest"}
        if token:
            headers["X-CSRF-Token"] = html_lib.unescape(token.group(1))
        query = urlencode({"resolution": "1920x1080", "button_clicked": "top_right", "vertical": "property"})
        res = self._request(f"{BASE}/services/property_contact_details/{listing_id}?{query}", headers, lambda r: r.ok)
        if res is None:
            self.log.warning("xe.gr phone lookup failed for %s", listing_id)
            return {}
        try:
            return res.json()
        except ValueError:
            return {}
