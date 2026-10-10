"""User-facing errors.

Every failure that reaches the UI is converted to an :class:`AppError` so the app can
show a short, understandable message while keeping the technical details available
behind the "Copy error" button.
"""

from __future__ import annotations

import traceback
from datetime import datetime, timezone

from .i18n import L, Text, en


class AppError(Exception):
    """``title``, ``message`` and ``hint`` are bilingual (see ``i18n.L``); ``details`` is technical."""

    def __init__(self, code: str, title: Text, message: Text, hint: Text = "", details: str = ""):
        super().__init__(f"{code}: {en(message)}")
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
            L("Could not sign in to the CRM", "Δεν έγινε σύνδεση στο CRM"),
            L("The React Real Estate dashboard rejected the username or password.",
              "Το React Real Estate δεν δέχτηκε το όνομα χρήστη ή τον κωδικό."),
            L("Open Settings and check the CRM username and password.",
              "Ανοίξτε τις Ρυθμίσεις και ελέγξτε το όνομα χρήστη και τον κωδικό του CRM."),
            details,
        )


class CRMError(AppError):
    def __init__(self, message: Text, details: str = "", hint: Text = ""):
        super().__init__(
            "CRM_ERROR",
            L("The CRM returned an error", "Το CRM επέστρεψε σφάλμα"),
            message,
            hint or L("The CRM may be busy. Try again in a minute.",
                      "Το CRM μπορεί να είναι απασχολημένο. Δοκιμάστε ξανά σε ένα λεπτό."),
            details,
        )


class BrowserError(AppError):
    def __init__(self, message: Text, details: str = "", hint: Text = ""):
        super().__init__(
            "BROWSER",
            L("The search browser could not start", "Ο browser αναζήτησης δεν ξεκίνησε"),
            message,
            hint or L("Make sure Google Chrome is installed. You can set its location in Settings.",
                      "Βεβαιωθείτε ότι το Google Chrome είναι εγκατεστημένο. Μπορείτε να ορίσετε τη θέση του "
                      "στις Ρυθμίσεις."),
            details,
        )


class SiteBlockedError(AppError):
    def __init__(self, site: str, details: str = ""):
        super().__init__(
            "SITE_BLOCKED",
            L(f"{site} is not responding", f"Το {site} δεν απαντά"),
            L(f"{site} is limiting how fast it can be read and did not let the search through right now.",
              f"Το {site} περιορίζει προσωρινά την ταχύτητα ανάγνωσης και δεν άφησε την αναζήτηση να "
              "ολοκληρωθεί."),
            L("Results from the other site are kept. Wait 10–15 minutes and search again, or raise "
              "'Search pace' in Settings (developer mode).",
              "Τα αποτελέσματα από το άλλο site κρατήθηκαν. Περιμένετε 10–15 λεπτά και ξαναψάξτε, ή αυξήστε τον "
              "'Ρυθμό αναζήτησης' στις Ρυθμίσεις (λειτουργία προγραμματιστή)."),
            details,
        )


class SiteError(AppError):
    """The site answered, but not with what we expected (not a block)."""

    def __init__(self, site: str, details: str = ""):
        super().__init__(
            "SITE_ERROR",
            L(f"{site} did not answer as expected", f"Το {site} δεν απάντησε όπως αναμενόταν"),
            L(f"{site} returned an unexpected answer, so its results are missing from this search.",
              f"Το {site} έδωσε απρόσμενη απάντηση, οπότε τα αποτελέσματά του λείπουν από αυτή την αναζήτηση."),
            L("Try again in a few minutes. If it keeps happening, copy the error and send it to support.",
              "Δοκιμάστε ξανά σε λίγα λεπτά. Αν συνεχίσει, αντιγράψτε το σφάλμα και στείλτε το στην υποστήριξη."),
            details,
        )


class ListingGoneError(AppError):
    """The ad was taken down between the search and reading it: skipped without a warning."""

    def __init__(self, site: str, url: str):
        super().__init__("LISTING_GONE", L("Ad removed", "Η αγγελία αφαιρέθηκε"),
                         L(f"This ad is no longer on {site}.", f"Η αγγελία δεν υπάρχει πια στο {site}."), "", url)


class CancelledError(AppError):
    def __init__(self):
        super().__init__("CANCELLED", L("Stopped", "Διακόπηκε"), L("The run was stopped.", "Η εκτέλεση σταμάτησε."), "")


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
        L("Something went wrong", "Κάτι πήγε στραβά"),
        L("An unexpected problem happened.", "Παρουσιάστηκε ένα απρόσμενο πρόβλημα."),
        L("Try again. If it happens again, copy the error and send it to support.",
          "Δοκιμάστε ξανά. Αν ξανασυμβεί, αντιγράψτε το σφάλμα και στείλτε το στην υποστήριξη."),
        details,
    )
