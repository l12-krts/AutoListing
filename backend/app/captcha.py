"""Getting past xe.gr's "are you a person?" check (a Google reCAPTCHA v2 checkbox).

When xe.gr thinks a client is busy, it can answer with a page holding a reCAPTCHA instead of
the results. :class:`HumanCheck` handles that page in the search window:

1. **Automatically**, with ``selenium_recaptcha_solver``: it ticks "I'm not a robot" and, when
   Google asks for more, switches to the audio challenge, transcribes it with Google's speech
   recognition and types the answer.
2. **By hand** when that fails (Google often refuses the audio challenge to a connection it has
   flagged): the Chrome window comes on screen, the app asks the user to tick the box, and the
   search continues by itself as soon as the check is gone.
"""

from __future__ import annotations

import base64
import contextlib
import functools
import logging
import os
import time
import warnings
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from .browser import BrowserSession
from .i18n import L, Text

log = logging.getLogger("autolisting.captcha")

# notify(title, message) shows a notice in the app; notify(None, None) clears it.
Notify = Callable[[Optional[Text], Optional[Text]], None]
Report = Callable[[Text, Optional[int], Optional[int]], None]

SAMPLE_RATE = 16000  # Hz, what the audio challenge is decoded to for speech recognition

# Where the reCAPTCHA widget is on the page: its checkbox frame ("anchor"), the challenge pop-up
# ("bframe", only counts while it is shown) and whether a token is already filled in (= passed).
_STATE_JS = r"""
const shown = (el) => {
  const r = el.getBoundingClientRect(), s = getComputedStyle(el);
  return r.width > 20 && r.height > 20 && r.bottom > 0 && r.right > 0 && r.top < innerHeight &&
         r.left < innerWidth && s.visibility !== 'hidden' && s.display !== 'none';
};
const frames = [...document.querySelectorAll('iframe')];
const src = (f) => f.src || '';
const anchor = frames.find(f => /\/recaptcha\/(api2|enterprise)\/anchor/.test(src(f)) &&
                                !/size=invisible/.test(src(f)) && shown(f)) || null;
const challenge = frames.find(f => /\/recaptcha\/(api2|enterprise)\/bframe/.test(src(f)) && shown(f)) || null;
const solved = [...document.querySelectorAll('textarea[name="g-recaptcha-response"]')]
  .some(t => (t.value || '').length > 20);
return {anchor, challenge, solved, src: src(anchor || challenge || {})};
"""

# After a pass, most pages carry on by themselves (the widget's callback). If one does not,
# send the form the token belongs to, like pressing its button.
_SUBMIT_JS = r"""
const token = document.querySelector('textarea[name="g-recaptcha-response"]');
const form = (token && token.closest('form')) || document.querySelector('form');
if (!form) return false;
const button = form.querySelector('button[type=submit], input[type=submit], button:not([type])');
if (button) button.click(); else if (form.requestSubmit) form.requestSubmit(); else form.submit();
return true;
"""

# Runs inside the challenge frame: downloads the audio challenge and lets Chrome decode the MP3
# (Web Audio, resampled to SAMPLE_RATE, mono), returning 16-bit PCM as base64.
_DECODE_AUDIO_JS = r"""
const cb = arguments[arguments.length - 1];
const [url, rate] = arguments;
(async () => {
  const res = await fetch(url, {credentials: 'include'});
  if (!res.ok) throw new Error('HTTP ' + res.status);
  const audio = await new OfflineAudioContext(1, 1, rate).decodeAudioData(await res.arrayBuffer());
  const channels = [...Array(audio.numberOfChannels)].map((_, c) => audio.getChannelData(c));
  const pcm = new Int16Array(audio.length);
  for (let i = 0; i < audio.length; i++) {
    let s = 0;
    for (const ch of channels) s += ch[i];
    s = Math.max(-1, Math.min(1, s / channels.length));
    pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  const bytes = new Uint8Array(pcm.buffer);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
})().then(pcm => cb({ok: true, pcm}), e => cb({ok: false, error: String(e)}));
"""

# reCAPTCHA's page language (hl=…) → speech recognition language.
_SPEECH_LOCALES = {"el": "el-GR", "en": "en-US"}


def speech_languages(widget_src: str) -> list[str]:
    """Languages to transcribe the audio challenge in: the widget's own language first, then
    English (Google falls back to English audio for languages it has no recordings for)."""
    hl = (parse_qs(urlparse(widget_src or "").query).get("hl") or [""])[0]
    first = _SPEECH_LOCALES.get(hl.split("-")[0].lower(), hl) if hl else "el-GR"
    return list(dict.fromkeys([first, "en-US"]))


@functools.lru_cache(maxsize=1)
def solver_ready() -> bool:
    """True when the automatic answer can run here: the solver imports and the FLAC encoder that the
    speech service needs is present and runnable (reported by /api/health, checked on the packaged app)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import selenium_recaptcha_solver  # noqa: F401
            import speech_recognition as sr
        flac = sr.get_flac_converter()
        return os.path.isfile(flac) and os.access(flac, os.X_OK)
    except Exception as exc:  # noqa: BLE001
        log.warning("The automatic reCAPTCHA answer is unavailable: %r", exc)
        return False


@dataclass
class CheckState:
    anchor: Any = None  # the checkbox frame (WebElement) or None
    challenge: Any = None  # the challenge pop-up frame (WebElement) or None
    solved: bool = False
    src: str = ""


def _audio_solver(driver, languages: list[str]):
    """``selenium_recaptcha_solver.RecaptchaSolver`` with one change: the audio challenge is decoded
    by Chrome instead of pydub + ffmpeg (so the app does not ship ffmpeg), and it is transcribed in
    each of ``languages`` until one is understood. Overrides a private method: the version is pinned."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # pydub warns at import that ffmpeg is missing; it is not used
        import speech_recognition as sr
        from selenium.common.exceptions import TimeoutException
        from selenium.webdriver.common.by import By
        from selenium_recaptcha_solver import RecaptchaException, RecaptchaSolver, StandardDelayConfig

    class AudioSolver(RecaptchaSolver):
        def _solve_audio_challenge(self, language: str) -> None:
            try:
                link = self._wait_for_element(by=By.CLASS_NAME, locator="rc-audiochallenge-tdownload-link", timeout=10)
            except TimeoutException:
                raise RecaptchaException("Google has detected automated queries. Try again later.") from None
            res = self._driver.execute_async_script(_DECODE_AUDIO_JS, link.get_attribute("href"), SAMPLE_RATE) or {}
            if not res.get("ok"):
                raise RecaptchaException(f"Could not decode the audio challenge: {res.get('error')}")
            audio = sr.AudioData(base64.b64decode(res["pcm"]), SAMPLE_RATE, 2)
            text = None
            for lang in languages:
                try:
                    text = self._service.recognize(self._recognizer, audio, lang)
                    break
                except sr.UnknownValueError:
                    continue
            if not text:
                raise RecaptchaException("Speech recognition could not understand the audio challenge")
            self._human_type(element=self._driver.find_element(By.ID, "audio-response"), text=text)

    solver = AudioSolver(driver, service_language=languages[0], delay_config=StandardDelayConfig(0.6, 1.2))
    solver._recognizer.operation_timeout = 20  # never wait forever on the speech service
    return solver


class HumanCheck:
    """Passes a reCAPTCHA "are you a person?" page in the search window, automatically or by hand."""

    max_attempts = 3  # per search: a check that keeps coming back is a block, not a check
    manual_timeout = 180.0  # seconds the user has to tick the box before the site is given up
    appear_timeout = 8.0  # seconds the widget gets to show up on the page

    def __init__(self, browser: BrowserSession, site: str, report: Report, notify: Notify,
                 logger: Optional[logging.Logger] = None):
        self.browser = browser
        self.site = site
        self.report = report
        self.notify = notify
        self.log = logger or log
        self.attempts = 0
        self.manual_allowed = True

    # -- page state ---------------------------------------------------------------------
    def state(self) -> Optional[CheckState]:
        """The check on the current page, or None when there is none."""
        try:
            self.browser.driver.switch_to.default_content()
            data = self.browser.execute(_STATE_JS) or {}
        except Exception as exc:  # noqa: BLE001 (a page that is navigating away)
            self.log.debug("Could not read the page: %s", exc)
            return CheckState()
        found = CheckState(data.get("anchor"), data.get("challenge"), bool(data.get("solved")), data.get("src") or "")
        return found if (found.anchor is not None or found.challenge is not None or found.solved) else None

    def wait_for_check(self, seconds: float) -> Optional[CheckState]:
        """The widget is added by a script after the page loads, so give it a moment."""
        end = time.time() + seconds
        while True:
            state = self.state()
            if state is not None and (state.anchor is not None or state.challenge is not None):
                return state
            if time.time() >= end:
                return None
            self._sleep(0.5)

    def _sleep(self, seconds: float) -> None:
        self.browser.check_cancel()
        time.sleep(seconds)

    def _passed(self, timeout: float, tick: Optional[Callable[[int], None]] = None) -> bool:
        """Wait until the page has moved past the check; send its form if it does not do it itself.
        ``tick(seconds_left)`` is called every few seconds."""
        end = time.time() + timeout
        solved_since: Optional[float] = None
        submitted = False
        next_tick = 0.0
        while time.time() < end:
            if tick and time.time() >= next_tick:
                tick(int(end - time.time()))
                next_tick = time.time() + 5
            state = self.state()
            if state is None:
                return True
            if state.solved:
                solved_since = solved_since or time.time()
                if not submitted and time.time() - solved_since > 4:
                    submitted = True
                    with contextlib.suppress(Exception):
                        self.browser.execute(_SUBMIT_JS)
            self._sleep(0.5)
        return False

    # -- solving ------------------------------------------------------------------------
    def pass_check(self) -> bool:
        """Call after the site refused a request and its page is open in the window. Returns True
        when the page had a check and it was passed (retry the request), False otherwise."""
        if self.attempts >= self.max_attempts:
            return False
        state = self.wait_for_check(self.appear_timeout)
        if state is None:
            return False
        self.attempts += 1
        self.log.info("%s shows a reCAPTCHA check (attempt %s)", self.site, self.attempts)
        self.browser.set_resource_blocking(False)  # the widget needs its images
        try:
            self.report(L(f"{self.site} asked to confirm this is a person, answering…",
                          f"Το {self.site} ζήτησε επιβεβαίωση ότι είστε άνθρωπος, απάντηση…"), None, None)
            if self._auto(state):
                self.log.info("%s check passed automatically", self.site)
                return True
            if self.manual_allowed and self.browser.can_show_window:
                if self._manual():
                    self.log.info("%s check passed by hand", self.site)
                    return True
                self.manual_allowed = False  # nobody answered: don't keep bringing the window up
            return False
        finally:
            self.browser.set_resource_blocking(True)

    def _auto(self, state: CheckState) -> bool:
        driver = self.browser.driver
        error: Optional[Exception] = None
        try:
            solver = _audio_solver(driver, speech_languages(state.src))
            if state.anchor is not None:
                solver.click_recaptcha_v2(iframe=state.anchor)
            else:
                solver.solve_recaptcha_v2_challenge(iframe=state.challenge)
        except Exception as exc:  # noqa: BLE001 (Google refused, audio not understood, timeouts, …)
            # Often just "no challenge appeared" because ticking the box was enough: the page decides.
            error = exc
        finally:
            with contextlib.suppress(Exception):
                driver.switch_to.default_content()
        passed = self._passed(timeout=20)
        if not passed:
            self.log.warning("Automatic %s check answer failed: %s", self.site,
                             (str(error).strip().splitlines() or [repr(error)])[0] if error else "the page did not move on")
        return passed

    def _manual(self) -> bool:
        self.log.info("Asking the user to answer the %s check", self.site)
        self.browser.show_window()
        self.notify(
            L(f"{self.site} wants to check you're a person", f"Το {self.site} θέλει να επιβεβαιώσει ότι είστε άνθρωπος"),
            L("The automatic answer didn't work. Tick “I'm not a robot” in the Chrome window that just opened "
              "(and answer the pictures if asked). The search then continues by itself.",
              "Η αυτόματη απάντηση δεν πέτυχε. Τσεκάρετε το «Δεν είμαι ρομπότ» στο παράθυρο του Chrome που μόλις "
              "άνοιξε (και απαντήστε στις εικόνες αν ζητηθεί). Η αναζήτηση μετά συνεχίζει μόνη της."),
        )

        def tick(left: int) -> None:
            time_left = f"{left // 60}:{left % 60:02d}"
            self.report(L(f"Waiting for you to answer the {self.site} check in the Chrome window ({time_left})…",
                          f"Αναμονή να απαντήσετε στον έλεγχο του {self.site} στο παράθυρο του Chrome ({time_left})…"),
                        None, None)

        try:
            return self._passed(self.manual_timeout, tick)
        finally:
            self.notify(None, None)
            self.browser.hide_window()
