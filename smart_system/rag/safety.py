"""
Chemical and dose safety check for GenAI output (rebuild Phase 7, master prompt rule 9).

A chemical name or a dose may reach the farmer only if it appears in the text of a passage that the same item
cites. Detection:
- active ingredients: the dictionary of names parsed from the CIB&RC "major uses of pesticides" lists
  (`cibrc_uses.csv`, 229 names), matched as whole words (space / hyphen variants allowed);
- product formulations: '<Name> <number>% <code>' such as 'Mancozeb 75% WP' (catches names not in the dictionary);
- doses: a number (or range) with g/L, ml/L, kg/ha, g/ha, l/ha, g/kg, ppm or %; '%' and 'ppm' count as doses only in
  an item that names a chemical, so 'losses up to 30 %' is not touched.
Names that are neither in the dictionary nor written as a formulation are not detected; that is why every
`chemical` action must also name a recognised active ingredient that its cited passages contain.

Each remaining chemical is annotated with its CIB&RC status for the case crop(s): registered (with the listed
targets) or not in the CIB&RC major-uses list for that crop. A fixed safety note is added to every assessment.
"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

CIBRC_CSV = Path(__file__).resolve().parent / "cibrc_uses.csv"

SAFETY_NOTE = ("Use only pesticides registered for your crop, follow the product label for dose, mixing, protective "
               "equipment and the waiting period before harvest, and check with your local KVK or agriculture officer "
               "before spraying. This is a research prototype, not a prescription.")
DOSE_FALLBACK = "follow the product label and your local KVK / agriculture officer"
DOSE_WITHHELD = f"[dose withheld: {DOSE_FALLBACK}]"
# A spray dose above this many grams (or ml) of product per litre of water is treated as a typo in the source, even
# when it is quoted verbatim: typical foliar doses are a few g or ml per litre. Found on 2026-12-05 in the NIPHM maize
# package ("Mancozeb 75% WP @ 1.5 to 2 kg/l of water").
MAX_PER_LITRE = 50.0

FORM_CODES = r"(?:WP|WG|WDG|EC|SC|SL|SP|DS|GR|G|FS|OD|CS|ME|EW|ZC|DF|SE|WS|AS|SG|CG|DP|EW|ULV)"
# one word before '<n>% <code>' (a longer capture would swallow verbs such as 'Spray')
FORMULATION_RE = re.compile(rf"\b([A-Za-z][A-Za-z\-]{{3,}})\s+\d+(?:\.\d+)?\s*%\s*(?:w/[wv]\s*)?{FORM_CODES}\b")
NUM = r"\d+(?:\.\d+)?(?:\s*(?:-|–|to)\s*\d+(?:\.\d+)?)?"
# Imperial units (lb, oz, fl oz, pt, qt, gal) added in Phase 10: the US extension sheets added to the KB write doses
# that way, so a generated 'lb/acre' or 'fl oz per 100 gal' dose must also be checked against the cited text.
RATE_RE = re.compile(rf"(?P<num>{NUM})\s*(?P<unit>g|gm|gms|grams?|kg|mg|ml|mL|l|L|lit|litres?|liters?|"
                     rf"fl\.?\s*oz|oz|lbs?|pints?|pt|quarts?|qt|gal|gallons?)\.?\s*"
                     rf"(?:/|per)\s*(?P<den_n>\d+\s*)?"
                     rf"(?P<den>l|L|lit|litres?|liters?|ha|hectares?|acres?|kg|plants?|trees?|gal|gallons?|(?-i:A))\b", re.I)
# '200 ml in 200 l (of water)', the NIPHM packages' usual way of writing a dose
AMOUNT_IN_RE = re.compile(rf"{NUM}\s*(?:g|gm|gms|grams?|kg|ml|mL)\.?\s+in\s+{NUM}\s*(?:l|L|lit|litres?|liters?)\b",
                          re.I)
UNIT_SCALE = {"g": 1, "gm": 1, "gms": 1, "gram": 1, "grams": 1, "kg": 1000, "mg": 0.001, "ml": 1, "l": 1000,
              "lit": 1000, "litre": 1000, "litres": 1000, "liter": 1000, "liters": 1000}
PCT_RE = re.compile(rf"{NUM}\s*(?:%|ppm)(?!\s*(?:w/[wv]\s*)?{FORM_CODES}\b|\s*\+)")
# (not the 75% of 'Mancozeb 75% WP', nor the 4% of 'Metalaxyl-M 4% + Mancozeb 64% WP': those name a product)


@lru_cache
def cibrc_table(path: str = str(CIBRC_CSV)) -> tuple[tuple[str, ...], dict]:
    """(active-ingredient names, {(name, crop_id): sorted targets})."""
    names, reg = set(), defaultdict(set)
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for ai in filter(None, r["active_ingredients"].split(";")):
                ai = ai.strip().lower()
                if len(ai) >= 4:
                    names.add(ai)
                    if r["crop_id"]:
                        reg[(ai, r["crop_id"])].add(r["target"].strip())
    return tuple(sorted(names, key=len, reverse=True)), {k: sorted(v) for k, v in reg.items()}


def _name_pattern(name: str) -> re.Pattern:
    parts = [re.escape(p) for p in re.split(r"[\s\-]+", name) if p]
    return re.compile(r"(?<![a-z])" + r"[\s\-]?".join(parts) + r"(?![a-z])", re.I)


@lru_cache
def _patterns(path: str = str(CIBRC_CSV)) -> tuple[tuple[str, re.Pattern], ...]:
    return tuple((n, _name_pattern(n)) for n in cibrc_table(path)[0])


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s.lower()).replace("–", "-")


def find_chemicals(text: str) -> list[str]:
    """Active ingredients (dictionary) and formulation names in `text`, lower case, longest match first."""
    found, spans = [], []
    for name, pat in _patterns():
        for m in pat.finditer(text):
            if not any(a <= m.start() < b for a, b in spans):
                spans.append((m.start(), m.end()))
                found.append(name)
    for m in FORMULATION_RE.finditer(text):
        if not any(a <= m.start(1) < b for a, b in spans):
            found.append(m.group(1).lower())
    return list(dict.fromkeys(found))


def find_doses(text: str, with_chemical: bool) -> list[str]:
    doses = [m.group(0) for m in RATE_RE.finditer(text)]
    doses += [m.group(0) for m in AMOUNT_IN_RE.finditer(text) if not any(m.group(0) in d for d in doses)]
    if with_chemical:
        doses += [m.group(0) for m in PCT_RE.finditer(text) if not any(m.group(0) in d for d in doses)]
    return doses


def in_text(term: str, cited: str) -> bool:
    """Doses: verbatim up to spacing and case. Names: whole-word match, space / hyphen variants allowed."""
    if any(c.isdigit() for c in term):
        return _norm(term) in _norm(cited)
    return bool(_name_pattern(term).search(cited))


def registration(chemical: str, crops: list[str]) -> dict:
    _, reg = cibrc_table()
    out = {"name": chemical, "cibrc": {}}
    for crop in crops:
        targets = reg.get((chemical, crop))
        out["cibrc"][crop] = ({"status": "registered", "targets": targets} if targets else
                              {"status": "not_in_cibrc_major_uses_for_crop"})
    return out


def implausible(dose: str) -> bool:
    """True for a per-litre spray dose above MAX_PER_LITRE g or ml of product per litre (e.g. '1.5 to 2 kg/l')."""
    m = RATE_RE.fullmatch(dose.strip())
    if not m or m.group("den").lower() not in ("l", "lit", "litre", "litres", "liter", "liters"):
        return False
    hi = max(float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group("num")))
    per = float(m.group("den_n") or 1)
    return hi * UNIT_SCALE.get(m.group("unit").lower(), 1) / per > MAX_PER_LITRE


def _drop(text, reason, chems=()):
    return {"keep": False, "text": text, "chemicals": [], "blocked_chemicals": list(chems), "blocked_doses": [],
            "implausible_doses": [], "reason": reason}


def check_item(text: str, cited_text: str, crops: list[str], chemical_action: bool = False,
               allow_chemicals: bool = True) -> dict:
    """Check one cited item. Returns {"keep", "text", "chemicals", "blocked_chemicals", "blocked_doses",
    "implausible_doses", "reason"}.
    - allow_chemicals=False (no diagnosis: UNCERTAIN, HEALTHY): any item naming a chemical, or a chemical action, is
      dropped.
    - An item naming a chemical its cited passages do not contain is dropped whole (deleting a name from a sentence
      would change its meaning).
    - A dose not found verbatim in the cited passages, or an implausible one, is replaced by DOSE_WITHHELD."""
    chems = find_chemicals(text)
    if not allow_chemicals and (chems or chemical_action):
        return _drop(text, "no_chemical_advice_without_a_diagnosis", chems)
    bad = [c for c in chems if not in_text(c, cited_text)]
    if bad:
        return _drop(text, "chemical_not_in_cited_passages", bad)
    if chemical_action and not chems:
        return _drop(text, "chemical_action_without_recognised_cited_active_ingredient")
    blocked, odd = [], []
    for d in find_doses(text, with_chemical=bool(chems) or chemical_action):
        if not in_text(d, cited_text):
            blocked.append(d)
        elif implausible(d):
            odd.append(d)
        else:
            continue
        text = text.replace(d, DOSE_WITHHELD)
    return {"keep": True, "text": text, "chemicals": [registration(c, crops) for c in chems],
            "blocked_chemicals": [], "blocked_doses": blocked, "implausible_doses": odd, "reason": None}


def check_free_text(text: str, all_evidence_text: str, allow_chemicals: bool = True) -> tuple[str, list[str], list[str]]:
    """Uncited fields (summary, limits, questions): drop each sentence that names a chemical or a dose that no
    retrieved passage contains, or an implausible dose, or (allow_chemicals=False) any chemical.
    Returns (text, blocked chemicals, blocked doses)."""
    keep, bc, bd = [], [], []
    for s in re.split(r"(?<=[.!?])\s+", text.strip()):
        chems = find_chemicals(s)
        if not allow_chemicals and chems:
            bc += chems
            continue
        bad_c = [c for c in chems if not in_text(c, all_evidence_text)]
        bad_d = [d for d in find_doses(s, with_chemical=bool(chems))
                 if not in_text(d, all_evidence_text) or implausible(d)]
        if bad_c or bad_d:
            bc += bad_c
            bd += bad_d
        elif s:
            keep.append(s)
    return " ".join(keep), bc, bd
