# Listing format

Both scrapers (xe.gr and spitogatos.gr) are turned into one common format, `Listing`, and the CRM
entry stage only ever reads from it. This page describes that format: every field, where its value
comes from, and how it ends up in the CRM.

```
raw scrape ──▶ processing/normalize.py ──▶ Listing ──▶ processing/enrich.py ──▶ processing/mapping.py ──▶ CRM
 (xe / spitogatos)   + processing/defaults.py              (CRM location, duplicates)   (UpdateListing payload)
```

| What | Where |
| --- | --- |
| The model | [`backend/app/models.py`](../backend/app/models.py) (`Listing`, `Owner`, `Location`, `CRMMatch`) |
| Raw → `Listing` | [`backend/app/processing/normalize.py`](../backend/app/processing/normalize.py) |
| Office rules (defaults and always-off) | [`backend/app/processing/defaults.py`](../backend/app/processing/defaults.py) |
| CRM ids and allowed dropdown values | [`backend/app/processing/vocab.py`](../backend/app/processing/vocab.py) |
| `Listing` → CRM payloads | [`backend/app/processing/mapping.py`](../backend/app/processing/mapping.py) |
| The same shape for the UI | [`frontend/src/lib/types.ts`](../frontend/src/lib/types.ts) |

A few conventions hold everywhere:

* **Missing is `null`** (`false` for flags, `[]` for lists). Nothing is guessed to fill a gap, except by the
  [office rules](#office-rules).
* **Values that go into a CRM dropdown are the CRM's own Greek text**, exactly as in the CRM form
  (`vocab.CRM_OPTIONS`, `vocab.CRM_FLOORS`). A value that does not match an option is dropped when the
  payload is built, never sent.
* **Text the user reads is bilingual**: `{"en": "...", "el": "..."}` (see `app/i18n.py`). A plain string is the
  same in both languages.
* **Names are capitals without accents** only in the CRM contact (`mapping.contact_name`). On the
  `Listing` the owner's name is stored as the site gave it.

## Fields

### Identity

| Field | Type | Notes |
| --- | --- | --- |
| `uid` | string | `"<source>:<source_id>"`, e.g. `"xe:1234567"`. Unique per ad. |
| `source` | `"xe"` \| `"spitogatos"` | |
| `source_id` | string | The site's own ad id. |
| `source_url` | string | Link to the ad. Written to the CRM (Στοιχεία Ανάθεσης → Παρατηρήσεις and the internal note), never to `ExternalUrl`. |

### Classification

| Field | Type | Notes |
| --- | --- | --- |
| `transaction` | `"sale"` \| `"rent"` | CRM `ListingTypeID` 1 / 2. |
| `category` | `"residential"` \| `"commercial"` \| `"land"` | CRM category 1 / 2 / 3. |
| `property_type` | string | One of the keys of `vocab.PROPERTY_TYPES`, e.g. `apartment`, `maisonette`, `detached_house`, `villa`, `building`. Sent as the CRM `ItemTypeID`. A site type that is not known falls back to `other_residential` / `other_commercial` / `other_land`. |
| `property_type_label` | string | Greek label of the type, e.g. `"Διαμέρισμα"`. |

### Text

| Field | Type | Notes |
| --- | --- | --- |
| `title` | string | The site's title; when empty, `summary()` is used: type, size, area, price. |
| `description` | string | Plain text. HTML is stripped (`<br>` and `</p>` become line breaks). Written to Στοιχεία Ανάθεσης → Παρατηρήσεις after the link; the CRM `Description` stays empty. |

### Numbers

| Field | Type | Notes |
| --- | --- | --- |
| `price` | int \| null | Euros. A listing without a price gets a warning. |
| `size_sqm` | float \| null | τ.μ. Zero or negative becomes `null`. **The CRM requires it**: without it the listing is `invalid` and a warning is shown. |
| `bedrooms`, `bathrooms`, `wc` | int \| null | |
| `kitchens`, `living_rooms` | int \| null | `1` is filled in for homes by the [office rules](#office-rules) when the ad does not say. |
| `floor` | string \| null | A CRM floor label (`vocab.CRM_FLOORS`): `"Υπόγειο"`, `"Ημιυπόγειο"`, `"Ισόγειο"`, `"Ημιόροφος"`, `"1ος"` … `"11ος"`, `"12+"`, `"-1ος"` and more. Not sent for land. |
| `levels` | int \| null | Number of levels of the property (maisonettes). Only set when more than 1. |
| `year_built` | int \| null | `null` when the property is under construction, or when the site gives a year after 2100. |
| `renovation_year` | int \| null | |
| `under_construction` | bool | |
| `balcony_area`, `garden_area`, `plot_area`, `storage_area` | float \| null | τ.μ. Sent as whole numbers; zero is not sent. |
| `monthly_fees` | int \| null | Monthly common expenses, euros. |

### CRM dropdown values

All are strings from the CRM's own lists (`vocab.CRM_OPTIONS`) or `null`.

| Field | CRM tag | Allowed values |
| --- | --- | --- |
| `energy_class` | 90 | `Α++`, `Α+`, `Α`, `Β`, `Β+`, `Γ`, `Δ`, `Ε`, `Ζ`, `Η`, `Εξαιρείται`, `ΠΕΑ υπό έκδοση` |
| `heating_type` | 4 | `Xωρίς θέρμανση` (starts with a **Latin X**), `Αυτόνομη`, `Κεντρική`, `Ατομικός Λέβητας` |
| `heating_medium` | 116 | `Πετρέλαιο`, `Φυσικό αέριο`, `Υγραέριο`, `Ηλεκτρικό Ρεύμα`, `Κλιματισμός`, `Σόμπα`, `Θερμοσυσσωρευτής`, `Αντλία Θερμότητας`, `Pellet`, `Υπέρυθρες`, `Fan Coil`, `Ξύλα`, `Τηλεθέρμανση`, `Γεωθερμική Ενέργεια` |
| `condition` | 11 | `Καλή`, `Πολύ Καλή`, `Εξαιρετική`, `Νεόδμητο`, `Ετοιμοπαράδοτο`, `Ημιτελές`, `Υπό Κατασκευή`, `Ανακαινισμένο`, `Πλήρως Ανακαινισμένο`, `Μερικώς Ανακαινισμένο`, `Χρήζει Ανακαίνισης` |
| `furnished` | 16 | `Μερικώς`, `Πλήρως`, `Ηλεκτρικές Συσκευές`, `Χωρίς Επίπλωση` |
| `parking` | 7 (Είδος/Θέσεις Parking) | `Ανοιχτό`, `Κλειστό`, `Πιλοτή`, and with places: `Κλειστό,1`, `Κλειστό,2`, `Κλειστό,3+`, `Ανοιχτό,1` …, `Πιλοτή,1` …, `Ανοιχτό,1+Κλειστό,1`, `Πιλοτή,1+Κλειστό,1` |
| `view` | 9 | `Απεριόριστη`, `Πανοραμική`, `Ανοιχτός Ορίζοντας`, `Θάλασσα`, `Βουνό`, `Άλσος`, `Πάρκο`, `Πλατεία`, `Πεζόδρομος`, `Ιστορικά Μνημεία`, `Ακρόπολη` |
| `orientation` | 121 | `Ανατολικός`, `Βόρειος`, `Δυτικός`, `Νότιος`, `Ανατολικοδυτικός`, `Ανατολικομεσημβρινός`, `Βορειοανατολικός`, `Βορειοδυτικός`, `Δυτικομεσημβρινός`, `Μεσημβρινός`, `Νοτιοανατολικός`, `Νοτιοδυτικός` |
| `frames` | 117 | `Ξύλινα`, `Αλουμινίου`, `Συνθετικά`, `Τζαμαρία`, `Υαλοπέτασμα`, `Ενεργειακά Θερμοδιακοπής` |
| `flooring` | 119 | `Μάρμαρο`, `Ξύλο`, `Πέτρα`, `Πλακάκι`, `Μωσαϊκό`, `Laminate`, combinations such as `Μάρμαρο & Ξύλο`, `Βιομηχανικό Δάπεδο`, `Τσιμεντοκονία`, `Μοκέτα`, `Μπετόν` |

The full, authoritative lists are in `vocab.CRM_OPTIONS`.

### Amenities: `features`

`features` is a map of amenity name → `true`. Only `true` values are kept, so an amenity that is off is
**absent** (not `false`). The names are the keys of `vocab.FEATURE_TAGS`; each is sent to the CRM as a
boolean tag (`TypeID` 4). One extra key is used by the map: `parking` (set when the ad has any parking) is not an amenity tag but adds the
`with_parking` tag (93).

The last column says whether an [office rule](#office-rules) touches it.

| Name | Greek | CRM tag | xe.gr field | spitogatos field | Office rule |
| --- | --- | --- | --- | --- | --- |
| `storage` | Αποθήκη | 1 | `storage_space` | `storage` | - |
| `solar_heater` | Ηλιακός | 2 | `solar_water_heater` | `solar_heater` | - |
| `secure_door` | Πόρτα ασφαλείας | 3 | `secure_door` | `secure_door` | on if built after 1980 |
| `balcony` | Βεράντες | 8 | `balconies` | `balcony` | on from the 1st floor up |
| `corner` | Γωνιακό | 12 | `property_orientation` (text) | `corner` | - |
| `front_facing` | Πρόσοψης | 13 | `property_orientation` (text) | - | - |
| `pool` | Πισίνα | 18 | `pool` | `pool` | - |
| `bright` | Φωτεινό | 19 | - | `bright` | always on |
| `quiet` | Ήσυχο | 20 | - | - | always on |
| `luxurious` | Πολυτελές | 22 | `styles` (text) | `luxHome` | - |
| `through` | Διαμπερές | 29 | `property_orientation` (text) | - | always on |
| `elevator` | Ασανσέρ | 30 | `has_elevator`, `elevator` | `elevator` | on if built after 1980, not for houses |
| `pets_allowed` | Κατοικίδια | 44 | `pets_allowed` | `petsAllowed` | - |
| `playroom` | Playroom | 45 | `playroom` | `playroom` | - |
| `fireplace` | Τζάκι | 49 | `fireplace`, `energy_fireplace` | `fireplace` | - |
| `price_negotiable` | Τιμή συζητήσιμη | 53 | `price_is_negotiable` | `negotiablePrice` | - |
| `penthouse` | Ρετιρέ | 55 | `apartment_type` (text) | `penthouse` | - |
| `boiler` | Boiler | 56 | - | - | - |
| `video_intercom` | Θυροτηλεόραση | 57 | `video_intercom` | - | on if built after 1980 |
| `awnings` | Τέντες | 58 | `tents` | `awning` | - |
| `garden` | Κήπος | 59 | `garden` | `garden` | - |
| `private_terrace` | Ιδιόκτητη ταράτσα | 60 | `private_terrace` | `terrace` | - |
| `thermal_facade` | Θερμοπρόσοψη | 61 | - | - | - |
| `double_glazing` | Διπλά τζάμια | 62 | `glass_type` (text) | `doubleGlass` | on if built after 1980 |
| `three_phase_power` | Τριφασικό ρεύμα | 65 | `electric_power` (text) | - | - |
| `alarm` | Συναγερμός | 66 | `alarm` | `alarm` | - |
| `air_conditioning` | Κλιματισμός | 67 | `air_conditioner` | `AC` | - |
| `structured_wiring` | Δομημένη καλωδίωση | 69 | `structured_wiring` | `structuredWiring` | - |
| `electric_shutters` | Ηλεκτρικά ρολά | 72 | - | - | - |
| `underfloor_heating` | Ενδοδαπέδια θέρμανση | 80 | `heating_info_extra_characteristics` (text) | `heatingUnderFloor` | - |
| `bbq` | Barbeque | 81 | `barbecue` | `builtInBBQ` | - |
| `jacuzzi` | Jacuzzi | 82 | `jacuzzi` | - | - |
| `satellite` | Δορυφορική | 87 | `satellite_antenna` | `satelite` | - |
| `internet` | Internet | 94 | - | `internet` | - |
| `insect_screens` | Σίτες | 101 | `insect_screens` | `pestNet` | - |
| `security_cameras` | Κάμερες | 102 | `security_cameras` | - | - |
| `semi_outdoor` | Ημιυπαίθριοι | 103 | `semi_open_space` | - | - |
| `investment` | Επενδυτικό | 104 | `suitable_for` (text) | `investment` | - |
| `night_power` | Νυχτερινό ρεύμα | 105 | `electric_power` (text) | `nightPower` | always on |
| `internal_stairs` | Εσωτερική σκάλα | 106 | `internal_staircase` | `internal_stairs` | - |
| `painted` | Βαμμένο | 107 | `painted` | `painted` | - |
| `false_ceiling` | Ψευδοροφή | 108 | `false_ceiling` | `furred_ceiling` | - |
| `commercial_use` | Για επαγγελματική στέγη | 109 | `suitable_for` (text) | `forCommercialUse` | - |
| `no_agent_fee` | Χωρίς μεσιτική αμοιβή | 115 | - | `noAgentFee` | **always off** |
| `ev_charger` | Φορτιστής Αυτοκινήτου | 181 | - | `electricCarChargingFacilities` | - |

"(text)" means the xe.gr value is a text field that is searched for a word (for example `electric_power`
containing "νυχτερινό"), not a yes/no flag. `-` in a site column means that site does not give the amenity.
Amenities with `-` in both site columns (`boiler`, `thermal_facade`, `electric_shutters`) are never read
from an ad.

### Media

| Field | Type | Notes |
| --- | --- | --- |
| `images` | string[] | Full-size photo URLs, de-duplicated, in the site's order. Placeholders are skipped. The CRM gets up to *N* (the *Photos per listing* setting, 20 by default); a picture that is already on the listing (same perceptual hash, `processing/photos.py`) is not uploaded again. |
| `other_urls` | string[] | The same property's ads on the other site, merged into this one (`enrich.merge_into`): their links go into the remarks after `source_url`, their extra details fill this ad's gaps and their photos are added. |
| `other_dates` | {url: `YYYY-MM-DD`} | The creation day of each ad in `other_urls` (`enrich.merge_into`): written as `DD/MM/YYYY` above its link in the remarks. |

### Owner: `owner`

| Field | Type | Notes |
| --- | --- | --- |
| `name` | string \| null | First and last name together, as the site gave them. |
| `first_name`, `last_name` | string \| null | |
| `phone` | string \| null | Digits only. Greek numbers have no `+30` / `0030`; foreign numbers keep `00<country code>`. |
| `email` | string \| null | Lower case. |
| `crm_first_name`, `crm_last_name` | string \| null | The name a new CRM contact gets, in Greek capitals without accents (`"ΓΕΩΡΓΙΟΣ"`, `"ΙΩΑΝΝΟΥ"`). `crm_last_name` is `"ΙΔΙΩΤΗΣ"` when the surname is missing or abbreviated. Set in the matching step by `name_model.owner_name`. |
| `gender` | `"male"` \| `"female"` \| null | Sets the contact's Προσφώνηση (`SalutationID`): male → Κύριε (0), female → Κυρία (1), null → Άνευ (2). |

xe.gr only gives a **phone** (no name, no e-mail). spitogatos.gr gives the `enquirer`'s name, phone and
e-mail. A listing without a phone gets a warning.

Owners often type their name in Greeklish. When the **name model** has been downloaded (Settings → Owner
names), a small local language model writes it in Greek: `"georgios ioannou"` →
`{"name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}`, `"maria kon"` →
`{"name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}`. A grammar (`processing/names.py`) only lets
it write Greek spellings of the letters it was given; common first names (`processing/greek_first_names.py`)
are written as listed and give the gender; surnames of 3 letters or fewer, initials and abbreviations
("Κ.", "Mich.") become ΙΔΙΩΤΗΣ. A person who is **not Greek** keeps the name in Latin capitals without
accents: `"john adams"` → `{"name": "JOHN", "lastname": "ADAMS", "gender": "male"}`. The model says whether
the person is Greek, except when the words settle it (`names.forced_origin`): a word no Greek name can be
(ends in a consonant other than -s/-n/-r, consonant + s, -e, -ova, -escu, -ski…: "adams", "Smith",
"Ivanova") → not Greek; Greek letters, a Greek surname ending (-ou, -opoulos, -idis, -akis…) or a listed
Greek first name with no surname → Greek. Without the model, names are only capitalised (Greeklish stays
Latin) and the gender comes from the first-name list.

The CRM contact is built from this (`mapping.contact_name`): `Lastname="ΠΑΠΑΔΟΠΟΥΛΟΣ", Firstname="ΓΙΑΝΝΗΣ"` (no leading "@");
no surname → `"ΙΔΙΩΤΗΣ"` plus the first name; no name at all (all xe.gr owners) → `"ΙΔΙΩΤΗΣ"` and Άνευ. An
existing contact with the same phone is linked, never modified.

### Location: `location`

| Field | Type | Notes |
| --- | --- | --- |
| `area` | string \| null | Municipality / city as shown on the site, e.g. `"Χαλάνδρι"`. |
| `subarea` | string \| null | Neighbourhood, e.g. `"Άνω Πάτημα"`. |
| `address` | string \| null | The full address text, if published. |
| `street`, `street_no`, `zipcode` | string \| null | Parsed from `address`. Zip code is five digits without a space. |
| `lat`, `lng` | float \| null | The ad's point. |
| `exact` | bool | `true` only when the site gives an exact address. Then the point is stored as the exact map point (`Latitudereal` / `Longitudereal`). |
| `context` | string \| null | The wider places the site puts the ad in, e.g. `"Αθήνα - Κέντρο, Αττική"` (xe.gr: `addressRegion` + the formatted address; spitogatos.gr: the names of its location levels). Only used to tell apart places with the same name in the CRM (Αμπελόκηποι Αθήνας / Θεσσαλονίκης, `processing/places.py`). |

The CRM never gets the point as the public one. The public map shows a 200 m circle whose centre is the
point moved 181–199 m in a random direction (`mapping.public_circle_center`).

### Dates

| Field | Type | Notes |
| --- | --- | --- |
| `created_at` | `YYYY-MM-DD` \| null | The day the ad was first created on the site. Written to the CRM remarks as `DD/MM/YYYY`. |
| `published_at` | string \| null | The site's publication timestamp as given. Only used in the internal note. |
| `updated_at` | string \| null | Last modification (spitogatos.gr only). |

### Pipeline state

These are set while the listing moves through the pipeline, not by the scrapers.

| Field | Type | Notes |
| --- | --- | --- |
| `status` | see below | |
| `status_reason` | bilingual text | Why the listing has this status (empty for `found`). |
| `warnings` | bilingual text[] | Problems found while reading the ad: no size, no price, no photos, no owner phone. A missing size also makes the listing `invalid`. |
| `older_ad` | bool | The ad was created before the searched period but changed within it (searches with *Include older ads that changed*). Such an ad is kept only when it updates a CRM listing of the same property; otherwise it is not shown. |
| `selected` | bool | Whether it will be added when the user presses *Add to CRM*. Ready listings start `true`; duplicates and invalid ones are set to `false`. |
| `crm` | object | Where the listing will go / went in the CRM, see below. |

`status`:

| Value | Meaning |
| --- | --- |
| `found` | Read and ready to add. |
| `duplicate` | Already in the CRM with nothing new (see "Updates" below), or the same property as another site's ad that has more details (merged into it). |
| `invalid` | Cannot be added: the area has no CRM location, or the size is missing. |
| `submitting` | Being created right now. |
| `submitted` | Created in the CRM. `crm.listing_code` is set. |
| `updated` | The same property was already in the CRM: that listing was updated (`crm.listing_code` is it). |
| `failed` | The CRM refused it or the upload failed. `status_reason` says why. |
| `skipped` | Prepared but not sent (dry run). |

`crm` (`CRMMatch`):

| Field | Notes |
| --- | --- |
| `location_id`, `location_label`, `region_id`, `county_id`, `city_id`, `district_id` | The matched CRM location. |
| `existing_customer_id`, `existing_customer_name` | The owner contact that already exists (found by phone), if any. It is linked, not changed. |
| `new_contact_name` | The name a new contact will get, e.g. `"ΙΔΙΩΤΗΣ ΓΙΑΝΝΗΣ"`. |
| `existing_listing_id`, `existing_listing_code` | The same property is already in the CRM with something new in this ad: adding it updates that listing instead of creating one. |
| `listing_id`, `listing_code`, `url` | The created CRM listing. |
| `customer_id`, `customer_created` | The contact used and whether the app created it. |
| `photos_uploaded` | How many photos were uploaded. |

### Original data: `raw`

`raw` is the scraped data as it came from the site (`summary`, `detail`, and for xe.gr also `ld` and `contact`).
It is only shown in developer mode. The office rules also leave a note here:

| Key | Content |
| --- | --- |
| `office_defaults` | What the office rules added, e.g. `["kitchens=1", "living_rooms=1", "bright", ...]`. |
| `office_forced_off` | What the always-off rule removed, e.g. `["no_agent_fee"]`. Only present when something was removed. |

## Office rules

Applied by `apply_office_defaults()` at the end of `normalize()`, so every listing has them before it is
shown. See [`defaults.py`](../backend/app/processing/defaults.py).

**Defaults.** For homes only (residential, and not a whole `building` or `apartment_complex`). They fill what
the ad leaves empty, and the ad's own value always wins.

| Rule | Result |
| --- | --- |
| Always | 1 kitchen, 1 living room; `bright`, `quiet`, `through`, `night_power` |
| Built after 1980 | `double_glazing`, `video_intercom`, `secure_door`; `elevator` too, except for `detached_house`, `semi_detached`, `villa` |
| 1st floor or higher | `balcony` |
| Frames not given: built 1990–2015 | `frames = "Αλουμινίου"` |
| Frames not given: built after 2015 | `frames = "Ενεργειακά Θερμοδιακοπής"` |

**Always off.** The amenities in `defaults.NEVER` are removed from **every** listing (homes, commercial and
land), whatever the ad says and whatever the defaults above would add. This runs last, so nothing can bring them
back. Today the list is:

| Name | Greek | Why |
| --- | --- | --- |
| `no_agent_fee` | Χωρίς μεσιτική αμοιβή | spitogatos.gr owners tick it; the office never does. |

To add another one, add its name (a key of `vocab.FEATURE_TAGS`) to `NEVER` and to this table.

## How a `Listing` becomes a CRM listing

`mapping.listing_payload()` builds the `AdminSvc::UpdateListing` payload (`ID: -1`, a new listing, status
**Ιδιωτικό-Εμπιστευτικό**). Most attributes are CRM "tags": `{"ID": <tag id>, "TypeID": <type>, "TagValue": <value>}`.

| `Listing` | CRM |
| --- | --- |
| `bedrooms`, `bathrooms`, `wc`, `kitchens`, `living_rooms`, `year_built`, `renovation_year`, `levels`, `balcony_area`, `garden_area`, `plot_area`, `storage_area`, `monthly_fees` | Integer tags (`TypeID` 1), rounded; zero or empty is not sent |
| `energy_class`, `heating_type`, `heating_medium`, `condition`, `furnished`, `parking`, `view`, `orientation`, `frames`, `flooring` | Fixed-list text tags (`TypeID` 2); only values that match the CRM list are sent |
| `floor` | Text tag 5 (with the empty `ExtraData` the form adds); not for land |
| `features` | Boolean tags (`TypeID` 4), one per `true` name |
| `category == "residential"` | Always adds Ζώνη = `"Οικιστική"`, as the form does |
| `price`, `size_sqm` | `CurrentPrice`, `Size` (`Description` is left empty) |
| `property_type`, `transaction` | `ItemTypeID`, `ListingTypeID` |
| `crm.*_id` | `RegionID`, `CountyID`, `CityID`, `DistrictID` |
| `location` | `Street_EL`, `Streetno`, `Zipcode`, the exact point (only if `exact`) and the public 200 m circle |
| `created_at` + `source_url` + `other_urls` + `other_dates` + `description` + `location` | `EntrustCust.Comments`: each ad's `DD/MM/YYYY` above its bare URL (this ad, then the other site's ads), then the description (the longer of the merged ads'; line breaks as double spaces; omitted when the ad has none). An update puts the new ad's date and link **on top** of the existing remarks (`update.plan_update`) |
| `location.lat`, `location.lng` | `EntrustCust.Instructions` (Στοιχεία Ανάθεσης → Οδηγίες): `lat, lng` (`mapping.map_point`) |
| `owner` | A new contact, or the existing one found by phone (then by e-mail), linked through `EntrustCust` |
| `images` | Uploaded one by one after the listing exists |
| `source_url`, `owner`, `location.address`, `published_at` | The internal note on the listing's history |

### Updates: the same property again

"The same property" ignores the price: same sale/rent, same `property_type`, size within 3 m², the same
floor when both give one and the same area (`enrich.same_property` between two ads, `enrich.same_as_crm`
against a CRM listing). Studio/apartment and similar types count as one family; size within max(3 m², 4%);
two points more than 800 m apart are never the same. A CRM listing of the same property is found through the
ledger (the same ad added before), the owner's contact (any listing, also one entered by hand), or the CRM's
own listing search in the same city (`EstateSvc::SearchRequest`, then the same phone or map points close
together). The same applies to manual uploads. `processing/update.py` then plans the
update: the new `CurrentPrice`, fields still empty in the CRM (street, number, postcode, map points), tags the
listing does not have (from the ad itself, never from `raw.office_defaults`), the new links appended to
`EntrustCust.Comments`, the map point in `EntrustCust.Instructions` when that is empty (only alongside another
change), and photos it does not have yet. Nothing the CRM already has is overwritten; status,
owner, title and description stay. The payload is the CRM form's own payload rebuilt from its `ListingDetailsFull` record
(`update.form_payload`: the record's read keys such as `StreetGR`, `Itemtypeid` mapped to the form's
`Street_EL`, `ItemTypeID`; the agents from `GetListingAgentInfo`) with only those keys changed, the listing is read back, and anything else that changed stops further updates in the run. A
history note says what changed. With nothing new the ad is `duplicate`.

Hard rules that the format relies on (see `CLAUDE.md`): the app creates records and updates listings only as
described above, never calls a portal-sync method, and leaves `ExternalUrl` empty.

## Example

An anonymised spitogatos.gr listing after normalising, enrichment and the office rules (`raw` shortened):

```json
{
  "uid": "spitogatos:100000001",
  "source": "spitogatos",
  "source_id": "100000001",
  "source_url": "https://www.spitogatos.gr/aggelia/11100000001",
  "transaction": "sale",
  "category": "residential",
  "property_type": "apartment",
  "property_type_label": "Διαμέρισμα",
  "title": "Διαμέρισμα, 78 τ.μ., Χαλάνδρι, 245.000 €",
  "description": "Φωτεινό διαμέρισμα στο Χαλάνδρι, ανακαινισμένο.",
  "price": 245000,
  "size_sqm": 78.0,
  "bedrooms": 2,
  "bathrooms": 1,
  "wc": null,
  "kitchens": 1,
  "living_rooms": 1,
  "floor": "2ος",
  "levels": null,
  "year_built": 1992,
  "renovation_year": 2021,
  "under_construction": false,
  "energy_class": "Β+",
  "heating_type": "Αυτόνομη",
  "heating_medium": "Φυσικό αέριο",
  "condition": "Ανακαινισμένο",
  "furnished": null,
  "parking": "Κλειστό,1",
  "view": null,
  "orientation": "Νότιος",
  "frames": "Αλουμινίου",
  "flooring": null,
  "balcony_area": 8.0,
  "garden_area": null,
  "plot_area": null,
  "storage_area": null,
  "monthly_fees": 60,
  "features": {
    "balcony": true,
    "bright": true,
    "double_glazing": true,
    "elevator": true,
    "night_power": true,
    "parking": true,
    "quiet": true,
    "secure_door": true,
    "through": true,
    "video_intercom": true
  },
  "images": [
    "https://m1.spitogatos.gr/100000001_1600x1200.jpg"
  ],
  "owner": {
    "name": "ΓΙΑΝΝΗΣ ΠΑΠΑΔΟΠΟΥΛΟΣ",
    "first_name": "ΓΙΑΝΝΗΣ",
    "last_name": "ΠΑΠΑΔΟΠΟΥΛΟΣ",
    "phone": "6900000000",
    "email": "owner@example.com",
    "crm_first_name": "ΓΙΑΝΝΗΣ",
    "crm_last_name": "ΠΑΠΑΔΟΠΟΥΛΟΣ",
    "gender": "male"
  },
  "location": {
    "area": "Χαλάνδρι",
    "subarea": "Άνω Πάτημα",
    "address": "Οδός Δείγμα, 152 32 Χαλάνδρι",
    "street": "Οδός Δείγμα",
    "street_no": null,
    "zipcode": "15232",
    "lat": 38.0,
    "lng": 23.8,
    "exact": false
  },
  "created_at": "2026-10-09",
  "published_at": "2026-10-09T14:34:17Z",
  "updated_at": "2026-10-09T14:34:17Z",
  "status": "found",
  "status_reason": "",
  "warnings": [],
  "selected": true,
  "crm": {
    "location_id": 1,
    "location_label": "Χαλάνδρι",
    "existing_customer_id": null,
    "new_contact_name": "ΠΑΠΑΔΟΠΟΥΛΟΣ ΓΙΑΝΝΗΣ",
    "listing_id": null,
    "listing_code": null,
    "customer_created": false,
    "photos_uploaded": 0
  },
  "raw": {
    "summary": { "...": "..." },
    "detail": { "...": "..." },
    "office_defaults": ["kitchens=1", "living_rooms=1", "bright", "quiet", "through", "night_power", "double_glazing", "video_intercom", "secure_door", "elevator", "balcony", "frames=Αλουμινίου"],
    "office_forced_off": ["no_agent_fee"]
  }
}
```

Here the ad also ticked `noAgentFee`; the always-off rule removed it, which is why it is missing from
`features` and listed in `raw.office_forced_off`.
