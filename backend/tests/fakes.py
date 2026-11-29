"""In-memory stand-in for the CRM client, so pipeline logic is tested without touching the live CRM."""

from __future__ import annotations

import copy

LOCATIONS = {
    "ΧΑΛΑΝΔΡΙ": [
        {"ID": 246, "Description": "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΒΟΡΕΙΑ ΠΡΟΑΣΤΙΑ > ΧΑΛΑΝΔΡΙ", "Region": 2, "County": 11, "City": 1107,
         "District": None, "CityDescription": "Χαλάνδρι", "CountyDescription": "Αττική - Βόρεια Προάστια", "DistrictDescription": None},
        {"ID": 2061, "Description": "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΒΟΡΕΙΑ ΠΡΟΑΣΤΙΑ > ΧΑΛΑΝΔΡΙ > ΑΓΙΑ ΑΝΝΑ", "Region": 2, "County": 11,
         "City": 1107, "District": 82, "CityDescription": "Χαλάνδρι", "CountyDescription": "Αττική - Βόρεια Προάστια",
         "DistrictDescription": "Αγία Άννα"},
    ],
}


# ListingDetailsFull reads some fields under other names than the edit form saves them with.
_READ_NAMES = {"Street_EL": "StreetGR", "Street_EN": "StreetUK", "ItemTypeID": "Itemtypeid", "ListingTypeID": "Listingtypeid"}
AGENT_KEYS = ("ServiceAgent", "PhotosAgent", "EntrustOrderAgent", "VideoAgent")


def as_details(payload: dict) -> dict:
    """A saved UpdateListing payload as ListingDetailsFull reads it back: renamed fields, no agents
    (GetListingAgentInfo has them), the owner links as a list."""
    out = {_READ_NAMES.get(k, k): copy.deepcopy(v) for k, v in payload.items() if k not in AGENT_KEYS}
    if isinstance(out.get("EntrustCust"), dict):
        out["EntrustCust"] = [out["EntrustCust"]]
    return out


class FakeCRM:
    def __init__(self, customers=None, customer_listings=None):
        self.user_id = 115
        self.calls: list[tuple] = []
        self.customers = customers or {}  # phone -> [customer]
        self._customer_listings = customer_listings or {}  # customer id -> [listing]
        self.listings: dict[str, dict] = {}  # code -> listing, as ListingDetailsFull returns it
        self.counter = 25588
        self.deleted_customers: list[int] = []
        self.base_url = "https://crm.example"
        self.photos: dict[int, list[str]] = {}  # listing id -> photo addresses
        self.agents: dict[int, dict] = {}  # listing id -> GetListingAgentInfo
        self.files: dict[str, bytes] = {}  # photo address -> content
        self.notes: dict[int, list[str]] = {}  # listing id -> internal notes
        self.contacts: dict[int, dict] = {}  # customer id -> CustomerDetails record (bulk editor)
        self.grid: dict[str, dict] = {}  # code -> fields only the listings grid (SearchRequest) has

    def login(self):
        return {"User": "admin", "UserID": 115}

    def close(self):
        pass

    def search_locations(self, term, lang="el"):
        from app.processing.vocab import fold

        key = fold(term)
        out = []
        for city, items in LOCATIONS.items():
            for item in items:
                if key in fold(item["Description"]):
                    out.append(item)
        return out

    def find_customers(self, query):
        self.calls.append(("find_customers", query))
        return self.customers.get(query, [])

    def customer_listings(self, customer_id):
        return self._customer_listings.get(customer_id, [])

    def next_listing_code(self):
        return str(self.counter + 1)

    def create_customer(self, payload):
        self.calls.append(("create_customer", payload))
        return 5000

    def create_listing(self, payload):
        assert payload["ID"] == -1
        self.calls.append(("create_listing", payload))
        self.counter += 1
        code = payload["ListingCode"] or str(self.counter)
        listing_id = 600000 + self.counter
        entrust = {**(payload.get("EntrustCust") or {}), "Entrusmentid": 900000 + self.counter, "Listingid": listing_id}
        self.listings[code] = as_details({**payload, "ID": listing_id, "ListingCode": code, "EntrustCust": entrust})
        self.agents[listing_id] = {k: payload.get(k) for k in AGENT_KEYS}
        return {"ID": listing_id, "ListingCode": code}

    def update_listing(self, payload):
        self.calls.append(("update_listing", payload))
        code = str(payload["ListingCode"])
        assert self.listings[code]["ID"] == payload["ID"]
        # Like the CRM: the payload replaces the record (a field left out is emptied), agents included.
        saved = as_details(payload)
        if "EntrustCust" not in payload:
            saved["EntrustCust"] = self.listings[code].get("EntrustCust")
        self.listings[code] = saved
        self.agents[payload["ID"]] = {k: payload.get(k) for k in AGENT_KEYS}
        return {"ID": payload["ID"], "ListingCode": code}

    def listing_agent_info(self, listing_id):
        return copy.deepcopy(self.agents.get(listing_id, {}))

    def search_listings(self, filters, offset=0, limit=100, status=-1):
        self.calls.append(("search_listings", filters))
        rows = []
        for record in self.listings.values():
            size = float(record.get("Size") or 0)
            if filters.get("CityID") and record.get("CityID") != filters["CityID"]:
                continue
            if filters.get("ListingTypeID") and record.get("Listingtypeid") != filters["ListingTypeID"]:
                continue
            if not (filters.get("SizeFrom", 0) <= size <= filters.get("SizeTo", 10 ** 9)):
                continue
            row = {k: v for k, v in record.items() if k != "EntrustCust"}
            row["ListingCityID"], row["ListingDistrictID"] = record.get("CityID"), record.get("DistrictID")
            rows.append(row)
        return rows[offset:offset + limit]

    def search_listings_page(self, filters, offset=0, limit=100, status=-1):
        self.calls.append(("search_listings_page", filters))
        rows = [{**{k: v for k, v in r.items() if k != "EntrustCust"}, **self.grid.get(code, {})}
                for code, r in self.listings.items()]
        if filters.get("SpecificStatuses"):
            rows = [r for r in rows if r.get("Statusid") in filters["SpecificStatuses"]]
        page = rows[offset:offset + limit]
        return {"Listings": page, "TotalCount": len(rows), "HasMore": offset + limit < len(rows)}

    def ensure_login(self):
        pass

    def call(self, method, data=None, http="POST", params=None, retries=2):
        self.calls.append((method, data))
        by_id = {r["ID"]: r for r in self.listings.values()}
        if method == "AdminSvc::GetAgents":
            return [{"UserID": 115, "Name": "AUTOLISTING "}, {"UserID": 150, "Name": "ΚΑΡΑΤΑΣΙΟΣ "}]
        if method == "AdminSvc::UpdateMassListingStatus":
            for i in data["ListingIDs"]:
                by_id[i]["Statusid"] = data["NewStatusID"]
            return {}
        if method == "AdminSvc::TransferListingOwnership":
            for i in data["Listings"]:
                by_id[i]["OwnerID"] = data["ToUserID"]
            return {}
        if method == "AdminSvc::MassServiceAgentUpdate":
            for i in data["Listings"]:
                self.agents.setdefault(i, {})["ServiceAgent"] = data["ToUserID"]
            return {"ListingsUpdated": len(data["Listings"])}
        if method == "AdminSvc::CustomerDetails":
            record = self.contacts.get(int(params["id"]))
            return [copy.deepcopy(record)] if record else []
        if method == "AdminSvc::UpdateCustomer":
            self.contacts[data["Customerid"]] = copy.deepcopy(data)
            return {"ID": data["Customerid"]}
        raise NotImplementedError(method)

    def listing_notes(self, listing_id):
        return [{"Note": n} for n in self.notes.get(listing_id, [])]

    def listing_photos(self, listing_id):
        return [{"ID": i, "Url": url} for i, url in enumerate(self.photos.get(listing_id, []))]

    def download(self, url):
        return self.files[url]

    def add_listing_note(self, listing_id, text):
        self.calls.append(("add_listing_note", listing_id, text))

    def upload_photo(self, listing_id, content, filename):
        self.calls.append(("upload_photo", listing_id, filename))
        url = f"{self.base_url}/photos/{listing_id}/{len(self.photos.get(listing_id, []))}.jpg"
        self.photos.setdefault(listing_id, []).append(url)
        self.files[url] = content

    def listing_url(self, code):
        return f"https://crm.example/panel/edit/{code}"

    def get_listing(self, code):
        if str(code) not in self.listings:
            raise LookupError("Details for listing not found.")
        return copy.deepcopy(self.listings[str(code)])

    def delete_listing(self, listing_id, code):
        self.calls.append(("delete_listing", listing_id, code))
        self.listings[str(code)]["Statusid"] = 3
        return {"DeletedListings": [{"ListingCode": code}]}

    def delete_customer(self, customer_id, customer_code=None):
        self.calls.append(("delete_customer", customer_id))
        self.deleted_customers.append(customer_id)


def crm_record(listing, code="24000", listing_id=1, customer_id=77, remarks=None) -> dict:
    """A CRM listing as ListingDetailsFull returns it, made from ``listing`` (as if typed in the form)."""
    from app.processing.mapping import entrust_remarks, listing_payload

    payload = listing_payload(listing, owner_user_id=115, listing_code=code, customer_id=customer_id)
    entrust = {**payload["EntrustCust"], "Entrusmentid": 4242, "Listingid": listing_id,
               "Comments": entrust_remarks(listing) if remarks is None else remarks}
    return as_details({**payload, "ID": listing_id, "ListingCode": code, "EntrustCust": entrust})
