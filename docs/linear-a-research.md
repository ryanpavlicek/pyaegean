# Linear A research controls

Run `python -m aegean.research --out study.json --database study.sqlite` for a fresh study. The command works offline with the bundled corpus. Add `--review review.json` to import Evidence Lab sign proposals into the same edition. Choose fresh paths for each run. The command does not modify the original corpus. The public Python interface is `aegean.research`.

## What the results measure

The object concordance groups catalogued faces and preserves every record. Unconfirmed links stay provisional. The 43 Zakros support corrections are the exact tablet identifiers from [Salgarella and Castellan, SigLA](https://sigla.phis.me/kind/Tablet/), reviewed on 2026-12-27. ZA17 remains under review. Do not redistribute restricted drawings or corpora with the index. Record joins, fragments, parallel passages and accounts as attributed relationships with `link`. Source tokens are one-based including dividers. Positions within a hyphenated form are also one-based. Occurrences are transliteration units and need manual registration with photographs.

`screen` examines each positive quantity after two or more earlier positive quantity lines. The prefix sum is computed before the algorithm consults the terms. It skips windows with approximate quantities unless requested. A sliding window increases the number of possible matches. Always report the search space. `solve` checks rational constraints across ledgers. Unknown coefficients must be supplied by researchers. `fraction_posterior` uses uniform discrete priors and a specified independent probability of a faulty equation. Related records can make that independence assumption implausible.

```python
from fractions import Fraction as F
from aegean.research import solve, fraction_posterior

# Illustrative two-ledger system with one common sign X
constraints = [({"X": 3}, F(1)), ({"X": 6}, F(2))]
values = {"X": [F(1, 2), F(1, 3), F(1, 4)]}
print(solve(constraints, values))
print(fraction_posterior(constraints, values, error=.1))
```

For large integer searches install `pyaegean[research]` and choose `backend="cpsat"`. Integer scaling is exact. The solver exposes timeout as an error. Treat a list at the result limit as truncated.

## Hypothesis tests

`paradigms` emits candidate alternations and missing cells. A missing cell may be a linguistically impossible form. `segment` enumerates the cheapest paths under an observed-form model. `fit_correspondences` estimates latent alignments from paired sequences using EM. `search_readings` uses a seeded annealing search over competing readings with arbitrary joint factors. Its ranked costs depend on all the prior choices. For example, a reader may supply a conditional sign mapping and downweight inconsistent spellings.

```python
from aegean.research import control, fit_correspondences, search_readings

p = fit_correspondences([(["X", "Y"], ["a", "b"]), (["Y"], ["b"])])
print(search_readings(p, [(("X", "Y"), {("a", "b"): .75, ("b", "a"): .25})]))
for script in ("linearb", "cypriot"):
    print(control(script), control(script, shuffle=True))
```

The controls use bundled, documented lexical examples. Training receives a paired syllable string per word with anonymous input signs. One word in five is withheld. The output includes coverage, a majority baseline and a shuffled-pair control. Recovering correspondences under this supervision is easier than working on Linear A. No automatic translation claim follows. For a particular study, reserve whole independent sites, scribal hands and formula families before selecting features. Treat repeated tests on the same holdout as exploration.
