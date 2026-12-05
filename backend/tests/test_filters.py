"""Floor / "ad posted" filters, and how the scrapers use them (fake browser, no network)."""

import json
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from app.browser import FetchResult
from app.config import Settings
from app.errors import ListingGoneError, SiteBlockedError
from app.models import Area, SearchCriteria
from app.processing.filters import floor_matches, posted_matches, relative_age_days, too_old
from app.scrapers.spitogatos import SpitogatosScraper, floor_token, uploaded_after_token
from app.scrapers.xe import XeScraper

AREA = Area(label="Χαλάνδρι", name="Χαλάνδρι", city="Χαλάνδρι")


class FakeBrowser:
    """Answers in-page fetches from a function, instantly."""

    def __init__(self, answer):
        self.settings = Settings.model_construct(**{**Settings().model_dump(), "pace": 0.0})  # no pacing
        self.answer = answer
        self.urls: list[str] = []
        self.bootstrap = None
        self.current_url = "https://www.xe.gr/property/"

    def check_cancel(self):
        pass

    def pause(self, seconds, jitter=True):
        pass

    def goto(self, url, ready=None, timeout=45):
        pass

    def fetch(self, url, method="GET", headers=None, body=None, timeout=45):
        self.urls.append(url)
        status, payload = self.answer(url)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return FetchResult(status, text, url)


def test_floor_filter_keeps_unknown_floors_and_handles_ranges():
    wanted = SearchCriteria(floor_min=1, floor_max=3)
    assert floor_matches(["2ος"], wanted)
    assert not floor_matches(["Ισόγειο"], wanted)
    assert not floor_matches(["Ημιώρ."], wanted)  # xe's abbreviation for Ημιόροφος
    assert floor_matches(["Ισόγειο", "1ος"], wanted)  # maisonette: any level in range
    assert floor_matches([], wanted) and floor_matches([None], wanted)  # unknown floor is kept
    assert floor_matches(["Δώμα"], SearchCriteria(floor_min=2, floor_max=12))  # 12 = "12th and above"
    assert floor_matches(["anything"], SearchCriteria())


def test_posted_filter_and_xe_relative_ages():
    week = SearchCriteria(posted_within_days=7)
    today = date(2026, 10, 10)
    assert posted_matches("2026-10-04", week, today)
    assert not posted_matches("2026-10-02 09:00:00", week, today)
    assert posted_matches(None, week, today)  # unknown date is kept
    assert relative_age_days("πριν από 42 λεπτά") < 0.1
    assert relative_age_days("Πριν 3 ώρες") < 1
    assert not too_old(relative_age_days("πριν από 7 ημέρες"), week)  # could be 6.5 days
    assert too_old(relative_age_days("πριν από 2 μήνες"), week)
    assert relative_age_days("κάτι άλλο") is None


def test_xe_age_is_compared_with_the_period_as_it_reaches_back_now():
    """"24 h" starts at 00:00 yesterday: at 20:00 that is 1.83 days back, so xe's "πριν από 2 ημέρες" (1.5 days
    or more) may still be in it and is kept for its creation date to decide; just after midnight it is not."""
    day = SearchCriteria(posted_within_days=1)
    two_days = relative_age_days("πριν από 2 ημέρες")
    assert not too_old(two_days, day, now=datetime(2026, 11, 29, 20, 0))
    assert too_old(two_days, day, now=datetime(2026, 11, 29, 0, 30))
    assert too_old(relative_age_days("πριν από 3 ημέρες"), day, now=datetime(2026, 11, 29, 23, 59))
    assert not too_old(relative_age_days("πριν από 23 ώρες"), day, now=datetime(2026, 11, 29, 0, 1))


def test_spitogatos_uses_the_sites_own_date_choices():
    assert uploaded_after_token(None) is None
    assert uploaded_after_token(1) == "24hours"
    assert uploaded_after_token(7) == "1week"
    assert uploaded_after_token(14) == "1month"  # nearest wider choice; the exact cut is ours
    params = dict(SpitogatosScraper(FakeBrowser(lambda u: (200, {})))._search_params(
        SearchCriteria(posted_within_days=3, floor_min=0, floor_max=12, include_changed=False), 123, 0))
    assert params["dateUploadedAfter"] == "3days"
    assert params["floorNumberLow"] == "ground_floor" and "floorNumberHigh" not in params


def test_spitogatos_floor_choices():
    assert [floor_token(f, low=True) for f in (None, -1, 0, 3, 11, 12)] == [None, "basement", "ground_floor", "3", "10", "10"]
    assert [floor_token(f, low=False) for f in (2, 11, 12)] == ["2", "15", None]


def _xe_item(i, *, private=True, levels=("2ος",), age="πριν από 2 ώρες"):
    return {"id": f"ad-{i}", "is_commercial": not private, "address": "Χαλάνδρι (Άνω Χαλάνδρι)",
            "type": "APARTMENT", "title": "Διαμέρισμα 80 τ.μ.", "levels": list(levels), "date": age,
            "url": f"https://www.xe.gr/property/d/x/ad-{i}"}


def _xe_answer(pages, blocked_from=None):
    def answer(url):
        if "/services/places/autocomplete" in url:
            return 200, [{"main_text": "Χαλάνδρι", "secondary_text": "Ελλάδα", "place_id": "PLACE"}]
        page = int(parse_qs(urlparse(url).query).get("page", ["1"])[0])
        if blocked_from and page >= blocked_from:
            return 403, "blocked"
        return 200, {"results": pages[page - 1], "paging": {"total_pages": len(pages)}}
    return answer


def test_xe_search_filters_on_the_results_and_stops_at_old_ads():
    pages = [
        [_xe_item(1), _xe_item(2, levels=("Ισόγειο",)), _xe_item(3, private=False), _xe_item(4, age="πριν από 3 ημέρες")],
        [_xe_item(5, age="πριν από 2 μήνες"), _xe_item(6, age="πριν από 3 μήνες")],
        [_xe_item(7)],  # never read: everything after page 2 is older than the limit
    ]
    browser = FakeBrowser(_xe_answer(pages))
    found = XeScraper(browser).search(SearchCriteria(areas=[AREA], floor_min=1, posted_within_days=7))
    assert [f["id"] for f in found] == ["ad-1", "ad-4"]
    result_urls = [u for u in browser.urls if "map_search" in u]
    assert len(result_urls) == 2
    query = parse_qs(urlparse(result_urls[0]).query)
    assert query["sorting"] == ["create_desc"]
    # xe filters by age itself (24 h is ~2 pages, not ~130), in 24 h periods from now: one more covers the
    # app's period, which starts at 00:00 of the day 7 days ago (as on spitogatos).
    assert query["publication_age"] == ["8"]


def test_xe_sends_no_age_filter_without_a_date_limit():
    url = XeScraper(FakeBrowser(lambda u: (200, {}))).build_url(SearchCriteria(areas=[AREA]), "PLACE", 1)
    assert "publication_age" not in parse_qs(urlparse(url).query)


def test_xe_block_keeps_the_ads_found_so_far():
    pages = [[_xe_item(1)], [_xe_item(2)], [_xe_item(3)]]
    scraper = XeScraper(FakeBrowser(_xe_answer(pages, blocked_from=2)))
    scraper.block_waits = ()  # give up at once in the test
    found = scraper.search(SearchCriteria(areas=[AREA]))
    assert [f["id"] for f in found] == ["ad-1"]
    assert isinstance(scraper.stopped_early, SiteBlockedError)


def test_xe_block_before_anything_was_found_is_an_error():
    scraper = XeScraper(FakeBrowser(_xe_answer([[_xe_item(1)]], blocked_from=1)))
    scraper.block_waits = ()
    with pytest.raises(SiteBlockedError):
        scraper.search(SearchCriteria(areas=[AREA]))


def test_xe_removed_ad_is_skipped_not_a_block():
    scraper = XeScraper(FakeBrowser(lambda url: (404, "<html>not found</html>")))
    with pytest.raises(ListingGoneError):
        scraper.details({"id": "gone", "url": "https://www.xe.gr/property/d/x/gone"})


def test_spitogatos_search_filters_and_stops_at_old_ads():
    today = date.today()
    recent = (today - timedelta(days=1)).isoformat() + " 10:00:00"
    old = (today - timedelta(days=40)).isoformat() + " 10:00:00"

    def item(i, *, floor=8, uploaded=recent, modified=recent):
        return {"id": i, "enquirerId": 5, "agent_id": None, "floorNumber": floor, "uploaded": uploaded,
                "modified": modified, "category": "house", "subtype": 1}

    pages = {0: [item(1), item(2, floor=3), item(3, uploaded=old), item(4, uploaded=old, modified=old)],
             30: [item(5)]}

    def answer(url):
        if "/geographies/autocomplete" in url:
            return 200, {"data": [{"geographyId": 99, "name": "Χαλάνδρι", "type": "municipality"}]}
        offset = int(parse_qs(urlparse(url).query)["offset"][0])
        return 200, {"data": pages[offset], "pagination": {"lastPage": 2, "perPage": 30}}

    browser = FakeBrowser(answer)
    scraper = SpitogatosScraper(browser)
    scraper.resolve_area = lambda area: 99
    found = scraper.search(SearchCriteria(areas=[AREA], floor_min=1, posted_within_days=7, include_changed=False))
    # floorNumber 8 = 3rd floor (kept), 3 = ground floor (dropped); ad 3 was uploaded too long ago
    assert [f["id"] for f in found] == [1]
    assert len([u for u in browser.urls if "search-results" in u]) == 1  # page 2 never read
    assert "dateUploadedAfter" in browser.urls[-1]

    # With older ads that changed: ad 3 (uploaded long ago, changed yesterday) is kept too, the site's
    # upload filter is not sent, and the scan still stops at the first ad last changed before the period.
    browser = FakeBrowser(answer)
    scraper = SpitogatosScraper(browser)
    scraper.resolve_area = lambda area: 99
    found = scraper.search(SearchCriteria(areas=[AREA], floor_min=1, posted_within_days=7))
    assert [f["id"] for f in found] == [1, 3]
    assert "dateUploadedAfter" not in browser.urls[-1]
    assert len([u for u in browser.urls if "search-results" in u]) == 1
    assert scraper.changed_ids == {"3"}  # reported apart: "… · 1 of them older ads that changed"


def test_xe_last_24_hours_covers_the_same_period_as_spitogatos():
    """The app's "24 h" starts at 00:00 yesterday (as spitogatos and the creation date are checked). xe's
    publication_age counts 24 h periods back from now, so 1 missed ads from yesterday morning: 2 is sent and
    the relative age leaves out what is certainly older."""
    pages = [[_xe_item(1, age="πριν από 3 ώρες"), _xe_item(2, age="πριν από 1 ημέρα"), _xe_item(3, age="πριν από 3 ημέρες")]]
    browser = FakeBrowser(_xe_answer(pages))
    found = XeScraper(browser).search(SearchCriteria(areas=[AREA], posted_within_days=1))
    assert [f["id"] for f in found] == ["ad-1", "ad-2"]
    query = parse_qs(urlparse([u for u in browser.urls if "map_search" in u][0]).query)
    assert query["publication_age"] == ["2"]


def test_xe_promoted_old_ad_at_the_end_of_a_page_does_not_stop_the_search():
    """Promoted ads are not in date order: an old one last on page 1 must not hide today's ads on page 2."""
    old_promoted = {**_xe_item(9, age="πριν από 2 μήνες"), "promoted": True}
    pages = [[_xe_item(1), old_promoted], [_xe_item(2), _xe_item(3)]]
    browser = FakeBrowser(_xe_answer(pages))
    found = XeScraper(browser).search(SearchCriteria(areas=[AREA], posted_within_days=1))
    assert [f["id"] for f in found] == ["ad-1", "ad-2", "ad-3"]


def test_xe_reads_on_when_it_does_not_say_how_many_pages():
    pages = [[_xe_item(1)], [_xe_item(2)], []]

    def answer(url):
        if "/services/places/autocomplete" in url:
            return 200, [{"main_text": "Χαλάνδρι", "secondary_text": "Ελλάδα", "place_id": "PLACE"}]
        page = int(parse_qs(urlparse(url).query).get("page", ["1"])[0])
        return 200, {"results": pages[page - 1] if page <= len(pages) else []}

    found = XeScraper(FakeBrowser(answer)).search(SearchCriteria(areas=[AREA], posted_within_days=1))
    assert [f["id"] for f in found] == ["ad-1", "ad-2"]


def test_xe_area_check_accepts_abbreviated_place_names():
    area = Area(label="Νέα Σμύρνη", name="Νέα Σμύρνη", city="Νέα Σμύρνη")
    results = [{**_xe_item(1), "address": "Ν. Σμύρνη (Κέντρο)"}, {**_xe_item(2), "address": "Παλαιό Φάληρο"}]

    def smyrni(url):
        if "/services/places/autocomplete" in url:
            return 200, [{"main_text": "Νέα Σμύρνη", "secondary_text": "Ελλάδα", "place_id": "NS"}]
        return 200, {"results": results, "paging": {"total_pages": 1}}

    found = XeScraper(FakeBrowser(smyrni)).search(SearchCriteria(areas=[area], posted_within_days=1))
    assert [f["id"] for f in found] == ["ad-1"]


def test_xe_uses_the_youngest_of_its_two_ages():
    item = {**_xe_item(1, age="πριν από 3 ημέρες"), "active_time_literal": "Πριν 5 ώρες"}
    found = XeScraper(FakeBrowser(_xe_answer([[item]]))).search(SearchCriteria(areas=[AREA], posted_within_days=1))
    assert [f["id"] for f in found] == ["ad-1"]
