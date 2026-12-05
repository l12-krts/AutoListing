# CLAUDE.md

Guidance for Claude (and other AI assistants) working in this repository.

## What this is

AutoListing is a desktop app for a Greek real estate office (React Real Estate, Χαλάνδρι). It finds
**private-owner** property ads on xe.gr and spitogatos.gr and creates them in the office's CRM
(reactestate.gr, a FORTE Systems "estatesrv" admin panel) as **Ιδιωτικό-Εμπιστευτικό** listings.

Pipeline: **Scraping → Processing → Entry**, orchestrated by `backend/app/pipeline.py`.

**Manual upload** (header nav "Add by link" → `ManualUpload.tsx`, `POST /api/manual`, `pipeline.run_manual`): the user
pastes xe.gr / spitogatos.gr ad links (`processing/links.py` parses them; `POST /api/manual/links` previews)
and each ad is read and added straight away (job `kind: "manual"`). No search, no private filter and no
review, but the same matching as a search (`pipeline._match_listing(check_area=False)`): an ad of a property
the CRM already has updates that listing, and the same property pasted from both sites becomes one listing
with both links (`mark_cross_site_duplicates`). The CRM location, office defaults and the owner contact
apply as in a search. A link that cannot be read becomes a failed placeholder `Listing` (empty
`property_type_label`, see `isUnreadAd`).

**`autolisting:` links** (for a browser extension's "Add with AutoListing" button): opening
`autolisting:<xe.gr or spitogatos.gr ad URL>` (also `autolisting://…`, URL-encoded, or `autolisting://open?url=…`)
starts a manual upload of that ad straight away. `electron/main.cjs` registers the scheme (package.json `protocols`
for the installers, `setAsDefaultProtocolClient` at start on Windows/macOS, a `~/.local/share/applications`
`.desktop` file + `xdg-mime` for the AppImage; never from a repo checkout), keeps one app instance
(`requestSingleInstanceLock`: a second launch hands its link over and quits; macOS `open-url`), accepts only
xe.gr / spitogatos.gr addresses (`adLinkFrom`; any page can open such a link) and sends them to the window
(`open-links` IPC, queued until the page says `links-ready`). `App.tsx` starts them like pasted links; links that
arrive during a run wait for it; without a CRM login they wait in the "Add by link" box.

**AutoRequest** (click the logo: the app switches between AutoListing, light blue, and AutoRequest, orange; `data-app` on
`<html>` sets krts.ui's `--krts-primary*` tokens in `index.css`): a buyer's request (Ζήτηση) into the CRM, then the
CRM's own matching listings. `AutoRequest.tsx`, `/api/autorequest/*`, `app/autorequest.py`, `processing/request_text.py`.
* A paste can hold several requests (`split_requests`); they are gone through one at a time ("2 of 11", Skip / Next;
  the next one is prepared while the user checks this one). `/api/autorequest/parse` returns the drafts (rules only),
  `/prepare` does the CRM and the name model for one. Text is read by rules (`parse_text`) in three forms:
  * the "LIVE at Spitogatos" e-mail: code, date, contact line, the "ψάχνει ακίνητο" line (its price = the most they pay,
    its size = the least), then the message, which wins (105-140 τμ, 3 δωμάτια, the areas it lists, χρονολογίας από 2010);
  * the Spitogatos requests list (entries "ΟΝΟΜΑ  25 Νοε 2026  +30…  e-mail  Μήνυμα …  Στοιχεία ακινήτου  Διαθέσιμο προς:
    …  Κατηγορία ακινήτου: Κατοικία, Διαμέρισμα …  Περιοχές ενδιαφέροντος  Χαλάνδρι (Αθήνα - Βόρεια Προάστια) …"; each
    area keeps its own wider place). The office's "ΖΗΤΗΣΗ <CRM request id>" line above an entry = already in the CRM
    (shown, not saved again); "$$" is left out. The site's generated message ("Αναζητώ κατοικία προς ενοικίαση στις
    περιοχές …") adds nothing; a written one wins as above, its places only as guesses inside the listed areas' counties;
  * free call notes: the same rules over the whole text, with capitalised words as place guesses kept only when the CRM
    has that place.
* Types: `request_text.REQUEST_TYPES` = the listing types + the request-only ones (Γκαρσονιέρα 4, Επαγγελματικός Χώρος
  34, Διαμέρισμα επαγγ. 35, Ιατρείο 32…, `EstateSvc::LookupData&id=0`). A specific type beats a category word; a bare
  category is the office's usual set (`GENERIC_TYPES`: Κατοικία → 1, 3, 5, 6, 7; Επαγγ. Στέγη → 22, 34, 35). "Αποθήκη" is
  a warehouse when it is what they look for, a storage room (extra) next to a home.
* The name model (when downloaded) reads only a message that says more than the site's sentence, and only for the fields
  the rules left empty (`missing_fields`). A 1.5B model invents numbers when given room (a phone as a price, the size as a
  price), so it answers a list of facts `{field, quote, value}` (`model_grammar`), and a fact counts only when its quote
  is in the text and says it (`check_fact`: the number is in the quote, on the right side of "έως"/"από", with its own
  word — υπνοδωμάτια, μπάνια, όροφος, τ.μ.; a place is capitalised words of the text). ~5–60 s on 2 threads.
* Places are matched to `SearchLocation` (abbreviations "Ν. Σμύρνη"; same-name places told apart by the site's
  "(Αθήνα - Βόρεια Προάστια)", then the other places' county, then Attica).
* The contact follows the owner rules (phone, then e-mail, linked unchanged; else "ΕΠΩΝΥΜΟ ΟΝΟΜΑ" in Greek capitals
  **without** the owners' "@", gender → Προσφώνηση, lead source Spitogatos).
* The agent: "Automatic" (default) saves the request for ΓΡΑΜΜΑΤΕΑΣ (`SECRETARY`, by name in `GetAgents`), then moves it
  (`transferRequestOwnership`) to the agent who has the most of its matching listings (tie: the newest match's agent; no
  matches: stays with ΓΡΑΜΜΑΤΕΑΣ). The user can pick an agent instead.
* `autorequest:details?<fields>` / `autorequest:freeform?text=<text>` links (`docs/AUTOREQUEST_LINKS.md`; Electron
  `requestLinkFrom`, `open-requests` IPC, the same registration and single instance as `autolisting:`) save straight
  away when nothing is missing (an area, the size an active home request needs); otherwise the form waits.
* The same site request is not saved twice (ledger `requests.dedupe_key`: the code, or phone + date for the list).

**Bulk editor** (header nav "Bulk changes" → `BulkEditor.tsx` + `components/bulk/`, `/api/bulk/*`, `app/bulk.py`):
finds CRM listings with the panel grid's own search (`EstateSvc::SearchRequest`), downloads them as .xlsx with
chosen columns (openpyxl), and changes many at once: price, status, responsible agent, service agent, street
find & replace, contact names, delete, and **field edits** (`kind: "fields"`: rows of field → action → value
over any editable field of `processing/crm_fields.py`, saved in one form save per listing). Columns and fields
come from `GET /api/bulk/meta` (`fields` catalog + `groups`); the column picker (`bulk/ColumnPicker.tsx`) and
the field editor (`bulk/FieldEditor.tsx`) search it in both languages. Search rows carry only the columns the
grid rows have; the table asks `POST /api/bulk/values` for the visible page's other columns (ListingDetailsFull,
read 6 at a time, cached until the next search) and polls `GET /api/bulk/reading` for the progress, shown on the
table and on the export / preview buttons. The preview lists each field's before → after (long texts cut where
they differ, `bulk.clip_pair`). **Full export** (`FullExportDialog.tsx`, `/api/bulk/full-export*`, `app/full_export.py`,
read-only): every catalog field, the CRM's own records, owner contact (`CustomerDetails`), agents, notes and the photos
(the compressed copies the CRM serves, never the uploaded originals), into one `.alx` file = a zip encrypted with AES-256 (pyzipper, WinZip AE-2, opens in 7-Zip) with a
password the user types (not saved); `manifest.json` + `listings/<code>/listing.json` + `photos/NN.jpg`. Runs in the
background (6 listings at a time), can be stopped; only the latest file is kept in `~/.autolisting/exports/`. Saved
straight to disk: in Electron the `save-download` IPC (`electron/main.cjs`) shows the Save dialog and streams the file from
the backend; in a browser it is a plain download (never a Blob).
`BulkService.record` lets an empty ListingDetailsFull value keep the grid row's (it has `ListingAddress`,
`ListingRegion`, `CustName`… empty, which blanked those columns in the .xlsx once a detail column was chosen); the
preview uses the record as it is (`fill=False`). See the hard rules below for how it may touch records.

```
backend/app/
  browser.py        undetected-chromedriver session (hidden window, in-page fetch, crash restart)
  scrapers/         xe.py, spitogatos.py — return PRIVATE listings only (raw dicts)
  bulk.py           bulk editor: CRM listing search, .xlsx export, preview + confirmed bulk changes
  full_export.py    bulk editor's full export: every field + photo into a password-protected .alx (AES zip)
  autorequest.py    AutoRequest: request text/link → CRM places, buyer contact, UpdateRequest, matches, delete
  processing/       links.py (pasted ad links → site + id), request_text.py (buyer request text / link fields → RequestDraft), vocab.py (CRM ids/values), normalize.py (raw → models.Listing),
                    places.py (same-name places told apart by county), defaults.py (office defaults for homes),
                    enrich.py (CRM location match, "same
                    property" + merging the other site's twin), update.py (updating the CRM listing of the
                    same property), photos.py (perceptual hash), mapping.py (Listing → CRM payloads), names.py (+ greek_first_names.py:
                    owner name → Greek capitals + gender, the grammar/prompt for the name model)
  name_model.py     the downloadable local model that writes owner names (llama.cpp, CPU)
  entry/crm.py      CRM JSON-RPC client (login, locations, customers, listings, photos, notes, delete)
  pipeline.py       Job model, events, run_search / run_submit / run_manual / delete_created
  ledger.py         SQLite record of everything we created/updated in the CRM (dedupe + safe clean-up)
  main.py           FastAPI routes + SSE event stream; run.py starts uvicorn on 127.0.0.1
frontend/
  electron/main.cjs spawns the backend on a free port, loads dist/index.html?api=<url>
  src/              React 19 + krts.ui + Tailwind v4 + motion; font Allo GR (src/assets/fonts, OFL)
```

## Commands

```bash
# backend
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest                          # unit tests (no network)
.venv/bin/python run.py --port 8765                 # API at http://127.0.0.1:8765
AUTOLISTING_LIVE=1 AUTOLISTING_LIVE_CRM_USERNAME=… AUTOLISTING_LIVE_CRM_PASSWORD=… \
  .venv/bin/python -m pytest tests/test_live_e2e.py -s   # creates + verifies + deletes 1 real listing

# frontend
cd frontend && npm install
npx tsc && npx vite build       # typecheck + build to dist/
npm run dev                     # browser UI on :5173 (talks to backend on :8765)
npx electron .                  # desktop app (spawns its own backend)
npm run dist                    # installer in release/: freezes the backend first (PyInstaller)
```

Packaging: `npm run dist` runs `scripts/freeze-backend.cjs`, which builds `backend/autolisting-backend.spec`
with PyInstaller into `backend/dist/autolisting-backend/`. electron-builder ships it as
`resources/backend-bin/`, and `electron/main.cjs` starts that executable in the installed app (Python
`run.py` is only used when running from the repo). `node_modules` is left out of the package because Vite
already bundles the UI. CI (`.github/workflows/ci.yml`) runs on every push to `main`, every PR, `v*` tags and manual dispatch.
* **checks** (Ubuntu): pytest, `npm run build` (tsc + vite) and `npm run check:i18n`, which fails on a
  `t()` text with no Greek or an unused Greek entry.
* **package** (Windows and Linux): runs pytest, builds the installer (NSIS `.exe` / AppImage), and runs
  `npm run check:package` to confirm the bundled backend answers `/api/health` with `captcha_solver` and
  `name_model_runtime` (llama.cpp's libraries, collected by the spec into `llama_cpp/lib/`) true.
* The installers are the `AutoListing-Windows-installer` / `AutoListing-Linux-AppImage` artifacts.

`scripts/build-windows.ps1` builds the Windows installer locally. The repo is private, so Windows CI
minutes count double; superseded runs are cancelled. Windows binaries must be built on Windows (PyInstaller does not
cross-compile). The app icon is `frontend/electron/icon.png`, rendered from `public/icon.svg`.

Use `AUTOLISTING_DATA_DIR=<tmp>` when experimenting so the real `~/.autolisting` (settings, ledger,
Chrome profile, logs) is untouched. Tests set this automatically in `tests/conftest.py`.

## Hard rules: the CRM is used live by the office

* **Create** records; the only other change is the **update** of a listing of the same property
  (`processing/update.py`, any listing, also one the office entered by hand): the new price, fields still
  empty, tags it lacks (from the ad, never `raw.office_defaults`), the new ad's date + link put **on top** of the
  remarks (in the ad owner's own Στοιχεία Ανάθεσης; none to hold it → a warning, never a new one), photos it
  lacks (perceptual hash, `processing/photos.py`) and the map point in an empty Οδηγίες. Never overwrite a value, never change
  status/owner/contact. The payload is the CRM's own `ListingDetailsFull` record with only those keys
  changed (`UpdatePlan.changed`); the listing is read back and `unexpected_changes` stops all further updates
  in the run. The update is verified live only by `test_live_e2e.py` (step 4): run it after touching this.
* **The bulk editor is the one exception** (the office asked for it): it may change or delete any listing and
  rename any contact, but only through `bulk.preview` → the user confirms the exact number of changes →
  `bulk.apply` with that preview's token (one use). Listing edits go through the edit form's payload
  (`update.form_payload` + agents) and are read back; anything else that changed stops the batch. Every
  change goes into the ledger's `bulk_changes` table with the value before. Dry run is respected. Searches
  and uploads refuse to start while a batch runs. Status / agents use the panel's own mass methods.
* **AutoRequest** only creates: a buyer contact (when none is found by phone / e-mail) and a request, exactly as the
  request form saves a new one (`autorequest.request_payload`), read back after saving. It deletes only requests in its
  ledger table (`requests`), and their contact only when it created it and the contact has no other request or listing.
  Dry run is respected.
* Outside the bulk editor: never delete a CRM record that AutoListing did not create (ledger rows with `action = 'created'`; rows
  with `action = 'updated'` are never deleted). `delete_created` re-reads the listing by code and refuses if
  the ID differs, and keeps a contact that has other listings.
* Existing contacts found by phone (then by e-mail: the CRM refuses a second contact with the same e-mail
  too, `enrich.owner_keys`) are **linked, never modified**. One contact per owner: the entry step
  reuses the contact it created for the owner's earlier listing in the run and looks the phone up again just
  before creating one (`pipeline._owner_contact`); the CRM refuses a second contact with the same phone.
* New owner contacts follow the office's naming (`mapping.contact_name`), "@" = not contacted yet, capitals
  without accents, the CRM shows "Lastname Firstname": `Lastname="@ΠΑΠΑΔΟΠΟΥΛΟΣ", Firstname="ΓΙΑΝΝΗΣ"`;
  no surname → `"@ΙΔΙΩΤΗΣ"` + first name; no name at all (all xe.gr owners) → `"@ΙΔΙΩΤΗΣ"`. Buyer contacts
  (AutoRequest) never get the "@". The name is
  written in Greek and the Προσφώνηση (`SalutationID` Κύριε 0 / Κυρία 1 / Άνευ 2) set from the owner's
  gender, see "Owner names" below.
* **The same new property on both sites is one listing** (`enrich.mark_cross_site_duplicates`, `_twins`): the same
  owner phone (or e-mail) and `same_property(same_owner=True)` (size within 5 m² / 8%, same CRM city, whatever the
  sites call the neighbourhood); when one ad has no phone (xe hides some), also the price within 10% and the same spot
  (≤ 150 m) or the same floor and bedrooms; different phones never. The richer ad is kept, the other merged into it.
* Never call any `SendTo*` / portal-sync method. Listings are created with no portal sync.
* `ExternalUrl` stays empty (it is the public "presentation page" link). The source ad goes into
  `EntrustCust.Comments` (Στοιχεία Ανάθεσης → Παρατηρήσεις): the ad's creation date (DD/MM/YYYY) above the
  bare URL, the same property's ad on the other site the same way (`Listing.other_urls` + `other_dates`), then the
  description (the longer of the two ads', line breaks as double spaces) (`mapping.entrust_remarks`). The map point `lat, lng` goes into
  `EntrustCust.Instructions` (Στοιχεία Ανάθεσης → Οδηγίες, `mapping.map_point`); an update adds it only when
  Οδηγίες is empty and something else changes. The CRM `Description` field stays empty; the description goes
  only into Παρατηρήσεις. The internal history note is off (`crm.add_listing_note` does nothing).
* Every live creation consumes a listing code (`Globalcounter`). Don't run live tests casually.
* Never commit credentials. They live in `~/.autolisting/settings.json`, env vars or `backend/.env`.
* Fixtures must stay anonymised (fake names/phones/e-mails, no real street numbers).

## CRM API cheat-sheet (see METHOD.md for how it was found)

* `POST /login` with HTTP Basic → cookie `estatesrv-sid`. `GET /admin?_mthd=AdminSvc::Ping` → `UserID`.
* RPC: `GET|POST /admin?_mthd=<Svc>::<Method>` body `{"data": …}` → `{"success": bool, "data"|"error"}`.
* Create listing: `AdminSvc::UpdateListing` with `ID: -1`; payload shape in `processing/mapping.py`
  (mirrors the CRM form exactly). `ListingCode` = `Fetchautolistingcode.Globalcounter + 1`; the server
  increments the counter.
* Read listing: `EstateSvc::ListingDetailsFull&id=<ListingCode>` (by **code**, not ID). It reads some fields
  under other names than the form saves them: `StreetGR`/`StreetUK` (form `Street_EL`/`Street_EN`),
  `Itemtypeid`, `Listingtypeid` (form `ItemTypeID`, `ListingTypeID`); use `update.read_key` / `enrich.field`.
  It has no agents: `AdminSvc::GetListingAgentInfo&id=<ID>` (saving without them would clear them). An
  update posts `update.form_payload(detail, agents)`, never the raw record.
* Listing search (the panel grid): `EstateSvc::SearchRequest&status=-1` with `ListingTypeID`, `RegionID`…
  `DistrictID` or the lists `Regions/Counties/Cities/Districts`, `SpecificStatuses`, `PriceFrom/To`,
  `SizeFrom/To`, `AgentID`, `FromDate/ToDate`, `Address`, `Offset`, `Limit` → `{Listings, TotalCount,
  HasMore}`. Rows have `CustName`, `CustMobile`, `CustID`, `OwnerID`, `ListingAddress`, `Statusid`. Used to find
  the same property in the city (`DuplicateChecker._area_target`) and by the bulk editor.
* Mass methods (bulk editor only): `UpdateMassListingStatus {NewStatusID, ListingIDs}`,
  `TransferListingOwnership {Listings, ToUserID}` (Υπεύθυνος), `MassServiceAgentUpdate {Listings, ToUserID}`;
  `AdminSvc::GetAgents` lists agents. Status names: `bulk.STATUSES`.
* Map: `Latitudereal/Longitudereal` = exact point (set only when the site gives an exact address);
  `Latitude/Longitude` = public point (Σημείο Δημόσιας Προβολής) and `Distance` = its circle radius in
  **km** (the form does `radius = 1000 * Distance`). We send a 200 m circle (`"0.2"`) whose centre is the
  ad's point moved 181–199 m in a random direction, so the point is inside the circle and ≤ 20 m from
  its edge (`mapping.public_circle_center`).
* Owner link: `EntrustCust: {Entrusmentid: -1, Listingid: -1, Customerid, Availability: 0, Comments}`.
  `Comments` is the "Παρατηρήσεις" box of the Στοιχεία Ανάθεσης tab (the CRM form itself only sends it when
  an existing listing is saved).
* Contacts: `SearchCustomerForListing` (by phone or e-mail), `UpdateCustomer` (`Customerid: -1` creates,
  `Status: 3` deletes; the bulk editor saves the `CustomerDetails` record back with only the names changed),
  `CustomerDetails&id=` for the full record (`GetCustomerInfoByID` has no `SalutationID`).
* Photos: multipart `POST /admin/upload?listingid=<ID>` field `file`. Notes: `FetchNotes&listingid=`.
  `GetListingPhotos&id=<ID>` → records with `ImagePath` (also ListingDetailsFull `Images`: the bare paths). The CRM
  serves a photo at `/images/user/<ImagePath>` (its own compressed copy; the original of a processed upload is kept as
  an "originalimages" document, `RestoreOriginalImage`) and `<ImagePath>.thumb` (300 px). An unknown path answers
  **200 with a "no photo" placeholder**, not 404 (`photos.crm_photo_url`, `crm_placeholder_url`).
* Delete listing: `DeleteListings {Listings: [{ID, ListingCode, Statusid: 3}]}`.
* Requests (Ζητήσεις; panel `partials/RequestEdit.html`, `admin-built.js` is at `/panel/admin-built.js`):
  * Create: `AdminSvc::UpdateRequest&id=-1` with `{Payload, Delta: null}` returns the new id. The payload has
    `Customer` = the contact's `CustomerDetails` record, `OwnerID` = the agent, `Statusid` (`autorequest.REQUEST_STATUSES`;
    1 Ενεργή, 9 Προσωρινή), `ListingTypeID`, `ItemCategory`, `SpecificItemTypes`, `CurrentPricefrom/to`, `Sizefrom/to`,
    `Locations [{Region, County, City, District}]`, `Description` (= ΣΗΜΕΙΩΣΕΙΣ ΜΟΥ; `Comcus` = Παρατηρήσεις Πελάτη).
  * Tags are ranges `{ID, TypeID: 6, TagValue: {From, To}}` (Υ/Δ 6, Μπάνια 50, Κατασκευή 10, Όροφος 5: −1 basement,
    0 ground floor) or yes/no TypeID 4.
  * The form refuses an active home request without `Sizefrom`.
  * Read: `RequestDetailsFull&id=` → `{Res: {Reqdata}}`. List: `SearchRequestData&status=-1 {CustomerID|Offset, Limit}`
    → `{Requests}`.
  * The CRM's matching: `GetMatchReqs&id=` (listing rows with `OwnerID`). Delete: `RemoveRequests {Id}`. The panel page
    is `/panel/requests/<id>`.
  * Change the agent: `transferRequestOwnership {Requests: [ids], ToUserID}`. The agent is then the record's
    `Res.Ownerid`; `Reqdata.OwnerID` keeps the saved form's value (the panel copies `Ownerid` over it when it reads).
* Status 10 = Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο). Lead source 20 = Χρυσή Ευκαιρία (xe), 30 = Spitogatos.
* Attribute tags `{ID, TypeID, TagValue}`: TypeID 1 int, 2 fixed-list text, 4 bool. Allowed values are in
  `vocab.CRM_OPTIONS`. Note "Xωρίς θέρμανση" starts with a **Latin X** in the CRM. Each tag definition has
  `HideForItemTypes` (e.g. Κουζίνα 113 is hidden for shops/warehouses, Σαλόνι 112 for complexes).
  "Τύπος Parking" (151) is only for parking-space listings; homes use "Είδος/Θέσεις Parking" (7).
* Office defaults (`processing/defaults.py`, from the office's old import extension `contentforte.js`) fill
  what the ad leaves empty on homes: 1 kitchen / 1 living room; Φωτεινό, Ήσυχο, Διαμπερές, Νυχτερινό ρεύμα;
  built after 1980 → Διπλά τζάμια, Θυροτηλεόραση, Πόρτα ασφαλείας, Ασανσέρ (not for detached houses /
  villas); 1st floor or higher → Βεράντες; frames 1990–2015 → Αλουμινίου, after 2015 → Ενεργειακά
  Θερμοδιακοπής. The ad's own values always win. The opposite rule is `defaults.NEVER`: amenities that
  are always off, for every listing and whatever the ad says (today `no_agent_fee`, Χωρίς μεσιτική αμοιβή).
* **Owner names** (`name_model.owner_name`, run in the matching step for owners without an existing
  contact): `"georgios ioannou"` → `{"name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}`,
  `"maria kon"` → `{"name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}`; gender → Κύριε / Κυρία,
  null → Άνευ. The model is Qwen2.5 1.5B Instruct Q4_K_M (986 MB, Apache-2.0), **not shipped**: the user
  downloads it in Settings → Owner names (`/api/name-model`, resumable, SHA-256 checked) into
  `~/.autolisting/models/`. It runs on the CPU with `llama-cpp-python` (prebuilt CPU wheels from
  abetlen.github.io, see requirements.txt), loads on first use and unloads after 5 idle minutes, ~2–3 s per
  name. Small models misspell Greek freely, so `names.grammar` (GBNF) only lets it write Greek spellings of
  the letters it was given (`UNITS`, `ENDINGS` like -is → -ΗΣ), listed first names
  (`greek_first_names.py`, which also fix the gender), first-name stems inside surnames (ΘΕΟΔΩΡ-ΟΥ,
  ΠΑΠΑ-ΓΕΩΡΓΙΟΥ), and ΙΔΙΩΤΗΣ only when the surname is missing or ≤ 4 letters; ≤ 3 letters, initials and
  "Mich." are always ΙΔΙΩΤΗΣ. A person who is not Greek keeps the name in Latin capitals without accents:
  `"john adams"` → `{"name": "JOHN", "lastname": "ADAMS", "gender": "male"}`. The JSON the model writes
  starts with `"greek": true|false`; `names.forced_origin` fixes it when the words settle it (a word that
  cannot be Greek like "adams", "Sophie", "Ivanova" → foreign; Greek letters, -ou/-opoulos/-idis/-akis, or
  a listed Greek first name with no surname, or a Greek surname ending even after a foreign-looking first
  name → Greek). Without the model (or if it fails) `names.rule_based` writes a Greek owner's name in Greek
  with the most likely spelling (`names.to_greek`: never a Greek first name with a Latin surname) and the job
  warns that it was spelled letter by letter. A first name not in the list gets its gender from how Greek
  names end (`names.guess_gender`: ΒΙΚΥ, ΜΑΡΓΙΕΤΤΑ → female, ΑΠΟΣΤΟΛΗΣ → male, then the surname: ΜΗΤΣΟΤΑΚΗ →
  female), overriding the model's guess. `tests/test_names.py::test_real_model` runs the real
  model when `AUTOLISTING_NAME_MODEL=<path to the .gguf>` is set.
* The `Listing` format (fields, amenities, where each value comes from, how it maps to the CRM) is in
  `docs/LISTING_FORMAT.md`. Keep it in sync with `models.py`; `tests/test_listing_format_doc.py` fails when a
  field or amenity is missing from it.

## Site gotchas

* **Chrome build**: the Playwright Chromium 141 in some containers crashes ~30% of the time under Xvfb
  on these sites. Chrome / Chrome for Testing 147 is stable. Point `AUTOLISTING_CHROME_PATH` at a real
  Chrome. The app passes `version_main` from the detected Chrome version.
* **One Chrome per profile.** A Chrome left running on our profile (e.g. from a start that failed
  half-way, or after the window was shown for an xe.gr check) makes every new launch hand off to it and
  exit (silently, exit code 0, no "DevTools listening" in chrome.log), and the driver then fails after
  ~60 s ("cannot connect to chrome" / `SessionNotCreatedException`). This broke a Windows install for days.
  * `kill_leftover_chrome()` (psutil) kills processes whose command line has our profile path, plus on
    Windows the owner of Chrome's hidden `Chrome_MessageWindow` titled with that path (how Chrome itself
    finds the holder). Never the user's own Chrome. Runs before each start, after a failed start, on close.
  * `_launch()` watches the start: on Windows/macOS, if Chrome exits right away, or the user cancels, it
    kills the driver so the attempt fails in under a second instead of after a minute.
  * `start()` retries up to 3 times: on a driver/browser version mismatch with "Current browser version
    is N"; otherwise once with a fresh, empty profile `chrome-profile-<time>` (name kept in
    `chrome-profile.txt`; old `chrome-profile*` folders are deleted when no longer locked). Only the
    sites' cookies are lost. Each failure's full text goes to backend.log.
* `DEPRECATED_ENDPOINT` / `PHONE_REGISTRATION_ERROR` / updater "named pipe" lines in chrome.log are
  Chrome's own background services and harmless.
* ChromeDriver is downloaded once per Chrome major into `~/.autolisting/chromedriver/<major>/` and passed as
  `driver_executable_path` (uc patches it on first use). Left to itself uc deletes and re-downloads it on
  every start with no timeout, and on Windows antivirus re-scans the new .exe / a stale driver locks it.
* On Windows the Chrome version comes from chrome.exe's version resource. The newest version folder
  next to it can be an update still waiting for a restart.
* undetected-chromedriver pipes Chrome's stdout/stderr and never reads them; `browser.py` redirects
  them to `~/.autolisting/logs/chrome.log`. Don't inject document-start scripts on spitogatos (crashes).
* Headless gets 403 on spitogatos, so the window is real but hidden (off-screen / Xvfb / minimised on mac).
* **xe.gr**: CloudFront blocks busy clients (403 on everything) for 10+ minutes, sometimes after only
  ~100–150 requests in 10 minutes → `interval = 4`s and 60/120/240/300 s back-off; when it still refuses,
  `search()` keeps what it found (`scraper.stopped_early`) and the run continues. Don't run live xe
  searches back to back. Results JSON comes from `/property/results/map_search?…&sorting=create_desc`,
  private = `is_commercial == false` (the site's own private filter is paywalled). xe returns
  neighbouring areas too, so `in_area` filters them by address. Result rows have `levels` (floor) and a
  relative `date` ("πριν από 3 ημέρες", never older than the creation), used to filter and to stop
  early (only once a whole page's non-promoted ads are too old: promoted ads are not in date order; the youngest of
  `date` / `active_time_literal` counts; without a page count it reads on to an empty page). `in_area` accepts
  abbreviated names ("Ν. Σμύρνη"); every private ad it skips is logged with the reason. Detail `creation_date` =
  "9 Οκτωβρίου 2026". The "Ad posted" filter is sent as
  `publication_age=<days>` (xe's "Ηλικία αγγελίας", any number of days, counted from the ad's last
  publication, so a superset of "created within"): 24 h in Χαλάνδρι = 61 ads / 2 pages instead of 132
  pages. It counts whole 24 h periods back from now, while the app's period starts at 00:00 of the day N days
ago (`filters.posted_cutoff`, as on spitogatos), so `publication_age = N + 1` is sent and the result rows' relative
age is compared with how far that period reaches back now (`filters.period_days`/`too_old`: xe's "πριν από 2
ημέρες" is ≥ 1.5 days and can be yesterday morning). With `publication_age=N` and a plain N-day age check, "24 h"
missed everything from yesterday before this hour. xe has no change date, so it never finds older ads that only
changed (spitogatos does: its step says how many of its private ads are those, `ScraperBase.changed_ids`).
`system_age` does nothing. `minimum_level` is unverified, so the floor filter runs client-side.
  Phone: `/services/property_contact_details/<id>`.
  A removed ad gives 404 (or redirects to results): `ListingGoneError`, skipped quietly.
* **xe.gr reCAPTCHA** (`app/captcha.py`, `HumanCheck`): on a 403/429, `XeScraper._pass_human_check` opens
  the refused page (results JSON → its HTML page) in the window. If it holds a reCAPTCHA v2 widget,
  `selenium_recaptcha_solver` (pinned `==1.9.1`; we override its private `_solve_audio_challenge`) ticks
  the box and answers the audio challenge: Chrome decodes the MP3 (Web Audio, so no ffmpeg), Google
  speech recognition transcribes it in the widget's `hl` language, then English. If that fails, the
  window is shown (`BrowserSession.show_window`), the UI shows the job's `attention` notice and the user
  has 3 minutes; then it falls back to the back-off. No widget (the plain "No robots allowed!" 403) →
  back-off as before. At most 3 checks per search; no manual prompt on Xvfb (`can_show_window`).
  Images are unblocked during a check (`set_resource_blocking`). The frozen backend keeps only this
  platform's FLAC encoder from SpeechRecognition (not its 40 MB model); `/api/health` reports
  `captcha_solver` and `npm run check:package` requires it. The solver pins Selenium 4.35 and
  requests < 2.33; Python 3.13+ needs `audioop-lts` / `standard-aifc` (in requirements.txt).
* **spitogatos.gr**: Reese84 challenge on `/`, then work from `/robots.txt` with in-page `fetch` to
  `/n_api/v1/properties/search-results` (30/page) and `/n_api/v1/properties/<id>` (includes the
  `enquirer` = owner name/phone/e-mail). Private = no `agent_id` and an `enquirerId`. Send
  `Accept-Language: el` or texts come back machine-translated to English. `floorNumber`: 1–4 =
  basement…mezzanine, n > 5 → (n − 5)ος. Ad URL = `/aggelia/11<id>`. Verified filters:
  `dateUploadedAfter` = `24hours|3days|1week|1month|3months|6months|1year` (a date gives 422) and
  `floorNumberLow/High` = `basement|ground_floor|1…10|15|20…`. Sorted by `datemodified` (≥ `uploaded`),
  which lets date-limited searches stop early.
* **Pacing on spitogatos**: `interval = 3` s and a 20–35 s rest every 30 requests (`ScraperBase.rest_every`);
  at 1.2 s long searches were refused ("asked us to slow down") and the flagged Reese84 token stayed in the
  Chrome profile, so every later search failed too. On a refusal the site's cookies are cleared and the
  challenge passed again (`_bootstrap(fresh=True)`) before waiting; the waits budget recovers after 15
  answers in a row; a search that is stopped keeps what it found.
* **Same-name places**: an `Area` carries its CRM `county`; `places.best_place` picks the site's place whose
  parents share it (Αμπελόκηποι Αθήνας 6002 vs Θεσσαλονίκης 2901 on spitogatos; "Αμπελόκηποι, Αθήνα" vs the
  plain "…, Ελλάδα" row on xe). Saved areas without a county get it from the CRM at search start. The ad's
  `location.context` (its wider places) does the same in `LocationResolver`.
* **Older ads that changed** (`SearchCriteria.include_changed`, on by default): ads created before the period
  but changed in it are read too and kept only when they update a CRM listing (`Listing.older_ad`); on
  spitogatos the scan then goes by last change instead of `dateUploadedAfter`.
* Private ads are 2–5% of all ads and sorted last, so searches scan every page. That is expected.

## Frontend conventions

* UI library: **krts.ui** (`npm i krts.ui`, React Aria + Tailwind v4; `@import "krts.ui/tailwind.css"` in
  `index.css`). Its theme tokens are the colours: `bg`, `fg`, `fg-muted`, `fg-subtle`, `surface`, `line`,
  `line-subtle`, `primary`, `danger`, `success`, `warning` (dark mode = `.dark` / `data-theme="dark"` on
  `<html>`); the page itself is `bg-canvas`. What krts.ui has no component for lives in
  `src/components/ui.tsx`, built on react-aria-components with the same tokens: `InfoTip`, `FieldLabel`,
  `TextInput`, `TextAreaInput`, `NumberInput`, `Choice` (select), `ComboField` (type to search, pick to add),
  `ChipList` (removable chips), `Callout`, `Panel`, `SectionTitle`, `OptionCards`, `PillToggle`, `warnToast`.
  No custom component CSS, no glassmorphism. Layout with Tailwind utility classes only.
* **Short labels, explanations in an (i).** A field or title gets a short label; anything longer goes into
  `info={…}` (an `InfoTip` tooltip), never a paragraph under the field.
* Motion follows the design-engineering rules: transitions name their properties (never `transition-all`),
  `ease-out` (krts.ui's strong curve) for entering, exits faster than entrances, nothing starts from
  `scale(0)`, no animation on things used many times a minute (menus fade in 120 ms). `motion/react` 14.1:
  animate `transform` strings, not `x`/`y`. `MotionConfig reducedMotion="user"` + `motion-reduce:` variants.
* `ComboField`: the spinner is a sibling **after** the input, never in its place (swapping the input remounts
  it and drops focus). After a pick the list closes (it opens again only when typing or via the chevron).
* `InfoTip` clears react-aria's `ButtonContext`: inside a NumberField / Select / ComboBox label a plain
  RAC `Button` would otherwise become that field's stepper or trigger (or throw "A slot prop is required").
* All API access goes through `src/lib/api.ts`. Live job state comes from SSE in `src/hooks/useJob.ts`.
* Errors → `useApp().showError(err)` → `ErrorDialog` (with "Copy error"). Warnings → `warnToast(…)` (krts.ui
  `Toaster`).
* **Two languages.** UI text is English in the code, wrapped in `t("…")` / `tn(n, one, many)` from
  `useT()` (`src/lib/i18n.tsx`); the Greek is in `src/lib/el.ts` (same keys, keep `{placeholders}`).
  Everything the backend shows the user (step labels/messages, warnings, errors, skip reasons) is
  bilingual: write it as `L("English", "Ελληνικά")` (`app/i18n.py`) and show it with `tx(…)`. Logs stay
  English. A key missing from `el.ts` falls back to English.
* Developer-only UI (logs, raw data, ledger clean-up, advanced settings) is gated by `devMode`.
