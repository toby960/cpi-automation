"""Deterministic description similarity (AI_OPPORTUNITIES_PLAN.md §2.1, §2.2).

Pure functions, no database and no AI. Used to *suggest* a line or vendor; a person
always confirms. Size/grade tokens ("W8x31", "3/4in", "20ft", "#4", "4000psi") weigh
more than words, and a conflicting size ("20ft" vs "40ft") sinks a candidate, because
picking the wrong size is worse than picking nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_STOPWORDS = frozenset(
    {"a", "an", "and", "the", "of", "for", "with", "to", "in", "on", "per", "x"}
    | {"fictional", "item", "items", "supply", "qty", "ea", "each"}
)
# Abbreviations suppliers commonly use -> our wording.
_SYNONYMS = {
    "conc": "concrete",
    "rdymix": "concrete",
    "readymix": "concrete",
    "reinf": "rebar",
    "reinforcing": "rebar",
    "galv": "galvanized",
    "stl": "steel",
    "bm": "beam",
    "ibeam": "beam",
    "lbr": "lumber",
    "ply": "plywood",
    "pt": "treated",
    "pressure": "treated",
    "elec": "electrical",
    "cond": "conduit",
    "emt": "conduit",
    "pvc": "pvc",
    "cu": "copper",
    "blk": "block",
    "cmu": "block",
    "dw": "drywall",
    "gyp": "drywall",
    "gypsum": "drywall",
    "sheetrock": "drywall",
    "wwm": "mesh",
}
_UNIT_WORDS = {
    "feet": "ft",
    "foot": "ft",
    "ft": "ft",
    "lf": "ft",
    "inch": "in",
    "inches": "in",
    "in": "in",
    "psi": "psi",
    "mm": "mm",
    "lb": "lb",
    "lbs": "lb",
    "gauge": "ga",
    "ga": "ga",
    "gal": "gal",
    "cy": "cy",
    "yd": "cy",
    "mil": "mil",
}


def _singular(word: str) -> str:
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(text: str | None) -> tuple[frozenset[str], frozenset[str]]:
    """(spec tokens, word tokens) of a description."""
    s = (text or "").lower()
    s = re.sub(r"(\d)\s*(?:'|\u2019)", r"\1 ft ", s)  # 20' -> 20 ft
    s = re.sub(r'(\d)\s*(?:"|\u201d|\u2033)', r"\1 in ", s)  # 3/4" -> 3/4 in
    # Lumber "2x6x10" = 2x6 nominal, 10 ft long.
    s = re.sub(r"\b(\d+)\s*x\s*(\d+)\s*x\s*(\d+)\b(?!\s*(?:ft|in|mm))", r" \1x\2 \3 ft ", s)
    s = re.sub(r"\b(?:sch|schedule)\.?\s*(\d+)\b", r" sch\1 ", s)  # "SCH 40" -> sch40
    # Steel shapes and nominal sizes: "W 8 x 31", "w8X31", "2 x 4" -> w8x31 / 2x4
    s = re.sub(r"\b([a-z]{0,3})\s*(\d+(?:\.\d+)?)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)\b", r" \1\2x\3 ", s)
    # Number followed by a unit word: "20 ft", "20-ft", "4000 psi" -> 20ft, 4000psi
    unit_alt = "|".join(sorted(_UNIT_WORDS, key=len, reverse=True))
    s = re.sub(
        rf"(\d+(?:[./]\d+)?)\s*-?\s*({unit_alt})\b",
        lambda m: f" {m.group(1)}{_UNIT_WORDS[m.group(2)]} ",
        s,
    )
    s = re.sub(r"#\s*(\d+)", r" no\1 ", s)  # "#4" rebar -> no4
    s = re.sub(r"\b(?:no\.?|number)\s+(\d+)\b", r" no\1 ", s)  # "No. 4" -> no4
    s = re.sub(r"\b(?:gr|grade)\.?\s*(\d+)\b", r" gr\1 ", s)  # "grade 60", "Gr.60" -> gr60
    raw = re.findall(r"[a-z0-9./]+", s)
    spec: set[str] = set()
    words: set[str] = set()
    for t in raw:
        t = t.strip("./")
        if not t:
            continue
        if any(c.isdigit() for c in t):
            # A bare fraction ("7/16 OSB", "3/4 ply") is inches in construction wording.
            spec.add(f"{t}in" if re.fullmatch(r"\d+/\d+", t) else t)
            continue
        t = _SYNONYMS.get(t, t)
        t = _singular(t)
        if t in _STOPWORDS or len(t) < 2:
            continue
        words.add(t)
    return frozenset(spec), frozenset(words)


def _kind(spec_token: str) -> str:
    """Shape of a spec token: '20ft' and '40ft' are the same kind; 'w8x31' is 'w#x#'."""
    return re.sub(r"[\d./]+", "#", spec_token)


SPEC_WEIGHT = 2.0


@dataclass
class Score:
    value: float
    matched: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def score(line: str | None, candidate: str | None) -> Score:
    ls, lw = tokens(line)
    cs, cw = tokens(candidate)
    if not (ls or lw) or not (cs or cw):
        return Score(0.0)
    common_s, common_w = ls & cs, lw & cw
    union = SPEC_WEIGHT * len(ls | cs) + len(lw | cw)
    value = (SPEC_WEIGHT * len(common_s) + len(common_w)) / union if union else 0.0
    cand_kinds = {_kind(t) for t in cs}
    conflicts = sorted(t for t in ls - cs if _kind(t) in cand_kinds)
    if conflicts:
        value *= 0.3  # a different size or grade of the same kind: almost certainly not it
    return Score(round(value, 3), sorted(common_s | common_w), conflicts)


@dataclass(frozen=True)
class Ranked:
    id: str
    score: Score


def rank(line: str | None, candidates: list[tuple[str, str]]) -> list[Ranked]:
    """Candidates (id, description) best first; ties keep input order."""
    scored = [Ranked(cid, score(line, desc)) for cid, desc in candidates]
    return sorted(scored, key=lambda r: -r.score.value)


# Show a rules-only suggestion (no AI call) when the best candidate is clearly ahead.
CONFIDENT_SCORE = 0.5
CONFIDENT_MARGIN = 0.2
# Below this, a candidate is not worth showing at all.
MIN_SCORE = 0.15


def confident(ranked: list[Ranked]) -> Ranked | None:
    if not ranked or ranked[0].score.value < CONFIDENT_SCORE or ranked[0].score.conflicts:
        return None
    runner_up = ranked[1].score.value if len(ranked) > 1 else 0.0
    return ranked[0] if ranked[0].score.value - runner_up >= CONFIDENT_MARGIN else None


# --- Vendor names ---------------------------------------------------------------------------

_COMPANY_SUFFIXES = re.compile(
    r"\b(llc|l\.l\.c|inc|incorporated|co|corp|corporation|ltd|limited|company|fictional|"
    r"the|group|holdings)\b"
)


def vendor_tokens(name: str | None) -> list[str]:
    s = re.sub(r"[^a-z0-9& ]+", " ", (name or "").lower()).replace("&", " and ")
    s = _COMPANY_SUFFIXES.sub(" ", s)
    return [t for t in s.split() if t != "and"]


def _trigrams(text: str) -> set[str]:
    t = f"  {text} "
    return {t[i : i + 3] for i in range(len(t) - 2)}


def vendor_score(printed: str | None, record_name: str | None) -> float:
    a, b = vendor_tokens(printed), vendor_tokens(record_name)
    if not a or not b:
        return 0.0
    sa, sb = set(a), set(b)
    if sa == sb:
        return 1.0
    jaccard = len(sa & sb) / len(sa | sb)
    shorter, longer = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    contained = 0.85 if shorter <= longer else 0.0
    ta, tb = _trigrams(" ".join(a)), _trigrams(" ".join(b))
    fuzzy = len(ta & tb) / len(ta | tb) if ta | tb else 0.0  # catches typos
    return round(max(jaccard, contained, fuzzy), 3)
