"""Build CRM payloads from a common :class:`~app.models.Listing`.

``listing_payload`` reproduces, key for key, the object the CRM's own "Νέο Ακίνητο" form
sends to ``AdminSvc::UpdateListing`` (captured from the form without saving), so new
listings look exactly as if they had been typed in by hand.
"""

from __future__ import annotations

import math
import random
from datetime import datetime
from typing import Optional

from ..models import SOURCE_LABELS, Listing, Owner
from .names import PRIVATE_OWNER
from .names import caps as _caps
from .vocab import (
    CRM_LEAD_SOURCE,
    CRM_LISTING_TYPE,
    CRM_STATUS_PRIVATE_CONFIDENTIAL,
    FEATURE_TAGS,
    INT_TAGS,
    PROPERTY_TYPES,
    TAG,
    TEXT_TAGS,
    match_option,
)

_LANGS = ["ru", "cn", "fr", "it", "il", "de", "tr", "es", "ar", "ro", "bg", "rs", "nl"]


def build_tags(listing: Listing) -> list[dict]:
    tags: list[dict] = []

    def add(tag_id: int, type_id: int, value) -> None:
        tags.append({"ID": tag_id, "TypeID": type_id, "TagValue": value})

    for field in sorted(INT_TAGS):
        value = getattr(listing, field, None)
        if value is None or value == "":
            continue
        try:
            number = int(round(float(value)))
        except (TypeError, ValueError):
            continue
        if number > 0:
            add(TAG[field], 1, number)

    for field in sorted(TEXT_TAGS):
        value = getattr(listing, field, None)
        if not value:
            continue
        valid = match_option(field, value)
        if valid:
            add(TAG[field], 2, valid)

    if listing.floor and listing.category != "land":
        add(TAG["floor"], 2, listing.floor)
        # The form also stores floor details next to the floor tag.
        tags[-1]["ExtraData"] = {
            "Size": None, "Height": None, "Depth": None, "Price": None, "Bedroom": None, "Diningroom": None,
            "Livingroom": None, "Kitchen": None, "Bathroom": None, "WC": None, "Playroom": None, "FreeText": None,
        }

    for name, enabled in sorted(listing.features.items()):
        if enabled and name in FEATURE_TAGS:
            add(FEATURE_TAGS[name], 4, True)
    if listing.features.get("parking") or listing.parking:
        add(TAG["with_parking"], 4, True)

    # The CRM form adds this default for every home ("Ζώνη: Οικιστική").
    if listing.category == "residential":
        add(TAG["zone"], 2, "Οικιστική")

    # De-duplicate by tag id (first wins).
    seen: set[int] = set()
    unique = []
    for tag in tags:
        if tag["ID"] in seen:
            continue
        seen.add(tag["ID"])
        unique.append(tag)
    return unique


# Public "area" circle (Σημείο Δημόσιας Προβολής): 200 m radius, centred so that the exact point is
# inside the circle and at most 20 m from its edge. The CRM keeps the radius in km ("Distance").
PUBLIC_RADIUS_M = 200
PUBLIC_EDGE_BAND_M = 20
EARTH_RADIUS_M = 6_378_137  # the sphere Google Maps draws its circles on
_random = random.SystemRandom()


def destination(lat: float, lng: float, distance_m: float, bearing: float) -> tuple[float, float]:
    """The point ``distance_m`` metres from (lat, lng) in direction ``bearing`` (radians from north)."""
    phi, lam, delta = math.radians(lat), math.radians(lng), distance_m / EARTH_RADIUS_M
    phi2 = math.asin(math.sin(phi) * math.cos(delta) + math.cos(phi) * math.sin(delta) * math.cos(bearing))
    lam2 = lam + math.atan2(math.sin(bearing) * math.sin(delta) * math.cos(phi),
                            math.cos(delta) - math.sin(phi) * math.sin(phi2))
    return math.degrees(phi2), (math.degrees(lam2) + 540) % 360 - 180


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((phi2 - phi1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def public_circle_center(lat: float, lng: float, rng: random.Random = _random) -> tuple[float, float]:
    """Centre of the public circle: the exact point moved 181–199 m in a random direction (1 m of
    margin on both sides of the 180–200 m band, for rounding)."""
    offset = rng.uniform(PUBLIC_RADIUS_M - PUBLIC_EDGE_BAND_M + 1, PUBLIC_RADIUS_M - 1)
    return destination(lat, lng, offset, rng.uniform(0, 2 * math.pi))


def listing_payload(listing: Listing, *, owner_user_id: Optional[int], listing_code: Optional[str],
                    customer_id: Optional[int]) -> dict:
    """The full UpdateListing payload for a brand-new listing (ID = -1)."""
    item_type_id = PROPERTY_TYPES[listing.property_type][0]
    crm = listing.crm
    loc = listing.location
    lat = f"{loc.lat}" if loc.lat is not None else None
    lng = f"{loc.lng}" if loc.lng is not None else None
    public_lat = public_lng = radius_km = None
    if loc.lat is not None and loc.lng is not None:
        center = public_circle_center(loc.lat, loc.lng)
        public_lat, public_lng = f"{center[0]:.7f}", f"{center[1]:.7f}"
        radius_km = f"{PUBLIC_RADIUS_M / 1000:g}"

    payload: dict = {
        "ID": -1,
        "Guests": None,
        "Rentalperiod": None,
        "Vacationrental": None,
        "RentalDescr": None,
        "OwnerID": owner_user_id,
        "ExternalPartnerID": None,
        "AdditionalExternalPartnerIDs": None,
        "UIPreferences": {"GeneratePriceOnly": False},
        "CurrentPrice": float(listing.price or 0),
        "Description": None,
        "Description_en": None,
        "PublicStreet": None,
        "FlatNo": None,
        "ExchangePercentage": None,
    }
    for lang in _LANGS:
        payload[f"Description_{lang}"] = None
    payload.update({
        "Size": int(round(listing.size_sqm or 0)),
        "ListingCode": listing_code or "",
        "LocationID": 0,
        "SizeBuildable": None,
        "PricePerBuildableSqm": None,
        "RegionID": crm.region_id,
        "CountyID": crm.county_id,
        "CityID": crm.city_id,
        "DistrictID": crm.district_id,
        "Confidential": False,
        "Statusid": CRM_STATUS_PRIVATE_CONFIDENTIAL,
        "Street_EL": loc.street,
        "Street_EN": None,
        "Streetno": loc.street_no,
        "Zipcode": loc.zipcode,
        # public circle; the exact point stays in Latitudereal/Longitudereal
        "Longitude": public_lng,
        "Latitude": public_lat,
        "Distance": radius_km,
        "Longitudereal": lng if loc.exact else None,
        "Latitudereal": lat if loc.exact else None,
        "Latitudemeet": None,
        "Longitudemeet": None,
        "Addressmeet": None,
        "Youtubeurl": None,
        "Vt360url": None,
        "EnergyPerformanceCertificate": None,
        "ItemTypeID": item_type_id,
        "ListingTypeID": CRM_LISTING_TYPE[listing.transaction],
        "Adfooter": None,
        "AutoDescription": None,
        "MissingxeDescription": None,
        "AutoBuild": True,
        "GenerateDescEn": True,
        "PlaceAttrID": None,
        # ExternalUrl is the CRM's public "presentation page" link; the source ad goes in the
        # entrustment remarks (EntrustCust.Comments) instead.
        "ExternalUrl": None,
        "U_String_Field_1": None,
        "ForceSelfOwner": False,
        "BuildingManager": None,
        "PublicServicesInfo": None,
        "Maintenance": None,
        "HidePrice": False,
        "Auction": False,
        "AuctionID": None,
        "AuctionInitialPrice": None,
        "AuctionUrl": None,
        "AuctionDate": None,
        "AuctionInfo": None,
        "U_Timestamp_Field_1": None,
        "U_Int_Field_1": None,
        "Tags": build_tags(listing),
        "ItemTypeIDs": [],
        "ServiceAgent": None,
        "PhotosAgent": None,
        "EntrustOrderAgent": None,
        "VideoAgent": None,
    })
    for lang in ["el", "en", *_LANGS]:
        payload[f"Title_{lang}"] = None
    payload.update({
        "RecordType": 0,
        "AttrIDs": [],
        "ManagementStartDate": None,
        "ManagementEndDate": None,
        "AnnualPayment": False,
        "ManagedRenovation": False,
        "Allow_Info_Disclosure": False,
        "CadastreCheckStatus": None,
        "CadastreCheckDate": None,
        "CadastreCheckAgent": None,
        "CadastreCheckRemarks": None,
        # Links the owner contact to the new listing, exactly like the form does.
        "EntrustCust": {"Entrusmentid": -1, "Listingid": -1, "Customerid": customer_id, "Availability": 0,
                        "Comments": entrust_remarks(listing), "Instructions": map_point(listing)},
        "Leases": None,
    })
    return payload


# Προσφώνηση of a contact (the CRM's SalutationID): Κύριε 0, Κυρία 1, Άνευ 2.
SALUTATION = {"male": 0, "female": 1}
SALUTATION_NONE = 2


def contact_name(owner: Owner) -> tuple[str, Optional[str]]:
    """(Lastname, Firstname) of a NEW contact, in capitals without accents and with no leading "@" (the CRM
    shows "Lastname Firstname"): "ΠΑΠΑΔΟΠΟΥΛΟΣ ΓΙΑΝΝΗΣ", "ΙΔΙΩΤΗΣ ΓΙΑΝΝΗΣ" without a surname, "ΙΔΙΩΤΗΣ" without a
    name. Uses the name written by ``name_model.owner_name`` when it has run, else the ad's name in capitals."""
    if owner.crm_first_name or owner.crm_last_name:
        return _no_at(owner.crm_last_name) or PRIVATE_OWNER, _no_at(owner.crm_first_name) or None
    first, last = _caps(owner.first_name), _caps(owner.last_name)
    if not first and not last and owner.name:
        first, _, last = _caps(owner.name).partition(" ")
    first, last = (_no_at(x) for x in (first, last))
    first, last = (x if x != PRIVATE_OWNER else "" for x in (first, last))  # "Ιδιώτης" is not a name
    return last or PRIVATE_OWNER, first or None


def _no_at(name: Optional[str]) -> str:
    """A name without a leading "@" (the office no longer marks new contacts with it)."""
    return (name or "").strip().lstrip("@").strip()


def customer_payload(listing: Listing) -> dict:
    """New CRM contact (Ιδιοκτήτης) for the private seller."""
    owner = listing.owner
    source_label = SOURCE_LABELS[listing.source]
    last, first = contact_name(owner)
    phone = owner.phone or None
    mobile = phone if phone and phone.startswith("69") else None
    landline = phone if phone and not mobile else None
    comments = (
        f"Ιδιώτης από {source_label} — αυτόματη καταχώρηση AutoListing "
        f"{datetime.now().strftime('%d/%m/%Y')}.\nΑγγελία: {listing.source_url}"
    )
    return {
        "Customercode": None,
        "Lastname": last,
        "Firstname": first,
        "Phones": landline,
        "Mobile": mobile,
        "SalutationID": SALUTATION.get(owner.gender, SALUTATION_NONE),
        "SalutationText": None,
        "SourceID": CRM_LEAD_SOURCE.get(listing.source),
        "Status": 1,
        "Address": None,
        "Nationalid": None,
        "Taxid": None,
        "Comments": comments,
        "Isdeveloper": False,
        "Isbroker": False,
        "Company": None,
        "LiveAbroad": bool(phone and phone.startswith("00")),
        "LanguageID": None,
        "Email": owner.email or None,
    }


def remark_date(created_at: Optional[str]) -> Optional[str]:
    """An ad's creation day as the remarks write it: "2026-12-05" → "05/12/2026"."""
    if not created_at or len(created_at) < 10:
        return None
    year, month, day = created_at[:10].split("-")
    return f"{day}/{month}/{year}"


def ad_lines(listing: Listing, urls: Optional[list[str]] = None) -> list[str]:
    """Each ad of the property, its creation day above its link: the ad itself, then the same property's ads
    on the other site (``other_urls``, merged into it). ``urls`` keeps only those links."""
    lines: list[str] = []
    dates = {listing.source_url: listing.created_at, **listing.other_dates}
    for url in [listing.source_url, *listing.other_urls]:
        if not url or (urls is not None and url not in urls) or url in lines:
            continue
        day = remark_date(dates.get(url))
        lines += [day, url] if day else [url]
    return lines


def entrust_remarks(listing: Listing) -> str:
    """Στοιχεία Ανάθεσης → Παρατηρήσεις: each ad of the property, its creation date (DD/MM/YYYY) above its link
    (the ad, then the same property's ad on the other site), then the ad's description. The map point goes into
    Οδηγίες (``map_point``)."""
    lines = ad_lines(listing)
    if listing.description:
        lines.append(listing.description.replace("\n", "  "))
    return "\n".join(lines)


def map_point(listing: Listing) -> Optional[str]:
    """Στοιχεία Ανάθεσης → Οδηγίες (``EntrustCust.Instructions``): the ad's map point, "lat, lng"."""
    if listing.location.lat and listing.location.lng:
        return f"{listing.location.lat}, {listing.location.lng}"
    return None


def note_text(listing: Listing, test_run: bool = False) -> str:
    return ""
