"""User-facing errors.

Every failure that reaches the UI is converted to an :class:`AppError` so the app can
show a short, understandable message while keeping the technical details available
behind the "Copy error" button.
"""

from __future__ import annotations

import traceback
from datetime import datetime, timezone


class AppError(Exception):
    def __init__(self, code: str, title: str, message: str, hint: str = "", details: str = ""):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.title = title
        self.message = message
        self.hint = hint
        self.details = details

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "title": self.title,
            "message": self.message,
            "hint": self.hint,
            "details": self.details,
            "time": datetime.now(timezone.utc).isoformat(),
        }


class CRMAuthError(AppError):
    def __init__(self, details: str = ""):
        super().__init__(
            "CRM_AUTH",
            "Could not sign in to the CRM",
            "The React Real Estate dashboard rejected the username or password.",
            "Open Settings and check the CRM username and password.",
            details,
        )


class CRMError(AppError):
    def __init__(self, message: str, details: str = "", hint: str = "The CRM may be busy. Try again in a minute."):
        super().__init__("CRM_ERROR", "The CRM returned an error", message, hint, details)


class BrowserError(AppError):
    def __init__(self, message: str, details: str = "", hint: str = ""):
        super().__init__(
            "BROWSER",
            "The search browser could not start",
            message,
            hint or "Make sure Google Chrome is installed. You can set its location in Settings.",
            details,
        )


class SiteBlockedError(AppError):
    def __init__(self, site: str, details: str = ""):
        super().__init__(
            "SITE_BLOCKED",
            f"{site} is not responding",
            f"{site} did not let the search through right now.",
            "Wait a few minutes and start again. If it keeps happening, turn on 'Show browser' in Settings.",
            details,
        )


class CancelledError(AppError):
    def __init__(self):
        super().__init__("CANCELLED", "Stopped", "The run was stopped.", "")


def wrap_exception(exc: BaseException, context: str = "") -> AppError:
    """Convert any exception into an AppError with a full traceback in ``details``."""
    if isinstance(exc, AppError):
        if not exc.details:
            exc.details = "".join(traceback.format_exception(exc))
        return exc
    details = "".join(traceback.format_exception(exc))
    if context:
        details = f"Context: {context}\n\n{details}"
    return AppError(
        "UNEXPECTED",
        "Something went wrong",
        f"An unexpected problem happened{(' while ' + context) if context else ''}.",
        "Try again. If it happens again, copy the error and send it to support.",
        details,
    )
