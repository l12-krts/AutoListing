"""Office defaults for homes, taken from the office's old CRM import extension (contentforte.js).

The extension filled these on every imported home; the app applies the same rules after an ad
is read. Values that the ad itself gives always win: these only fill what is missing.

* 1 kitchen and 1 living room;
* Φωτεινό, Ήσυχο, Διαμπερές and Νυχτερινό ρεύμα are always ticked;
* built after 1980: Διπλά τζάμια, Θυροτηλεόραση, Πόρτα ασφαλείας and Ασανσέρ (the elevator only
  for apartment-type homes, not for detached houses and villas);
* on the 1st floor or higher: Βεράντες;
* frames when the ad does not say: built 1990–2015 → Αλουμινίου, after 2015 → Ενεργειακά
  Θερμοδιακοπής.
"""

from __future__ import annotations

from ..models import Listing
from .filters import floor_rank

# Whole buildings and complexes are not single homes: none of the rules apply to them.
_NOT_A_HOME = {"building", "apartment_complex"}
# Stand-alone houses rarely have an elevator.
_HOUSES = {"detached_house", "semi_detached", "villa"}

ALWAYS = ("bright", "quiet", "through", "night_power")
BUILT_AFTER_1980 = ("double_glazing", "video_intercom", "secure_door")


def is_home(listing: Listing) -> bool:
    return listing.category == "residential" and listing.property_type not in _NOT_A_HOME


def apply_office_defaults(listing: Listing) -> list[str]:
    """Fill in the office defaults; returns what was added (shown in developer mode)."""
    if not is_home(listing):
        return []
    added: list[str] = []

    def feature(name: str) -> None:
        if not listing.features.get(name):
            listing.features[name] = True
            added.append(name)

    if not listing.kitchens:
        listing.kitchens = 1
        added.append("kitchens=1")
    if not listing.living_rooms:
        listing.living_rooms = 1
        added.append("living_rooms=1")

    for name in ALWAYS:
        feature(name)

    year = listing.year_built
    if year and year > 1980:
        for name in BUILT_AFTER_1980:
            feature(name)
        if listing.property_type not in _HOUSES:
            feature("elevator")

    rank = floor_rank(listing.floor)
    if rank is not None and rank >= 1:
        feature("balcony")

    if not listing.frames and year:
        if year > 2015:
            listing.frames = "Ενεργειακά Θερμοδιακοπής"
        elif year >= 1990:
            listing.frames = "Αλουμινίου"
        if listing.frames:
            added.append(f"frames={listing.frames}")

    if added:
        listing.raw["office_defaults"] = added
    return added
