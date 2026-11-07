"""Updating a CRM listing from a newer ad of the same property.

When an ad turns out to be a property that is already in the CRM (the same ad again, the property
re-posted at a new price, or its twin on the other site), that listing is updated instead of a second
one being created. Any CRM listing can be updated, also one the office entered by hand, but only like
this, and never overwriting a value the CRM already has:

* the price (``CurrentPrice``), when the ad's price differs;
* fields still empty in the CRM: street, number, postcode, map points;
* attribute tags the listing does not have yet (rooms, floor, year, energy class, amenities…), taken
  from the ad itself and never from the office defaults (those are guesses for new listings);
* the ad's link (and its twin's) added to the remarks (Στοιχεία Ανάθεσης → Παρατηρήσεις);
* photos the listing does not have yet (compared by perceptual hash, see ``photos.py``);
* a history note saying what changed.

Status, owner, contact, title, description and everything else stay as they are. The payload is the
CRM's own record (``ListingDetailsFull``) with only these changes, and the listing is read back
afterwards: ``unexpected_changes`` lists anything else that changed, so the run can stop updating.
"""

from __future__ import annotations

import copy
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from ..i18n import L, Text
from ..models import SOURCE_LABELS, Listing
from .mapping import build_tags, listing_payload
from .vocab import FEATURE_LABELS, FEATURE_TAGS, TAG

log = logging.getLogger("autolisting.update")

# Greek names of what can be filled, for the history note.
_FIELD_LABELS = {
    "bedrooms": "Υπνοδωμάτια", "bathrooms": "Μπάνια", "wc": "WC", "kitchens": "Κουζίνες", "living_rooms": "Σαλόνια",
    "year_built": "Έτος κατασκευής", "renovation_year": "Έτος ανακαίνισης", "levels": "Επίπεδα", "floor": "Όροφος",
    "energy_class": "Ενεργειακή κλάση", "heating_type": "Θέρμανση", "heating_medium": "Μέσο θέρμανσης",
    "condition": "Κατάσταση", "furnished": "Επίπλωση", "parking": "Parking", "with_parking": "Με parking",
    "view": "Θέα", "orientation": "Προσανατολισμός", "frames": "Κουφώματα", "flooring": "Δάπεδα",
    "balcony_area": "Εμβαδόν βεραντών", "garden_area": "Εμβαδόν κήπου", "plot_area": "Εμβαδόν οικοπέδου",
    "storage_area": "Εμβαδόν αποθήκης", "monthly_fees": "Κοινόχρηστα",
}
_TAG_LABELS = {
    **{TAG[name]: label for name, label in _FIELD_LABELS.items() if name in TAG},
    **{tag_id: FEATURE_LABELS.get(name, name) for name, tag_id in FEATURE_TAGS.items()},
}
# Plain fields filled when empty in the CRM (payload key → label).
_FILL_KEYS = {"Street_EL": "Οδός", "Streetno": "Αριθμός", "Zipcode": "Τ.Κ."}
# Map points, each group filled only when all of it is empty.
_FILL_GROUPS = [
    (("Latitudereal", "Longitudereal"), "Ακριβές σημείο στον χάρτη"),
    (("Latitude", "Longitude", "Distance"), "Σημείο δημόσιας προβολής"),
]
# Texts the CRM writes itself when "AutoBuild" is on: they may change after any update.
_AUTO_TEXT = re.compile(r"^(Title_|Description|AutoDescription|MissingxeDescription|Adfooter)")
# Values the CRM keeps up to date by itself (dates, counters, prices derived from the price).
_VOLATILE = re.compile(r"(date|time|stamp|updated|modified|price|count|views|version)", re.I)


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _num(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def euros(value) -> str:
    return f"{int(round(float(value))):,} €".replace(",", ".")


def ad_only(listing: Listing) -> Listing:
    """The listing without the office defaults: those are guesses for new listings, not facts from the ad."""
    clean = listing.model_copy(deep=True)
    for entry in listing.raw.get("office_defaults") or []:
        if "=" in entry:
            setattr(clean, entry.split("=", 1)[0], None)
        else:
            clean.features.pop(entry, None)
    return clean


def crm_floor(detail: dict) -> Optional[str]:
    """The floor tag ("1ος", "Ισόγειο") of a CRM listing."""
    for tag in detail.get("Tags") or []:
        if isinstance(tag, dict) and _num(tag.get("ID")) == TAG["floor"] and not _empty(tag.get("TagValue")):
            return str(tag["TagValue"])
    return None


def single_entrustment(detail: dict) -> Optional[dict]:
    """The listing's owner link (EntrustCust), when there is exactly one with an id."""
    entrust = detail.get("EntrustCust")
    if isinstance(entrust, list):
        entrust = entrust[0] if len(entrust) == 1 else None
    return entrust if isinstance(entrust, dict) and entrust.get("Entrusmentid") not in (None, -1) else None


@dataclass
class UpdatePlan:
    payload: Optional[dict]  # the UpdateListing payload, None when no field changes
    changed: set[str] = field(default_factory=set)  # the payload keys this update changes
    old_price: Optional[float] = None
    new_price: Optional[float] = None
    filled: list[str] = field(default_factory=list)  # Greek labels of the fields and tags filled
    links: list[str] = field(default_factory=list)  # links added to the remarks
    note_links: list[str] = field(default_factory=list)  # new links with no remarks to hold them (note only)
    more_photos: bool = False  # the ad has more photos than the listing: look for new ones

    @property
    def empty(self) -> bool:
        return self.payload is None and not self.note_links and not self.more_photos

    @property
    def price_changed(self) -> bool:
        return self.new_price is not None and self.old_price != self.new_price

    def summary(self) -> Text:
        en: list[str] = []
        el: list[str] = []
        if self.price_changed:
            old = euros(self.old_price) if self.old_price else "—"
            en.append(f"price {old} → {euros(self.new_price)}")
            el.append(f"τιμή {old} → {euros(self.new_price)}")
        if self.filled:
            n = len(self.filled)
            en.append(f"{n} new detail{'s' if n != 1 else ''}")
            el.append(f"{n} νέ{'ο στοιχείο' if n == 1 else 'α στοιχεία'}")
        if self.links or self.note_links:
            n = len(self.links) + len(self.note_links)
            en.append(f"{n} ad link{'s' if n != 1 else ''}")
            el.append(f"{n} σύνδεσμ{'ος' if n == 1 else 'οι'} αγγελίας")
        if self.more_photos:
            en.append("new photos")
            el.append("νέες φωτογραφίες")
        return L(", ".join(en), ", ".join(el))

    def note(self, listing: Listing, photos_added: int, test_run: bool = False) -> str:
        """The history note left on the updated listing."""
        lines = [("[ΔΟΚΙΜΗ AutoListing] " if test_run else "")
                 + f"Ενημέρωση από AutoListing: νεότερη αγγελία του ίδιου ακινήτου ({SOURCE_LABELS[listing.source]})."]
        lines.append(f"Αγγελία: {listing.source_url}")
        for url in listing.other_urls:
            lines.append(f"Και στο: {url}")
        if self.price_changed:
            lines.append(f"Τιμή: {euros(self.old_price) if self.old_price else '—'} → {euros(self.new_price)}")
        if self.filled:
            lines.append("Συμπληρώθηκαν: " + ", ".join(self.filled))
        if photos_added:
            lines.append(f"Νέες φωτογραφίες: {photos_added}")
        return "\n".join(lines)


def plan_update(detail: dict, listing: Listing, crm_photo_count: Optional[int] = None) -> UpdatePlan:
    """What a newer ad of the same property changes on the CRM listing ``detail`` (ListingDetailsFull)."""
    ad = ad_only(listing)
    fresh = listing_payload(ad, owner_user_id=None, listing_code=None, customer_id=None)
    changes: dict = {}
    plan = UpdatePlan(payload=None, old_price=_num(detail.get("CurrentPrice")))

    if ad.price:
        plan.new_price = float(ad.price)
        if plan.old_price is None or abs(plan.old_price - plan.new_price) >= 1:
            changes["CurrentPrice"] = plan.new_price
        else:
            plan.new_price = plan.old_price

    for key, label in _FILL_KEYS.items():
        if _empty(detail.get(key)) and not _empty(fresh.get(key)):
            changes[key] = fresh[key]
            plan.filled.append(label)
    for keys, label in _FILL_GROUPS:
        if all(_empty(detail.get(k)) for k in keys) and not any(_empty(fresh.get(k)) for k in keys):
            changes.update({k: fresh[k] for k in keys})
            plan.filled.append(label)

    tags = detail.get("Tags")
    if isinstance(tags, list) and all(isinstance(t, dict) and _num(t.get("ID")) is not None for t in tags):
        have = {int(_num(t["ID"])) for t in tags}
        new = [t for t in build_tags(ad) if t["ID"] not in have and t["ID"] != TAG["zone"]]
        if new:
            changes["Tags"] = copy.deepcopy(tags) + new
            plan.filled += [_TAG_LABELS.get(t["ID"], str(t["ID"])) for t in new]
    elif tags:
        log.warning("Listing %s: unexpected Tags shape, its attributes are left as they are", detail.get("ListingCode"))

    entrust = single_entrustment(detail)
    remarks = (entrust or {}).get("Comments") or ""
    new_links = [u for u in [listing.source_url, *listing.other_urls] if u and u not in remarks]
    if new_links and entrust is not None:
        changes["EntrustCust"] = {**copy.deepcopy(entrust), "Comments": "\n".join([remarks.rstrip(), *new_links]).strip()}
        plan.links = new_links
    else:
        plan.note_links = new_links

    plan.more_photos = crm_photo_count is not None and len(listing.images) > crm_photo_count
    if changes:
        payload = copy.deepcopy(detail)  # everything as the CRM has it…
        payload.pop("EntrustCust", None)  # …the owner link is only sent when its remarks change
        payload.update(changes)
        plan.payload = payload
        plan.changed = set(changes)
    return plan


def _same(a, b) -> bool:
    if _empty(a) and _empty(b):
        return True
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-6
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    return str(a).strip() == str(b).strip()


def unexpected_changes(before: dict, after: dict, plan: UpdatePlan) -> list[str]:
    """What changed on the listing besides the plan ("Key: before → after"); empty when all is well."""
    changed = plan.changed
    auto_texts = bool(before.get("AutoBuild"))
    problems = []
    for key, old in before.items():
        if key in changed or key in ("Tags", "EntrustCust") or _VOLATILE.search(key):
            continue
        if auto_texts and _AUTO_TEXT.match(key):
            continue
        if isinstance(old, (dict, list)):
            continue
        if key not in after:
            if not _empty(old):
                problems.append(f"{key}: {old!r} → (missing)")
            continue
        if not _same(old, after[key]):
            problems.append(f"{key}: {old!r} → {after[key]!r}")

    def tag_set(detail: dict) -> set:
        return {(int(_num(t["ID"])), str(t.get("TagValue"))) for t in detail.get("Tags") or []
                if isinstance(t, dict) and _num(t.get("ID")) is not None}

    lost = tag_set(before) - tag_set(after)
    if lost:
        problems.append("Tags lost: " + ", ".join(f"{_TAG_LABELS.get(i, i)}={v}" for i, v in sorted(lost)))

    def owners(detail: dict) -> set:
        entrust = detail.get("EntrustCust")
        items = entrust if isinstance(entrust, list) else [entrust] if isinstance(entrust, dict) else []
        return {str(e.get("Customerid")) for e in items if isinstance(e, dict) and e.get("Customerid")}

    if owners(before) - owners(after):
        problems.append(f"EntrustCust owners: {sorted(owners(before))} → {sorted(owners(after))}")
    return problems
