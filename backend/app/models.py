"""Data models shared by every stage of the pipeline.

``Listing`` is the "common listing language": both scrapers are normalised into it and
the CRM entry stage only ever reads from it. Values that end up in CRM dropdowns use
the CRM's own Greek vocabulary (see ``processing/vocab.py``).
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from .i18n import Text

Source = Literal["xe", "spitogatos"]
Transaction = Literal["sale", "rent"]
Category = Literal["residential", "commercial", "land"]

SOURCE_LABELS = {"xe": "xe.gr", "spitogatos": "spitogatos.gr"}


class Area(BaseModel):
    """A search area. Comes from the CRM location list so it maps 1:1 to the CRM."""

    label: str  # e.g. "Χαλάνδρι" or "Άνω Χαλάνδρι (Χαλάνδρι)"
    name: str  # the most specific place name, e.g. "Άνω Χαλάνδρι"
    city: Optional[str] = None  # city / municipality name, e.g. "Χαλάνδρι"
    # The CRM county ("Αττική - Αθήνα Κέντρο"): tells apart places with the same name in different
    # parts of Greece (Αμπελόκηποι in Athens and in Thessaloniki).
    county: Optional[str] = None
    crm_location_id: Optional[int] = None
    region_id: Optional[int] = None
    county_id: Optional[int] = None
    city_id: Optional[int] = None
    district_id: Optional[int] = None


class SearchCriteria(BaseModel):
    transaction: Transaction = "sale"
    category: Category = "residential"
    property_types: list[str] = Field(default_factory=list)  # normalised types, empty = all
    areas: list[Area] = Field(default_factory=list)
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    size_min: Optional[int] = None
    size_max: Optional[int] = None
    bedrooms_min: Optional[int] = None
    bedrooms_max: Optional[int] = None
    bathrooms_min: Optional[int] = None
    year_min: Optional[int] = None
    # Floor range: -1 = basement, 0 = ground floor, 1… = floor number; 12 = "12th and above".
    floor_min: Optional[int] = Field(default=None, ge=-1, le=12)
    floor_max: Optional[int] = Field(default=None, ge=-1, le=12)
    # Only ads created on the site in the last N days.
    posted_within_days: Optional[int] = Field(default=None, ge=1, le=365)
    # With an "ad posted" period: also read older ads that changed in it (new price, details, re-posted),
    # to update the CRM listings of their properties. Older ads that are not in the CRM are left out.
    include_changed: bool = True
    sources: list[Source] = Field(default_factory=lambda: ["xe", "spitogatos"])
    # Stop collecting once this many private listings were found per site (keeps runs short).
    max_results: int = Field(default=100, ge=1, le=500)
    # Safety limit on result pages scanned per site and area. Private ads are usually only
    # 2-5% of all ads and sites list agencies first, so a full scan is often needed.
    max_pages: int = Field(default=200, ge=1, le=400)


class Owner(BaseModel):
    name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None  # digits only, Greek numbers without the +30 prefix
    email: Optional[str] = None
    # The name a NEW CRM contact gets, in Greek capitals (set before entry by name_model.owner_name)
    crm_first_name: Optional[str] = None
    crm_last_name: Optional[str] = None  # "ΙΔΙΩΤΗΣ" when the ad has no usable surname
    gender: Optional[Literal["male", "female"]] = None  # → Προσφώνηση Κύριε / Κυρία; None → Άνευ


class Location(BaseModel):
    area: Optional[str] = None  # municipality / city as shown on the site
    subarea: Optional[str] = None  # neighbourhood
    address: Optional[str] = None  # full address text if published
    street: Optional[str] = None
    street_no: Optional[str] = None
    zipcode: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    exact: bool = False
    # The wider places the site puts the ad in ("Αττική, Αθήνα - Κέντρο"): which of several CRM places with
    # the same name the ad is in (see ``places.context_score``).
    context: Optional[str] = None


class CRMMatch(BaseModel):
    """Where the listing will go / went in the CRM."""

    location_id: Optional[int] = None
    location_label: Optional[str] = None
    region_id: Optional[int] = None
    county_id: Optional[int] = None
    city_id: Optional[int] = None
    district_id: Optional[int] = None
    existing_customer_id: Optional[int] = None
    existing_customer_name: Optional[str] = None
    # The same property is already in the CRM: adding this ad updates that listing instead of creating one.
    existing_listing_id: Optional[int] = None
    existing_listing_code: Optional[str] = None
    new_contact_name: Optional[str] = None  # name the owner contact will get if created, e.g. "@ΙΔΙΩΤΗΣ ΓΙΑΝΝΗΣ"
    listing_id: Optional[int] = None
    listing_code: Optional[str] = None
    customer_id: Optional[int] = None
    customer_created: bool = False
    photos_uploaded: int = 0
    url: Optional[str] = None


ListingStatus = Literal["found", "duplicate", "invalid", "submitting", "submitted", "updated", "failed", "skipped"]


class Listing(BaseModel):
    uid: str  # "<source>:<source_id>"
    source: Source
    source_id: str
    source_url: str

    transaction: Transaction = "sale"
    category: Category = "residential"
    property_type: str = "apartment"  # normalised, see vocab.PROPERTY_TYPES
    property_type_label: str = "Διαμέρισμα"

    title: str = ""
    description: str = ""

    price: Optional[int] = None
    size_sqm: Optional[float] = None
    bedrooms: Optional[int] = None
    bathrooms: Optional[int] = None
    wc: Optional[int] = None
    kitchens: Optional[int] = None
    living_rooms: Optional[int] = None
    floor: Optional[str] = None  # CRM floor label, e.g. "1ος", "Ισόγειο"
    levels: Optional[int] = None
    year_built: Optional[int] = None
    renovation_year: Optional[int] = None
    under_construction: bool = False

    energy_class: Optional[str] = None  # CRM label, e.g. "Β+"
    heating_type: Optional[str] = None  # CRM label, e.g. "Αυτόνομη"
    heating_medium: Optional[str] = None  # CRM label, e.g. "Φυσικό αέριο"
    condition: Optional[str] = None  # CRM ConstructionStatus label
    furnished: Optional[str] = None  # CRM label
    parking: Optional[str] = None  # CRM label, e.g. "Πιλοτή,1"
    view: Optional[str] = None  # CRM label
    orientation: Optional[str] = None  # CRM label
    frames: Optional[str] = None  # CRM label, e.g. "Αλουμινίου"
    flooring: Optional[str] = None  # CRM label, e.g. "Μάρμαρο & Ξύλο"

    balcony_area: Optional[float] = None
    garden_area: Optional[float] = None
    plot_area: Optional[float] = None
    storage_area: Optional[float] = None
    monthly_fees: Optional[int] = None

    # Boolean amenities keyed by vocab.FEATURE_TAGS names.
    features: dict[str, bool] = Field(default_factory=dict)

    images: list[str] = Field(default_factory=list)
    # The same property's ads on the other site, merged into this one (their links go into the remarks).
    other_urls: list[str] = Field(default_factory=list)
    # The creation day (YYYY-MM-DD) of each of those ads, by link: written above its link in the remarks.
    other_dates: dict[str, str] = Field(default_factory=dict)
    owner: Owner = Field(default_factory=Owner)
    location: Location = Field(default_factory=Location)

    created_at: Optional[str] = None  # ISO date (YYYY-MM-DD) the ad was first created on the site
    # Created before the search's "ad posted" period but changed (price, details, re-published) inside
    # it: kept only when it is the property of a CRM listing, which it then updates.
    older_ad: bool = False
    published_at: Optional[str] = None
    updated_at: Optional[str] = None

    status: ListingStatus = "found"
    status_reason: Text = ""  # bilingual, see i18n.L
    warnings: list[Text] = Field(default_factory=list)
    selected: bool = True
    crm: CRMMatch = Field(default_factory=CRMMatch)

    # Original scraped data, only shown in developer mode.
    raw: dict = Field(default_factory=dict)

    def summary(self) -> str:
        parts = [self.property_type_label]
        if self.size_sqm:
            parts.append(f"{self.size_sqm:g} τ.μ.")
        if self.location.area:
            parts.append(self.location.area)
        if self.price:
            parts.append(f"{self.price:,} €".replace(",", "."))
        return ", ".join(parts)
