"""Owner names for new CRM contacts: Greek capitals without accents, plus the gender that sets the contact's
Προσφώνηση (male = Κύριε, female = Κυρία, unknown = Άνευ).

Owners often type their name in Greeklish ("georgios ioannou"). A small local language model
(``app/name_model.py``) writes it in Greek, but it cannot invent a spelling: ``grammar`` only lets it write
Greek spellings of the letters it was given, ΙΔΙΩΤΗΣ for a missing or abbreviated surname, and a common
first name only as listed in ``greek_first_names`` (with its gender). A person who is not Greek ("john adams")
is written letter by letter instead (``FOREIGN_LETTERS``: ΤΖΩΗΝ ΑΔΑΜΣ); the model says which it is, unless
the words settle it (``forced_origin``). Without the model, ``rule_based`` keeps the old behaviour (capitals
of what the ad says, so Greeklish stays Latin), still uses the first-name list and writes names that cannot
be Greek letter by letter.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from ..models import Owner
from .greek_first_names import GENDER
from .vocab import strip_accents

PRIVATE_OWNER = "ΙΔΙΩΤΗΣ"  # surname of a contact whose surname we don't know

# Greeklish letter groups → the Greek spellings they can stand for (longest groups are tried too).
UNITS: dict[str, tuple[str, ...]] = {
    "th": ("Θ",), "ch": ("Χ",), "kh": ("Χ",), "ph": ("Φ",), "ps": ("Ψ",), "ks": ("Ξ",), "ts": ("ΤΣ",),
    "tz": ("ΤΖ",), "ou": ("ΟΥ",), "ei": ("ΕΙ", "Ι", "Η"), "oi": ("ΟΙ", "Ι"), "ai": ("ΑΙ", "Ε"),
    "av": ("ΑΥ", "ΑΒ"), "af": ("ΑΥ", "ΑΦ"), "ev": ("ΕΥ", "ΕΒ"), "ef": ("ΕΥ", "ΕΦ"), "mp": ("ΜΠ",),
    "nt": ("ΝΤ",), "mb": ("ΜΠ", "ΜΒ"), "gk": ("ΓΚ",), "gg": ("ΓΓ",), "ng": ("ΓΓ", "ΝΓ"), "nk": ("ΓΚ", "ΝΚ"),
    "a": ("Α",), "b": ("Β", "ΜΠ"), "c": ("Κ",), "d": ("Δ", "ΝΤ"), "e": ("Ε", "ΑΙ"), "f": ("Φ",),
    "g": ("Γ",), "h": ("Χ", "Η"), "i": ("Ι", "Η", "Υ", "ΕΙ"), "j": ("ΤΖ",), "k": ("Κ",), "l": ("Λ",),
    "m": ("Μ",), "n": ("Ν",), "o": ("Ο", "Ω"), "p": ("Π",), "q": ("Κ",), "r": ("Ρ",), "s": ("Σ",),
    "t": ("Τ",), "u": ("ΟΥ", "Υ"), "v": ("Β",), "w": ("Ω",), "x": ("Ξ", "Χ"), "y": ("Υ", "Ι", "Γ"),
    "z": ("Ζ",), "8": ("Θ",), "-": ("-",),
}
# How Greek names end, whatever the vowel the ad used: "-is" is almost always -ΗΣ, "-i" -Η, "-os" -ΟΣ.
ENDINGS = {
    "opoulos": "ΟΠΟΥΛΟΣ", "opoulou": "ΟΠΟΥΛΟΥ", "iadis": "ΙΑΔΗΣ", "iadi": "ΙΑΔΗ", "iadou": "ΙΑΔΟΥ",
    "idis": "ΙΔΗΣ", "idi": "ΙΔΗ", "idou": "ΙΔΟΥ", "akis": "ΑΚΗΣ", "aki": "ΑΚΗ", "is": "ΗΣ", "i": "Η",
    "os": "ΟΣ",
}
# Greeklish "b" is ΜΠ at the start of a word (Β is written "v"): "Bakas" → ΜΠΑΚΑΣ.
STARTS = {"b": "ΜΠ"}
# Surname prefixes put before a first-name stem: ΠΑΠΑ-ΓΕΩΡΓΙΟΥ, ΧΑΤΖΗ-ΔΗΜΗΤΡΙΟΥ, ΚΑΡΑ-ΓΙΑΝΝΗΣ.
SURNAME_PREFIXES = {"papa": "ΠΑΠΑ", "chatzi": "ΧΑΤΖΗ", "hatzi": "ΧΑΤΖΗ", "xatzi": "ΧΑΤΖΗ", "kara": "ΚΑΡΑ"}
# Letter pairs that are never two separate Greek letters ("th" is Θ, never ΤΗ).
WHOLE = {"th", "ch", "kh", "ph", "ps", "ks", "ts", "tz", "ou"}
_LATIN_UNITS = sorted(UNITS, key=len, reverse=True)
# A person who is not Greek is written letter by letter: "john adams" → ΤΖΩΗΝ ΑΔΑΜΣ.
FOREIGN_LETTERS = {
    "a": "Α", "b": "ΜΠ", "c": "Κ", "d": "Δ", "e": "Ε", "f": "Φ", "g": "Γ", "h": "Η", "i": "Ι", "j": "ΤΖ",
    "k": "Κ", "l": "Λ", "m": "Μ", "n": "Ν", "o": "Ω", "p": "Π", "q": "Κ", "r": "Ρ", "s": "Σ", "t": "Τ",
    "u": "ΟΥ", "v": "Β", "w": "ΟΥ", "x": "Ξ", "y": "Υ", "z": "Ζ", "-": "-",
}
_GREEK = re.compile(r"[Α-Ωα-ωΆ-Ώά-ώϊϋΐΰ]")


@dataclass
class OwnerName:
    first: Optional[str]  # e.g. "ΓΕΩΡΓΙΟΣ"; None when the ad gives no first name
    last: str  # e.g. "ΙΩΑΝΝΟΥ", or ΙΔΙΩΤΗΣ
    gender: Optional[str]  # "male" | "female" | None
    source: str  # "model" | "rules" | "none"

    def as_json(self) -> dict:
        return {"name": self.first, "lastname": self.last, "gender": self.gender}


def caps(text: Optional[str]) -> str:
    """Capitals without accents, as the office writes names: "Χρήστος" → "ΧΡΗΣΤΟΣ"."""
    return " ".join(strip_accents(text or "").upper().split())


def is_greek(word: str) -> bool:
    return bool(_GREEK.search(word))


def has_latin(text: Optional[str]) -> bool:
    return bool(re.search(r"[A-Za-z]", text or ""))


def is_initial(word: str) -> bool:
    """"Κ.", "P", "Mich." — an initial or an abbreviation, never a real name."""
    return word.endswith(".") or len(word) <= 1


def is_short_surname(word: str) -> bool:
    """A surname of up to 3 letters ("kon", "Παπ") is an abbreviation: Greek surnames are longer."""
    return is_initial(word) or len(word) <= 3


def _words(text: Optional[str]) -> list[str]:
    words = re.split(r"[\s,/]+", re.sub(r"[^\w\s.,/'-]|\d(?<!8)|_", " ", text or ""))
    return [w for w in (x.strip("-'") for x in words) if w.strip(".") and caps(w.strip(".")) != PRIVATE_OWNER]


def owner_words(owner: Owner) -> tuple[list[str], list[str]]:
    """(first-name words, surname words) as the ad gives them. A surname typed first is swapped back."""
    if owner.first_name or owner.last_name:
        first, last = _words(owner.first_name), _words(owner.last_name)
    else:
        words = _words(owner.name)
        first, last = words[:1], words[1:]
    if first and last and not any(map(first_name_choices, first)) and any(map(first_name_choices, last)):
        first, last = last, first
    return first, last


# -- Greek spellings of a Greeklish word ------------------------------------------------

@lru_cache(maxsize=1024)
def _steps(word: str, endings: bool = True) -> tuple[tuple[tuple[str, int], ...], ...]:
    """For each position in ``word`` (lower case Latin), the Greek pieces that can be written there and
    the position after them."""
    n = len(word)
    steps = []
    for i in range(n):
        if endings and word[i:] in ENDINGS and i > 0:
            steps.append(((ENDINGS[word[i:]], n),))
            continue
        if i == 0 and word[0] in STARTS:
            steps.append(((STARTS[word[0]], 1),))
            continue
        units = [unit for unit in _LATIN_UNITS if word.startswith(unit, i)]
        units = [unit for unit in units if unit in WHOLE] or units
        options = [(greek, i + len(unit)) for unit in units for greek in UNITS[unit]]
        steps.append(tuple(options) or (("", i + 1),))  # a letter we don't know is dropped
    return tuple(steps)


def can_spell(latin: str, greek: str) -> bool:
    """True if ``greek`` (capitals) is one of the spellings ``grammar`` allows for ``latin``."""
    word, steps = latin.lower().strip("."), _steps(latin.lower().strip("."))

    @lru_cache(maxsize=None)
    def go(i: int, j: int) -> bool:
        if i == len(word):
            return j == len(greek)
        return any(greek.startswith(piece, j) and go(nxt, j + len(piece)) for piece, nxt in steps[i])

    return go(0, 0)


def _prefix_ends(word: str, greek: str) -> set[int]:
    """Positions k where ``word[:k]`` can be spelled exactly as ``greek`` (endings rules off)."""
    steps, ends = _steps(word, endings=False), set()

    @lru_cache(maxsize=None)
    def go(i: int, j: int) -> None:
        if j == len(greek):
            ends.add(i)
        elif i < len(word):
            for piece, nxt in steps[i]:
                if piece and greek.startswith(piece, j):
                    go(nxt, j + len(piece))

    go(0, 0)
    return ends


def _stem(name: str) -> str:
    for ending in ("ΟΣ", "ΗΣ", "ΑΣ", "ΩΝ", "Α", "Η", "Ω"):
        if name.endswith(ending):
            return name[: -len(ending)]
    return name


# Many surnames are built on a first name (ΘΕΟΔΩΡ-ΟΥ, ΑΝΤΩΝΙ-ΑΔΗΣ, ΚΩΣΤ-ΟΠΟΥΛΟΣ): their stems keep its spelling.
STEMS = sorted({stem for stem in map(_stem, GENDER) if len(stem) >= 3})


@lru_cache(maxsize=512)
def surname_stems(word: str) -> tuple[tuple[str, int], ...]:
    """(stem, length of ``word`` it covers) for the longest first-name stems ``word`` starts with,
    after a prefix such as ΠΑΠΑ- if it has one."""
    word = word.lower()
    found = [(stem, k) for stem in STEMS for k in _prefix_ends(word, stem)]
    for latin, greek in SURNAME_PREFIXES.items():
        if word.startswith(latin):
            rest = word[len(latin):]
            found += [(greek + stem, len(latin) + k) for stem in STEMS for k in _prefix_ends(rest, stem)]
    longest = max((k for _, k in found), default=0)
    return tuple(sorted({(stem, k) for stem, k in found if k == longest}))


@lru_cache(maxsize=512)
def first_name_choices(word: str) -> tuple[str, ...]:
    """Listed first names this word can be: "Dimitris" → ("ΔΗΜΗΤΡΗΣ",), "Μαρία" → ("ΜΑΡΙΑ",)."""
    if is_initial(word):
        return ()
    if is_greek(word):
        return (caps(word),) if caps(word) in GENDER else ()
    return tuple(name for name in GENDER if can_spell(word, name))


# -- names of people who are not Greek -------------------------------------------------

def foreign_spelling(word: str) -> str:
    """Letter by letter, for a name that is not Greek: "john" → ΤΖΩΗΝ, "Adams" → ΑΔΑΜΣ."""
    if is_greek(word):
        return caps(word)
    return "".join(FOREIGN_LETTERS.get(c, "") for c in strip_accents(word).lower())


# Endings of foreign surnames that Greek names never have: Ivanova, Popescu, Kowalski, Shevchenko.
FOREIGN_ENDINGS = ("ova", "eva", "escu", "ski", "sky", "ska", "enko")


def looks_foreign(word: str) -> bool:
    """True for a Latin word no Greek name could be. Greek names end in a vowel other than "e" (Greeklish
    for -Ε is rare in names), -Σ, -Ν or -Ρ ("h" is Greeklish for Η): "adams", "smith", "Brown", "Sophie",
    "Ivanova" cannot be Greek; listed first names (ΜΙΧΑΗΛ) always can."""
    w = strip_accents(word).lower().strip(".-'")
    if len(w) < 2 or is_greek(w) or not w.isalpha() or first_name_choices(word):
        return False
    if w.endswith(FOREIGN_ENDINGS) or w[-1] == "e":
        return True
    vowels = "aeiouyh"
    if w[-1] in vowels.replace("h", "") or w.endswith(("ps", "ks", "x")):
        return False
    return not (w[-1] in "snr" and w[-2] in vowels)


# Surname endings that only Greek names have: Petrou, Papadopoulos, Kyriakidis, Papadakis.
GREEK_SURNAME_ENDINGS = ("ou", "opoulos", "opoulou", "idis", "idou", "iadis", "akis", "akos", "atos", "oglou")


def forced_origin(first: list[str], last: list[str]) -> Optional[bool]:
    """True when the name is surely Greek (Greek letters, a Greek surname ending), False when it surely is
    not (a word that cannot be Greek), None when the model has to tell."""
    words = first + last
    if any(map(is_greek, words)):
        return True
    if any(map(looks_foreign, words)):
        return False
    if any(strip_accents(w).lower().endswith(GREEK_SURNAME_ENDINGS) for w in last):
        return True
    return None


# -- what the model is asked, and what it may answer ------------------------------------

SYSTEM_PROMPT = """You turn the name of a Greek property owner, as typed in an online ad, into the form a Greek CRM needs.
- Write the first name and the last name in Greek capital letters without accents (e.g. ΓΕΩΡΓΙΟΣ, ΙΩΑΝΝΟΥ). Convert Latin letters (Greeklish) to the usual Greek spelling of the name.
- If the last name is missing, a single letter, an initial, or clearly abbreviated (e.g. "kon", "Π."), the last name is ΙΔΙΩΤΗΣ.
- If there is no first name, name is null.
- gender is "male" or "female" from the first name, or null when it cannot be told.
- greek is false when the person is not Greek (a foreign name such as "john adams"): the name is then written letter by letter (ΤΖΩΗΝ ΑΔΑΜΣ).
Reply with JSON only."""

EXAMPLES = [
    ("georgios ioannou", {"greek": True, "name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}),
    ("maria kon", {"greek": True, "name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}),
    ("john adams", {"greek": False, "name": "ΤΖΩΗΝ", "lastname": "ΑΔΑΜΣ", "gender": "male"}),
    ("Giulia Bianchi", {"greek": False, "name": "ΓΙΟΥΛΙΑ", "lastname": "ΜΠΙΑΝΚΗΙ", "gender": "female"}),
    ("Spyros Kyriakidis", {"greek": True, "name": "ΣΠΥΡΟΣ", "lastname": "ΚΥΡΙΑΚΙΔΗΣ", "gender": "male"}),
    ("Igor Petrenko", {"greek": False, "name": "ΙΓΩΡ", "lastname": "ΠΕΤΡΕΝΚΩ", "gender": "male"}),
    ("Ελένη Παπαδοπούλου", {"greek": True, "name": "ΕΛΕΝΗ", "lastname": "ΠΑΠΑΔΟΠΟΥΛΟΥ", "gender": "female"}),
]


def messages(first: list[str], last: list[str]) -> list[dict]:
    out = [{"role": "system", "content": SYSTEM_PROMPT}]
    for text, answer in EXAMPLES:
        out += [{"role": "user", "content": text},
                {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}]
    return out + [{"role": "user", "content": " ".join(first + last)}]


def _literal(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _word_rules(word: str, rule: str, rules: dict[str, str], surname: bool = False) -> None:
    if is_greek(word):
        rules[rule] = _literal(caps(word))
        return
    word = word.lower()
    for i, options in enumerate(_steps(word)):
        rules[f"{rule}-{i}"] = " | ".join(f"{_literal(piece)} {rule}-{nxt}" if piece else f"{rule}-{nxt}"
                                          for piece, nxt in options)
    rules[f"{rule}-{len(word)}"] = '""'
    stems = surname_stems(word) if surname else ()
    rules[rule] = " | ".join(f"{_literal(stem)} {rule}-{k}" for stem, k in stems) or f"{rule}-0"


def grammar(first: list[str], last: list[str]) -> str:
    """GBNF grammar of every answer allowed for this owner:
    {"greek": …, "name": …, "lastname": …, "gender": …}."""
    rules: dict[str, str] = {}
    quote, space = r'"\""', '" "'

    def phrase(words: list[str], tag: str, foreign: bool) -> str:
        names = []
        for k, word in enumerate(words):
            rule = f"{tag}{k}"
            choices = first_name_choices(word) if tag.endswith("f") else ()
            if choices:
                rules[rule] = " | ".join(map(_literal, choices))
            elif foreign:
                rules[rule] = _literal(foreign_spelling(word))
            else:
                _word_rules(word, rule, rules, surname=tag.endswith("l"))
            names.append(rule)
        return f"{quote} {f' {space} '.join(names)} {quote}"

    first = [w for w in first if not is_initial(w)]
    last = [w for w in last if not is_short_surname(w)]
    private = _literal(_literal(PRIVATE_OWNER))

    def answer(foreign: bool) -> str:
        tag = "x" if foreign else "g"
        name = phrase(first, tag + "f", foreign) if first else '"null"'
        if not last:
            lastname = private
        elif len(last) == 1 and len(last[0]) <= 4:  # "Kons", "Papa": maybe abbreviated, the model decides
            lastname = f'{phrase(last, tag + "l", foreign)} | {private}'
        else:
            lastname = phrase(last, tag + "l", foreign)
        return (f'"{"false" if foreign else "true"}, \\"name\\": " ( {name} ) '
                f'", \\"lastname\\": " ( {lastname} )')

    greek = forced_origin(first, last)
    origins = [answer(False)] * (greek is not False) + [answer(True)] * (greek is not True)
    genders = {GENDER[c] for c in first_name_choices(first[0])} if first else set()
    gender = _literal(_literal(genders.pop())) if len(genders) == 1 else r'"\"male\"" | "\"female\"" | "null"'
    root = (f'root ::= "{{\\"greek\\": " ( {" | ".join(f"( {o} )" for o in origins)} ) '
            f'", \\"gender\\": " ( {gender} ) "}}"')
    return "\n".join([root, *(f"{k} ::= {v}" for k, v in rules.items())])


def parse_answer(text: str) -> OwnerName:
    data = json.loads(text)
    gender = data.get("gender")
    return OwnerName(first=data.get("name") or None, last=data.get("lastname") or PRIVATE_OWNER,
                     gender=gender if gender in ("male", "female") else None, source="model")


def rule_based(first: list[str], last: list[str]) -> OwnerName:
    """Without the model: capitals of what the ad says (Greeklish stays Latin), listed first names in Greek,
    names that cannot be Greek letter by letter."""
    spell = foreign_spelling if forced_origin(first, last) is False else caps
    names = []
    for word in (w for w in first if not is_initial(w)):
        choices = first_name_choices(word)
        names.append(choices[0] if choices else spell(word))
    surname = " ".join(spell(w) for w in last if not is_short_surname(w))
    gender = GENDER.get(names[0]) if names else None
    return OwnerName(first=" ".join(names) or None, last=surname or PRIVATE_OWNER, gender=gender, source="rules")
