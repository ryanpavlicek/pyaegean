"""Blind account screening and exact inference over shared uncertain fractions."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from fractions import Fraction
from itertools import product
from typing import Any


def quantity(s: str) -> Fraction | None:
    token = unicodedata.normalize("NFKC", s.strip().lstrip("≈").strip()).replace("⁄", "/")
    if not re.fullmatch(r"[0-9]{1,12}(?:/[0-9]{1,12})?", token):
        return None
    if "/" in token and int(token.split("/")[1]) <= int(token.split("/")[0]):
        return None
    return Fraction(token)


def screen(records: Iterable[dict[str, Any]], *, max_window: int | None = None,
           allow_estimates: bool = False) -> list[dict[str, Any]]:
    """Find all prefix balances, optionally contiguous subtotals. Reveal terms after scoring."""
    if max_window is not None and max_window < 2:
        raise ValueError("At least two item lines required")
    out: list[dict[str, Any]] = []
    for r in records:
        values: list[tuple[int, Fraction, bool]] = []
        lines = r.get("lines") or []
        for line_no, tokens in enumerate(lines):
            total = sum((v for s in tokens if (v := quantity(s)) is not None), Fraction())
            estimated = any("≈" in s for s in tokens)
            if total > 0:
                values.append((line_no, total, estimated))
        for j, (line, value, approx) in enumerate(values):
            if j < 2:
                continue
            starts = range(max(0, j-max_window), j-1) if max_window is not None else range(1)
            for start in starts:
                prior = values[start:j]
                unclear = approx or any(x[2] for x in prior)
                if unclear and not allow_estimates:
                    continue
                expected = sum((x[1] for x in prior), Fraction())
                out.append(dict(id=r["id"], site=r.get("site"), line=line+1,
                                first=prior[0][0]+1, items=len(prior), estimated=unclear,
                                actual=str(value), predicted=str(expected),
                                discrepancy=str(expected-value), agrees=expected == value,
                                final=j == len(values)-1,
                                terms=[t for t in lines[line] if "-" in t]))
    return out


def operators(checks: Sequence[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """Unblind. Counts are descriptive because overlapping sections share observations."""
    hits: Counter[str] = Counter()
    all_terms: Counter[str] = Counter()
    for c in checks:
        terms = set(c["terms"])
        all_terms.update(terms)
        if c["agrees"]:
            hits.update(terms)
    return {term: (hits[term], n) for term, n in all_terms.items()}


Equation = tuple[dict[str, int], Fraction]


def solve(equations: Sequence[Equation], domains: Mapping[str, Sequence[Fraction]], *,
          backend: str = "exact", limit: int = 100) -> list[dict[str, Fraction]]:
    """Shared sign values across ledgers. Use coefficients of either sign for deficits.

    A solution is consistent with supplied constraints only. Call with limit+1 to test truncation.
    """
    keys = sorted(domains)
    if not equations or not keys or limit < 1 or any(not domains[k] for k in keys):
        raise ValueError("Equations, nonempty domains and positive limit required")
    if any(k not in domains for terms, _ in equations for k in terms):
        raise ValueError("Undefined quantity variable")
    unique = {k: sorted(set(domains[k])) for k in keys}
    results: list[dict[str, Fraction]] = []
    if backend == "exact":
        if math.prod(len(v) for v in unique.values()) > 1_000_000:
            raise ValueError("Narrow domains or use the optional cpsat backend")
        for values in product(*unique.values()):
            proposal = dict(zip(keys, values))
            if all(sum((proposal[k]*c for k, c in terms.items()), Fraction()) == target
                   for terms, target in equations):
                results.append(proposal)
                if len(results) == limit:
                    break
    elif backend == "cpsat":
        import importlib
        cp = importlib.import_module("ortools.sat.python.cp_model")
        scale = math.lcm(*(v.denominator for vs in unique.values() for v in vs),
                         *(t.denominator for _, t in equations))
        model = cp.CpModel()
        variables = {k: model.new_int_var_from_domain(
            cp.Domain.from_values([int(scale*v) for v in vals]), k
        ) for k, vals in unique.items()}
        for terms, target in equations:
            model.add(sum(variables[k]*c for k, c in terms.items()) == int(scale*target))
        solver = cp.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.max_time_in_seconds = 10
        while len(results) < limit:
            status = solver.solve(model)
            if status == cp.INFEASIBLE:
                break
            if status not in (cp.FEASIBLE, cp.OPTIMAL):
                raise RuntimeError("Inconclusive solver status")
            found = [solver.value(variables[k]) for k in keys]
            results.append({k: Fraction(v, scale) for k, v in zip(keys, found)})
            model.add_forbidden_assignments(list(variables.values()), [found])
    else:
        raise ValueError("Unknown solver")
    return results


def fraction_posterior(equations: Sequence[Equation], domains: Mapping[str, Sequence[Fraction]],
                       error: float = 0.1) -> dict[str, dict[str, float]]:
    """Uniform priors, shared assignments and independent symmetric noisy balance checks."""
    if not 0 < error < .5 or not equations or not domains or any(not x for x in domains.values()):
        raise ValueError("Invalid fraction model")
    if math.prod(len(x) for x in domains.values()) > 100_000:
        raise ValueError("Too many hypotheses")
    masses: dict[str, dict[str, float]] = {k: {} for k in domains}
    rows: list[tuple[dict[str, Fraction], int]] = []
    for case in product(*(sorted(set(x)) for x in domains.values())):
        prop = dict(zip(domains, case))
        n = sum(sum((prop[k]*c for k, c in coeff.items()), Fraction()) == target
                for coeff, target in equations)
        rows.append((prop, n))
    peak = max(n for _, n in rows)
    total = 0.0
    for prop, n in rows:
        prob = (error / (1-error)) ** (peak-n)
        total += prob
        for k, v in prop.items():
            masses[k][str(v)] = masses[k].get(str(v), 0.0) + prob
    return {k: {v: x/total for v, x in vals.items()} for k, vals in masses.items()}


def shared_fractions(groups: Mapping[str, Sequence[Equation]],
                     domains: Mapping[str, Sequence[Fraction]],
                     error: float = .1) -> dict[str, Any]:
    """Group correlated equations, then hold out each independent object.

    Uniform prior over distinct assignments, one noisy equality observation per
    object. Use negative coefficients to move unknown totals to the left.
    """
    if not groups or not domains or not 0 < error < .5:
        raise ValueError("Need independent accounts, candidates and a valid error rate")
    if any(not key or not rows for key, rows in groups.items()):
        raise ValueError("Each object needs at least one equation")
    used = {k for rows in groups.values() for terms, _ in rows for k in terms}
    values = {k: sorted(set(v)) for k, v in domains.items()}
    if used != set(values) or any(not vs or not all(0 < v < 1 for v in vs)
                                  for vs in values.values()):
        raise ValueError("Supply proper fractions for every variable")
    if math.prod(map(len, values.values())) * sum(map(len, groups.values())) > 1_000_000:
        raise ValueError("Narrow the joint domain")
    assignments = []
    checks = []
    for combination in product(*values.values()):
        a = dict(zip(values, combination))
        assignments.append({k: str(v) for k, v in a.items()})
        checks.append([all(sum((a[k] * c for k, c in terms.items()), Fraction()) == t
                           for terms, t in equations) for equations in groups.values()])

    def mass(drop: int | None = None) -> list[float]:
        counts = [sum(row) - (row[drop] if drop is not None else 0) for row in checks]
        best = max(counts)
        weights = [(error / (1-error))**(best-n) for n in counts]
        denominator = sum(weights)
        return [w/denominator for w in weights]

    cases: list[dict[str, Any]] = [dict(assignment=a, matches=sum(row), probability=p)
             for a, row, p in zip(assignments, checks, mass())]
    held = {key: sum(w for w, row in zip(mass(i), checks) if row[i])
            for i, key in enumerate(groups)}
    return {"cases": sorted(cases, key=lambda r: -float(r["probability"])), "held": held}
