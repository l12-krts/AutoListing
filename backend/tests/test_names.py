"""Owner names for new CRM contacts: Greeklish → Greek capitals + gender (processing/names.py, name_model.py)."""

import hashlib
import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from app import name_model as nm
from app.models import Owner
from app.processing import names
from app.processing.mapping import contact_name, customer_payload
from app.processing.normalize import normalize


def test_spellings_follow_greeklish():
    assert names.can_spell("georgios", "ΓΕΩΡΓΙΟΣ")
    assert names.can_spell("ioannou", "ΙΩΑΝΝΟΥ")
    assert names.can_spell("Psarrou", "ΨΑΡΡΟΥ")
    assert names.can_spell("Kyriakidis", "ΚΥΡΙΑΚΙΔΗΣ")
    assert names.can_spell("Bakas", "ΜΠΑΚΑΣ")
    assert not names.can_spell("kon", "ΠΑΠΑΔΟΠΟΥΛΟΥ")  # the model cannot invent a surname
    assert not names.can_spell("Psarrou", "ΠΣΑΡΡΟΥ")  # "ps" is always Ψ
    assert not names.can_spell("Kyriakidis", "ΚΥΡΙΑΚΙΔΙΣ")  # "-is" is written -ΗΣ
    assert not names.can_spell("Bakas", "ΒΑΚΑΣ")  # a leading "b" is ΜΠ


def test_first_names_come_from_the_list():
    assert names.first_name_choices("Dimitris") == ("ΔΗΜΗΤΡΗΣ",)
    assert names.first_name_choices("giorgos") == ("ΓΙΩΡΓΟΣ",)
    assert names.first_name_choices("Μαρία") == ("ΜΑΡΙΑ",)
    assert names.first_name_choices("Ioannou") == ()  # a surname
    assert names.first_name_choices("Κ.") == ()


def test_surnames_keep_the_spelling_of_the_first_name_they_are_built_on():
    assert ("ΘΕΟΔΩΡ", 7) in names.surname_stems("Theodorou")
    assert ("ΑΝΤΩΝΙ", 6) in names.surname_stems("Antoniadis")
    assert ("ΠΑΠΑΓΕΩΡΓΙ", 10) in names.surname_stems("Papageorgiou")
    assert names.surname_stems("Zervas") == ()


def test_owner_words():
    assert names.owner_words(Owner(first_name="maria", last_name="kon")) == (["maria"], ["kon"])
    assert names.owner_words(Owner(name="georgios ioannou")) == (["georgios"], ["ioannou"])
    # surname typed in the first-name field
    assert names.owner_words(Owner(first_name="Ioannou", last_name="Georgios")) == (["Georgios"], ["Ioannou"])
    assert names.owner_words(Owner(first_name="Ιδιώτης")) == ([], [])
    assert names.owner_words(Owner(phone="6900000000")) == ([], [])


def test_short_and_abbreviated_surnames_are_not_surnames():
    assert all(map(names.is_short_surname, ["kon", "Κ.", "P", "Mich.", "Παπ"]))
    assert not any(map(names.is_short_surname, ["Kons", "Ioannou", "Ζέρβας"]))


def test_rule_based_without_the_model():
    assert names.rule_based(["maria"], ["kon"]).as_json() == {"name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}
    # a Greek owner's name is all in Greek, never a Greek first name with a Latin surname
    assert names.rule_based(["georgios"], ["ioannou"]).as_json() == {"name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}
    assert names.rule_based(["Αλεξ"], ["Πέτρου"]).as_json() == {"name": "ΑΛΕΞ", "lastname": "ΠΕΤΡΟΥ", "gender": None}
    assert names.rule_based(["Euaggelos"], ["Zervas"]).as_json() == {"name": "ΕΥΑΓΓΕΛΟΣ", "lastname": "ΖΕΡΒΑΣ", "gender": "male"}
    assert names.rule_based(["Kostas"], ["Papageorgiou"]).as_json()["lastname"] == "ΠΑΠΑΓΕΩΡΓΙΟΥ"
    assert names.rule_based(["Dimitrhs"], ["Nikolaidhs"]).as_json()["lastname"] == "ΝΙΚΟΛΑΙΔΗΣ"
    assert names.rule_based(["Chrysa"], ["Bakas"]).as_json()["lastname"] == "ΜΠΑΚΑΣ"


def test_greek_spelling_without_the_model():
    assert names.to_greek("Ioannou", surname=True) == "ΙΩΑΝΝΟΥ"
    assert names.to_greek("Theodorou", surname=True) == "ΘΕΟΔΩΡΟΥ"
    assert names.to_greek("Mitsotakh", surname=True) == "ΜΙΤΣΟΤΑΚΗ"
    assert names.to_greek("Papadopoulou-Ioannou", surname=True) == "ΠΑΠΑΔΟΠΟΥΛΟΥ-ΙΩΑΝΝΟΥ"
    assert names.to_greek("Ζέρβας") == "ΖΕΡΒΑΣ"


def test_gender_of_names_the_list_does_not_have():
    # women were addressed as Κύριε when the first name was not in the list
    assert names.guess_gender("ΒΙΚΥ", "ΛΑΜΠΡΟΥ") == "female"
    assert names.guess_gender("ΜΑΡΓΙΕΤΤΑ", None) == "female"
    assert names.guess_gender("ΑΠΟΣΤΟΛΗΣ", "ΙΩΑΝΝΟΥ") == "male"
    assert names.guess_gender(None, "ΜΗΤΣΟΤΑΚΗ") == "female"  # from the surname when there is no first name
    assert names.guess_gender(None, "ΠΑΠΑΔΟΠΟΥΛΟΥ") == "female"
    assert names.guess_gender(None, "ΙΩΑΝΝΟΥ") is None  # men have it too
    assert names.guess_gender("JOHN", "ADAMS", foreign=True) is None
    assert names.rule_based(["Margietta"], []).as_json() == {"name": "ΜΑΡΓΙΕΤΤΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}
    assert names.rule_based(["Vicky"], ["Papadopoulou"]).gender == "female"


def test_foreign_names_are_recognised():
    assert all(map(names.looks_foreign, ["adams", "Smith", "Brown", "Sophie", "Ivanova", "Popescu", "Kowalski"]))
    # Greek names, Greeklish "h" for Η, listed first names ending in a consonant
    assert not any(map(names.looks_foreign, ["Ioannou", "Dimitrhs", "Nikolaidhs", "Michail", "Avraam", "Peter"]))
    assert names.forced_origin(["john"], ["adams"]) is False
    assert names.forced_origin(["Alex"], ["Petrou"]) is True  # a Greek surname ending
    assert names.forced_origin(["Γιάννης"], []) is True
    assert names.forced_origin(["Peter"], ["Miller"]) is None  # the model tells
    assert names.forced_origin(["Anna"], []) is True  # a Greek first name and nothing else
    assert names.forced_origin(["Effie"], ["Mitsotaki"]) is True  # a Greek surname beats a foreign-looking name
    assert names.forced_origin(["Margietta"], []) is True  # one name, nothing foreign about it
    assert names.forced_origin(["Euaggelos"], ["Zervas"]) is True


def test_rule_based_keeps_foreign_names_in_latin_capitals():
    john = names.rule_based(["john"], ["adams"])
    assert john.as_json() == {"name": "JOHN", "lastname": "ADAMS", "gender": None} and john.foreign
    assert names.rule_based(["Maria"], ["Smith"]).as_json() == {"name": "MARIA", "lastname": "SMITH", "gender": "female"}
    assert names.rule_based(["José"], ["Müller-Brown"]).as_json() == {"name": "JOSE", "lastname": "MULLER-BROWN", "gender": None}
    assert not names.rule_based(["georgios"], ["ioannou"]).foreign


def test_grammar_limits_the_answer():
    grammar = names.grammar(["maria"], ["kon"])
    assert 'lastname\\": " ( "\\"ΙΔΙΩΤΗΣ\\"" )' in grammar  # no surname to write
    assert 'gender\\": " ( "\\"female\\"" )' in grammar  # ΜΑΡΙΑ is a listed female name
    assert '"ΜΑΡΙΑ"' in grammar
    # a long surname must be written; ΙΔΙΩΤΗΣ is not an option
    assert "ΙΔΙΩΤΗΣ" not in names.grammar(["georgios"], ["ioannou"])
    # a 4-letter surname may be an abbreviation: the model decides
    assert "ΙΔΙΩΤΗΣ" in names.grammar(["maria"], ["kons"])
    # a name that cannot be Greek: only the letter-by-letter answer
    foreign = names.grammar(["john"], ["adams"])
    assert '"false, ' in foreign and '"true, ' not in foreign and '"JOHN"' in foreign and '"ADAMS"' in foreign
    assert "ΤΖ" not in foreign  # no Greek spelling is offered
    assert '"true, ' in names.grammar(["Alex"], ["Petrou"]) and '"false, ' not in names.grammar(["Alex"], ["Petrou"])
    both = names.grammar(["Peter"], ["Miller"])  # the model says whether he is Greek
    assert '"true, ' in both and '"false, ' in both


@pytest.mark.parametrize("first,last", [
    (["georgios"], ["ioannou"]), (["maria"], ["kon"]), (["Νίκος"], []), ([], ["Papadopoulou-Ioannou"]),
    (["Alex"], ["Petrou"]), (["Ιδιώτης?!"], ["O'Neil"]), (["x"], ["8eodorou"]), (["john"], ["adams"]),
    (["Peter"], ["Miller"]),
])
def test_grammar_is_valid_gbnf(first, last):
    llama_cpp = pytest.importorskip("llama_cpp")
    assert llama_cpp.LlamaGrammar.from_string(names.grammar(first, last), verbose=False)


def test_answer_parsing():
    result = names.parse_answer('{"greek": true, "name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}')
    assert (result.first, result.last, result.gender, result.source) == ("ΜΑΡΙΑ", "ΙΔΙΩΤΗΣ", "female", "model")
    assert not result.foreign
    assert names.parse_answer('{"greek": false, "name": "JOHN", "lastname": "ADAMS", "gender": "male"}').foreign
    assert names.parse_answer('{"name": null, "lastname": "ΙΔΙΩΤΗΣ", "gender": null}').first is None


def test_owner_name_uses_the_model_and_falls_back(monkeypatch):
    model = nm.NameModel()
    monkeypatch.setattr(model, "is_ready", lambda: True)
    monkeypatch.setattr(model, "ask", lambda first, last: names.OwnerName("ΓΕΩΡΓΙΟΣ", "ΙΩΑΝΝΟΥ", "male", "model"))
    assert model.owner_name(Owner(name="georgios ioannou")).as_json() == {
        "name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}

    # a first name the list does not have: the gender follows how Greek names end, not the model's guess
    monkeypatch.setattr(model, "ask", lambda first, last: names.OwnerName("ΒΙΚΥ", "ΛΑΜΠΡΟΥ", "male", "model"))
    assert model.owner_name(Owner(name="Viky Lamprou")).gender == "female"

    def broken(first, last):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(model, "ask", broken)
    assert model.owner_name(Owner(name="maria kon")).source == "rules"
    assert model.owner_name(Owner(phone="6900000000")).as_json() == {"name": None, "lastname": "ΙΔΙΩΤΗΣ", "gender": None}


def test_contact_uses_the_written_name_and_salutation(spitogatos_raw, xe_raw):
    owner = Owner(first_name="georgios", last_name="ioannou", crm_first_name="ΓΕΩΡΓΙΟΣ", crm_last_name="ΙΩΑΝΝΟΥ", gender="male")
    assert contact_name(owner) == ("@ΙΩΑΝΝΟΥ", "ΓΕΩΡΓΙΟΣ")
    assert contact_name(Owner(first_name="maria", last_name="kon", crm_first_name="ΜΑΡΙΑ", crm_last_name="ΙΔΙΩΤΗΣ")) == ("@ΙΔΙΩΤΗΣ", "ΜΑΡΙΑ")

    listing = normalize("spitogatos", spitogatos_raw[0])
    for gender, salutation in (("male", 0), ("female", 1), (None, 2)):  # Κύριε, Κυρία, Άνευ
        listing.owner.gender = gender
        assert customer_payload(listing)["SalutationID"] == salutation
    assert customer_payload(normalize("xe", xe_raw[0]))["SalutationID"] == 2  # no name → Άνευ


# -- download ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, body: bytes, status: int):
        self.body, self.status_code = body, status

    def iter_bytes(self, size):
        for i in range(0, len(self.body), 3):
            yield self.body[i:i + 3]


def _fake_server(monkeypatch, content: bytes, requests: list):
    @contextmanager
    def stream(method, url, headers=None, **kwargs):
        requests.append(headers or {})
        start = int(headers["Range"].split("=")[1].rstrip("-")) if headers and "Range" in headers else 0
        yield FakeResponse(content[start:], 206 if start else 200)

    monkeypatch.setattr(nm.httpx, "stream", stream)


@pytest.fixture
def model_files(monkeypatch, tmp_path):
    content = b"pretend this is a gguf model"
    monkeypatch.setattr(nm, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(nm, "MODEL_PATH", tmp_path / "model.gguf")
    monkeypatch.setattr(nm, "MODEL_SIZE", len(content))
    monkeypatch.setattr(nm, "MODEL_SHA256", hashlib.sha256(content).hexdigest())
    return content


def _wait(model):
    model._thread.join(timeout=10)
    return model.status()


def test_download_resumes_and_checks_the_file(monkeypatch, model_files):
    requests: list = []
    _fake_server(monkeypatch, model_files, requests)
    model = nm.NameModel()
    model.part_path.write_bytes(model_files[:10])  # an earlier download stopped here
    assert model.status()["state"] == "missing" and model.status()["downloaded"] == 10
    model.start_download()
    status = _wait(model)
    assert status["state"] == "ready" and status["downloaded"] == len(model_files)
    assert requests == [{"Range": "bytes=10-"}]
    assert nm.MODEL_PATH.read_bytes() == model_files and not model.part_path.exists()
    assert model.remove()["state"] == "missing" and not nm.MODEL_PATH.exists()


def test_download_with_a_bad_checksum_is_thrown_away(monkeypatch, model_files):
    _fake_server(monkeypatch, b"x" * len(model_files), [])
    model = nm.NameModel()
    model.start_download()
    status = _wait(model)
    assert status["state"] == "error" and "Checksum" in status["error"]["details"]
    assert not nm.MODEL_PATH.exists() and not model.part_path.exists()


# -- the real model (opt-in: AUTOLISTING_NAME_MODEL=<path to the downloaded .gguf>) ------

@pytest.mark.skipif(not os.environ.get("AUTOLISTING_NAME_MODEL"), reason="set AUTOLISTING_NAME_MODEL to the model file")
@pytest.mark.parametrize("first,last,expected", [
    ("georgios", "ioannou", {"name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}),
    ("maria", "kon", {"name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}),
    ("Vasiliki", "Theodorou", {"name": "ΒΑΣΙΛΙΚΗ", "lastname": "ΘΕΟΔΩΡΟΥ", "gender": "female"}),
    ("Papadakis", "Manolis", {"name": "ΜΑΝΩΛΗΣ", "lastname": "ΠΑΠΑΔΑΚΗΣ", "gender": "male"}),
    ("Νίκος", "Κ.", {"name": "ΝΙΚΟΣ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "male"}),
    ("john", "adams", {"name": "JOHN", "lastname": "ADAMS", "gender": "male"}),
    ("Peter", "Miller", {"name": "PETER", "lastname": "MILLER", "gender": "male"}),
    ("Emma", "Watson", {"name": "EMMA", "lastname": "WATSON", "gender": "female"}),
])
def test_real_model(monkeypatch, first, last, expected):
    monkeypatch.setattr(nm, "MODEL_PATH", Path(os.environ["AUTOLISTING_NAME_MODEL"]))
    result = nm.name_model.owner_name(Owner(first_name=first, last_name=last))
    assert result.source == "model" and result.as_json() == expected
