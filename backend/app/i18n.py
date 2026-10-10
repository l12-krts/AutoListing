"""Bilingual text for the UI.

Everything the user reads (step labels, progress messages, warnings, errors, reasons a
listing was skipped) is sent in both English and Greek, so the app can switch language
instantly, even in the middle of a run. Logs stay in English.
"""

from __future__ import annotations

from typing import Union

# A plain string (same in both languages, e.g. a site name) or {"en": ..., "el": ...}.
Text = Union[str, dict[str, str]]


def L(en: str, el: str) -> dict[str, str]:
    return {"en": en, "el": el}


def en(text: Text) -> str:
    """The English version, for logs and exception messages."""
    if isinstance(text, dict):
        return text.get("en", "")
    return text or ""


def join(parts: list[Text], sep: str = "; ") -> dict[str, str]:
    return {lang: sep.join(p[lang] if isinstance(p, dict) else p for p in parts) for lang in ("en", "el")}
