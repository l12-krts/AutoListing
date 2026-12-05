"""AutoRequest: a buyer's request (Ζήτηση) from text or an ``autorequest:`` link into the CRM, then the CRM's own
matching listings.

1. ``prepare``: a ``RequestDraft`` (``processing/request_text.py``, plus the name model's checked reading of the
   message when it is downloaded) gets its place names matched to the CRM's locations and the buyer's contact looked up
   by phone, then e-mail (linked unchanged, as for owners). A request saved before (the same site request in the
   ledger, or the office's "ΖΗΤΗΣΗ <id>" mark) is reported instead.
2. ``save``: the contact (an existing one, or a new one in Greek capitals "ΕΠΩΝΥΜΟ ΟΝΟΜΑ", gender → Προσφώνηση), then
   the request exactly as the CRM form saves it (``AdminSvc::UpdateRequest`` with ID -1, see ``request_payload``),
   read back and recorded in the ledger. Unless the user chose the agent, it is saved for ΓΡΑΜΜΑΤΕΑΣ and then moved
   (``transferRequestOwnership``) to the agent who has the most of its matching listings (``GetMatchReqs``).
3. ``delete``: only a request AutoRequest created (ledger), and its contact when AutoRequest created it and nothing
   else uses it.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from .bulk import STATUS_NAMES, agents_by_id
from .config import Settings
from .entry.crm import CRMClient
from .errors import AppError
from .i18n import L, Text
from .ledger import Ledger
from .models import Owner
from .name_model import name_model
from .processing import request_text
from .processing.mapping import SALUTATION, SALUTATION_NONE
from .processing.names import PRIVATE_OWNER, caps
from .processing.photos import crm_image_url
from .processing.request_text import RequestDraft
from .processing.request_text import REQUEST_TYPES, category_of
from .processing.vocab import CRM_CATEGORY, CRM_LEAD_SOURCE, CRM_LISTING_TYPE, TAG, fold

log = logging.getLogger("autolisting.autorequest")

# The CRM's request statuses (RequestEdit's ``RequestStatus``). New requests are Ενεργή.
REQUEST_STATUSES: list[tuple[int, str]] = [
    (9, "Προσωρινή"), (1, "Ενεργή (Διαθέσιμη)"), (14, "Υπό Διαπραγμάτευση"), (7, "Προκαταβολή"), (2, "Ανενεργή"),
    (3, "Διεκπεραιωμένη"), (15, "Διεκπεραίωση από τρίτους"), (4, "Σε αναμονή"), (5, "Ακυρωμένη"),
]
REQUEST_ACTIVE = 1
# Request tags ({ID, TypeID, TagValue}): ranges are TypeID 6 with {"From", "To"}, yes/no TypeID 4.
RANGE_TAGS = {"bedrooms_min": (TAG["bedrooms"], "Υ/Δ"), "bathrooms_min": (TAG["bathrooms"], "Μπάνια"),
              "year_min": (TAG["year_built"], "Κατασκευή"), "floor_min": (TAG["floor"], "Όροφος")}
FLAG_TAGS = {"parking": (TAG["with_parking"], "Parking"), "elevator": (30, "Ασανσέρ"), "storage": (1, "Αποθήκη"),
             "pets": (44, "Επιτρέπονται Κατοικίδια")}
FURNISHED_TAG = (TAG["furnished"], "Επιπλωμένο", "Πλήρως")
HEATING_TAG = (TAG["heating_type"], "Θέρμανση", "Αυτόνομη")
# New requests go to this agent first (by name in AdminSvc::GetAgents), then to the agent of most matching listings.
SECRETARY = "ΓΡΑΜΜΑΤΕΑΣ"
# Abbreviations in place names: "Ν. Σμύρνη", "Π. Ψυχικό", "Αγ. Παρασκευή".
ABBREVIATIONS = {"Ν": ("ΝΕΑ", "ΝΕΟ", "ΝΕΟΣ", "ΝΕΕΣ", "ΝΕΟΙ"), "Π": ("ΠΑΛΑΙΟ", "ΠΑΛΑΙΑ", "ΠΑΛΙΟ", "ΠΑΛΙΑ"),
                 "ΑΓ": ("ΑΓΙΟΣ", "ΑΓΙΑ", "ΑΓΙΟΙ", "ΑΓΙΕΣ"), "ΑΝ": ("ΑΝΩ",), "Κ": ("ΚΑΤΩ",)}


class RequestLocation(BaseModel):
    name: str  # the CRM's name of the place ("Αγία Παρασκευή")
    written: Optional[str] = None  # as the request wrote it ("Αγια Παρασκευη")
    label: str  # "Χαλάνδρι", "Άνω Πάτημα (Χαλάνδρι)"
    path: Optional[str] = None  # "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΒΟΡΕΙΑ ΠΡΟΑΣΤΙΑ > ΧΑΛΑΝΔΡΙ"
    region_id: int
    county_id: int
    city_id: Optional[int] = None
    district_id: Optional[int] = None
    crm_location_id: Optional[int] = None  # the CRM's location row (the area picker's key)
    county: Optional[str] = None  # "Αττική - Βόρεια Προάστια"


class ContactInfo(BaseModel):
    existing_id: Optional[int] = None
    existing_name: Optional[str] = None
    existing_requests: list[dict] = Field(default_factory=list)  # the contact's other requests in the CRM
    last_name: Optional[str] = None  # a NEW contact's name ("ΠΑΠΑΔΑΚΗ", "ΜΑΡΙΑ")
    first_name: Optional[str] = None
    gender: Optional[str] = None
    name_source: Optional[str] = None  # "model" | "rules" | "none"


class Prepared(BaseModel):
    draft: RequestDraft
    locations: list[RequestLocation] = Field(default_factory=list)
    unmatched: list[str] = Field(default_factory=list)  # place names the CRM has no place for
    contact: ContactInfo = Field(default_factory=ContactInfo)
    # {request_id, url, created_at, noted} of the same request saved before ("noted": the office's "ΖΗΤΗΣΗ <id>" mark)
    duplicate: Optional[dict] = None
    agent_id: Optional[int] = None  # from a link's agent= parameter
    agent_unknown: Optional[str] = None  # an agent= value that matches no CRM agent (or several)
    unknown_params: list[str] = Field(default_factory=list)
    warnings: list[Text] = Field(default_factory=list)


class SaveRequest(BaseModel):
    draft: RequestDraft
    locations: list[RequestLocation]
    agent_id: Optional[int] = None  # None: ΓΡΑΜΜΑΤΕΑΣ, then the agent of most matching listings
    status_id: int = REQUEST_ACTIVE
    contact_id: Optional[int] = None  # an existing contact the user kept (from ``prepare``)
    last_name: Optional[str] = None  # a new contact's name as the form shows it (the user may fix it)
    first_name: Optional[str] = None
    gender: Optional[str] = None


# -- prepare ----------------------------------------------------------------------------

def read_with_model(draft: RequestDraft) -> None:
    """The name model reads the message too, when it is downloaded and the message says more than the site's own
    sentence; only its facts that the text really states fill what the rules missed."""
    text = request_text.model_text(draft)
    fields = request_text.missing_fields(draft)
    if not text or not fields or not name_model.is_ready():
        return
    try:
        raw = name_model.complete(request_text.model_messages(text, fields), request_text.model_grammar(fields), 420)
        facts = request_text.parse_facts(raw)
        rejected = request_text.fill_from_model(draft, facts, text)
        log.info("Name model read the request: %d facts, %d not in the text, filled %s", len(facts), len(rejected),
                 draft.from_model or "nothing")
    except Exception as exc:  # noqa: BLE001
        log.warning("Name model could not read the request, using the rules only: %r", exc)


def prepare(crm: CRMClient, ledger: Ledger, draft: RequestDraft, agent: Optional[str] = None,
            unknown_params: Optional[list[str]] = None, use_model: bool = True) -> Prepared:
    if use_model:
        read_with_model(draft)
    out = Prepared(draft=draft, unknown_params=unknown_params or [])
    out.duplicate = saved_before(crm, ledger, draft)
    out.locations, out.unmatched = resolve_places(crm, draft.areas, draft.area_context, draft.area_guesses)
    out.contact = find_contact(crm, draft)
    if agent:
        out.agent_id, out.agent_unknown = match_agent(agents_by_id(crm), agent)
    if not out.locations:
        out.warnings.append(L("No area of the request was found in the CRM. Add one before saving.",
                              "Καμία περιοχή της ζήτησης δεν βρέθηκε στο CRM. Προσθέστε μία πριν την αποθήκευση."))
    if "property_types" in draft.guessed:
        out.warnings.append(L("The text names no property type: Apartment is set.",
                              "Το κείμενο δεν αναφέρει είδος ακινήτου: ορίστηκε Διαμέρισμα."))
    if not (draft.phone or draft.email):
        out.warnings.append(L("No phone or e-mail was found for the buyer.",
                              "Δεν βρέθηκε τηλέφωνο ή e-mail του ενδιαφερόμενου."))
    return out


def saved_before(crm: CRMClient, ledger: Ledger, draft: RequestDraft) -> Optional[dict]:
    """The CRM request this one already is: saved by AutoRequest (ledger), or marked by the office "ΖΗΤΗΣΗ <id>"."""
    row = ledger.find_request(draft.dedupe_key)
    if row:
        return {"request_id": row["crm_request_id"], "url": crm.request_url(row["crm_request_id"]),
                "created_at": row["created_at"], "noted": False}
    if draft.existing_request_id:
        try:
            res = crm.request_details(draft.existing_request_id).get("Res") or {}
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not read the noted request %s: %s", draft.existing_request_id, exc)
            res = {}
        if res.get("Id") == draft.existing_request_id:
            return {"request_id": draft.existing_request_id, "url": crm.request_url(draft.existing_request_id),
                    "created_at": res.get("DateCreated"), "noted": True}
    return None


def match_agent(agents: dict[int, str], value: str) -> tuple[Optional[int], Optional[str]]:
    """A link's agent=: a CRM user id, or a name / part of one ("Παπαδόπουλος", "ΠΑΝΟΣ ΠΑΠΑΔΟΠΟΥΛΟΣ")."""
    value = value.strip()
    if value.isdigit():
        return (int(value), None) if int(value) in agents else (None, value)
    words = fold(value).split()
    hits = [i for i, name in agents.items() if words and all(w in fold(name).split() for w in words)]
    if not hits:
        hits = [i for i, name in agents.items() if words and all(any(n.startswith(w) for n in fold(name).split()) for w in words)]
    return (hits[0], None) if len(hits) == 1 else (None, value)


def _name_tokens_match(name: str, place: str) -> bool:
    """"Αγια Παρασκευη" = "Αγία Παρασκευή", "Π. Ψυχικό" = "Παλαιό Ψυχικό", "Ν Σμυρνη" = "Νέα Σμύρνη"."""
    a, b = fold(name).split(), fold(place).split()
    if a == b:
        return True
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        if y in ABBREVIATIONS.get(x, ()) or (len(x) <= 3 and y.startswith(x) and len(y) > len(x)):
            continue
        return False
    return True


def _context_score(context: Optional[str], loc: dict) -> int:
    """How many words of the site's wider place ("Αθήνα - Βόρεια Προάστια") the CRM place's county shares."""
    if not context:
        return 0
    county = set(fold(loc.get("CountyDescription")).split()) | set(fold(loc.get("Description")).split())
    return len(set(fold(context).split()) & county)


def resolve_places(crm: CRMClient, names: list[str], context: Optional[str] = None,
                   guesses: Optional[list[str]] = None) -> tuple[list[RequestLocation], list[str]]:
    """Each place name → the CRM location with that city / neighbourhood name. Same-name places are told apart by
    the site's wider place, then by the county of the other places found, then Attica (the office's). Names in
    ``guesses`` (capitalised words in notes) are kept only when found."""
    found: list[tuple[str, list, bool, Optional[str]]] = []  # (name, CRM locations, a guess, its wider place)
    unmatched: list[str] = []
    for written, guess in [(n, False) for n in names] + [(g, True) for g in (guesses or [])]:
        own = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", written)  # "Χαλάνδρι (Αθήνα - Βόρεια Προάστια)"
        name, name_context = (own.group(1).strip(), own.group(2).strip()) if own else (written.strip(), context)
        if len(fold(name)) < 3:
            continue
        same, items = [], []
        # The CRM's search does not know abbreviations ("Ν. Σμύρνη"): then by the name's longest word.
        for query in dict.fromkeys([name, max(name.replace(".", " ").split(), key=len)]):
            try:
                items = crm.search_locations(query)
            except Exception as exc:  # noqa: BLE001
                log.warning("Location search failed for %s: %s", query, exc)
                items = []
            same = [i for i in items if _name_tokens_match(name, i.get("DistrictDescription") or i.get("CityDescription") or "")]
            if same:
                break
        if not same and not guess:  # a wider place by its name ("Βόρεια Προάστια")
            same = [i for i in items if not i.get("City") and fold(name) in fold(i.get("CountyDescription"))]
        if not same:
            if not guess:
                unmatched.append(written)
            continue
        found.append((name, same, guess, name_context))
    counties = [c[0].get("County") for _, c, g, _ in found if len({x.get("County") for x in c}) == 1 and not g]
    out: list[RequestLocation] = []
    for name, candidates, guess, name_context in found:
        def rank(loc: dict) -> tuple:
            return (_context_score(name_context, loc), loc.get("County") in counties, loc.get("Region") == 2,
                    loc.get("District") is None)
        loc = max(candidates, key=rank)
        if guess and counties and loc.get("County") not in counties:
            continue  # a place the message mentions outside the areas the request names ("Αθήνα" in a sentence)
        city, district = loc.get("CityDescription"), loc.get("DistrictDescription")
        label = f"{district} ({city})" if district and city else city or loc.get("CountyDescription") or name
        item = RequestLocation(name=district or city or loc.get("CountyDescription") or name, written=name, label=label, path=loc.get("Description"), region_id=loc["Region"],
                               county_id=loc["County"], city_id=loc.get("City"), district_id=loc.get("District"),
                               crm_location_id=loc.get("ID"), county=loc.get("CountyDescription"))
        if not any(_covers(o, item) for o in out):
            out = [o for o in out if not _covers(item, o)] + [item]
    return out, list(dict.fromkeys(unmatched))


def _covers(a: RequestLocation, b: RequestLocation) -> bool:
    """``a`` already includes ``b`` (the same place, or ``b`` is a neighbourhood of city ``a``)."""
    if (a.region_id, a.county_id) != (b.region_id, b.county_id):
        return False
    if a.city_id is None:
        return True
    return a.city_id == b.city_id and (a.district_id is None or a.district_id == b.district_id)


def find_contact(crm: CRMClient, draft: RequestDraft) -> ContactInfo:
    """The buyer's existing contact (by phone, then e-mail: linked, never changed), else the name a new one gets."""
    info = ContactInfo()
    for key in [k for k in (draft.phone, (draft.email or "").strip().lower()) if k]:
        try:
            found = crm.find_customers(key)
        except Exception as exc:  # noqa: BLE001
            log.warning("Contact lookup failed: %s", exc)
            found = []
        if found:
            customer = found[0]
            info.existing_id = int(customer["Customerid"])
            info.existing_name = " ".join(x for x in [customer.get("Lastname"), customer.get("Firstname")] if x) or None
            try:
                info.existing_requests = [request_summary(crm, r) for r in crm.search_requests({"CustomerID": info.existing_id})]
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not read the contact's requests: %s", exc)
            return info
    name = name_model.owner_name(Owner(name=draft.name)) if draft.name else None
    if name and (name.first or name.last != PRIVATE_OWNER):
        info.last_name, info.first_name, info.gender, info.name_source = name.last, name.first, name.gender, name.source
    else:
        info.last_name, info.name_source = PRIVATE_OWNER, "none"
    return info


def request_summary(crm: CRMClient, row: dict) -> dict:
    data = row.get("Reqdata") or {}
    return {"id": row.get("Id"), "url": crm.request_url(row.get("Id")), "summary": (row.get("ShortDescription") or "").strip(),
            "created": (row.get("DateCreated") or "")[:10] or None, "agent": row.get("Agent"),
            "status": dict(REQUEST_STATUSES).get(data.get("Statusid"))}


# -- save -------------------------------------------------------------------------------

def buyer_payload(body: SaveRequest) -> dict:
    """A NEW contact for the buyer: "ΕΠΩΝΥΜΟ ΟΝΟΜΑ" in capitals like new owners, but without the owners' "@"
    (which marks an owner not contacted yet; requests never get it, even when typed)."""
    draft = body.draft
    phone = draft.phone or None
    mobile = phone if phone and phone.startswith("69") else None
    last = caps(body.last_name or "").strip().lstrip("@").strip() or PRIVATE_OWNER
    source = "Spitogatos" if draft.source == "spitogatos" else "AutoRequest"
    code = f" (κωδ. {draft.source_code})" if draft.source_code else ""
    return {
        "Customercode": None, "Lastname": last, "Firstname": caps(body.first_name or "").strip() or None,
        "Phones": phone if phone and not mobile else None, "Mobile": mobile,
        "SalutationID": SALUTATION.get(body.gender or "", SALUTATION_NONE), "SalutationText": None,
        "SourceID": CRM_LEAD_SOURCE.get(draft.source), "Status": 1, "Address": None, "Nationalid": None, "Taxid": None,
        "Comments": f"Ζήτηση από {source}{code} — αυτόματη καταχώρηση AutoRequest {datetime.now().strftime('%d/%m/%Y')}.",
        "Isdeveloper": False, "Isbroker": False, "Company": None, "LiveAbroad": bool(phone and phone.startswith("00")),
        "LanguageID": None, "Email": draft.email or None,
    }


def request_tags(draft: RequestDraft) -> list[dict]:
    tags = []
    for field, (tag_id, label) in RANGE_TAGS.items():
        value = getattr(draft, field)
        if value is not None:
            tags.append({"ID": tag_id, "TypeID": 6, "TagValue": {"From": int(value), "To": None}, "Description": label})
    for field, (tag_id, label) in FLAG_TAGS.items():
        if getattr(draft, field):
            tags.append({"ID": tag_id, "TypeID": 4, "TagValue": True, "Description": label})
    if draft.furnished:
        tags.append({"ID": FURNISHED_TAG[0], "TypeID": 2, "TagValue": FURNISHED_TAG[2], "Description": FURNISHED_TAG[1]})
    if draft.autonomous_heating:
        tags.append({"ID": HEATING_TAG[0], "TypeID": 2, "TagValue": HEATING_TAG[2], "Description": HEATING_TAG[1]})
    return tags


def request_payload(body: SaveRequest, customer: dict, owner_id: Optional[int]) -> dict:
    """The request exactly as RequestEdit's ``saveRequest`` builds it for a new one (``IsForIns``)."""
    draft = body.draft
    types = request_text.one_category(draft.property_types) or list(request_text.DEFAULT_TYPES)
    return {
        "ID": -1, "Customer": customer,
        "CurrentPricefrom": draft.price_min, "CurrentPriceto": draft.price_max,
        "Description": draft.notes or None, "Comcus": None, "Mynotes": None,
        "PaymentTerms": None, "CashLoanCashAmount": None, "BankArrangement": None, "LoanAppplicationSentDate": None,
        "SizeBuildableFrom": None, "SizeBuildableTo": None, "PricePerBuildableSqmFrom": None, "PricePerBuildableSqmTo": None,
        "LoanComments": None, "BuyerContact": None, "OwnerID": owner_id, "AttrIDs": [],
        "Sizefrom": draft.size_min, "Sizeto": draft.size_max,
        "Superstructurefrom": None, "Superstructureto": None, "GroundFloorfrom": None, "GroundFloorto": None,
        "ListingCode": None, "sizeElasticity": None, "priceElasticity": None, "PricePerSqmfrom": None, "PricePerSqmto": None,
        "ItemCategory": CRM_CATEGORY[category_of(types)],
        "Locations": [{"Region": loc.region_id, "County": loc.county_id, "City": loc.city_id, "District": loc.district_id}
                      for loc in body.locations],
        "AllSelectedLocations": [],
        "ForceSelfOwner": False, "KeystagFilter": False, "ExclusiveOrderFilter": False, "OpenToAll": False,
        "Confidential": False, "Important": False, "InFocus": False, "PriorityDate": None,
        "U_timestamp_field_1": None, "ListingCodeDates": [], "Statusid": body.status_id,
        "Street_EL": None, "Street_EN": None, "Streetno": None, "Zipcode": None,
        "Longitude": None, "Latitude": None, "Distance": None, "Youtubeurl": None, "ItemTypeID": 0, "ListingPlaces": [],
        "ExternalPartnerID": None, "AdditionalExternalPartnerIDs": None,
        "SpecificItemTypes": [REQUEST_TYPES[t][0] for t in types],
        "ListingTypeID": CRM_LISTING_TYPE[draft.listing_type], "PriceOffer": None,
        "Tags": request_tags(draft),
    }


def _check(body: SaveRequest) -> None:
    if not body.locations:
        raise AppError("INVALID", L("Missing area", "Λείπει περιοχή"),
                       L("Add at least one area the buyer is looking in.", "Προσθέστε τουλάχιστον μία περιοχή αναζήτησης."))
    d = body.draft
    if d.price_min and d.price_max and d.price_min > d.price_max or d.size_min and d.size_max and d.size_min > d.size_max:
        raise AppError("INVALID", L("Check the ranges", "Ελέγξτε τα όρια"),
                       L("A 'from' value is larger than its 'to' value.", "Μια τιμή «από» είναι μεγαλύτερη από την «έως»."))
    # The form's own rule: an active home request needs the smallest size (else it offers Προσωρινή).
    if category_of(d.property_types or request_text.DEFAULT_TYPES) == "residential" \
            and body.status_id == REQUEST_ACTIVE and not d.size_min:
        raise AppError("INVALID", L("Missing size", "Λείπει εμβαδόν"),
                       L("An active home request needs the smallest size. Add it, or save the request as Προσωρινή.",
                         "Μια ενεργή ζήτηση κατοικίας χρειάζεται το κάτω όριο εμβαδού. Συμπληρώστε το ή αποθηκεύστε τη ζήτηση ως Προσωρινή."))


def secretary_id(crm: CRMClient, agents: Optional[dict[int, str]] = None) -> Optional[int]:
    agents = agents if agents is not None else agents_by_id(crm)
    return next((i for i, name in agents.items() if fold(name) == SECRETARY), None)


def busiest_agent(found: list[dict]) -> tuple[Optional[int], int]:
    """The agent who has the most of the matching listings (a tie goes to the one with the newest match: the list is
    newest first), and how many."""
    counts = Counter(m["agent_id"] for m in found if m.get("agent_id"))
    if not counts:
        return None, 0
    best = max(counts.values())
    agent = next(m["agent_id"] for m in found if counts.get(m.get("agent_id")) == best)
    return agent, best


def save(crm: CRMClient, ledger: Ledger, settings: Settings, body: SaveRequest) -> dict:
    _check(body)
    draft = body.draft
    before = saved_before(crm, ledger, draft)
    if before:
        return {"duplicate": True, "request_id": before["request_id"], "url": before["url"],
                "matches": matches(crm, before["request_id"])}
    agents = agents_by_id(crm)
    owner = body.agent_id or secretary_id(crm, agents) or crm.user_id
    if settings.dry_run:
        payload = request_payload(body, {"Customerid": body.contact_id or -1}, owner)
        return {"dry_run": True, "payload": payload}

    contact_id, created = body.contact_id, False
    if not contact_id:  # look again just before creating: the CRM refuses a second contact with the same phone
        again = find_contact(crm, draft)
        contact_id = again.existing_id
    if not contact_id:
        contact_id = crm.create_customer(buyer_payload(body))
        created = True
        log.info("Created buyer contact %s", contact_id)
    customer = crm.customer_record(contact_id)
    if not customer:
        raise AppError("CRM_ERROR", L("Contact not found", "Η επαφή δεν βρέθηκε"),
                       L(f"The CRM did not return contact {contact_id}.", f"Το CRM δεν επέστρεψε την επαφή {contact_id}."))
    try:
        request_id = crm.create_request(request_payload(body, customer, owner))
    except Exception:
        if created:  # nothing points to the contact we just made
            try:
                crm.delete_customer(contact_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not remove contact %s after the request failed: %s", contact_id, exc)
        raise
    log.info("Created request %s for contact %s (agent %s)", request_id, contact_id, owner)
    summary = f"{', '.join(loc.label for loc in body.locations)} · {draft.name or ''}".strip(" ·")
    ledger.add_request(source=draft.source, source_code=draft.source_code, dedupe_key=draft.dedupe_key, summary=summary,
                       crm_request_id=request_id, crm_customer_id=contact_id, customer_created=created)
    found = matches(crm, request_id)
    warnings = []
    reason = "chosen" if body.agent_id else "secretary"
    count = 0
    if not body.agent_id:  # to the agent who has the most of its matching listings
        best, count = busiest_agent(found)
        if best and best != owner:
            try:
                crm.transfer_requests([request_id], best)
                owner, reason = best, "matches"
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not move request %s to agent %s: %s", request_id, best, exc)
                warnings.append(L(f"The request stays with {agents.get(owner, owner)}: moving it to {agents.get(best, best)} failed.",
                                  f"Η ζήτηση έμεινε στον/στην {agents.get(owner, owner)}: η μεταφορά στον/στην {agents.get(best, best)} απέτυχε."))
        elif best:
            reason = "matches"
    warnings += verify(crm, request_id, contact_id, body, owner)
    return {"request_id": request_id, "url": crm.request_url(request_id), "contact_id": contact_id,
            "contact_created": created, "warnings": warnings, "matches": found,
            "agent": {"id": owner, "name": agents.get(owner), "reason": reason, "matches": count}}


def verify(crm: CRMClient, request_id: int, contact_id: int, body: SaveRequest, owner: Optional[int] = None) -> list[Text]:
    """Read the request back: the contact, agent, purpose and areas must be what was sent."""
    try:
        res = crm.request_details(request_id).get("Res") or {}
        data = res.get("Reqdata") or {}
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read request %s back: %s", request_id, exc)
        return [L("The request was saved but could not be read back.", "Η ζήτηση αποθηκεύτηκε αλλά δεν διαβάστηκε ξανά.")]
    problems = []
    if (data.get("Customer") or {}).get("Customerid") not in (contact_id, None):
        problems.append("contact")
    if data.get("ListingTypeID") != CRM_LISTING_TYPE[body.draft.listing_type]:
        problems.append("ListingTypeID")
    if len(data.get("Locations") or []) != len(body.locations):
        problems.append("Locations")
    # The agent is the record's "Ownerid" (a move does not change the saved form in "Reqdata"; the panel copies it).
    if owner and (res.get("Ownerid") or data.get("OwnerID")) not in (owner, None):
        problems.append("OwnerID")
    if problems:
        log.warning("Request %s reads back differently: %s", request_id, problems)
        return [L(f"Check the request in the CRM: {', '.join(problems)} differ from what was sent.",
                  f"Ελέγξτε τη ζήτηση στο CRM: {', '.join(problems)} διαφέρουν από ό,τι στάλθηκε.")]
    return []


def matches(crm: CRMClient, request_id: int) -> list[dict]:
    """The CRM's own matching listings for the request, newest first, ready to show."""
    try:
        rows = crm.request_matches(request_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("Matching failed for request %s: %s", request_id, exc)
        return []
    out = []
    for r in rows:
        place = r.get("ListingDistrict") or r.get("ListingCity")
        out.append({
            "id": r.get("ID"), "code": r.get("ListingCode"), "url": crm.listing_url(r.get("ListingCode") or ""),
            "type": r.get("ItemTypeDescription"), "deal": r.get("ListingTypeDescription"),
            "place": f"{place} ({r.get('ListingCity')})" if r.get("ListingDistrict") and r.get("ListingCity") else place,
            "address": r.get("ListingAddress"), "price": r.get("CurrentPrice"), "size": r.get("Size"),
            "status": STATUS_NAMES.get(r.get("Statusid")), "status_id": r.get("Statusid"),
            "photo": crm_image_url(r["ImagePath"], crm.base_url) + ".thumb" if r.get("ImagePath") else None,
            "updated": (r.get("LastModifiedDate") or r.get("CreateDate") or "")[:10] or None,
            "agent_id": r.get("OwnerID"),
        })
    out.sort(key=lambda m: m["updated"] or "", reverse=True)
    return out


# -- delete -----------------------------------------------------------------------------

def delete(crm: CRMClient, ledger: Ledger, request_id: int) -> dict:
    """Delete a request AutoRequest created, and its contact when AutoRequest created it and nothing else uses it."""
    row = ledger.request_row(request_id)
    if not row:
        raise AppError("NOT_OURS", L("Not created by AutoRequest", "Δεν δημιουργήθηκε από το AutoRequest"),
                       L("Only requests AutoRequest created can be deleted here.",
                         "Εδώ διαγράφονται μόνο ζητήσεις που δημιούργησε το AutoRequest."))
    crm.remove_request(request_id)
    ledger.mark_request_deleted(row["id"])
    contact_deleted = False
    customer_id = row.get("crm_customer_id")
    if row.get("customer_created") and customer_id and not ledger.customer_used_by_listing(customer_id):
        try:
            others = [r for r in crm.search_requests({"CustomerID": customer_id}) if r.get("Id") != request_id]
            if not others and not crm.customer_listings(customer_id):
                crm.delete_customer(customer_id)
                contact_deleted = True
        except Exception as exc:  # noqa: BLE001
            log.warning("Kept contact %s: %s", customer_id, exc)
    return {"deleted": True, "contact_deleted": contact_deleted}


def meta(crm: CRMClient, settings: Settings) -> dict:
    types = {k: {"label": v[1], "category": v[2]} for k, v in REQUEST_TYPES.items()}
    agents = agents_by_id(crm)
    return {
        "agents": [{"id": k, "name": v} for k, v in sorted(agents.items(), key=lambda kv: kv[1])],
        "secretary_id": secretary_id(crm, agents),
        "statuses": [{"id": i, "name": n} for i, n in REQUEST_STATUSES],
        "property_types": types,
        "dry_run": settings.dry_run,
        "model_ready": name_model.is_ready(),
        "today": date.today().isoformat(),
    }
