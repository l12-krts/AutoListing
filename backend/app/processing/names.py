"""Owner names for new CRM contacts: Greek capitals without accents, plus the gender that sets the contact's
Προσφώνηση (male = Κύριε, female = Κυρία, unknown = Άνευ).

Owners often type their name in Greeklish ("georgios ioannou"). A small local language model
(``app/name_model.py``) writes it in Greek, but it cannot invent a spelling: ``grammar`` only lets it write
Greek spellings of the letters it was given, ΙΔΙΩΤΗΣ for a missing or abbreviated surname, and a common
first name only as listed in ``greek_first_names`` (with its gender). A person who is not Greek ("john adams")
keeps the name in Latin capitals (JOHN ADAMS); the model says which it is, unless the words settle it
(``forced_origin``). Without the model, ``rule_based`` writes a Greek owner's name in Greek with the most likely
spelling (``to_greek``), so a contact is never half Greek and half Latin. The gender of a first name that is
not listed comes from how Greek names end (``guess_gender``).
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
    "tz": ("ΤΖ",), "ck": ("Κ",), "ou": ("ΟΥ",), "ei": ("ΕΙ", "Ι", "Η"), "oi": ("ΟΙ", "Ι"), "ai": ("ΑΙ", "Ε"),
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
WHOLE = {"th", "ch", "kh", "ph", "ps", "ks", "ts", "tz", "ck", "ou"}
_LATIN_UNITS = sorted(UNITS, key=len, reverse=True)
_GREEK = re.compile(r"[Α-Ωα-ωΆ-Ώά-ώϊϋΐΰ]")


@dataclass
class OwnerName:
    first: Optional[str]  # e.g. "ΓΕΩΡΓΙΟΣ"; None when the ad gives no first name
    last: str  # e.g. "ΙΩΑΝΝΟΥ", or ΙΔΙΩΤΗΣ
    gender: Optional[str]  # "male" | "female" | None
    source: str  # "model" | "rules" | "none"
    foreign: bool = False  # not a Greek person: the name stays in Latin capitals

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


def listed_spelling(model_first: Optional[str], first_words: list[str]) -> Optional[str]:
    """The model's first name with each part that is a listed first name spelled as the list spells it: the model
    wrote "Evangelos-Angelos" as ΕΥΑΓΓΕΛΟΣ-ΑΝΓΕΛΟΣ, the list has ΑΓΓΕΛΟΣ. Parts are matched by position."""
    if not model_first:
        return model_first
    written = [p for w in first_words for p in re.split(r"[-\s]+", w) if p]
    parts = re.split(r"([-\s]+)", model_first)
    words = parts[::2]
    if len(words) != len(written):
        return model_first
    for i, (mine, theirs) in enumerate(zip(words, written)):
        choices = first_name_choices(theirs)
        if choices and mine not in choices:
            parts[2 * i] = choices[0]
    return "".join(parts)


# -- names of people who are not Greek -------------------------------------------------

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


# Surname endings that only Greek names have: Petrou, Papadopoulos, Kyriakidis, Papadakis, Mitsotaki.
GREEK_SURNAME_ENDINGS = ("ou", "opoulos", "opoulou", "idis", "idhs", "idou", "iadis", "akis", "akhs", "aki",
                         "akh", "akos", "atos", "oglou")
# Endings of Greeklish names that are Greek unless something says otherwise: Euaggelos, Apostolis, Margietta.
GREEK_NAME_ENDINGS = ("os", "is", "hs", "ou", "oula", "itsa", "ia", "ina", "etta", "ikh", "iki")


def forced_origin(first: list[str], last: list[str]) -> Optional[bool]:
    """True when the name is surely Greek (Greek letters, a Greek surname ending, a listed Greek first name
    with no surname), False when it surely is not (a word that cannot be Greek), None when the model has to
    tell. ``first`` / ``last`` without initials and abbreviated surnames."""
    words = first + last
    if any(map(is_greek, words)):
        return True
    if any(_lower(w).endswith(GREEK_SURNAME_ENDINGS) for w in last):  # "Effie Mitsotaki": the surname settles it
        return True
    if any(map(looks_foreign, words)):
        return False
    if not last and any(map(first_name_choices, first)):  # "Anna P": nothing says she is not Greek
        return True
    if not last or any(_lower(w).endswith(GREEK_NAME_ENDINGS) for w in words):
        return True  # "Margietta", "Euaggelos Zervas": nothing foreign, and the ad is on a Greek site
    return None


def _lower(word: str) -> str:
    return strip_accents(word).lower().strip(".-'")


# -- what the model is asked, and what it may answer ------------------------------------

SYSTEM_PROMPT = """You turn the name of a Greek property owner, as typed in an online ad, into the form a Greek CRM needs.
- Write the first name and the last name in Greek capital letters without accents (e.g. ΓΕΩΡΓΙΟΣ, ΙΩΑΝΝΟΥ). Convert Latin letters (Greeklish) to the usual Greek spelling of the name.
- If the last name is missing, a single letter, an initial, or clearly abbreviated (e.g. "kon", "Π."), the last name is ΙΔΙΩΤΗΣ.
- If there is no first name, name is null.
- gender is "male" or "female" from the first name, or null when it cannot be told.
- greek is false when the person is not Greek (a foreign name such as "john adams"): the name then stays in Latin capitals without accents (JOHN ADAMS).
Reply with JSON only."""

EXAMPLES = [
    ("georgios ioannou", {"greek": True, "name": "ΓΕΩΡΓΙΟΣ", "lastname": "ΙΩΑΝΝΟΥ", "gender": "male"}),
    ("maria kon", {"greek": True, "name": "ΜΑΡΙΑ", "lastname": "ΙΔΙΩΤΗΣ", "gender": "female"}),
    ("john adams", {"greek": False, "name": "JOHN", "lastname": "ADAMS", "gender": "male"}),
    ("Giulia Bianchi", {"greek": False, "name": "GIULIA", "lastname": "BIANCHI", "gender": "female"}),
    ("Spyros Kyriakidis", {"greek": True, "name": "ΣΠΥΡΟΣ", "lastname": "ΚΥΡΙΑΚΙΔΗΣ", "gender": "male"}),
    ("Igor Petrenko", {"greek": False, "name": "IGOR", "lastname": "PETRENKO", "gender": "male"}),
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
            choices = first_name_choices(word) if tag.endswith("f") and not foreign else ()
            if foreign:
                rules[rule] = _literal(caps(word))
            elif choices:
                rules[rule] = " | ".join(map(_literal, choices))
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
    origins = ([answer(foreign=False)] if greek is not False else []) + ([answer(foreign=True)] if greek is not True else [])
    genders = {GENDER[c] for c in first_name_choices(first[0])} if first else set()
    gender = _literal(_literal(genders.pop())) if len(genders) == 1 else r'"\"male\"" | "\"female\"" | "null"'
    root = (f'root ::= "{{\\"greek\\": " ( {" | ".join(f"( {o} )" for o in origins)} ) '
            f'", \\"gender\\": " ( {gender} ) "}}"')
    return "\n".join([root, *(f"{k} ::= {v}" for k, v in rules.items())])


def parse_answer(text: str) -> OwnerName:
    data = json.loads(text)
    gender = data.get("gender")
    return OwnerName(first=data.get("name") or None, last=data.get("lastname") or PRIVATE_OWNER,
                     gender=gender if gender in ("male", "female") else None, source="model",
                     foreign=data.get("greek") is False)


def rule_based(first: list[str], last: list[str]) -> OwnerName:
    """Without the model: a Greek owner's name in Greek (listed first names as listed, other Greeklish words
    letter by letter, ``to_greek``), a person who is surely not Greek in Latin capitals."""
    first = [w for w in first if not is_initial(w)]
    last = [w for w in last if not is_short_surname(w)]
    foreign = forced_origin(first, last) is False
    names = []
    for word in first:
        choices = () if foreign else first_name_choices(word)
        names.append(choices[0] if choices else caps(word) if foreign else to_greek(word))
    surname = " ".join(caps(w) if foreign else to_greek(w, surname=True) for w in last)
    first_name = " ".join(names) or None
    listed = {GENDER[c] for c in first_name_choices(first[0])} if first else set()
    gender = listed.pop() if len(listed) == 1 else None if foreign else guess_gender(first_name, surname)
    return OwnerName(first=first_name, last=surname or PRIVATE_OWNER, gender=gender, source="rules",
                     foreign=foreign)


# -- without the model: one Greek spelling, and the gender from how Greek names end ----------

def to_greek(word: str, surname: bool = False) -> str:
    """The most likely Greek spelling of a Greeklish word ("Ioannou" → ΙΩΑΝΝΟΥ, "Zervas" → ΖΕΡΒΑΣ,
    "Mitsotakh" → ΜΙΤΣΟΤΑΚΗ). A surname built on a first name keeps its spelling (ΘΕΟΔΩΡ-ΟΥ). Greek words
    are only put in capitals."""
    if is_greek(word):
        return caps(word)
    latin = "".join(c for c in strip_accents(word).lower() if c.isalpha() or c in "8-")
    if not latin:
        return caps(word)
    if "-" in latin:
        return "-".join(to_greek(part, surname) for part in latin.split("-") if part)
    if len(latin) > 2 and latin[-1] == "h" and latin[-2] not in "aeiouy":  # "Mitsotakh": a final "h" is Η
        return to_greek(latin[:-1], surname) + "Η"
    head, start = "", 0
    if surname:
        stems = surname_stems(latin)
        if stems:
            head, start = stems[0]
    elif first_name_choices(latin):
        return first_name_choices(latin)[0]
    return head + _spell(latin, start)


def _spell(word: str, start: int) -> str:
    """``word[start:]`` letter by letter, taking the first (most common) Greek spelling of each group."""
    steps, out, i, n = _steps(word), [], start, len(word)
    while i < n:
        if word[i] == "h" and i > 0:  # Greeklish "h" inside a word is Η ("Dimitrhs"), Χ before a vowel
            vowel_next = i + 1 < n and word[i + 1] in "aeiouy"
            out.append("Χ" if vowel_next and word[i - 1] not in "aeiouy" else "Η")
            i += 1
            continue
        if i == start and start:  # after a first-name stem no word start rule applies
            options = [o for o in steps[i] if o[0] != STARTS.get(word[i])] or steps[i]
        else:
            options = steps[i]
        piece, i = options[0]
        out.append(piece)
    return "".join(out)


FEMALE_ENDINGS = ("Α", "Η", "Ω", "Υ", "Ι", "ΟΥ", "Ω")
MALE_ENDINGS = ("ΟΣ", "ΗΣ", "ΑΣ", "ΕΣ", "ΩΝ", "ΥΣ", "ΙΣ", "ΑΝ")
FEMALE_SURNAME_ENDINGS = ("ΟΠΟΥΛΟΥ", "ΙΔΟΥ", "ΙΑΔΟΥ", "ΑΚΟΥ", "Η", "Α")  # ΠΑΠΑΔΟΠΟΥΛΟΥ, ΜΗΤΣΟΤΑΚΗ, ΖΕΡΒΑ
MALE_SURNAME_ENDINGS = ("ΟΣ", "ΗΣ", "ΑΣ")  # ΙΩΑΝΝΟΥ / ΠΕΤΡΟΥ say nothing: men have them too


def guess_gender(first: Optional[str], last: Optional[str], foreign: bool = False) -> Optional[str]:
    """The gender of a Greek name: a listed first name settles it, otherwise how the first name ends
    (ΒΙΚΥ, ΜΑΡΓΙΕΤΤΑ → female, ΑΠΟΣΤΟΛΗΣ → male), then the surname (ΜΗΤΣΟΤΑΚΗ → female, ΖΕΡΒΑΣ → male).
    None when nothing says (and for names that are not Greek, unless the first name is listed)."""
    word = (first or "").split()[0] if first else ""
    listed = GENDER.get(word) if word else None
    if listed or foreign:
        return listed
    if word and is_greek(word) and len(word) >= 3:
        if word.endswith(MALE_ENDINGS):
            return "male"
        if word.endswith(FEMALE_ENDINGS):
            return "female"
    surname = (last or "").split("-")[0].split()[0] if last and last != PRIVATE_OWNER else ""
    if surname and is_greek(surname) and len(surname) >= 4:
        if surname.endswith(FEMALE_SURNAME_ENDINGS):
            return "female"
        if surname.endswith(MALE_SURNAME_ENDINGS):
            return "male"
    return None
