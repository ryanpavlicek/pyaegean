"""Lemma-blocked controls with no paired examples in the estimator."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from math import sqrt
from typing import Any, TypeVar

from ..data import load_bundled_json

T = TypeVar("T")


class _Shuffle:
    """Same deterministic study permutation as the browser."""

    def __init__(self, seed: int):
        self.state = seed

    def shuffle(self, values: Sequence[T]) -> list[T]:
        out = list(values)
        for i in range(len(out)-1, 0, -1):
            self.state = (1664525*self.state + 1013904223) % (1 << 32)
            j = self.state * (i+1) // (1 << 32)
            out[i], out[j] = out[j], out[i]
        return out


def _profiles(words: Sequence[Sequence[str]]) -> dict[str, list[float]]:
    rows: dict[str, list[int]] = defaultdict(lambda: [0]*10)
    total = sum(map(len, words))
    for word in words:
        for i, unit in enumerate(word):
            pos = 0 if i == 0 else 2 if i == len(word)-1 else 1
            rows[unit][0] += 1
            rows[unit][1+3*min(2, len(word)-2)+pos] += 1
    return {s: [sqrt(v/total) for v in values] for s, values in rows.items()}


def match_profiles(source: Sequence[Sequence[str]],
                   reference: Sequence[Sequence[str]]) -> dict[str, str]:
    """Match frequency and length-by-position profiles, abstaining on ties."""
    if any(len(word) < 2 for stream in (source, reference) for word in stream):
        raise ValueError("Use sequences of two or more units")
    targets = _profiles(reference)
    result = {}
    for label, a in _profiles(source).items():
        ranked = sorted((sum((x-y)**2 for x, y in zip(a, b)), k)
                        for k, b in targets.items())
        if ranked and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] >= 1e-12):
            result[label] = ranked[0][1]
    return result


def unpaired(script: str, *, disjoint: bool = True, seed: int = 271828,
             draws: int = 199) -> dict[str, Any]:
    """Hold out lemma families. Keep disjoint vocabularies by default."""
    if script not in ("linearb", "cypriot") or not 0 <= draws <= 10000:
        raise ValueError("Unknown control script or invalid draw count")
    info = load_bundled_json(script, "lexicon.json")
    sounds = load_bundled_json(script, "phonetic_map.json")
    rng = _Shuffle(seed)
    ids = {k: f"s{i}" for i, k in enumerate(rng.shuffle(sorted(sounds)))}
    words = [w for w in sorted(info) if "-" in w and set(w.split("-")) <= set(ids)]
    groups = rng.shuffle(sorted({info[w]["lemma"] for w in words}))
    fold = {w: groups.index(info[w]["lemma"]) % 5 for w in words}
    test = [w for w in words if not fold[w]]
    train = [w for w in words if fold[w] and (not disjoint or fold[w] < 3)]
    refs = [w for w in words if fold[w] and (not disjoint or fold[w] >= 3)]

    def x(w: str) -> list[str]:
        return [ids[k] for k in w.split("-")]

    def y(w: str) -> list[str]:
        return [sounds[k] for k in w.split("-")]

    source = rng.shuffle([x(w) for w in train])
    target = rng.shuffle([y(w) for w in refs])
    chosen = match_profiles(source, target)
    majority = Counter(s for word in target for s in word).most_common(1)[0][0]
    cases = [(s, t) for w in test for s, t in zip(x(w), y(w))]
    correct = sum(chosen.get(k) == v for k, v in cases)
    nulls = []
    for _ in range(draws):
        noise = dict(zip(chosen, rng.shuffle(list(chosen.values()))))
        nulls.append(sum(noise.get(k) == v for k, v in cases))
    return dict(script=script, seed=seed, disjoint=disjoint, eligible=len(words),
                training=train, referenceWords=refs, held=len(test), test=test,
                positions=len(cases), correct=correct, covered=sum(k in chosen for k, _ in cases),
                baseline=sum(v == majority for _, v in cases),
                exact=sum([chosen.get(k) for k in x(w)] == y(w) for w in test),
                tail=(1+sum(n >= correct for n in nulls))/(1+draws) if draws else None)


def comparative_forms(language: str, *, include_flagged: bool = False) -> list[dict[str, Any]]:
    """Seven attributed IE-CoR extracts, selected by CLDF language ID."""
    data = load_bundled_json("lineara", "iecor.json")
    if language not in data["languages"]:
        raise ValueError("Unknown reference variety")
    return [dict(row, doi=data["doi"], licence=data["licence"]) for row in data["entries"]
            if row["language"] == language and (include_flagged or not row["flags"])]
