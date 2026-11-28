# AutoListing

AutoListing finds **private-owner** property ads on **xe.gr** and **spitogatos.gr** and adds them to the
**React Real Estate CRM** for you, so nobody has to copy them by hand.

You pick what you are looking for, press one button, and the app:

1. **Searches** both websites in the background and keeps only ads posted by private owners. It
   skips realtors and agencies.
2. **Reads every ad**: price, size, rooms, floor, heating, energy class, photos, description and the
   owner's phone (and name/e-mail when published).
3. **Checks your CRM**. It skips ads that are already there (same owner with a similar property, or an
   ad you added before) and spots the same property posted on both sites.
4. Shows you the results. You choose which ones to keep, and it **creates them in the CRM**:
   * status **Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)**
   * the owner saved as a contact (an existing contact is reused, never changed). New contacts are
     named the office's way, with "@" meaning "not contacted yet": **@ΕΠΩΝΥΜΟ ΟΝΟΜΑ** (surname, then first name),
     **@ΙΔΙΩΤΗΣ ΟΝΟΜΑ** when there is no surname, and just **@ΙΔΙΩΤΗΣ** when the ad has no name
   * the public map shows a **200 m circle** around the property, placed at random so the exact spot
     can't be read from it. The property is always inside the circle, close to its edge
   * the office's usual defaults for homes, when the ad doesn't say otherwise: 1 kitchen and 1 living
     room; Φωτεινό, Ήσυχο, Διαμπερές and Νυχτερινό ρεύμα; for buildings after 1980 double glazing,
     video intercom, security door and (not for detached houses) elevator; Βεράντες from the 1st floor
     up; aluminium frames for 1990–2015 and thermal-break frames after 2015. "Χωρίς μεσιτική αμοιβή" is
     never ticked, whatever the ad says (see [docs/LISTING_FORMAT.md](docs/LISTING_FORMAT.md))
   * up to 20 photos
   * in **Στοιχεία Ανάθεσης → Παρατηρήσεις**: the date the ad was created, then the link to the original ad
   * an internal note with the source and the owner's details

---

## Getting started

You need, once:

* **Google Chrome** (the app uses it in the background to read the websites)
* **Python 3.10+** and **Node.js 20+**

Then run the setup script from the project folder:

| macOS / Linux | Windows (PowerShell) |
| --- | --- |
| `scripts/setup.sh` | `scripts\setup.ps1` |

And start the app any time with `scripts/start.sh` (or `scripts\start.ps1`).

### First run

The first time, the app asks you to **connect the CRM**: enter the CRM address
(`https://www.reactestate.gr`), username and password, then press **Save & test**. The app keeps them
only on your computer, in `~/.autolisting/settings.json`.

---

## Using it

1. **Choose what you want.**
   * Sale or rent, and homes, commercial or land.
   * Optionally the type (Διαμέρισμα, Μεζονέτα, …).
   * One or more **areas**. Χαλάνδρι is pre-selected; nearby areas are one click away.
   * Optional ranges for price, size, bedrooms, bathrooms and **floor**.
   * **Ad posted**: only ads created in the last 24 hours, 3/7/14/30 days or 3 months. This also makes the
     search much faster.
2. Press **Find private listings** and let it work. You can watch each step and see listings
   appear as they are found. A big area can take several minutes, because both sites list agencies
   first and private ads are only a few percent of all ads, so every page has to be checked.
3. **Review.** Every ad is shown as a card with photos and the owner's details. **Ready** ones are
   pre-selected, and **Skipped** ones show why (already in the CRM with nothing new, missing size, …). Open
   **Details** to see everything that will be saved.
   * The same property on both sites becomes one listing: the richer ad is kept, the other ad's link goes
     into its remarks and its extra details and photos are added.
   * A property that is already in the CRM (the same owner, sale/rent, type, size, floor and area, at any
     price) is marked **Update**: adding it gives that listing the new price, the details it is missing,
     the ad's link and new photos, plus a note in its history. Nothing it already has is overwritten.
4. Press **Add to CRM** and confirm. When it finishes, each new listing has an **Open** button that
   takes you straight to it in the CRM.

### Add by link

Already have the ads? Choose **Add by link** at the top and paste one or more links to xe.gr or
spitogatos.gr ads (one per line). The box shows how many ads it recognised and which links are not ads.
Press **Add to CRM** and each ad is read and added to the CRM straight away: there is no search, no
private-owner filter and no review step. A property the CRM already has is updated instead of added
twice, and the owner is saved as a contact the usual way (an existing contact with the same phone is
linked, never changed). Links that could not be added are listed with the reason.

### Bulk changes

**Bulk changes** at the top works on the listings already in the CRM:

1. **Find** them with the filters (areas, sale/rent, status, agent, price, size, dates, address, owner)
   and press **Search the CRM**.
2. **Columns**: type a field's name (Υ/Δ, Θέρμανση, Παρατηρήσεις…) to add it to the table and the Excel
   file, and remove a column with its ×. Fields marked with a clock are read listing by listing, so they
   fill in page by page and make the download slower; the table and the **Download .xlsx** button show
   how far the reading is.
3. **Change** the ticked listings: price, status, responsible or service agent, street names, owner
   names, **Other fields** (any field, feature or assignment remark: pick the field, what to do and the
   value, and **Add a change** for more), or delete them.
4. **Preview the changes** lists every listing with each field's value before and after. Nothing is sent
   until you tick "I checked these changes" and apply them (deleting needs a long press).

Hover the **(i)** next to a title or a field for a short explanation.

### If something goes wrong

A short message explains what happened and what to try. **Copy error** copies the technical details
so you can send them to whoever supports the app.

Common cases:

* **"xe.gr / spitogatos.gr asked us to slow down."** The site is limiting how fast it can be read. The
  app waits (up to about 12 minutes for xe.gr) and continues on its own. If the site still refuses,
  everything found until then is kept, together with the other site's results, and you can search
  again in 10–15 minutes. xe.gr is the stricter one: several big searches in a row can trigger it, and
  the **Ad posted** filter helps a lot because far fewer pages are read.
* **"xe.gr wants to check you're a person."** xe.gr showed its "I'm not a robot" check (reCAPTCHA).
  The app answers it by itself first. When that does not work, the Chrome window comes up: tick the
  box (and answer the pictures if asked) and the search continues on its own. If nobody answers within
  3 minutes, the app goes back to waiting as above.
* **"Could not sign in to the CRM."** Check the username and password in **Settings**.
* **"Google Chrome was not found."** Install Chrome, or set its location in **Settings → Advanced**
  (visible in developer mode).

---

### Language

The app is available in **Greek and English**. Switch with the **ΕΛ / EN** button at the top or in
**Settings**. It starts in Greek on a Greek computer.

---

## Developer mode

Press **Ctrl + Shift + D** (or turn it on in **Settings**) to reveal what happens behind the scenes:

* **Live log**: every step, request and decision.
* **Raw data**: for each listing, the scraped data and the exact payload sent to the CRM.
* **Created in CRM**: everything the app has created. You can delete records from here, and only
  records the app created can ever be deleted this way.
* **Advanced settings**:
  * *Dry run*: prepare everything but send nothing.
  * *Show the search browser*.
  * *Search pace*: slower is gentler on the websites.
  * *Photos per listing*.
  * *Chrome location*.

---

## Sharing the app (Windows installer)

To give AutoListing to someone, send them the installer, e.g. **AutoListing-Setup-1.0.0.exe** (the number is the version).
It contains everything, so they don't need Python, Node.js or the project folder. They only need
**Google Chrome**, which the app uses in the background to read the websites.

**Getting the installer.** Pick one of these:

* **On GitHub (no Windows PC needed).** Every change merged into `main` is tested and built by the
  **CI** workflow.
  1. Open the repository's **Actions** tab, choose **CI**, and open the latest run on `main`.
  2. Under **Artifacts**, download **AutoListing-Windows-installer**, a zip with the `.exe` inside.
     **AutoListing-Linux-AppImage** is there too, for Linux.

  To build without a change, use **Run workflow** on the CI page. Pushing a tag such as `v1.1.0` also
  builds it.
* **On a Windows PC.** Run `scripts\build-windows.ps1`. The installer appears in `frontend\release\`.

**Installing.** Double-click the `.exe`. It installs for the current user, with no administrator rights
needed, and adds a Start-menu and desktop shortcut. The installer isn't code-signed, so Windows may show
"Windows protected your PC". Click **More info → Run anyway**. Each person then connects the CRM once,
on the first launch.

To release a new version, raise `"version"` in `frontend/package.json` before building.

---

## Project layout

```
backend/    Python (FastAPI) — scraping → processing → CRM entry
frontend/   Desktop app (Electron + React + krts.ui)
scripts/    setup / start helpers
```

Run the backend tests with `cd backend && .venv/bin/python -m pytest`. A live test against the real
websites and CRM is included but only runs when asked to; see `backend/tests/test_live_e2e.py`.
