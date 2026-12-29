# Validation and review

This page records how pyaegean verifies its code, benchmarks, and data, how to
review annotations interactively, how to package reproducible research bundles,
and which parts of the project have received outside peer review.

Related documentation covers the evaluation protocol
([Methodology](Methodology)), measured scores ([Benchmarks](Benchmarks)), and
dataset licensing ([Data & Provenance](Data-and-Provenance)).

---

## Summary

| Question | Status | Reference |
| --- | --- | --- |
| Are accuracy figures reproducible? | Yes, via a fixed protocol on held-out folds with reproduction commands. | [Benchmarks](Benchmarks), [Methodology](Methodology) |
| Is the test set excluded from training? | Yes, via an exclusion manifest and a license split. | [Methodology](Methodology#3-leakage-control) |
| Do public functions have output-checking tests? | Yes, required for all public APIs. | [CONTRIBUTING](https://github.com/ryanpavlicek/pyaegean/blob/main/CONTRIBUTING.md#tests) |
| Are published numbers guarded against drift? | Yes, pinned to a JSON registry checked on every commit. | [Claims registry](#claims-registry) |
| Has the software undergone external scholarly peer review? | No. | [External review status](#external-review-status) |
| Has it undergone a formal external software audit? | No. | [External review status](#external-review-status) |
| How are errors or challenges submitted? | Through the Correction, Validation, Data-contribution, or Reproduction-discrepancy issue forms. | [Reporting errors and submitting findings](#reporting-errors-and-submitting-findings) |

---

## Internal verification

The checks below run inside the project repository and in continuous
integration across all supported Python versions prior to release, alongside
linting and type-checking.

### Output-checking tests

Every public function must have a test asserting its output against gold data,
a hand-computed value, or a formal invariant (round-trip preservation, range
bound, or symmetry). A test that only checks that a call runs without raising an
exception is insufficient. Two earlier defects (a dead elision entry and an
incorrect dative-plural accent) passed execution-only checks before output
assertions caught them.

### Benchmark protocol and leakage controls

UD-Perseus, UD-PROIEL (with default `agdt_perseus` and explicit `koine_proiel`
schema conditioning), PapyGreek (regularized and diplomatic `orig`), and the
small-sample Euripides *Bacchae* verse fold are scored with the official CoNLL
2018 evaluator (SHA-256-pinned) over gold tokenization, accompanied by 95%
bootstrap confidence intervals. The Nestle 1904 Greek New Testament and the DBBE
Byzantine book-epigram fold provide additional out-of-domain checks for lemmas
and tagging (their golds lack dependency trees), and
`training/results/hard-input-coverage-ledger-v1.json` records deterministic
offline hard-input diagnostics. Out-of-domain figures are always reported
alongside in-family scores.

Two controls prevent test leakage: `aegean.greek.ud.agdt_ud_overlap()` maps
every UD-Perseus dev and test sentence back to its AGDT source and removes it
from training, and models train only on CC BY-SA treebanks while CC BY-NC-SA
treebanks remain strictly evaluation-only. Dense retrieval (`grc-embed-v1`) and
exploratory lacuna restoration (`grc-restore-v1`) are qualified under the same
one-shot locked-test discipline: 6,531 work-disjoint pairs against a
6,483-passage gallery for retrieval
(`training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`), and
5,725 document-disjoint `certain`-only epigraphic and papyrological spans (plus
a 1,000-span diplomatic uppercase slice) for restoration
(`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`).
Full details appear on [Methodology](Methodology) and [Benchmarks](Benchmarks).

### Claims registry

Every published benchmark number is recorded in
`training/results/published-claims.json`. `tests/test_benchmark_claims.py`
asserts that documentation echoes match that registry on every commit, and
`scripts/check_benchmarks.py` re-measures the offline-stack rows against it.
Any updated measurement lands with its evidence file, registry update, and
documentation update in the same commit.

### Adversarial internal audits

Before major milestones, the repository undergoes internal adversarial reviews
targeting correctness, regressions in recent diffs, propagation of bug fixes
across sibling code paths, handling of malformed or hostile inputs, agreement
between documented examples and live execution, and philological accuracy
against standard authorities (Smyth, LSJ, and published editions). Every
candidate finding is reproduced independently before changing code, and
confirmed fixes ship with regression tests.

---

## External review status

Internal automated tests and audits catch code regressions, stale numbers, and
data defects, but they do not constitute external scholarly peer review or an
independent software audit.

**Upstream scholarship.** Established-tier data (sign values, Greek lexica and
morphology, bundled transliterations, treebank annotations, and evaluation
golds) derives from published, externally reviewed scholarly editions and
datasets (GORILA, Perseus AGDT, LSJ, Nestle 1904, DAMOS, epigraphic corpora,
and the CoNLL 2018 evaluator). Every record cites its source, and errors in
transcription or mapping are corrected against that authority.

**pyaegean software and derived results.** The codebase, its integration of
upstream sources, its measured benchmark numbers, and its exploratory outputs
have not received external scholarly peer review or an external software audit.
Measured numbers are reproducible from the recorded protocol; they have no
external certification. Undeciphered-script analyses (Linear A and Cypro-Minoan)
and all AI-layer outputs carry exploratory labels at the point of use. See
[For Specialists](For-Specialists) and [Limitations](Limitations).

---

## Interactive annotation review and disagreement adjudication

Automated annotations can be audited, proofed, and adjudicated through two
workflows without editing raw JSON by hand:

- **Inline browser proofing (`aegean browse`, zero extra dependencies).** Launch
  the local Greek visual browser (`aegean browse`) to inspect passages with
  Schema-2 uncertainty highlighting, proof token lemmas, parts of speech, and
  morphology inline, and persist human decisions transactionally to SQLite or
  verified `aegean.bundle` archives. See
  [Greek Visual Browser](Greek-Browser).
- **Review spreadsheets and multi-reviewer adjudication (`aegean review`,
  `[cli]` extra).** Export a compact review CSV (optionally prioritized via
  `--priority calibrated-risk`), edit decisions in any spreadsheet, merge
  multiple reviewers' copies, and apply verified decisions back to the corpus:

```bash
# Export an editable review table paired with a SHA-256-bound .companion.json snapshot
aegean review export nt -o review.csv --layout editable --priority calibrated-risk

# Merge two reviewers' copies and flag disagreements explicitly
aegean review merge alice.csv bob.csv -o merged.csv --on-conflict report

# Apply reviewed decisions back to the corpus snapshot
aegean review apply nt merged.csv -o nt-reviewed.json --reviewer "Your Name"
```

In Python, `aegean.io.merge_review_tables(..., on_conflict="report")` merges
reviewer spreadsheets and lists every disagreement with each reviewer's decision
(`accept`, `correct`, `defer`, `reject`), value, note, and citation. Companion
snapshot hashes verify edited CSVs before `aegean review apply`
without drifting from the analyzed corpus snapshot. See
[When the Tool Is Wrong](When-the-Tool-Is-Wrong).

---

## Reproducible research bundles

To share a study with collaborators, reviewers, or an archive, package all
inputs, human review artifacts, receipts, and citations into a single
deterministic, SHA-256-verified `.zip` archive (`aegean-research-bundle/1`)
using `aegean bundle` or the Python `aegean.bundle` module:

```bash
# Create a license-clean bundle with corpus, review CSVs, and evaluation receipts
aegean bundle create study-bundle.zip \
  --corpus isicily \
  --title "Sicilian funerary lemmas" \
  --review review.csv \
  --receipt eval-receipt.json

# Inspect manifest metadata and member hashes without extracting
aegean bundle inspect study-bundle.zip

# Verify archive path safety and SHA-256 checksums for every member
aegean bundle verify study-bundle.zip

# Unpack and reconstruct corpus + workspace (pass --fetch for pointer corpora)
aegean bundle hydrate study-bundle.zip ./reproduced-study --fetch
```

By default (`--embed-corpus auto`), redistributable corpora are embedded as
`corpus.json.gz`, while NonCommercial or restricted corpora (such as `damos`,
`sigla`, `iip`, `igcyr`, `crete`, or `homer-scholia`) are recorded as
license-clean retrieval pointers (`CorpusReference`) so the bundle remains
redistributable; `aegean bundle hydrate --fetch` reconstructs the exact corpus
from its pinned upstream asset. Passing `--embed-corpus always` embeds an NC
corpus for private archival and marks `manifest.redistributable = false` with an
explicit warning.

Every bundle automatically includes:

- `manifest.json` with `pyaegean` version, policy flags, and per-member SHA-256
  digests
- any supplied review CSVs alongside their `.companion.json` snapshots
- any supplied analysis or evaluation receipts and optional workbench state
  backups (`--state`)
- generated citations in `CITATIONS.bib`, `CITATIONS.txt`, and `citations.json`

The same operations are available in Python via `aegean.bundle`
(`create_bundle`, `inspect_bundle`, `verify_bundle`, `extract_bundle`, and
`hydrate_bundle`).

---

## One-command evidence check

An independent reviewer can verify the repository's public evidence records from
a clean source checkout with:

```bash
python scripts/reproduce_review.py
```

The script checks every file in `review/review-manifest-v1.json` by SHA-256 and
reproduces one small, project-authored offline result without network access,
neural model execution, bytecode writes, or cache creation. A pass confirms
file integrity and offline regression parity; it does not rerun the neural
benchmarks or establish external certification. See
[Independent Review](Independent-Review) for the model card, data card, and
discrepancy reporting workflow.

---

## Reporting errors and submitting findings

External corrections and refutations are recorded with their source citations.
Four GitHub issue forms cover the standard cases (New issue → select a
template):

| Form | Use when | Include |
| --- | --- | --- |
| **Correction** | An established fact is wrong (sign value, gloss, lemma, bridge reading, or benchmark item) | Exact value and published source |
| **Validation** | Confirming or refuting an exploratory result | Output, verdict, reasoning, and `trace()` |
| **Data contribution** | Adding a single sourced, openly licensed fact | Fact and citation |
| **Reproduction discrepancy** | Review script, benchmark protocol, or digest fails to match | Versions, hashes, environment, expected and observed output, and local edits |

Check [Limitations](Limitations) for known boundaries before filing, and see
[For Specialists](For-Specialists) (§6) for target file paths and tests. Open a
form from the
[issue chooser](https://github.com/ryanpavlicek/pyaegean/issues/new/choose), or
review the
[contribution menu](https://github.com/ryanpavlicek/pyaegean/blob/main/CONTRIBUTING.md#good-first-contributions-a-menu)
for pull requests.

---

## See also

- [For Specialists](For-Specialists): evidence tiers and contribution paths
- [Benchmarks](Benchmarks) and [Methodology](Methodology): measured scores,
  evaluation protocol, and leakage controls
- [Independent Review](Independent-Review): bounded verification command, model
  and data cards, and discrepancy form
- [When the Tool Is Wrong](When-the-Tool-Is-Wrong): error analysis and
  review CSV workflows
- [Greek Visual Browser](Greek-Browser): local visual reading and inline
  annotation proofing (`aegean browse`)
- [Citing Computational Assistance](Citing-Computational-Assistance): citing
  editions, versions, receipts, and bundles
- [Data & Provenance](Data-and-Provenance) and [Limitations](Limitations):
  upstream datasets, licenses, and documented limits
