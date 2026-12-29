# Linear A research controls

Run `python -m aegean.research --out study.json --database study.sqlite` for a fresh study. The command works offline with the bundled corpus. Add `--review review.json` to import Evidence Lab sign proposals into the same edition. Choose fresh paths for each run. The command does not modify the original corpus. The public Python interface is `aegean.research`.

## What the results measure

The object concordance groups catalogued faces and preserves every record. Unconfirmed links stay provisional. The 43 Zakros support corrections are the exact tablet identifiers from [Salgarella and Castellan, SigLA](https://sigla.phis.me/kind/Tablet/), reviewed on 2026-12-27. The separate ZA17 correction relies on GORILA III 188–189. Its provenance is uncertain. Do not redistribute restricted drawings or corpora with the index. Record joins, fragments, parallel passages and accounts as attributed relationships with `link`. Source tokens are one-based including dividers. Positions within a hyphenated form are also one-based. The optional `visual_evidence` table stores the 72-component image descriptor and the lighting angles alongside the matching proposal. Original photographs remain separate. Occurrences are transliteration units and need manual registration with photographs.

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

## Concealed-sign benchmark

Each study includes five-fold runs by physical object, site, hand and structural formula, reduced to fewer folds when necessary. The split keeps related faces together even when source fields disagree. Provide an `object` field on custom records. Formula groups use one shared label for hyphenated words, one for quantities and keep the other labels. Unknown hands or sites form a single group. Report any very large group. A fold can leave too little evidence for inference.

The model conceals one sign at a time and ranks candidates by both neighbors with additive smoothing. It resolves equal scores by frequency then Unicode order. `majority` always chooses the most frequent training sign. `positional` chooses the most frequent sign in a training word of the same length at that position, falling back to the majority. `novel` counts positions in whole forms absent from training. Coverage includes every position whose sign was observed in training. The main denominator includes unseen signs.

`delta_interval` gives the 2.5th and 97.5th percentiles from 499 draws of whole scored groups with replacement for the accuracy difference from the positional baseline. It holds the fitted folds fixed. Sparse groups, imbalanced sites and related formulae limit interpretation. The saved record lists allow exact replication. The Python and browser implementations use different splits and can break ties differently.

### Reference measurements for the 3.0.0 edition

The seeded reference run uses all 1,721 records, 3,963 eligible sign positions, five folds and seed 271828. All percentages are top-choice accuracy except the top-three column. The last column restricts evaluation to forms absent from training. A group is counted only if it supplies a scored position.

| Held-out grouping | Scored groups | Commonest sign | Positional | Both neighbors | Top three | Both neighbors on unseen forms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Object | 482 | 4.4% | 9.3% | 19.9% | 32.9% | 253/2766 (9.1%) |
| Site | 48 | 3.3% | 7.5% | 11.2% | 22.8% | 242/3413 (7.1%) |
| Hand | 52 | 3.3% | 6.8% | 14.3% | 25.6% | 217/3184 (6.8%) |
| Formula | 279 | 4.4% | 9.5% | 19.0% | 32.0% | 248/2882 (8.6%) |

Holding out whole sites reduced correct first choices from 788 to 443. Repetition within sites appears to account for some of the performance. Differences in material and in the proportion of new words also change the task. For unfamiliar forms, compare the same subsets in the exported `novel_positional` column. Each concealed sign is an existing editorial reading. Correct predictions measure the predictability of a transcript and cannot establish a translation or resolve a damaged reading by themselves.

### Reference measurements for the 3.4.0 edition

The updated object concordance affects the fold assignments. We repeated the five-fold study with the same seed, 271828, and 3,963 eligible positions. Each number is a count of correct first choices unless the column specifies the top three. The last two columns use only positions in forms absent from the corresponding training fold.

| Group held out | Scored groups | Positional | Both neighbors | Top three | Positional on unseen forms | Both neighbors on unseen forms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Object | 482 | 383 | 800 | 1329 | 166/2746 | 253/2746 |
| Site | 48 | 297 | 443 | 903 | 189/3413 | 242/3413 |
| Scribe | 52 | 268 | 566 | 1015 | 148/3184 | 217/3184 |
| Formula | 278 | 389 | 724 | 1224 | 182/2916 | 249/2916 |

For the site split, first-choice accuracy was 11.2% overall and 7.1% for unfamiliar forms. The positional baseline scored 7.5% and 5.5% respectively. Splits address different questions. The apparent difference between editions also includes changes to the held-out groups. For a test with no paired words, see the [known-script results](https://github.com/ryanpavlicek/linearaworkbench/blob/v3.4.0/docs/VALIDATION.md).

## Workbench 3.4 studies

The same 1,721 records and 1,615 provisional objects are available to the browser and the offline studies. The edition corrects five numeral readings, moves two displaced lines and links HT154J faces. See the bundled `lineara/evidence.json` for the source of each change and the disposition of all 39 non-exact catalogue matches.

- `shared_fractions` accepts equations grouped by object and a domain of exact fractions for each variable. Move variables on the right to the left with negative coefficients. A repeated equation on the same object cannot increase support. The withheld result is the mass of assignments that fit the omitted object.
- `reading_posterior` takes prior weights and one complete likelihood table per independent group. It reports an equal-prior sensitivity check and the result of removing each group in turn. Correlated witnesses must be grouped before use.
- `context_paths` returns line-level witnesses from an evidence database. Count distinct objects when grouping related faces.
- `agreement` checks two reports against adjudicated decisions. The CLI stores the review history and recomputed agreement alongside accepted proposals when an adjudication file is supplied to `--review`. Preserve the private key separately. Names and independence require human verification.
- `unpaired` tests known scripts with entire lemma groups held out. It compares position and length profiles without aligned word pairs. The separate-vocabulary mode is the default. A high result with the same vocabulary on both sides can be a consequence of the shared inventory.

`comparative_forms("173")` selects Mycenaean Greek from seven varieties. The 947-entry extract preserves the source IDs and expert cognate judgments. Marked forms and possible loans are excluded by default. Missing flags do not prove that a form is attested or inherited. See [the Workbench methods](https://github.com/ryanpavlicek/linearaworkbench/blob/v3.4.0/docs/EVIDENCE.md) for limitations.

The comparative data derive from Heggarty, Paul, Cormac Anderson and Matthew Scarborough (2024), Indo-European Cognate Relationships database, MPI-EVA, Leipzig, [Lexibank CLDF v1.2.1](https://doi.org/10.5281/zenodo.23183358), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The Workbench extraction selects seven varieties, joins concepts and expert judgments and adds screening flags. The release includes the extraction script and exact input identifiers.
