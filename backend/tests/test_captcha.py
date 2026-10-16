"""xe.gr's reCAPTCHA check: when it is answered, and the manual fallback (fakes, no network)."""

import pytest

from app.captcha import CheckState, HumanCheck, speech_languages
from app.errors import SiteBlockedError
from app.models import SearchCriteria
from app.scrapers.xe import XeScraper
from tests.test_filters import AREA, FakeBrowser, _xe_answer, _xe_item


def test_audio_is_transcribed_in_the_widgets_language_then_english():
    anchor = "https://www.google.com/recaptcha/api2/anchor?ar=1&k=KEY&co=x&hl=el&v=abc&size=normal"
    assert speech_languages(anchor) == ["el-GR", "en-US"]
    assert speech_languages(anchor.replace("hl=el", "hl=en")) == ["en-US"]
    assert speech_languages(anchor.replace("hl=el", "hl=de")) == ["de", "en-US"]
    assert speech_languages("") == ["el-GR", "en-US"]  # no hl: Chrome runs in Greek


class Browser(FakeBrowser):
    def __init__(self, answer):
        super().__init__(answer)
        self.pages: list[str] = []
        self.can_show_window = True
        self.calls: list[str] = []

    def goto(self, url, ready=None, timeout=45):
        self.pages.append(url)

    def show_window(self):
        self.calls.append("show")

    def hide_window(self):
        self.calls.append("hide")

    def set_resource_blocking(self, on):
        self.calls.append(f"blocking={on}")


class ScriptedCheck:
    """Stands in for HumanCheck in scraper tests."""

    max_attempts = 3

    def __init__(self, passes: bool, on_pass=None):
        self.passes = passes
        self.on_pass = on_pass
        self.attempts = 0

    def pass_check(self):
        self.attempts += 1
        if self.passes and self.on_pass:
            self.on_pass()
        return self.passes


def test_xe_answers_the_check_and_retries_instead_of_waiting():
    blocked = {"on": True}
    answer = _xe_answer([[_xe_item(1)], [_xe_item(2)]])

    def gated(url):
        if blocked["on"] and "map_search" in url and "page=2" in url:
            return 403, "<html>check</html>"
        return answer(url)

    browser = Browser(gated)
    scraper = XeScraper(browser)
    scraper.block_waits = ()  # a back-off would make the search fail: the check must be used
    scraper.human_check = ScriptedCheck(True, on_pass=lambda: blocked.update(on=False))
    found = scraper.search(SearchCriteria(areas=[AREA]))
    assert [f["id"] for f in found] == ["ad-1", "ad-2"]
    assert scraper.stopped_early is None
    # The check is answered on the results page itself, not on the JSON endpoint.
    assert browser.pages and "/property/results?" in browser.pages[0] and "map_search" not in browser.pages[0]


def test_xe_without_a_check_falls_back_to_waiting():
    scraper = XeScraper(Browser(_xe_answer([[_xe_item(1)]], blocked_from=1)))
    scraper.block_waits = ()
    scraper.human_check = ScriptedCheck(False)
    with pytest.raises(SiteBlockedError):
        scraper.search(SearchCriteria(areas=[AREA]))
    assert scraper.human_check.attempts == 1


def _check(browser, states, monkeypatch, auto=False):
    """A HumanCheck whose page goes through ``states`` (the last one repeats)."""
    notices, reports = [], []
    check = HumanCheck(browser, "xe.gr", lambda m, c, t: reports.append(m), lambda t, m: notices.append(t))
    seq = list(states)
    monkeypatch.setattr(check, "state", lambda: seq.pop(0) if len(seq) > 1 else seq[0])
    monkeypatch.setattr(check, "_auto", lambda state: auto)
    monkeypatch.setattr(check, "_sleep", lambda s: None)
    return check, notices, reports


def test_no_check_on_the_page_means_a_plain_block(monkeypatch):
    browser = Browser(lambda u: (200, {}))
    check, notices, _ = _check(browser, [None], monkeypatch)
    check.appear_timeout = 0
    assert check.pass_check() is False
    assert check.attempts == 0 and notices == [] and browser.calls == []


def test_automatic_answer(monkeypatch):
    browser = Browser(lambda u: (200, {}))
    check, notices, _ = _check(browser, [CheckState(anchor="frame")], monkeypatch, auto=True)
    assert check.pass_check() is True
    assert notices == [] and "show" not in browser.calls
    assert browser.calls == ["blocking=False", "blocking=True"]  # the widget's images are let through


def test_manual_answer_after_the_automatic_one_fails(monkeypatch):
    browser = Browser(lambda u: (200, {}))
    waiting = CheckState(anchor="frame")
    check, notices, reports = _check(browser, [waiting, waiting, waiting, None], monkeypatch)
    assert check.pass_check() is True
    assert browser.calls == ["blocking=False", "show", "hide", "blocking=True"]
    assert notices[0] is not None and notices[-1] is None  # the notice is shown, then cleared
    assert any("Waiting for you" in r["en"] for r in reports if isinstance(r, dict))


def test_manual_answer_that_never_comes_is_not_asked_again(monkeypatch):
    browser = Browser(lambda u: (200, {}))
    check, notices, _ = _check(browser, [CheckState(anchor="frame")], monkeypatch)
    check.manual_timeout = 0.01
    assert check.pass_check() is False
    assert check.manual_allowed is False and browser.calls[-2:] == ["hide", "blocking=True"]
    notices.clear()
    assert check.pass_check() is False
    assert notices == []  # second time: no window, no notice


def test_no_manual_answer_without_a_visible_window(monkeypatch):
    browser = Browser(lambda u: (200, {}))
    browser.can_show_window = False  # Linux without a desktop: Chrome is on a virtual display
    check, notices, _ = _check(browser, [CheckState(anchor="frame")], monkeypatch)
    assert check.pass_check() is False
    assert notices == [] and "show" not in browser.calls


def test_attempts_are_limited(monkeypatch):
    browser = Browser(lambda u: (200, {}))
    check, _, _ = _check(browser, [CheckState(anchor="frame")], monkeypatch, auto=True)
    assert [check.pass_check() for _ in range(4)] == [True, True, True, False]
