"""Places with the same name in different counties (processing/places.py): Αμπελόκηποι of Athens is not
Αμπελόκηποι of Thessaloniki."""

from app.models import Area
from app.processing.places import area_context, best_place, context_score, name_matches

ATHENS = Area(label="Αμπελόκηποι (Αθήνα)", name="Αμπελόκηποι", city="Αθήνα", county="Αττική - Αθήνα Κέντρο")
THESSALONIKI = Area(label="Αμπελόκηποι", name="Αμπελόκηποι", city="Αμπελόκηποι", county="Θεσσαλονίκη - Δυτικά Προάστια")

# xe.gr's place autocomplete (Google places): the plain "…, Ελλάδα" row is the Thessaloniki municipality.
XE_ROWS = [
    {"place_id": "thess", "main_text": "Αμπελόκηποι", "secondary_text": "Ελλάδα"},
    {"place_id": "athens", "main_text": "Αμπελόκηποι", "secondary_text": "Αθήνα, Ελλάδα"},
]
# spitogatos.gr's geography autocomplete: same name, different parents and levels.
SPITO_ROWS = [
    {"geographyId": 2901, "name": "Αμπελόκηποι", "level": 3, "fullName": "Αμπελόκηποι, Θεσσαλονίκη - Δυτικά",
     "searchNames": {"parentName": "Θεσσαλονίκη - Δυτικά"}},
    {"geographyId": 6002, "name": "Αμπελόκηποι", "level": 4, "fullName": "Αμπελόκηποι, Αθήνα - Κέντρο",
     "searchNames": {"parentName": "Αθήνα - Κέντρο"}},
]


def _xe(area):
    return best_place(XE_ROWS, area.name, area_context(area), name=lambda i: i["main_text"],
                      parent=lambda i: i["secondary_text"], tiebreak=lambda i: i["secondary_text"] != "Ελλάδα")["place_id"]


def _spito(area):
    return best_place(SPITO_ROWS, area.name, area_context(area), name=lambda i: i["name"],
                      parent=lambda i: f"{i['searchNames']['parentName']} {i['fullName']}", tiebreak=lambda i: i["level"])["geographyId"]


def test_same_name_places_follow_the_crm_county():
    assert _xe(ATHENS) == "athens" and _xe(THESSALONIKI) == "thess"
    assert _spito(ATHENS) == 6002 and _spito(THESSALONIKI) == 2901


def test_context_and_names():
    assert context_score(["Αττική - Αθήνα Κέντρο"], "Αθήνα, Ελλάδα", "Αμπελόκηποι") > 0
    assert context_score(["Αττική - Αθήνα Κέντρο"], "Θεσσαλονίκη - Δυτικά", "Αμπελόκηποι") == 0
    assert name_matches("Αμπελόκηποι", "αμπελοκηποι") == 2
    assert name_matches("Νέα Σμύρνη - Άνω", "Νέα Σμύρνη") == 1
    assert area_context(ATHENS) == ["Αττική - Αθήνα Κέντρο", "Αθήνα"]
