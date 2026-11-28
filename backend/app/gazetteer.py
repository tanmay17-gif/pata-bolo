"""
Pata Bolo – in-memory neighbourhood gazetteer and spoken-name matching.

Why this exists: a customer on a call says a shop or temple name the way they
hear it ("Hari Sweet", "phermacy", "हरि स्वीट्स"), and speech recognition adds its
own spelling noise. Matching that against OpenStreetMap names needs to be
  * script-agnostic (Devanagari / Tamil / Latin all fold to one Latin form),
  * phonetic (vowel length, aspirates, v/w, sh/s, plurals do not matter),
  * coverage-aware (every *distinctive* spoken word should be present), and
  * IDF-weighted (rare words like "hari" decide; common ones like "sweets",
    "bank", "medical" barely count).

`name_quality()` implements that score in [0, 1]. `Gazetteer` indexes one
neighbourhood's named OSM features once per area so every later utterance is
resolved locally in milliseconds instead of with per-utterance network calls.
"""
from __future__ import annotations

import math
import re
import time
from collections import OrderedDict, defaultdict
from functools import lru_cache
from typing import Any, Iterable, Optional

from rapidfuzz import fuzz

# Spoken glue words that never identify a place.
_FILLER = {
    "the", "of", "and", "a", "an", "near", "at", "in", "ka", "ki", "ke", "ko", "wala", "wali", "wale",
    "vala", "vali", "vale", "shop", "store", "dukan", "dukaan", "sri", "shri", "shree", "sree",
}
# Words that describe a category; they help a little but must not decide identity.
_GENERIC_WEIGHT = 0.25

_PHON_RULES: tuple[tuple[str, str], ...] = (
    ("ksh", "x"), ("ck", "k"), ("sh", "s"), ("ch", "c"), ("th", "t"), ("dh", "d"), ("bh", "b"),
    ("kh", "k"), ("gh", "g"), ("ph", "f"), ("jh", "j"), ("w", "v"), ("z", "j"), ("q", "k"),
    ("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"), ("ou", "u"), ("au", "o"),
    ("ai", "e"), ("ey", "e"), ("y", "i"),
)


def _prepare(text: str) -> str:
    # Lazy import: resolver owns the Indic transliteration + spelling folds.
    from backend.app.resolver import _prepare_name
    return _prepare_name(text)


@lru_cache(maxsize=1)
def _generic_tokens() -> frozenset[str]:
    from backend.app.resolver import _CATEGORY_NAME_STOPWORDS
    words = set(_CATEGORY_NAME_STOPWORDS) - {"the", "of"}
    words |= {phon(word) for word in list(words)}
    return frozenset(words)


@lru_cache(maxsize=20000)
def phon(token: str) -> str:
    """Indic-aware phonetic key for one Latin token."""
    t = token.lower()
    for src, dst in _PHON_RULES:
        t = t.replace(src, dst)
    t = re.sub(r"([bcdfgjklmnpqrstvx])h", r"\1", t)
    t = re.sub(r"(.)\1+", r"\1", t)
    if len(t) > 4 and t.endswith("s"):
        t = t[:-1]
    if len(t) > 3 and t.endswith("a"):
        t = t[:-1]
    return t


@lru_cache(maxsize=20000)
def tokens(text: str) -> tuple[str, ...]:
    prepared = _prepare(text)
    return tuple(tok for tok in prepared.split() if tok and tok not in _FILLER)


def _is_generic(token: str) -> bool:
    generic = _generic_tokens()
    return token in generic or phon(token) in generic


def _token_match(t: str, cand_tokens: tuple[str, ...], cand_phons: tuple[str, ...]) -> float:
    best = 0.0
    pt = phon(t)
    for u, pu in zip(cand_tokens, cand_phons):
        if t == u:
            return 1.0
        if pt and pt == pu:
            best = max(best, 0.93)
            continue
        if len(t) >= 4 and len(u) >= 4:
            ratio = max(fuzz.ratio(t, u), fuzz.ratio(pt, pu)) / 100.0
            if ratio >= 0.8:
                best = max(best, 0.95 * ratio)
        if len(t) >= 3 and u.startswith(t):
            best = max(best, 0.8)
        elif len(u) >= 3 and t.startswith(u):
            best = max(best, 0.72)
    # Acronyms spoken as letters: "srs" ~ "Sri Rama Stores", "hp" ~ "Hindustan Petroleum".
    if 2 <= len(t) <= 5 and len(cand_tokens) >= len(t):
        initials = "".join(u[0] for u in cand_tokens if u)
        if t in initials:
            best = max(best, 0.88)
    return best


def name_quality(
    query: str,
    names: Iterable[str],
    idf: Optional[dict[str, float]] = None,
) -> float:
    """Return how well a spoken name identifies one candidate (0..1), best over its name variants."""
    q_tokens = tokens(query)
    if not q_tokens:
        return 0.0
    idf = idf or {}
    default_idf = max(idf.values()) if idf else 1.0

    def weight(tok: str) -> float:
        base = idf.get(phon(tok), default_idf)
        return base * (_GENERIC_WEIGHT if _is_generic(tok) else 1.0)

    q_weights = [weight(t) for t in q_tokens]
    q_total = sum(q_weights) or 1.0
    q_phons = tuple(phon(t) for t in q_tokens)
    only_generic = all(_is_generic(t) for t in q_tokens)
    best = 0.0
    for name in names:
        c_tokens = tokens(name)
        if not c_tokens:
            continue
        c_phons = tuple(phon(u) for u in c_tokens)
        matched = [_token_match(t, c_tokens, c_phons) for t in q_tokens]
        q_cov = sum(w * m for w, m in zip(q_weights, matched)) / q_total
        # Candidate-side coverage: penalise lightly when the place has distinctive words nobody said.
        c_weights = [weight(u) for u in c_tokens]
        c_hit = [1.0 if _token_match(u, q_tokens, q_phons) >= 0.75 else 0.0 for u in c_tokens]
        c_total = sum(c_weights) or 1.0
        c_cov = sum(w * h for w, h in zip(c_weights, c_hit)) / c_total
        if only_generic:
            # "bank", "hospital" alone cannot identify a place by name.
            q_cov *= 0.6
        best = max(best, 0.8 * q_cov + 0.2 * c_cov)
    return round(min(1.0, best), 4)


_NAME_FIELDS = ("name", "brand", "operator", "alt_name", "short_name", "official_name",
                "name:en", "name:hi", "name:mr", "name:ta", "old_name", "loc_name")


def element_names(elem: dict) -> list[str]:
    tags = elem.get("tags", {})
    out: list[str] = []
    for key in _NAME_FIELDS:
        value = tags.get(key)
        if value:
            for part in str(value).split(";"):
                part = part.strip()
                if part and part not in out:
                    out.append(part)
    return out


_POI_KEYS = ("amenity", "shop", "tourism", "healthcare", "office", "leisure", "public_transport", "historic", "railway")


class Gazetteer:
    """One area's named OSM features with a phonetic inverted index and token IDF."""

    def __init__(self, elements: list[dict], source: str = "index") -> None:
        started = time.perf_counter()
        self.source = source
        self.entries: list[dict[str, Any]] = []
        self.road_ways = [
            e for e in elements
            if e.get("type") == "way" and e.get("tags", {}).get("highway") and e.get("geometry")
        ]
        self.entrances = [e for e in elements if e.get("tags", {}).get("entrance")]
        df: dict[str, int] = defaultdict(int)
        self._by_phon: dict[str, set[int]] = defaultdict(set)
        self._by_prefix: dict[str, set[int]] = defaultdict(set)
        for elem in elements:
            tags = elem.get("tags", {})
            if elem.get("type") == "way" and tags.get("highway"):
                continue
            names = element_names(elem)
            if not names and not any(k in tags for k in _POI_KEYS):
                continue
            idx = len(self.entries)
            self.entries.append({"elem": elem, "names": names})
            seen: set[str] = set()
            for name in names:
                for tok in tokens(name):
                    key = phon(tok)
                    if not key:
                        continue
                    self._by_phon[key].add(idx)
                    self._by_prefix[key[:3]].add(idx)
                    if key not in seen:
                        df[key] += 1
                        seen.add(key)
        n = max(1, len(self.entries))
        self.idf = {key: math.log(1.0 + n / (1.0 + count)) for key, count in df.items()}
        self.build_ms = round((time.perf_counter() - started) * 1000, 1)

    def __len__(self) -> int:
        return len(self.entries)

    def lookup(self, queries: Iterable[str], limit: int = 40) -> list[tuple[dict, float]]:
        """Return (element, name_quality) for entries sharing a phonetic token or prefix with any query."""
        queries = [q for q in queries if q]
        if not queries:
            return []
        candidate_ids: set[int] = set()
        for q in queries:
            for tok in tokens(q):
                key = phon(tok)
                candidate_ids |= self._by_phon.get(key, set())
                if len(key) >= 3:
                    candidate_ids |= self._by_prefix.get(key[:3], set())
        scored: list[tuple[dict, float]] = []
        for idx in candidate_ids:
            entry = self.entries[idx]
            quality = max(name_quality(q, entry["names"], self.idf) for q in queries)
            if quality > 0:
                scored.append((entry["elem"], quality))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]

    def by_category(self, matches_category) -> list[dict]:
        return [entry["elem"] for entry in self.entries if matches_category(entry["elem"].get("tags", {}))]


_cache: "OrderedDict[tuple, Gazetteer]" = OrderedDict()
_CACHE_MAX = 32


def gazetteer_for(key: tuple, elements: list[dict], source: str) -> Gazetteer:
    """Build once per cached neighbourhood payload; LRU-bounded."""
    found = _cache.get(key)
    if found is not None:
        _cache.move_to_end(key)
        return found
    gaz = Gazetteer(elements, source=source)
    _cache[key] = gaz
    while len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return gaz
