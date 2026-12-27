"""Out-of-sample sign prediction using blocked folds and an explicit null baseline."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any


def _forms(row: dict[str, Any]) -> list[tuple[str, ...]]:
    return [tuple(w.split("-")) for w in row["words"] if "-" in w and
            not any(c in w for c in "[]?+") and all(w.split("-"))]


def _counts(train: list[tuple[str, ...]], tests: list[list[tuple[str, ...]]]) -> list[Counter[str]]:
    known = set(train)
    freq: Counter[str] = Counter()
    edges: Counter[tuple[str, str]] = Counter()
    slots: dict[tuple[int, int], Counter[str]] = defaultdict(Counter)
    for word in train:
        freq.update(word)
        edges.update(zip(("^", *word), (*word, "$")))
        for j, sign in enumerate(word):
            slots[len(word), j][sign] += 1
    vocab = sorted(freq, key=lambda x: (-freq[x], x))
    results = []
    for test in tests:
        result: Counter[str] = Counter()
        for word in test:
            for j, actual in enumerate(word):
                left, right = word[j-1] if j else "^", word[j+1] if j+1 < len(word) else "$"
                guess = sorted(vocab, key=lambda x: -(
                    (edges[left, x]+.1)*(edges[x, right]+.1)/(freq[x]+1)))
                by_position = slots[len(word), j]
                baseline = max(vocab, key=lambda x: by_position[x], default=None)
                result["positions"] += 1
                result["covered"] += actual in freq
                result["correct"] += guess[:1] == [actual]
                result["top3"] += actual in guess[:3]
                result["majority"] += vocab[:1] == [actual]
                result["positional"] += baseline == actual
                if word not in known:
                    result["novel"] += 1
                    result["novel_correct"] += guess[:1] == [actual]
                    result["novel_positional"] += baseline == actual
        results.append(result)
    return results


def benchmark(records: Sequence[dict[str, Any]], *, group: str = "object",
              folds: int = 5, seed: int = 271828, draws: int = 499) -> dict[str, Any]:
    """Hold out connected groups of related records, scoring one unseen position at a time.

    Include an object key when multiple records refer to one object. All unknown
    sites or hands share one group. Resample independent units, never token rows.
    """
    if group not in {"object", "site", "scribe", "formula"} or folds < 2 or draws < 1:
        raise ValueError("Choose a supported group, at least two folds and a positive draw count")
    parent: dict[str, str] = {}

    def root(key: str) -> str:
        while parent.setdefault(key, key) != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    labelled = []
    for r in records:
        obj = str(r.get("object") or r["id"])
        if group == "formula":
            label = " ".join("#" if w[:1].isdigit() else "W" if "-" in w else w
                             for w in r["words"])
        else:
            label = obj if group == "object" else str(r.get(group) or "Unknown")
        parent[root("object:"+obj)] = root("group:"+label)
        labelled.append(("object:"+obj, r))
    units: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for key, r in labelled:
        units[root(key)].append(r)
    if len(units) < 2:
        raise ValueError("At least two independent groups required")
    n = min(len(units), folds)
    rng = random.Random(seed)
    order = sorted(units)
    rng.shuffle(order)
    groups = {k: [word for row in rows for word in _forms(row)] for k, rows in units.items()}
    report = []
    scores: list[Counter[str]] = []
    total: Counter[str] = Counter()
    for i in range(n):
        held = order[i::n]
        withheld = set(held)
        training = [word for k in order if k not in withheld for word in groups[k]]
        metrics: Counter[str] = Counter()
        for outcome in _counts(training, [groups[k] for k in held]):
            if outcome["positions"]:
                scores.append(outcome)
                metrics.update(outcome)
        total.update(metrics)
        report.append({"fold": i, "records": sorted(r["id"] for k in held for r in units[k]),
                       "training_words": len(training), "counts": dict(metrics)})
    interval = None
    if len(scores) >= 2:
        samples = []
        for _ in range(draws):
            sample = rng.choices(scores, k=len(scores))
            samples.append(sum(x["correct"]-x["positional"] for x in sample)
                           / sum(x["positions"] for x in sample))
        samples.sort()
        interval = [samples[int(draws*.025)], samples[int(draws*.975)]]
    return dict(group=group, groups=len(order), scored_groups=len(scores), folds=report,
                counts=dict(total), seed=seed, draws=draws, delta_interval=interval)
