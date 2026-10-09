"""In-memory stand-in for the CRM client, so pipeline logic is tested without touching the live CRM."""

from __future__ import annotations

LOCATIONS = {
    "ΧΑΛΑΝΔΡΙ": [
        {"ID": 246, "Description": "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΒΟΡΕΙΑ ΠΡΟΑΣΤΙΑ > ΧΑΛΑΝΔΡΙ", "Region": 2, "County": 11, "City": 1107,
         "District": None, "CityDescription": "Χαλάνδρι", "CountyDescription": "Αττική - Βόρεια Προάστια", "DistrictDescription": None},
        {"ID": 2061, "Description": "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΒΟΡΕΙΑ ΠΡΟΑΣΤΙΑ > ΧΑΛΑΝΔΡΙ > ΑΓΙΑ ΑΝΝΑ", "Region": 2, "County": 11,
         "City": 1107, "District": 82, "CityDescription": "Χαλάνδρι", "CountyDescription": "Αττική - Βόρεια Προάστια",
         "DistrictDescription": "Αγία Άννα"},
    ],
}


class FakeCRM:
    def __init__(self, customers=None, customer_listings=None):
        self.user_id = 115
        self.calls: list[tuple] = []
        self.customers = customers or {}  # phone -> [customer]
        self._customer_listings = customer_listings or {}  # customer id -> [listing]
        self.listings: dict[str, dict] = {}  # code -> listing
        self.counter = 25588
        self.deleted_customers: list[int] = []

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
        self.listings[code] = {"ID": 600000 + self.counter, "ListingCode": code, "Statusid": payload["Statusid"]}
        return {"ID": 600000 + self.counter, "ListingCode": code}

    def add_listing_note(self, listing_id, text):
        self.calls.append(("add_listing_note", listing_id, text))

    def upload_photo(self, listing_id, content, filename):
        self.calls.append(("upload_photo", listing_id, filename))

    def listing_url(self, code):
        return f"https://crm.example/panel/edit/{code}"

    def get_listing(self, code):
        return self.listings.get(str(code), {})

    def delete_listing(self, listing_id, code):
        self.calls.append(("delete_listing", listing_id, code))
        self.listings[str(code)]["Statusid"] = 3
        return {"DeletedListings": [{"ListingCode": code}]}

    def delete_customer(self, customer_id, customer_code=None):
        self.calls.append(("delete_customer", customer_id))
        self.deleted_customers.append(customer_id)
