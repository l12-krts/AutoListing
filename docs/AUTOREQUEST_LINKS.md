# `autorequest:` links

Opening one of these links in the desktop app reads a buyer's request (Ζήτηση) in **AutoRequest** (the app switches to
it). A browser extension can build them from a page, e.g. a "LIVE at Spitogatos" e-mail in webmail.

Two forms:

```
autorequest:freeform?text=<the request text, URL-encoded>
autorequest:details?<field>=<value>&<field>=<value>…
```

`autorequest://freeform?…` and `autorequest://details/?…` work too. Encode every value with `encodeURIComponent`
(or `URLSearchParams`). A link is at most 32,000 characters.

* **freeform**: `text` is read exactly like text pasted into AutoRequest: the Spitogatos e-mail (code, date, contact,
  the "ψάχνει ακίνητο" line, the message), one or more entries of the Spitogatos requests list, or free notes ("ζητάει
  3άρι Χαλάνδρι έως 350κ, Μαρία 69…"). Several requests in one text are gone through one after the other.
* **details**: the fields below. `message` is read like free notes and fills what the other fields leave empty.

## Saved straight away, or shown first

A request from a link is **saved straight away** when nothing is missing: at least one area found in the CRM, the
smallest size for an active home request, and not saved before (the same Spitogatos request, or the office's
`ΖΗΤΗΣΗ <id>` mark / `crm_request=<id>`). The app then shows the saved request and the CRM's matching listings.
Otherwise the filled form opens and waits for the fix. Without a CRM login the link waits until the CRM is connected.

The agent is chosen automatically: the request is saved for ΓΡΑΜΜΑΤΕΑΣ and moved to the agent who has the most of its
matching listings. `agent=` picks one instead.

Contacts follow the owner rules: found by phone, then by e-mail, and linked unchanged. Otherwise a new contact
"ΕΠΩΝΥΜΟ ΟΝΟΜΑ" is created in Greek capitals (no leading "@"), with Προσφώνηση from the name's gender.

## Fields (`details`)

| Field | Also accepted | Value |
|---|---|---|
| `name` | `fullname`, `full_name` | "Μαρία Παπαδάκη" (written in Greek capitals for a new contact) |
| `phone` | `tel`, `mobile` | any format: "+30 690 000 0000", "6900000000" |
| `email` | `mail` | |
| `deal` | `listing_type`, `purpose` | `sale` / `rent` (also "πώληση", "ενοικίαση", "αγορά") |
| `type` | `types`, `property_type`, `category` | comma-separated app keys (`apartment`, `floor_apartment`, `studio`, `garsoniera`, `maisonette`, `detached_house`, `semi_detached`, `villa`, `loft`, `building`, `office`, `professional_space`, `store`, `warehouse`, `commercial_building`, `plot`, `parcel`, …), Greek words ("Διαμέρισμα" = Διαμέρισμα + Οροφοδιαμέρισμα), or the site's category field as written ("Κατοικία, Μονοκατοικία", "Επαγγ. Στέγη, Αποθήκη"; a bare "Κατοικία" = the office's usual home types) |
| `price_min` | `price_from` | euros: "250000", "250.000", "250k" |
| `price_max` | `price_to`, `price`, `budget` | euros; a single price is the most they pay |
| `size_min` | `size_from`, `size`, `sqm` | m²; a single size is the least they want |
| `size_max` | `size_to` | m² |
| `areas` | `area`, `region`, `location` | comma-separated names, or the field repeated; each is matched to the CRM's places |
| `area_context` | | the wider place that tells same-name places apart, e.g. "Αθήνα - Βόρεια Προάστια" |
| `bedrooms` | `bedrooms_min`, `rooms` | at least this many bedrooms (Υ/Δ) |
| `bathrooms` | `bathrooms_min` | at least |
| `year_min` | `year`, `built_after` | oldest construction year accepted |
| `floor_min` | `floor` | lowest floor: 0 = ground floor, -1 = basement |
| `parking`, `elevator`, `storage`, `furnished`, `autonomous_heating`, `pets` | | `1` / `true` / `yes` / `ναι` |
| `message` | `notes`, `comments` | the buyer's message (kept in the request's notes) |
| `source` | | `spitogatos` for a Spitogatos request (lead source, duplicate check) |
| `code` | `request_code` | the site's request code ("Κωδικός αίτησης") |
| `date` | `submitted` | "28/11/2026" or "2026-11-28" |
| `crm_request` | | the CRM request it already is (the office's "ΖΗΤΗΣΗ <id>"): shown, not saved again |
| `agent` | | the responsible agent instead of the automatic one: CRM user id, or a name / surname ("Παπαδόπουλος") that matches exactly one agent |

Unknown fields are listed in the form and otherwise ignored.

## Examples

```js
// A whole e-mail, as the extension finds it on the page:
location.href = "autorequest:freeform?text=" + encodeURIComponent(emailBody);

// Fields the extension read itself (saved at once; the agent is chosen automatically unless agent= is given):
location.href = "autorequest:details?" + new URLSearchParams({
  source: "spitogatos", code: "520208", date: "28/11/2026",
  name: "Μαρία Παπαδάκη", phone: "6900000000", email: "maria@example.com",
  type: "Διαμέρισμα", deal: "sale", price_max: "430000", size_min: "105", size_max: "140",
  areas: "Χαλάνδρι, Αγία Παρασκευή, Χολαργός, Παπάγου", area_context: "Αθήνα - Βόρεια Προάστια",
  bedrooms: "3", year_min: "2010", message: "Ενδιαφέρομαι για διαμέρισμα από 105-140 τμ…",
});
```
