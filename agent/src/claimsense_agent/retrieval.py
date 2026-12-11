"""Retrieval over the policy clause corpus.

Coverage output must cite the clauses it actually relied on. This module is the
only place a clause identifier is created: ``retrieve`` returns clauses from
``policy_corpus/clauses.json``, ranked by a deterministic lexical score
(inverse-document-frequency weighted term overlap). The same query always returns
the same clauses in the same order, offline, with no model and no network.

``ungrounded_ids`` is the check that makes the citation honest: a statement may
mention only clause identifiers that were retrieved for that claim.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

DEFAULT_K = 4

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an and are as at be by can for from if in is it its of on or that the this to we when with which".split()
)


@dataclass(frozen=True)
class Clause:
    id: str
    title: str
    text: str
    score: float = 0.0
    applies_to: str = ""  # "COLLISION", "COMPREHENSIVE", or "" for every claim


def _stem(token: str) -> str:
    return token[:-1] if len(token) > 3 and token.endswith("s") and not token.endswith("ss") else token


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


@lru_cache(maxsize=1)
def load_corpus() -> tuple[Clause, ...]:
    raw = resources.files("claimsense_agent.policy_corpus").joinpath("clauses.json").read_text(encoding="utf-8")
    clauses = tuple(
        Clause(id=c["id"], title=c["title"], text=c["text"], applies_to=c.get("applies_to", ""))
        for c in json.loads(raw)
    )
    ids = [c.id for c in clauses]
    if len(set(ids)) != len(ids):
        raise ValueError("policy corpus has duplicate clause ids")
    return clauses


@lru_cache(maxsize=1)
def _index() -> tuple[dict[str, float], dict[str, list[str]]]:
    """Per-term IDF and the weighted token list of every clause (title counts double)."""
    corpus = load_corpus()
    docs = {c.id: _tokens(c.title) * 2 + _tokens(c.text) for c in corpus}
    df: dict[str, int] = {}
    for toks in docs.values():
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    n = len(corpus)
    return {t: math.log(1 + n / d) for t, d in df.items()}, docs


def retrieve(query: str, *, k: int = DEFAULT_K, category: str | None = None) -> list[Clause]:
    """The top ``k`` clauses for ``query``; clauses with no term overlap are never returned.

    With a ``category`` (COLLISION or COMPREHENSIVE), clauses written for the other coverage are skipped.
    """
    idf, docs = _index()
    q = set(_tokens(query))
    scored: list[Clause] = []
    for c in load_corpus():
        if category and c.applies_to and c.applies_to != category:
            continue
        toks = docs[c.id]
        tf: dict[str, int] = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        raw = sum(idf[t] * tf[t] for t in q if t in tf)
        if raw > 0:
            scored.append(Clause(c.id, c.title, c.text, round(raw / math.sqrt(len(toks)), 4), c.applies_to))
    scored.sort(key=lambda c: (-c.score, c.id))
    return scored[:k]


@lru_cache(maxsize=1)
def _id_pattern() -> re.Pattern[str]:
    prefixes = sorted({c.id.rsplit("-", 1)[0] for c in load_corpus()}, key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(re.escape(p) for p in prefixes) + r")-\d+(?:\.\d+)?\b")


def clause_ids_in(text: str) -> list[str]:
    """Every clause-shaped identifier in ``text``, in order, without repeats."""
    seen: list[str] = []
    for m in _id_pattern().findall(text):
        if m not in seen:
            seen.append(m)
    return seen


def ungrounded_ids(text: str, retrieved_ids: list[str]) -> list[str]:
    """Clause identifiers that ``text`` cites but that were not retrieved."""
    allowed = set(retrieved_ids)
    return [i for i in clause_ids_in(text) if i not in allowed]
