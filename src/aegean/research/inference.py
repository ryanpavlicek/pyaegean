"""Small-data models. Scores are conditional on the supplied sources and priors."""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from itertools import combinations
from typing import Any

from ..data import load_bundled_json


def segment(signs: Sequence[str], frequencies: Mapping[tuple[str, ...], int], *,
            top: int = 5, unknown: float = .01) -> list[tuple[float, list[str]]]:
    """K-best paths through a sign-boundary lattice, with singleton unknowns."""
    if top <= 0 or not 0 < unknown < 1 or any(n <= 0 or not k for k, n in frequencies.items()):
        raise ValueError("Bad segmentation parameters")
    paths: list[list[tuple[float, list[str]]]] = [[(0.0, [])]]
    denominator = sum(frequencies.values()) or 1
    span = max(map(len, frequencies), default=1)
    for j in range(1, len(signs)+1):
        options: list[tuple[float, list[str]]] = []
        for i in range(max(0, j-span), j):
            word = tuple(signs[i:j])
            prob = (1-unknown)*frequencies.get(word, 0)/denominator
            if prob or j-i == 1:
                options.extend((cost-math.log(prob or unknown), seq+["-".join(word)])
                               for cost, seq in paths[i])
        paths.append(sorted(options)[:top])
    return paths[-1]


def fit_correspondences(pairs: Sequence[tuple[Sequence[str], Sequence[str]]], *,
                        rounds: int = 20, smoothing: float = .05,
                        priors: Mapping[str, Mapping[str, float]] | None = None
                        ) -> dict[str, dict[str, float]]:
    """Dirichlet-smoothed EM for latent alignments in paired word/reading sequences.

    Each target unit chooses a source position with a soft relative-position prior.
    Labels may be phonemes, graphemes or contextual classes. Training needs paired evidence.
    """
    if not pairs or any(not left or not right for left, right in pairs):
        raise ValueError("Supply nonempty aligned examples")
    if rounds < 1 or smoothing <= 0 or not math.isfinite(smoothing):
        raise ValueError("Positive rounds and smoothing required")
    src = sorted({x for a, _ in pairs for x in a})
    dst = sorted({y for _, b in pairs for y in b})
    base = {x: {y: smoothing + (priors or {}).get(x, {}).get(y, 0.) for y in dst} for x in src}
    if any(not math.isfinite(v) or v <= 0 for row in base.values() for v in row.values()):
        raise ValueError("Invalid prior")

    def normalise(values: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        return {k: {v: n/sum(row.values()) for v, n in row.items()} for k, row in values.items()}

    table = normalise(base)
    for _ in range(rounds):
        counts = {k: row.copy() for k, row in base.items()}
        for signs, target in pairs:
            for j, y in enumerate(target):
                weights = [table[x][y]*math.exp(-6*abs((i+.5)/len(signs)-(j+.5)/len(target)))
                           for i, x in enumerate(signs)]
                mass = sum(weights)
                for x, weight in zip(signs, weights):
                    counts[x][y] += weight/mass
        table = normalise(counts)
    return table


def search_readings(options: Mapping[str, Mapping[str, float]],
                    factors: Sequence[tuple[tuple[str, ...], Mapping[tuple[str, ...], float]]],
                    *, seed: int = 271828, steps: int = 5000,
                    distinct: bool = False) -> list[tuple[float, dict[str, str]]]:
    """Seeded simulated annealing with joint compatibility weights and optional all-different.

    Factors encode context, comparanda or morphology. Unspecified combinations get weight
    1e-8. Return the best distinct assignments visited, never a claim of optimality.
    """
    keys = sorted(options)
    if not keys or steps < 1 or any(not v for v in options.values()):
        raise ValueError("Empty search")
    weights = [x for opts in options.values() for x in opts.values()]
    weights.extend(x for _, factor in factors for x in factor.values())
    if any(x <= 0 or not math.isfinite(x) for x in weights):
        raise ValueError("Weights must be finite and positive")
    rng = random.Random(seed)

    def cost(a: dict[str, str]) -> float:
        collisions = len(a)-len(set(a.values())) if distinct else 0
        return (1000.0*collisions - sum(math.log(options[k][v]) for k, v in a.items())
                - sum(math.log(f.get(tuple(a[k] for k in terms), 1e-8)) for terms, f in factors))

    state = {k: max(options[k], key=lambda v: options[k][v]) for k in keys}
    current = cost(state)
    visited = {tuple(state.values()): current}
    for i in range(steps):
        proposal = state.copy()
        key = rng.choice(keys)
        val = rng.choice(sorted(options[key]))
        other = next((k for k in keys if state[k] == val and k != key), None)
        if distinct and other and state[key] in options[other]:
            proposal[other] = state[key]
        proposal[key] = val
        score = cost(proposal)
        visited[tuple(proposal.values())] = score
        if score <= current or rng.random() < math.exp((current-score)/(5*.005**(i/steps))):
            state, current = proposal, score
    return [(score, dict(zip(keys, values))) for values, score in
            sorted(visited.items(), key=lambda pair: pair[1])
            if not distinct or len(values) == len(set(values))][:20]


def paradigms(records: Sequence[dict[str, Any]], *, prefix: bool = False,
              width: int = 1, minimum: int = 2) -> list[dict[str, Any]]:
    """Kober-style rectangular paradigms and unfilled cells with independent witnesses."""
    if width < 1 or minimum < 1:
        raise ValueError("Use positive widths and support")
    families: dict[str, dict[str, set[str]]] = {}
    for r in records:
        for word in r["words"]:
            p = word.split("-")
            if len(p) <= width or not all(p):
                continue
            stem, end = (p[width:], p[:width]) if prefix else (p[:-width], p[-width:])
            families.setdefault("-".join(stem), {}).setdefault("-".join(end), set()).add(
                r.get("object") or r["id"])
    by_pair: dict[tuple[str, str], list[str]] = {}
    for base, forms in families.items():
        for a, b in combinations(sorted(forms), 2):
            by_pair.setdefault((a, b), []).append(base)
    out: list[dict[str, Any]] = []
    for (a, b), stems in by_pair.items():
        if len(stems) < minimum:
            continue
        ids = set().union(*(families[s][x] for s in stems for x in (a, b)))
        holes = [("-".join((end, stem) if prefix else (stem, end)))
                 for stem, forms in families.items() if (a in forms) != (b in forms)
                 for end in [b if a in forms else a]]
        out.append(dict(affixes=[a, b], stems=sorted(stems), witnesses=sorted(ids),
                        predictions=sorted(holes)))
    return sorted(out, key=lambda item: -len(item["stems"]))


def control(script: str, *, seed: int = 271828, shuffle: bool = False,
            cap: int = 995) -> dict[str, Any]:
    """Known-script control. Opaque signs, aligned reading sequences, whole-word holdout.

    The target syllables are given, but their alignments and the sign map are hidden.
    This tests supervised identifiability, not unsupervised language detection.
    """
    if script not in {"linearb", "cypriot"} or cap < 5:
        raise ValueError("Choose linearb or cypriot and at least five examples")
    lex = load_bundled_json(script, "lexicon.json")
    sounds = load_bundled_json(script, "phonetic_map.json")
    rng = random.Random(seed)
    forms = sorted(w for w in lex if "-" in w and all(x in sounds for x in w.split("-")))
    rng.shuffle(forms)
    opaque = {x: str(i) for i, x in enumerate(sorted(sounds))}
    pairs = [([opaque[x] for x in w.split("-")], [sounds[x] for x in w.split("-")])
             for w in forms[:cap]]
    train = [(x, y) for i, (x, y) in enumerate(pairs) if i % 5]
    test = [(x, y) for i, (x, y) in enumerate(pairs) if i % 5 == 0]
    if shuffle:
        targets = [y for _, y in train]
        rng.shuffle(targets)
        train = [(x, y) for (x, _), y in zip(train, targets)]
    table = fit_correspondences(train)
    correct = known = all_positions = exact = 0
    baseline = Counter(y for _, ys in train for y in ys).most_common(1)[0][0]
    for xs, ys in test:
        predicted = [max(table[x], key=table[x].__getitem__) if x in table else None for x in xs]
        known += sum(x in table for x in xs)
        all_positions += len(xs)
        correct += sum(a == b for a, b in zip(predicted, ys))
        exact += predicted == ys
    return dict(script=script, seed=seed, shuffled=shuffle, train=len(train), test=len(test),
                positions=all_positions, covered=known, correct=correct, exact_forms=exact,
                majority_correct=sum(y == baseline for _, ys in test for y in ys))


def reading_posterior(priors: Mapping[str, float],
                      groups: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    """Conditional reading probabilities with one likelihood per independent group."""
    if (len(priors) < 2 or not groups or any(not 0 < v <= 1 for v in priors.values())
            or any(not name or set(scores) != set(priors) or
                   any(not 0 <= x <= 1 for x in scores.values())
                   for name, scores in groups.items())):
        raise ValueError("Provide complete likelihoods for each reading and group")

    def weights(drop: str | None = None, flat: bool = False) -> dict[str, float]:
        logs = {k: (0 if flat else math.log(p)) + sum(
            math.log(row[k]) if row[k] else -math.inf
            for name, row in groups.items() if name != drop
        ) for k, p in priors.items()}
        best = max(logs.values())
        if not math.isfinite(best):
            raise ValueError("No compatible reading")
        scores = {k: math.exp(x-best) for k, x in logs.items()}
        total = sum(scores.values())
        return {k: x/total for k, x in scores.items()}

    full = weights()
    credible = []
    mass = 0.0
    for key in sorted(full, key=full.__getitem__, reverse=True):
        credible.append(key)
        mass += full[key]
        if mass >= .95:
            break
    return {"posterior": full, "credible": credible, "uniform": weights(flat=True),
            "without": {g: weights(g) for g in groups},
            "entropy": -sum(v*math.log2(v) for v in full.values() if v)}
