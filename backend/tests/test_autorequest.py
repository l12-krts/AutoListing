"""AutoRequest: buyer requests read from text / link parameters and saved as CRM requests (fake CRM, no network)."""

import copy
from datetime import date
from pathlib import Path

import pytest

from app import autorequest
from app.autorequest import SaveRequest
from app.config import Settings
from app.errors import AppError
from app.ledger import Ledger
from app.processing import request_text
from app.processing.request_text import fill_from_model, from_params, parse_text
from tests.fakes import FakeCRM

TODAY = date(2026, 11, 29)

# Anonymised: fake name, phone and e-mail.
SPITOGATOS = """Αίτηση ζήτησης ακινήτου από επισκέπτη του Spitogatos Network - React Real Estate

Κωδικός αίτησης: 520208

Ημερομηνία Υποβολής: 28/11/2026

Στοιχεία επικοινωνίας: Μαρία Παπαδάκη, 6900000001, maria.test@example.com

Ο χρήστης ψάχνει ακίνητο με τα εξής στοιχεία: Διαμέρισμα, προς πώληση, 430.000 €, 110τ.μ., Χαλάνδρι (Αθήνα - Βόρεια Προάστια)

Μήνυμα: Ενδιαφέρομαι για διαμέρισμα από 105-140 τμ
Με 3 δωμάτια στις περιοχές Χαλάνδρι , Αγια Παρασκευη , Χολαργός , Παπαγου χρονολογίας από το 2010 έως σήμερα"""


def _loc(id_, city_id, city, county_id=11, county="Αττική - Βόρεια Προάστια", region=2, district_id=None, district=None):
    path = f"ΑΤΤΙΚΗ > {county.upper()} > {city.upper()}" + (f" > {district.upper()}" if district else "")
    return {"ID": id_, "Description": path, "Region": region, "County": county_id, "City": city_id, "District": district_id,
            "CityDescription": city, "CountyDescription": county, "DistrictDescription": district}


PLACES = [
    _loc(246, 1107, "Χαλάνδρι"), _loc(2061, 1107, "Χαλάνδρι", district_id=82, district="Αγία Άννα"),
    _loc(224, 10, "Αγία Παρασκευή"),
    {**_loc(1253, 439, "Καλαμπάκι", county_id=19, county="Δράμα", region=1, district_id=213, district="Αγία Παρασκευή"),
     "Description": "ΑΝΑΤΟΛΙΚΗ ΜΑΚΕΔΟΝΙΑ > ΔΡΑΜΑ > ΚΑΛΑΜΠΑΚΙ > ΑΓΙΑ ΠΑΡΑΣΚΕΥΗ"},
    _loc(247, 1120, "Χολαργός"), _loc(240, 826, "Παπάγου"), _loc(2400, 710, "Νέα Σμύρνη", county_id=13, county="Αττική - Νότια Προάστια"),
    _loc(250, 810, "Νέο Ψυχικό"), _loc(251, 600, "Μαρούσι"), _loc(252, 200, "Βριλήσσια"), _loc(253, 610, "Μελίσσια"),
    _loc(254, 700, "Νέα Ιωνία", county_id=12, county="Αττική - Δυτικά Προάστια"),
    _loc(255, 300, "Γέρακας", county_id=14, county="Αττική - Ανατολικά Προάστια"),
    _loc(2100, 1107, "Χαλάνδρι", district_id=95, district="Κάτω Χαλάνδρι"),
    {**_loc(9, None, "x", county_id=9, county="Αττική - Αθήνα Κέντρο"), "Description": "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΑΘΗΝΑ ΚΕΝΤΡΟ > ΑΘΗΝΑ",
     "City": 1, "CityDescription": "Αθήνα"},
    {"ID": 20, "Description": "ΑΤΤΙΚΗ > ΑΤΤΙΚΗ - ΒΟΡΕΙΑ ΠΡΟΑΣΤΙΑ", "Region": 2, "County": 11, "City": None, "District": None,
     "CityDescription": None, "CountyDescription": "Αττική - Βόρεια Προάστια", "DistrictDescription": None},
]
AGENTS = [{"UserID": 115, "Name": "AUTOLISTING "}, {"UserID": 150, "Name": "ΚΑΡΑΤΑΣΙΟΣ "}, {"UserID": 152, "Name": "ΓΡΑΜΜΑΤΕΑΣ "},
          {"UserID": 160, "Name": "ΔΟΚΙΜΟΣ ΝΙΚΟΣ"}]


class RequestCRM(FakeCRM):
    """The fake CRM with places, contacts and requests."""

    def __init__(self, customers=None):
        super().__init__(customers=customers)
        self.requests: dict[int, dict] = {}
        self.next_request = 500000
        self.next_customer = 9000
        self.fail_request = False
        self.match_owners = [160]
        self.transfers: list[tuple] = []

    def call(self, method, data=None, http="POST", params=None, retries=2):
        if method == "AdminSvc::GetAgents":
            return AGENTS
        return super().call(method, data, http, params, retries)

    def transfer_requests(self, request_ids, agent_id):
        self.transfers.append((list(request_ids), agent_id))
        for i in request_ids:
            self.requests[i]["OwnerID"] = agent_id

    def search_locations(self, term, lang="el"):
        from app.processing.vocab import fold

        return [p for p in PLACES if fold(term) in fold(p["Description"])]

    def create_customer(self, payload):
        self.next_customer += 1
        self.contacts[self.next_customer] = {**copy.deepcopy(payload), "Customerid": self.next_customer}
        return self.next_customer

    def customer_record(self, customer_id):
        return copy.deepcopy(self.contacts.get(customer_id, {"Customerid": customer_id}))

    def request_url(self, request_id):
        return f"{self.base_url}/panel/requests/{request_id}"

    def create_request(self, payload):
        assert payload["ID"] == -1
        if self.fail_request:
            raise RuntimeError("CRM refused")
        self.next_request += 1
        self.requests[self.next_request] = copy.deepcopy(payload)
        return self.next_request

    def request_details(self, request_id):
        if request_id not in self.requests:
            return {}
        data = copy.deepcopy(self.requests[request_id])
        return {"Res": {"Id": request_id, "DateCreated": "2026-11-25T00:00:00Z", "Ownerid": data.get("OwnerID"), "Reqdata": data}}

    def search_requests(self, filters, status=-1):
        return [{"Id": i, "Reqdata": r, "ShortDescription": " 100τμ+", "DateCreated": "2026-11-01T00:00:00Z", "Agent": "X"}
                for i, r in self.requests.items() if r["Customer"].get("Customerid") == filters.get("CustomerID")]

    def request_matches(self, request_id):
        return [{"ID": i + 1, "ListingCode": str(24001 + i), "ItemTypeDescription": "Διαμέρισμα", "ListingCity": "Χαλάνδρι",
                 "ListingDistrict": "Πάτημα", "CurrentPrice": 400000, "Size": 110, "Statusid": 10, "ImagePath": "a/b.jpg",
                 "LastModifiedDate": f"2026-11-{20 - i:02d}T10:00:00Z", "OwnerID": owner}
                for i, owner in enumerate(self.match_owners)]

    def remove_request(self, request_id):
        self.requests.pop(request_id)


SETTINGS = Settings.model_construct(**{**Settings().model_dump(), "dry_run": False})


@pytest.fixture(autouse=True)
def own_ledger(tmp_path, monkeypatch):
    """Each test its own ledger (Ledger() is the shared one in the test data folder)."""
    monkeypatch.setattr("tests.test_autorequest.Ledger", lambda: autorequest.Ledger(tmp_path / "ledger.db"))


# -- reading the text -----------------------------------------------------------------

def test_spitogatos_request_line_then_message_wins():
    d = parse_text(SPITOGATOS, TODAY)
    assert (d.source, d.source_code, d.submitted) == ("spitogatos", "520208", "2026-11-28")
    assert (d.name, d.phone, d.email) == ("Μαρία Παπαδάκη", "6900000001", "maria.test@example.com")
    assert d.listing_type == "sale" and d.property_types == ["apartment", "floor_apartment"]
    assert (d.price_min, d.price_max) == (None, 430000)  # the form's price is the most they pay
    assert (d.size_min, d.size_max) == (105, 140)  # the message's range beats the form's 110
    assert d.areas == ["Χαλάνδρι", "Αγια Παρασκευη", "Χολαργός", "Παπαγου"]
    assert d.area_context == "Αθήνα - Βόρεια Προάστια"
    assert (d.bedrooms_min, d.year_min) == (3, 2010)
    assert d.notes.splitlines()[0] == "28/11/26 Ζήτηση από Spitogatos (κωδ. 520208)"
    assert d.notes.splitlines()[2].startswith("Μήνυμα: Ενδιαφέρομαι")


def test_spitogatos_form_size_without_message():
    text = SPITOGATOS.split("Μήνυμα:")[0]
    d = parse_text(text, TODAY)
    assert (d.size_min, d.size_max, d.price_max) == (110, None, 430000)
    assert d.areas == ["Χαλάνδρι"] and d.message is None


@pytest.mark.parametrize("text, expected", [
    ("ζητάει 3άρι Χαλάνδρι έως 350κ, Μαρία 6912345678",
     {"name": "Μαρία", "phone": "6912345678", "price_max": 350000, "bedrooms_min": 2, "listing_type": "sale",
      "area_guesses": ["Χαλάνδρι"]}),
    ("Κώστας 6944444444 θέλει να νοικιάσει μεζονέτα στο Μαρούσι ή Κηφισιά, 1500-2000€, τουλάχιστον 150 τμ, με parking, "
     "όχι ισόγειο, κατοικίδιο σκύλος",
     {"listing_type": "rent", "property_types": ["maisonette"], "price_min": 1500, "price_max": 2000, "size_min": 150,
      "areas": ["Μαρούσι", "Κηφισιά"], "floor_min": 1, "parking": True, "pets": True}),
    ("Ψάχνει οικόπεδο σε Ντράφι έως 1,2 εκ. τηλ 2106000000",
     {"property_types": ["plot"], "price_max": 1200000, "areas": ["Ντράφι"], "phone": "2106000000"}),
    ("θέλει διαμέρισμα 80-100 τ.μ. με 2 υπνοδωμάτια και 2 μπάνια, κατασκευή μετά το 2005, ασανσέρ, αποθήκη",
     {"size_min": 80, "size_max": 100, "bedrooms_min": 2, "bathrooms_min": 2, "year_min": 2005, "elevator": True,
      "storage": True}),
    ("αγορά γραφείου έως 200.000 € στο Μαρούσι", {"property_types": ["office"], "price_max": 200000, "listing_type": "sale"}),
])
def test_free_notes(text, expected):
    d = parse_text(text, TODAY)
    assert d.source == "notes"
    for key, value in expected.items():
        assert getattr(d, key) == value, key


def test_no_type_is_guessed_as_apartment_and_said():
    d = parse_text("Ζητάει κάτι στο Χαλάνδρι έως 300.000", TODAY)
    assert d.property_types == ["apartment", "floor_apartment"] and "property_types" in d.guessed


def test_link_parameters():
    d, unknown, agent = from_params({"name": "Νίκος Τεστ", "tel": "+30 690 000 0002", "type": "Μεζονέτα,Μονοκατοικία",
                                     "deal": "rent", "price_max": "1.200", "size": "90", "areas": ["Χαλάνδρι, Βριλήσσια"],
                                     "bedrooms": "2", "parking": "1", "agent": "Γεωργίου", "utm_source": "x",
                                     "message": "από το 2000 και μετά"}, TODAY)
    assert (d.source, d.name, d.phone, d.listing_type) == ("link", "Νίκος Τεστ", "6900000002", "rent")
    assert d.property_types == ["maisonette", "detached_house"]
    assert (d.price_max, d.size_min, d.bedrooms_min, d.parking) == (1200, 90, 2, True)
    assert d.areas == ["Χαλάνδρι", "Βριλήσσια"]
    assert d.year_min == 2000  # the message fills what the parameters leave empty
    assert unknown == ["utm_source"] and agent == "Γεωργίου"


def test_link_with_spitogatos_source_and_vocab_types():
    d, _, _ = from_params({"source": "spitogatos", "code": "520300", "type": "apartment", "price": "300k"}, TODAY)
    assert (d.source, d.source_code, d.property_types, d.price_max) == ("spitogatos", "520300", ["apartment"], 300000)


def test_model_grammar_compiles_and_only_facts_the_text_states_count():
    llama_cpp = pytest.importorskip("llama_cpp")
    llama_cpp.LlamaGrammar.from_string(request_text.model_grammar(), verbose=False)
    text = "Ζητάει κάτι στο Χαλάνδρι έως 300.000, 90 τμ, 3 υπνοδωμάτια, ενοικίαση, με ασανσέρ. Τηλ 6900000003"
    d = parse_text(text, TODAY)
    d.size_min = d.bedrooms_min = d.elevator = None  # as if the rules had missed them
    d.guessed.append("listing_type")
    facts = [
        {"field": "price_max", "quote": "έως 300.000", "value": 999},  # not the quote's number
        {"field": "price_min", "quote": "έως 300.000", "value": 300000},  # "έως" is a maximum
        {"field": "price_max", "quote": "Τηλ 6900000003", "value": 6900000003},  # the phone
        {"field": "size_min", "quote": "90 τμ", "value": 90},
        {"field": "bedrooms_min", "quote": "3 υπνοδωμάτια", "value": 3},
        {"field": "bathrooms_min", "quote": "3 υπνοδωμάτια", "value": 3},  # a number of bedrooms
        {"field": "elevator", "quote": "με ασανσέρ", "value": True},
        {"field": "parking", "quote": "με ασανσέρ", "value": True},  # the quote does not say it
        {"field": "listing_type", "quote": "ενοικίαση", "value": "rent"},
        {"field": "area", "quote": "στο Χαλάνδρι", "value": "Χαλάνδρι"},
        {"field": "area", "quote": "x", "value": ":[{"},
        {"field": "area", "quote": "Βριλήσσια", "value": "Βριλήσσια"},  # not in the text
        {"field": "property_type", "quote": "κάτι", "value": "villa"},
    ]
    rejected = fill_from_model(d, facts, text)
    assert d.price_max == 300000 and d.price_min is None
    assert (d.size_min, d.bedrooms_min, d.elevator, d.parking, d.listing_type) == (90, 3, True, None, "rent")
    assert d.property_types == ["apartment", "floor_apartment"]  # "κάτι" names no villa
    assert len(rejected) == 8
    assert set(d.from_model) == {"size_min", "bedrooms_min", "elevator", "listing_type"}


def test_model_answer_cut_short_keeps_its_complete_facts():
    raw = '[{"field": "size_min", "quote": "90 τμ", "value": 90}, {"field": "area", "quote": "στο Χα'
    assert request_text.parse_facts(raw) == [{"field": "size_min", "quote": "90 τμ", "value": 90}]
    assert request_text.parse_facts("") == []


def test_model_reads_only_messages_that_say_more_than_the_site():
    d = parse_text(SPITOGATOS, TODAY)
    assert request_text.model_text(d).startswith("Ενδιαφέρομαι")
    d.message = "Αναζητώ κατοικία προς ενοικίαση στις περιοχές Χαλάνδρι, Αγία Παρασκευή.... Παρακαλώ επικοινωνήστε " \
                "μαζί μου με προτάσεις ακινήτων που πληρούν αυτά τα κριτήρια εφόσον υπάρχουν διαθέσιμες επιλογές."
    assert request_text.model_text(d) is None


# -- the Spitogatos requests list -------------------------------------------------------

LIST = (Path(__file__).parent / "fixtures" / "spitogatos_requests_list.txt").read_text(encoding="utf-8")


def test_list_is_split_into_requests_with_the_sites_fields():
    drafts = request_text.parse_requests(LIST, TODAY)
    assert len(drafts) == 11
    first = drafts[0]
    assert (first.source, first.name, first.phone, first.email, first.submitted) == \
        ("spitogatos", "ΣΟΦΙΑ ΔΟΚΙΜΙΟΥ", "6900000101", "sofia.test@example.com", "2026-11-26")
    assert (first.listing_type, first.price_max, first.size_min, first.bedrooms_min, first.elevator) == ("rent", 900, 30, None, None)
    assert first.property_types == request_text.GENERIC_TYPES["residential"]  # "Κατοικία": the office's usual set
    assert first.areas == ["Παπάγου (Αθήνα - Βόρεια Προάστια)", "Χαλάνδρι (Αθήνα - Βόρεια Προάστια)",
                           "Χολαργός (Αθήνα - Βόρεια Προάστια)"]
    assert first.contact_hours == "Ολες τις ώρες" and first.dedupe_key == "spitogatos:6900000101:2026-11-26"
    assert "Διαθέσιμο προς: Ενοικίαση · Κατηγορία ακινήτου: Κατοικία" in first.notes


@pytest.mark.parametrize("index, types", [
    (1, ["warehouse"]),  # "Επαγγ. Στέγη, Αποθήκη" (and "Αναζητώ αποθήκη"): not a home with a storage room
    (2, ["detached_house"]),  # "Κατοικία, Μονοκατοικία"
    (6, ["apartment", "floor_apartment"]),  # "Κατοικία, Διαμέρισμα"
    (7, ["commercial_building"]),  # "Επαγγ. Στέγη, Κτίριο επαγγελματικών χώρων"
])
def test_list_categories(index, types):
    d = request_text.parse_requests(LIST, TODAY)[index]
    assert d.property_types == types
    assert d.storage is None


def test_list_office_marks_and_detailed_message():
    drafts = request_text.parse_requests(LIST, TODAY)
    assert [d.existing_request_id for d in drafts[3:5]] == [100001, 100002]
    assert drafts[3].name == "ΕΛΊΖΑ ΤΕΣΤΑΚΗ" and drafts[4].name == "ΡΟΔΗ ΔΟΚΙΜΗ"  # "$$" left out
    d = drafts[5]  # the message says more than the site's fields
    assert (d.listing_type, d.price_max, d.size_min, d.size_max) == ("sale", 260000, 78, 100)
    assert (d.bedrooms_min, d.floor_min, d.year_min) == (2, 1, 2000)
    assert (d.parking, d.elevator, d.autonomous_heating) == (True, True, True)
    assert d.area_guesses == ["Κάτω Χαλάνδρι", "Κάτω Χολαργός"]
    assert drafts[8].phone == "0037060000109"  # a foreign number keeps its country code


def test_list_places_keep_their_own_wider_place_and_message_places_stay_inside():
    crm = RequestCRM()
    d = request_text.parse_requests(LIST, TODAY)[3]
    p = autorequest.prepare(crm, Ledger(), d, use_model=False)
    assert [loc.label for loc in p.locations] == ["Αγία Παρασκευή", "Μαρούσι", "Χαλάνδρι", "Νέα Ιωνία"]
    assert p.duplicate is None  # request 100001 is not in this CRM
    d = request_text.parse_requests(LIST, TODAY)[7]  # "Βόρεια Προάστια" only; the message names "Αθήνα"
    d.area_guesses = ["Αθήνα"]
    p = autorequest.prepare(crm, Ledger(), d, use_model=False)
    assert [loc.label for loc in p.locations] == ["Αττική - Βόρεια Προάστια"]


def test_office_mark_is_the_request_saved_before():
    crm = RequestCRM()
    crm.requests[100001] = {"Customer": {"Customerid": 1}}
    d = request_text.parse_requests(LIST, TODAY)[3]
    p = autorequest.prepare(crm, Ledger(), d, use_model=False)
    assert p.duplicate["request_id"] == 100001 and p.duplicate["noted"]


# -- preparing against the CRM ----------------------------------------------------------

def test_prepare_matches_places_contact_and_agent():
    crm = RequestCRM()
    p = autorequest.prepare(crm, Ledger(), parse_text(SPITOGATOS, TODAY), agent="ΚΑΡΑΤΑΣΙΟΣ", use_model=False)
    assert [(loc.label, loc.city_id) for loc in p.locations] == [("Χαλάνδρι", 1107), ("Αγία Παρασκευή", 10), ("Χολαργός", 1120),
                                                                 ("Παπάγου", 826)]  # not Αγία Παρασκευή in Drama
    assert p.unmatched == []
    assert (p.contact.existing_id, p.contact.last_name, p.contact.first_name, p.contact.gender) == \
        (None, "ΠΑΠΑΔΑΚΗ", "ΜΑΡΙΑ", "female")
    assert p.agent_id == 150 and p.warnings == []


def test_prepare_reports_unknown_places_and_drops_wrong_guesses():
    crm = RequestCRM()
    p = autorequest.prepare(crm, Ledger(), parse_text("θέλει διαμέρισμα 90 τμ στις περιοχές Ν. Σμύρνη, Ατλαντίδα. "
                                                     "Γιώργος 6900000004", TODAY), use_model=False)
    assert [loc.label for loc in p.locations] == ["Νέα Σμύρνη"] and p.unmatched == ["Ατλαντίδα"]


def test_prepare_links_existing_contact_and_finds_duplicate():
    crm = RequestCRM(customers={"6900000001": [{"Customerid": 77, "Lastname": "ΠΑΠΑΔΑΚΗ", "Firstname": "ΜΑΡΙΑ"}]})
    led = Ledger()
    led.add_request(source="spitogatos", source_code="520208", dedupe_key="spitogatos:520208", summary="x",
                    crm_request_id=499000, crm_customer_id=77, customer_created=False)
    p = autorequest.prepare(crm, led, parse_text(SPITOGATOS, TODAY), use_model=False)
    assert (p.contact.existing_id, p.contact.existing_name) == (77, "ΠΑΠΑΔΑΚΗ ΜΑΡΙΑ")
    assert p.duplicate["request_id"] == 499000


def test_agent_names():
    agents = {155: "ΠΑΠΑΔΟΠΟΥΛΟΣ ΠΑΝΟΣ", 160: "ΓΕΩΡΓΙΟΥ ΜΑΡΙΑ", 170: "ΠΑΠΑΣ ΠΑΝΟΣ"}
    assert autorequest.match_agent(agents, "Παπαδόπουλος") == (155, None)
    assert autorequest.match_agent(agents, "πανος παπαδοπουλος") == (155, None)
    assert autorequest.match_agent(agents, "160") == (160, None)
    assert autorequest.match_agent(agents, "Πάνος") == (None, "Πάνος")  # two agents: not guessed
    assert autorequest.match_agent(agents, "999") == (None, "999")


# -- saving -----------------------------------------------------------------------------

def _body(crm, text=SPITOGATOS, **extra):
    p = autorequest.prepare(crm, Ledger(), parse_text(text, TODAY), use_model=False)  # noqa: F811
    fields = {"agent_id": 150, **extra}
    return SaveRequest(draft=p.draft, locations=p.locations, last_name=p.contact.last_name,
                       first_name=p.contact.first_name, gender=p.contact.gender, contact_id=p.contact.existing_id, **fields)


def test_save_creates_contact_and_request_like_the_form():
    crm = RequestCRM()
    led = Ledger()
    res = autorequest.save(crm, led, SETTINGS, _body(crm))
    payload = crm.requests[res["request_id"]]
    contact = crm.contacts[res["contact_id"]]
    assert res["contact_created"] and (contact["Lastname"], contact["Firstname"], contact["SalutationID"]) == ("ΠΑΠΑΔΑΚΗ", "ΜΑΡΙΑ", 1)
    assert (contact["Mobile"], contact["Email"], contact["SourceID"]) == ("6900000001", "maria.test@example.com", 30)
    assert payload["Customer"]["Customerid"] == res["contact_id"]
    assert (payload["OwnerID"], payload["Statusid"], payload["ListingTypeID"], payload["ItemCategory"]) == (150, 1, 1, 1)
    assert res["agent"] == {"id": 150, "name": "ΚΑΡΑΤΑΣΙΟΣ", "reason": "chosen", "matches": 0} and not crm.transfers
    assert payload["SpecificItemTypes"] == [1, 3]
    assert (payload["CurrentPricefrom"], payload["CurrentPriceto"], payload["Sizefrom"], payload["Sizeto"]) == (None, 430000, 105, 140)
    assert payload["Locations"][0] == {"Region": 2, "County": 11, "City": 1107, "District": None}
    assert payload["Tags"] == [{"ID": 6, "TypeID": 6, "TagValue": {"From": 3, "To": None}, "Description": "Υ/Δ"},
                               {"ID": 10, "TypeID": 6, "TagValue": {"From": 2010, "To": None}, "Description": "Κατασκευή"}]
    assert payload["Description"].startswith("28/11/26 Ζήτηση από Spitogatos (κωδ. 520208)")
    assert res["warnings"] == [] and res["matches"][0]["code"] == "24001"
    assert res["matches"][0]["photo"].endswith("/images/user/a/b.jpg.thumb")
    # The same site request again: the saved one, nothing new.
    again = autorequest.save(crm, led, SETTINGS, _body(crm))
    assert again["duplicate"] and again["request_id"] == res["request_id"] and len(crm.requests) == 1


def test_save_links_existing_contact_unchanged():
    crm = RequestCRM(customers={"6900000001": [{"Customerid": 77, "Lastname": "ΠΑΠΑΔΑΚΗ", "Firstname": "ΜΑΡΙΑ"}]})
    crm.contacts[77] = {"Customerid": 77, "Lastname": "ΠΑΠΑΔΑΚΗ", "Firstname": "ΜΑΡΙΑ"}
    res = autorequest.save(crm, Ledger(), SETTINGS, _body(crm))
    assert res["contact_id"] == 77 and not res["contact_created"]
    assert crm.contacts[77] == {"Customerid": 77, "Lastname": "ΠΑΠΑΔΑΚΗ", "Firstname": "ΜΑΡΙΑ"}


def test_save_checks_and_dry_run():
    crm = RequestCRM()
    body = _body(crm)
    with pytest.raises(AppError):
        autorequest.save(crm, Ledger(), SETTINGS, body.model_copy(update={"locations": []}))
    no_size = body.model_copy(deep=True)
    no_size.draft.size_min = None
    with pytest.raises(AppError):  # the form's rule: an active home request needs the smallest size
        autorequest.save(crm, Ledger(), SETTINGS, no_size)
    no_size.status_id = 9  # Προσωρινή is allowed without it
    dry = Settings.model_construct(**{**Settings().model_dump(), "dry_run": True})
    assert autorequest.save(crm, Ledger(), dry, no_size)["dry_run"] and not crm.requests and not crm.contacts


def test_failed_request_removes_the_new_contact():
    crm = RequestCRM()
    crm.fail_request = True
    with pytest.raises(RuntimeError):
        autorequest.save(crm, Ledger(), SETTINGS, _body(crm))
    assert crm.deleted_customers == [9001]


def test_delete_only_our_requests_and_unused_contacts():
    crm = RequestCRM()
    led = Ledger()
    res = autorequest.save(crm, led, SETTINGS, _body(crm))
    with pytest.raises(AppError):
        autorequest.delete(crm, led, 123)  # not in the ledger
    assert autorequest.delete(crm, led, res["request_id"]) == {"deleted": True, "contact_deleted": True}
    assert not crm.requests and crm.deleted_customers == [res["contact_id"]]


def test_agent_is_the_secretary_then_the_agent_of_most_matches():
    crm = RequestCRM()
    crm.match_owners = [150, 160, 160, 152]
    res = autorequest.save(crm, Ledger(), SETTINGS, _body(crm, agent_id=None))
    rid = res["request_id"]
    assert crm.transfers == [([rid], 160)]  # saved for ΓΡΑΜΜΑΤΕΑΣ (152), moved to the agent of 2 of 4 matches
    assert crm.requests[rid]["OwnerID"] == 160
    assert res["agent"] == {"id": 160, "name": "ΔΟΚΙΜΟΣ ΝΙΚΟΣ", "reason": "matches", "matches": 2}


def test_agent_tie_goes_to_the_newest_match_and_no_matches_stays_with_the_secretary():
    assert autorequest.busiest_agent([{"agent_id": 150}, {"agent_id": 160}, {"agent_id": 160}, {"agent_id": 150}]) == (150, 2)
    crm = RequestCRM()
    crm.match_owners = []
    res = autorequest.save(crm, Ledger(), SETTINGS, _body(crm, agent_id=None))
    assert crm.requests[res["request_id"]]["OwnerID"] == 152 and not crm.transfers
    assert res["agent"]["reason"] == "secretary"


def test_request_tags_and_types_only_requests_have():
    crm = RequestCRM()
    d = request_text.parse_requests(LIST, TODAY)[5]
    p = autorequest.prepare(crm, Ledger(), d, use_model=False)
    payload = autorequest.request_payload(SaveRequest(draft=p.draft, locations=p.locations), {"Customerid": 1}, 152)
    assert {"ID": 4, "TypeID": 2, "TagValue": "Αυτόνομη", "Description": "Θέρμανση"} in payload["Tags"]
    office = request_text.parse_text("ζητάει επαγγελματικό χώρο για γραφείο στο Χαλάνδρι 100 τμ", TODAY)
    payload = autorequest.request_payload(SaveRequest(draft=office, locations=p.locations), {"Customerid": 1}, 152)
    assert (payload["ItemCategory"], payload["SpecificItemTypes"]) == (2, [34, 22])
