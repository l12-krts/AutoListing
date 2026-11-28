"""Telling apart places with the same name (Αμπελόκηποι in Athens, in Thessaloniki, in Patras…).

The CRM, xe.gr and spitogatos.gr all name the wider area a place is in ("Αττική - Αθήνα Κέντρο",
"Αθήνα, Ελλάδα", "Αθήνα - Κέντρο", "Περιφερειακή ενότητα Κεντρικού Τομέα Αθηνών"). ``context_score``
counts the place names two such texts share, comparing word stems so that Αθήνα, Αθηνών and ΑΘΗΝΑ
match while words like "Κέντρο" or "Βόρεια", which every city has, do not count.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

from .vocab import fold

# Endings Greek place names take in other cases: Αθήνα / Αθηνών / Αθήνας, Θεσσαλονίκη / Θεσσαλονίκης.
_ENDINGS = ("ΟΥΣ", "ΩΝ", "ΗΣ", "ΑΣ", "ΟΣ", "ΟΥ", "ΕΣ", "ΑΙ", "ΟΙ", "Α", "Η", "Ο", "Ι", "Υ", "Ω", "Σ")
# Stems of words that say where in a city, not which city.
_GENERIC = ("ΚΕΝΤΡ", "ΚΕΝΤΡΙΚ", "ΚΟΙ", "ΒΟΡΕΙ", "ΒΟΡΕΙΟ", "ΝΟΤΙ", "ΝΟΤΙΟ", "ΔΥΤΙΚ", "ΑΝΑΤΟΛΙΚ", "ΠΡΟΑΣΤΙ", "ΠΕΡΙΦ",
            "ΠΕΡΙΦΕΡΕΙ", "ΠΕΡΙΦΕΡΕΙΑΚ", "ΔΗΜ", "ΔΗΜΟΙ", "ΕΝΟΤΗΤ", "ΤΟΜΕ", "ΕΛΛΑΔ", "GREECE", "ΝΟΜ", "ΝΗΣΙ",
            "ΝΗΣ", "ΑΝ", "ΚΑΤ", "ΝΕ", "ΠΑΛΑΙ", "ΑΓΙ", "ΚΟΙΝΟΤΗΤ", "ΠΟΛ", "ΠΟΛΗ", "ΠΕΡΙΟΧ")
# A county named after its region also stands for the region's main city.
_ALIASES = {"ΑΤΤΙΚ": {"ΑΘΗΝ", "ΠΕΙΡΑΙ", "ΠΕΙΡΑ"}}


def stem(word: str) -> str:
    word = fold(word)
    for ending in _ENDINGS:
        if len(word) - len(ending) >= 3 and word.endswith(ending):
            return word[: -len(ending)]
    return word


def stems(*texts: Optional[str]) -> set[str]:
    """Place-name stems in the texts, without the generic words (and with aliases added)."""
    out: set[str] = set()
    for text in texts:
        for word in re.split(r"[^\wΑ-Ωα-ωΆ-Ώά-ώ]+", text or ""):
            s = stem(word)
            if len(s) < 3 or s.isdigit() or s in _GENERIC:
                continue
            out.add(s)
            out |= _ALIASES.get(s, set())
    return out


def context_score(context: Iterable[str] | str | None, candidate: Optional[str], name: Optional[str] = None) -> int:
    """How many place names ``candidate`` (an autocomplete row's parent text, a CRM path) shares with
    ``context`` (what is known about where the place is). The place's own ``name`` is not counted."""
    if isinstance(context, str) or context is None:
        context = [context or ""]
    own = stems(name)
    return len((stems(*context) - own) & (stems(candidate) - own))


def name_matches(name: Optional[str], term: Optional[str]) -> int:
    """2 when ``name`` is ``term``, 1 when it is one part of a combined name ("Αμπελόκηποι - Πεντάγωνο"
    for "Αμπελόκηποι"), 0 otherwise."""
    if not name or not term:
        return 0
    if fold(name) == fold(term):
        return 2
    return 1 if fold(term) in {fold(part) for part in re.split(r"\s+-\s+|/", name)} else 0


def best_place(items: list, term: str, context: list[str], name, parent, tiebreak=lambda item: 0):
    """The autocomplete row for ``term`` that best fits ``context`` (the area's county and city): rows named
    ``term`` (or with it as part of their name), most shared place names first, then an exact name,
    then ``tiebreak`` (lower first). None when no row is named ``term``."""
    rows = []
    for index, item in enumerate(items or []):
        match = name_matches(name(item), term)
        if match:
            score = context_score(context, parent(item), term)
            rows.append(((-score, -match, tiebreak(item), index), item))
    if not rows:
        return None
    rows.sort(key=lambda row: row[0])
    best_key, best = rows[0]
    if best_key[1] == -1 and any(key[0] == best_key[0] and key[1] == -2 for key, _ in rows):
        return next(item for key, item in rows if key[0] == best_key[0] and key[1] == -2)
    return best


def area_context(area) -> list[str]:
    """What is known about where a search area is: its CRM county and city (when it is a neighbourhood)."""
    return [text for text in (getattr(area, "county", None), area.city if area.city != area.name else None) if text]
