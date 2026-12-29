# Methodology

This page consolidates pyaegean's evidentiary framework, Greek NLP evaluation
protocol, leakage controls, model training and quantization procedure, and data
provenance rules. Each section points to its primary record:

- Evaluation protocol, leakage controls, and metric definitions:
  [Benchmarks](Benchmarks) and [Greek NLP](Greek-NLP)
- Training scripts and int8 quantization records:
  [`training/README.md`](https://github.com/ryanpavlicek/pyaegean/blob/main/training/README.md)
  and [`training/results/`](https://github.com/ryanpavlicek/pyaegean/tree/main/training/results)
- Data sources, licenses, and cache versioning:
  [Data & Provenance](Data-and-Provenance)
- Evidence tiers and auditing workflows:
  [For Specialists](For-Specialists) and [Limitations](Limitations)

Every measured figure on this page can be reproduced with the commands listed
below.

---

## Contents

| Section | Scope | Primary source |
| --- | --- | --- |
| [1. Evidence-tier framework](#1-the-evidence-tier-framework) | Distinction between facts, measurements, and hypotheses | [For Specialists](For-Specialists) |
| [2. Evaluation methodology](#2-evaluation-methodology) | Greek NLP evaluation protocol and metrics | [Benchmarks](Benchmarks) |
| [3. Leakage control](#3-leakage-control) | Separation of training and test treebanks | [Benchmarks](Benchmarks) |
| [4. Training and quantization](#4-training-and-quantization) | Joint GreBerta training stages and weight-only quantization | [`training/README.md`](https://github.com/ryanpavlicek/pyaegean/blob/main/training/README.md) |
| [5. Data provenance, licensing, and reproducibility](#5-data-provenance-licensing-and-reproducibility) | Licensing boundaries, version manifests, and review receipts | [Data & Provenance](Data-and-Provenance) |

---

## 1. The evidence-tier framework

Every output in pyaegean falls into one of three registers. The register marks
the kind of claim being made and determines how errors are handled.

| Register | Scope | Marking | Error handling |
| --- | --- | --- | --- |
| **Established** | Facts taken from editions, lexica, and Unicode: Linear B and Cypriot sign values, Greek lexicon and morphology (Perseus AGDT, LSJ), and bundled transliterations. | Source citations (`info` / `cite`, [Data & Provenance](Data-and-Provenance), `NOTICE`). | **Correction** against the source |
| **Measured** | Model accuracies evaluated on held-out folds without training leakage (Greek offline baseline, joint neural pipeline `grc-joint-v4`, dense semantic encoder `grc-embed-v1`, and exploratory lacuna restorer `grc-restore-v1`). | Reproducible protocol ([Benchmarks](Benchmarks), [Greek NLP](Greek-NLP)). | **Reproduce or challenge** the figure |
| **Exploratory** | Analytical output over undeciphered scripts (cross-linguistic distances, morphological clusters, structure heuristics), cross-sentence Greek pro-drop/anaphora tracking (`greek.track_discourse`, `exploratory=True`), lacuna restoration candidates (`grc-restore-v1`), and all AI-layer output. | `[EXPLORATORY …]` tag, `exploratory=True` flag, red Jupyter badge, and auditable `trace()`. | **Validation** (confirm or refute) |

### Editorial certainty on tokens

Each token carries a `ReadingStatus` following Leiden and EpiDoc conventions.
The status round-trips through JSON, SQLite, and token-carrier EpiDoc:

| `ReadingStatus` | Meaning | EpiDoc / Leiden |
| --- | --- | --- |
| `certain` | Securely read (default) | — |
| `unclear` | Damaged but legible | `<unclear>` / underdot |
| `restored` | Editorially supplied | `<supplied>` / `[ ]` |
| `lost` | Not preserved / lacuna | `<gap>` or `<supplied reason="undefined">` / `[---]` |

Bundled corpora are normalized transcriptions, mostly `certain` with preserved
damage markers. In the bundled Linear A corpus, 552 tokens load as `LOST` and
120 as `UNCLEAR`, affecting 366 of the 1,721 documents; downstream code can
filter or weight damaged tokens directly.

### Undeciphered scripts

pyaegean covers two undeciphered scripts and never emits translations for them:

- **Linear A** (`lineara`): 50 of the 342 signs in the bundled inventory carry
  working sound values drawn from the 81 signs shared with Linear B, each with a
  `confidence` attribute. The remaining signs have no agreed reading. Phonetic
  transcription uses Linear B values strictly as a working convention, and Linear
  A has no Greek-reading bridge.
- **Cypro-Minoan** (`cyprominoan`): none of its 99 catalogued signs has an
  accepted sound value. pyaegean provides only the sign inventory and
  sign-sequence tokenization, with no transliteration or lexicon.

Linear B and the Cypriot syllabary write Greek, so both carry established
Greek-reading bridges.

### Auditing exploratory output

Every generative AI call returns an `ExploratoryResult` carrying an
`[EXPLORATORY …]` prefix and a `trace()` method listing the local grounding
items by source and reference. A trace reading
`grounding: none (ungrounded generation …)` indicates that the model relied only
on its pretraining weights. Grounding fidelity is tested via `ai.run_eval` /
`aegean ai eval`, which measures **groundedness** and **fabrication rate** on
fixed cases, while `aegean.translate.evaluate_translation_fidelity` compares
parse-grounded Greek-to-English translation configurations across six
philological dimensions with corrections, regressions, and SHA-256 receipts.
See [For Specialists](For-Specialists) for details.

---

## 2. Evaluation methodology

Greek NLP accuracy figures are measured on standard Ancient Greek benchmarks
under a fixed, reproducible protocol. Full tables, cross-tool comparisons, and
literature citations appear on [Benchmarks](Benchmarks) (mirrored from
`docs/benchmarks.md`).

### Protocol

- **Test sets.** Universal Dependencies Ancient Greek test folds:
  `UD_Ancient_Greek-Perseus` (commit `331ddef`, CC BY-NC-SA 2.5) and
  `UD_Ancient_Greek-PROIEL` (commit `a4ab8d4`, CC BY-NC-SA 3.0). Both are
  fetched to cache strictly for evaluation, never bundled and never trained on.
- **Scorer.** The official CoNLL 2018 shared-task evaluator (`conll18_ud_eval.py`,
  MPL-2.0), fetched with a pinned SHA-256 digest. Reported figures are F1 per
  metric.
- **Gold tokenization.** Models run over each fold's gold `FORM` column to
  isolate tagging, lemmatization, and parsing accuracy from tokenizer
  differences. End-to-end evaluation from raw text through pyaegean's own
  tokenizer scores 99.97 tokens F1 on UD Perseus and tracks gold-tokenization
  metrics closely.
- **No tagset reconciliation on UD folds.** UPOS and lemmas are scored verbatim;
  treebank convention differences count against pyaegean here (unlike
  `greek.evaluate_on_proiel`, which reconciles tagsets to isolate model errors).
- **Lemma scoring.** UD folds use exact string matching with no extra
  normalization because UD gold is already NFC and free of homograph-index
  digits. Differences in principal parts, movable nu, or proper-noun citation
  forms count as errors. Native-corpus evaluations (`evaluate_on_nt` and
  `evaluate_on_proiel`) apply NFC normalization and strip homograph-index digits
  because those golds are not pre-normalized.
- **Train / dev / test split.** Models train on the leakage-checked corpus
  (§3). Development folds govern early stopping, checkpoint selection, schedule
  tuning, and quantization gating. Test folds are evaluated once on the frozen
  release candidate and never used for selection.

### Checkpoint selection and export gating

Candidate model selection enforces a frozen, machine-readable policy over the
leakage-checked Perseus and PapyGreek development sources (superseding the
historical v3 script's local average of LAS and lemma accuracy). The policy
binds the exact release decoder, guards all seven reported tasks globally and
per source alongside OOV lemma accuracy, and weights literary and documentary
sources equally. No guarded development metric may drop more than 0.01
percentage point below its baseline.

The selector verifies the source manifest and every candidate report, recomputes
scores from integer counts, rejects missing or mismatched evidence, and ranks
passing candidates by Pareto fronts with deterministic tie-breakers. It operates
exclusively on development evidence and never executes a model or reads a locked
test fold. Locked test folds are scored once after a candidate is frozen.

Export and optimization sit inside this gate. Conversion commands stage an
artifact, rebuild reference and candidate development reports from prediction
records, and compare every guarded metric plus decoded UPOS, XPOS, UFeats,
lemma, head, and relation. A framework export must be prediction-identical to
its reference; an optimized artifact must reduce total artifact bytes while
staying within its declared tolerances. Qualification runs the full development
set through ONNX Runtime on CPU in sequential/windowed mode, recording latency,
resident memory, artifact size, runtime versions, and the active execution
provider (probing CUDA if installed). Development qualification records govern
promotion; they are not published benchmarks and never touch locked test folds.
A smaller ONNX graph is not guaranteed to run faster.

### Metric definitions

All metrics are percentages against human-annotated gold data (higher is better):

| Metric | Definition |
| --- | --- |
| **UPOS** | Universal Dependencies 17-tag coarse part of speech. |
| **XPOS** | Treebank-specific fine-grained tag; incomparable across treebanks with distinct tagsets (`n/a` where schemes differ). |
| **UFeats** | Full morphological feature bundle (case, number, gender, tense, mood, voice, person). Exact-match only: every feature must agree. |
| **Lemma** | Dictionary citation form (`λέγει` → `λέγω`). |
| **UAS** | Unlabeled Attachment Score: share of tokens attached to the correct syntactic head. |
| **LAS** | Labeled Attachment Score: correct syntactic head and correct dependency relation label. |

The evaluator reports **F1** per metric. **Bootstrap confidence intervals**
(e.g. `[90.29, 91.51]`) estimate sampling variability by resampling sentences
with replacement (`greek.bootstrap_ud`, default 999 resamples).

### Measured neural pipeline scores

The shipped joint model (`grc-joint-v4`, activated via
`greek.use_neural_pipeline()` with the `[neural]` extra) uses a single
domain-adapted GreBerta-512 encoder with multi-schema conditioning to predict
UPOS, XPOS, UD FEATS, five PROIEL-schema auxiliary features, dependency trees
(single-root Chu-Liu/Edmonds MST decoding, supporting non-projective trees), and
preverb-aware edit-script lemmas. Measured once through pyaegean's own CPU
sequential inference path:

| Test fold | Lemma | UAS | LAS | UPOS | UFeats | XPOS |
| --- | --- | --- | --- | --- | --- | --- |
| UD Perseus (in family) | 95.02 | 90.89 | 86.47 | 97.36 | 96.55 | 94.36 |
| UD PROIEL (`schema="koine_proiel"`, OOD) | 91.15 | 82.66 | 74.37 | 87.94 | 88.10 | n/a |
| UD PROIEL (default `agdt_perseus`, OOD) | 91.21 | 82.66 | 63.64 | 87.36 | 59.40 | n/a |

Historical decoder-v1 training of the earlier `v2`/`v3` recipe has five seed
replicates; across those five seeds, UD Perseus test mean ± standard deviation
was LAS 85.58 ± 0.10, UAS 90.15 ± 0.12, UPOS 97.00 ± 0.06, UFeats 96.06 ± 0.04,
lemma 94.30 ± 0.02, and XPOS 93.52 ± 0.05 (PROIEL LAS 63.50 ± 0.04). Within-fold
95% percentile bootstrap confidence intervals (999 resamples) accompany every
headline figure on [Benchmarks](Benchmarks).

Out-of-domain PROIEL scores are always reported alongside in-family Perseus
scores because no pyaegean model trains on PROIEL. Under default `agdt_perseus`,
PROIEL UFeats and LAS reflect annotation-scheme divergence; passing
`schema="koine_proiel"` on the same `grc-joint-v4` checkpoint closes most of
that convention gap (UFeats 88.10, LAS 74.37) with zero PROIEL training data.

A second out-of-domain test evaluates the pipeline against the **Nestle 1904**
Greek New Testament (`greek.evaluate_on_nt()`): lemma 90.20 (90.97 with opt-in
OOV reranker) and reconciled UPOS 89.68 across 137,303 tokens. No NT text enters
training.

### Zero-dependency baseline

The offline rule, seed, paradigm (`use_paradigms()`), and AGDT treebank
(`use_treebank()`) baseline runs without third-party neural dependencies (66.98%
lemma accuracy bare on the full NT, 71.21% with `use_paradigms()`; historical
pure-Python stack reference rows appear in [Benchmarks](Benchmarks)). Because
`use_treebank()` builds from the full AGDT (which includes UD-Perseus test
forms), its Perseus lookup coverage is an in-training upper bound, while PROIEL
and NT reflect out-of-domain performance. Generalization accuracy claims rest
on the neural pipeline.

### Reproducing the measurements

```python
from aegean import greek

greek.use_neural_pipeline()
greek.evaluate_on_ud("perseus", "test")                        # in-family
greek.evaluate_on_ud("proiel", "test", schema="koine_proiel")  # out of domain
greek.evaluate_on_nt()                                         # Koine / NT, out of domain
```

```bash
aegean greek eval ud --fold perseus --split test --neural
aegean greek eval ud --fold proiel --split test --schema koine_proiel --neural
aegean greek eval nt --neural
```

Every published score is stored in `training/results/published-claims.json`.
`tests/test_benchmark_claims.py` checks documentation echoes against that
registry on every commit, and `scripts/check_benchmarks.py` re-measures the
offline-stack rows. Full tables, external system comparisons, and citations live
on [Benchmarks](Benchmarks); evaluation functions are documented on
[Greek NLP](Greek-NLP#standard-benchmark-evaluation-universal-dependencies).

---

## 3. Leakage control

UD Perseus converts sentences directly from the Perseus AGDT, so naive training
on AGDT leaks the evaluation set. Two controls prevent test leakage in the
neural pipeline:

- **UD-Perseus exclusion manifest.** `aegean.greek.ud.agdt_ud_overlap()` maps
  every UD-Perseus dev and test sentence back to its AGDT source and confirms
  identity by NFC form-sequence matching: **2,443 form-identical sentences
  across 5 AGDT
  files**. Neural training excludes every sentence in that manifest (cached at
  `ud-grc/agdt-ud-exclusion.json`).
- **Held-out PROIEL and cross-treebank deduplication.** No pyaegean model trains
  on PROIEL. Combined-corpus training adds the Gorman and Pedalion treebanks
  (both CC BY-SA 4.0); overlap checks exclude 1,591 Gorman sentences and 155
  Pedalion sentences matching either evaluation fold, and Gorman's Herodotus
  files (which share text with PROIEL's `hdt.xml`) are dropped at source.

The pure-Python baseline is the sole exception: it builds directly from the full
AGDT, making its Perseus score an in-training upper bound and its PROIEL score
the out-of-domain figure.

Licensing enforces the same split: models train exclusively on CC BY-SA
treebanks (AGDT, Gorman, Pedalion) and open CC-licensed Greek corpora, while CC
BY-NC-SA evaluation treebanks (UD Perseus, UD PROIEL, PROIEL) are fetched solely
for evaluation and never enter training (§5).

---

## 4. Training and quantization

Training code lives in
[`training/`](https://github.com/ryanpavlicek/pyaegean/tree/main/training) and
does not ship in the Python wheel. Trained weights are published as GitHub
release assets and fetched to the local cache on demand. Evidence files for all
recorded runs live in
[`training/results/`](https://github.com/ryanpavlicek/pyaegean/tree/main/training/results).

### Data splits

- **Train:** AGDT + Gorman + Pedalion (~1.41M tokens) plus leakage-filtered open
  CC-licensed Greek corpora for continued pretraining and 5-teacher silver
  distillation, minus all sentences in the UD-Perseus dev+test exclusion
  manifest (`aegean.greek.ud.agdt_ud_overlap()`) and all PROIEL/Herodotus/PapyGreek
  overlaps.
- **Dev:** UD-Perseus dev and PapyGreek dev folds, used for early stopping,
  checkpoint selection, OOV reranker weight fitting, calibration fitting, and
  quantization gating.
- **Test:** Disjoint from train and dev; scored once against the finished model.

`training/data/` and `training/out/` are gitignored; datasets rebuild
deterministically from cached upstream sources.

### Model stages

A single domain-adapted **GreBerta-512** encoder backs all 18 output heads in
one forward pass:

- **Continued pretraining:** Adapt GreBerta (Apache-2.0 RoBERTa for Ancient
  Greek) on open CC-licensed Greek corpora across literary, documentary, and
  post-Classical registers.
- **Multi-schema joint tagging and morphology:** Predict UPOS, 9-position AGDT
  XPOS, UD FEATS, and five PROIEL-schema auxiliary morphological features
  conditioned on explicit schema embeddings (`agdt_perseus`, `gorman`,
  `pedalion`, `documentary`, `koine_proiel`).
- **Biaffine parser:** Dozat–Manning arc and relation scorers on the shared
  encoder with single-root Chu-Liu/Edmonds MST decoding.
- **Preverb-aware lemmatizer:** `PreverbStemCodec` edit-script classifier plus a
  train-only form lookup on the same checkpoint, paired with annealed diplomatic
  orthographic training.
- **Ensemble distillation & export:** Distill a 5-teacher ensemble into a single
  compact student, export torch-free ONNX, and apply weight-only quantization to
  build the shipped `grc-joint-v4` asset (historical `grc-joint-v3` and fp32
  `grc-joint-v2` remain archived for reproducibility).

Candidate joint checkpoints adhere to the dependency-free
`pyaegean-neural-preprocessing-v1` contract across training, evaluation, and
runtime inference. Checkpoints record their annotation profile, NFC
normalization, pretokenized RoBERTa policy, alignment rules, and subword limit;
export validates each field against the serialized tokenizer, requires a unique
model identity, rejects stale or foreign output files, and writes a schema-1
content manifest. Historical `grc-joint-v3` retains its original legacy manifest
and measured numbers unchanged.

Release training receipts bind the exact selection-policy file and digest so a
checkpoint stays tied to its selection criteria. Operational records bind the
report's model identity and full bundle digest. Optimization accepts only the
exact fp32 source named in its reference evidence and writes reproducible
archives for passing candidates.

The runtime registry defines four variant labels (`default`, `fast`, `compact`,
and optional `balanced`) independently of any candidate model:

- `default`: the release-selected artifact (currently `grc-joint-v4`); makes no
  speed or size claim.
- `compact`: artifact size ≤ 90% of the reference.
- `fast`: five same-environment full CPU runs with median latency ≤ 90% of the
  reference and at least four candidate runs faster than the reference median.
- `balanced`: meets the `compact` size bound plus five runs with median latency
  and median peak resident memory each ≤ 105% of the reference.

An ONNX numeric format never earns a variant label without meeting these gates.
Until a qualified candidate earns them, `fast`, `compact`, and `balanced` remain
reserved and unavailable. Public award receipts record operational summaries and
hashes; they omit development scores, predictions, rejected candidates, and raw
timing series.

### Quantization

The shipped `grc-joint-v4` archive is **179 MB** (`tar.gz`, 171.2 MiB; **190 MB**
uncompressed `model.onnx`), roughly 3× smaller than the uncompressed fp32
reference (**579 MB** `model.onnx`). On 200 Perseus dev sentences (3,931 tokens),
quantization achieved **99.92% minimum parity across all 18 output heads**,
**100.00%** on all five `koine_proiel` feature heads, **100.00%** dynamic batch-4
parity, and **100.00%** GPU-vs-CPU parity. The recipe applies **weight-only int8
+ fp16 with fp32 activations**: ONNX Runtime `MatMulNBits` (block size 128,
symmetric) on MatMul weights, fp16 on remaining weights, and fp32 activations
throughout.

Full int8 quantization (quantized activations) collapses the GreBerta encoder
because of activation outliers: recorded dynamic and static int8 runs dropped
UPOS from 97 to 16–32 and LAS from 86 to 1–13, exceeding the ≤ 0.3-point
acceptance gate. Those excluded runs are recorded in
`training/results/gate-report.json`, and shipped `v4` sizes and parity checks in
`training/results/v4-locked-test-qualification-2026-11-30.json`.

Weight-only quantization trades CPU throughput for download size: `MatMulNBits`
CPU kernels run at roughly 20–70 words/s on plain laptop CPU versus ~300 words/s
for the historical fp32 reference on the development machine. Throughput varies
by hardware and sentence length, so treat these figures as illustrative
estimates. The quantized asset requires `onnxruntime >= 1.23` for its 8-bit
`MatMulNBits` CPU kernel. Models run torch-free on `numpy` + `onnxruntime` and
load only when activated.

### Dense semantic encoder (`grc-embed-v1`)

`grc-embed-v1` (activated via `greek.use_embedder()`, `[neural]` extra) is a
GreBerta-512 bi-encoder fine-tuned leakage-clean on **121,078 work-disjoint
pairs** drawn strictly from open-licensed (Public Domain, CC0, CC BY, CC BY-SA)
Ancient Greek corpora, parallel English translations, and lexica, with zero
NonCommercial training or evaluation data. It outputs unit-normalized
Matryoshka vectors at `128`, `256`, `384`, and `768` dimensions (defaulting to
compact `float16` `256d` corpus sidecars).

The shipped ONNX archive (**~115 MB** / 110.1 MiB `tar.gz`; **~128 MB** / 121.7
MiB uncompressed `model.onnx`) combines 8-bit weight-only `MatMulNBits` with
int8 word embeddings and fp16 non-MatMul weights, verified against the fp32
PyTorch model (mean cosine `0.9996`, top-10 overlap `0.985`, CPU batch-1 vs.
batch-8 and CPU-vs-CUDA mean cosine `1.0000`). Evaluated once on the held-out
locked test split (`6,531` pairs, `6,483`-passage gallery, zero split overlap;
evidence: `training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`),
`grc-embed-v1` reaches **0.7955 MRR@10** and **98.22% hard-negative win rate**
versus `0.2086` / `26.17%` for diacritic-folded TF-IDF. For Greek-to-Greek
search, hybrid Reciprocal Rank Fusion (`mode="hybrid"`) pairs dense conceptual
recall with FTS5 lexical exactness on verbatim quotations and rare n-grams.

### Exploratory epigraphic and papyrological lacuna restorer (`grc-restore-v1`)

`grc-restore-v1` (activated via `greek.use_restorer()`, `[neural]` extra) pairs
a GreBerta-512 context encoder and a 3-layer 97-character local boundary encoder
(48 characters per side with direct boundary-edge conditioning) with a 4-layer
exact-length countdown character decoder (`296`-token canonical NFC Greek
character vocabulary, `284` output tokens; exact length 1 to 20 NFC characters
enforced via constrained beam search). It was trained on **148,252 strictly
attested `certain`-only spans** across 51,116 document groups from five
open-licensed corpora (DDbDP papyri, I.Sicily, IOSPE, Aphrodisias IAph2007, and
EDH; zero NonCommercial data and zero editorially restored targets).

The shipped two-graph ONNX archive (**~134 MB** / 128.1 MiB `tar.gz`; **140.8
MiB** uncompressed across `encoder.onnx` 131.9 MiB and `decoder.onnx` 8.9 MiB)
uses weight-only 8-bit `MatMulNBits` (block 128, symmetric) plus per-row int8
BPE embeddings with pure IEEE-754 fp32 activations, verified on dev at **100.00%
CPU vs. CUDA EP** top-1 and top-5 parity (`0.00 pp` CER drift, `n=200`) and
96.0% top-1 / 96.3% top-5 overlap vs. fp32 PyTorch (`0.33 pp` poly / `0.26 pp`
folded CER drift). Evaluated once on the document- and Trismegistos-ID-disjoint
locked test split (`5,725` spans / `42,846` target chars + matched `1,000`-span
diplomatic uppercase view; evidence:
`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`),
`grc-restore-v1` reaches **55.05% polytonic CER / 47.86% Top-5** (**51.91%
folded CER / 48.59% folded Top-5**) versus `70.95%` / `29.07%` for the
exact-length 5-gram lexical baseline, and **56.87% CER / 42.10% Top-5** on the
diplomatic uppercase slice (`n=1,000`). Every returned result carries
`exploratory=True` and `EXPLORATORY_RESTORATION_NOTE` to flag neural
restorations as ranked hypotheses.

### Annotation and domain profile records

The annotation registry records output provenance without altering model
evaluation. Immutable, SHA-256-identified `AnnotationProfile` records declare
output labels, relation schemes, segmentation, normalization, mapping direction,
and reversibility/loss. `DomainProfile` records carry caller-supplied source
scope and editorial layer metadata (pyaegean never infers them automatically
from text).

Default inference emits the canonical Perseus/AGDT-derived UD convention, while
`grc-joint-v4` also supports explicit `schema="koine_proiel"` conditioning for
PROIEL-convention morphology and relations. Differences between Perseus/AGDT and
UD-PROIEL (POS collapse, token splits, missing features, dependency
restructuring) are documented as diagnostic comparisons and can be
non-invertible. Native-PROIEL XML evaluation strips `#N` homograph suffixes and
omits empty tokens; exact UD-fold evaluation does not. The PapyGreek `orig` fold
swaps in diplomatic `FORM` spellings while retaining regularized-layer gold
analyses. Receipt schema 4 binds the runtime variant, composed output profile,
and ordered post-processing steps; schemas 1–3 remain readable for archived
historical evidence.

---

## 5. Data provenance, licensing, and reproducibility

Full per-dataset provenance and licensing live on
[Data & Provenance](Data-and-Provenance).

### Bundled vs. fetched assets

Code and small text JSON tables are bundled in the wheel and work offline with
zero third-party dependencies. Large or license-restricted assets are fetched on
demand into a persistent local cache and verified by SHA-256. CI's
`scripts/check_footprint.py` enforces wheel size limits and zero-dependency
import speed. Cached downloads persist until removed.

### Licensing separation

- **Training treebanks (CC BY-SA):** AGDT (CC BY-SA 3.0), Gorman (CC BY-SA 4.0),
  and Pedalion (CC BY-SA 4.0). Derived model weights are published under
  ShareAlike terms as fetched release assets, never bundled.
- **Evaluation treebanks (CC BY-NC-SA):** UD-Perseus (CC BY-NC-SA 2.5),
  UD-PROIEL (CC BY-NC-SA 3.0), and PROIEL (CC BY-NC-SA 3.0), plus the CoNLL
  2018 scorer (MPL-2.0). Fetched strictly for `evaluate_on_ud()` /
  `evaluate_on_proiel()`, with NonCommercial and ShareAlike terms passing
  through to the user.

The base encoder `bowphs/GreBerta` is Apache-2.0; the derived `grc-joint`,
`grc-embed`, and `grc-restore` release archives are CC BY-SA 4.0; the pyaegean
wheel remains Apache-2.0. Bundled Aegean sign data derives from the Unicode
Character Database (Unicode-3.0), and the Linear A corpus JSON derives from
GORILA via `mwenge/lineara.xyz` (Apache-2.0) without redistributing facsimile
plates. NonCommercial corpora (DAMOS, SigLA, IIP, IGCyr, Crete, Homer Multitext)
and CC0 Nestle 1904 NT are catalogued on [Data & Provenance](Data-and-Provenance).

### Pinning an analysis

`data.versions()` outputs a JSON manifest recording `package`, `bundled` (live
SHA-256 hashes of bundled JSON files), and `fetched` (pinned URL, SHA-256,
license, and cache status for every remote asset):

```python
import json
import aegean
from aegean import data

with open("data-versions.json", "w", encoding="utf-8") as f:
    json.dump({"package": aegean.__version__, "data": data.versions()}, f, indent=2)
```

```bash
aegean library versions --json > data-versions.json
```

Store `aegean.__version__` and this manifest alongside published results, or
package the corpus (or license-clean retrieval pointer), review CSVs, analysis
receipts, and generated citations into a single SHA-256-verified archive with
`aegean bundle create`. Loaded literary works record their upstream commit in
`Provenance.data_version`, and filtered corpora carry subset metadata in
citations. Cite the underlying scholarly edition alongside pyaegean; see
[For Specialists](For-Specialists) and
[Citing Computational Assistance](Citing-Computational-Assistance).

### Training-environment evidence

`training/environment-lock.json` defines the reproducible training environment
specification (Python, CUDA/cuDNN, PyTorch, and ONNX Runtime versions) used for
model builds. Completed locked-test qualification records, artifact SHA-256
digests, quantization parity checks, and dataset receipts for the shipped models
are archived in `training/results/v4-locked-test-qualification-2026-11-30.json`
(`grc-joint-v4`),
`training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`
(`grc-embed-v1`), and
`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`
(`grc-restore-v1`).

### Bounded public review receipt

From a clean checkout, `python scripts/reproduce_review.py` verifies every file
in the canonical public review manifest by SHA-256 and reproduces one small,
project-authored offline result without network access, model execution,
bytecode writes, or cache creation. It checks file integrity and offline
regression parity; it does not rerun neural benchmarks or constitute external
peer review. See [Independent Review](Independent-Review) for model and data
cards, scope, and the discrepancy reporting form.

---

## See also

- [Greek NLP](Greek-NLP): pipeline usage, backend tiers, and evaluation calls
- [Benchmarks](Benchmarks): full evaluation tables, external comparisons, and citations
- [Data & Provenance](Data-and-Provenance): dataset registry, licenses, and cache layout
- [For Specialists](For-Specialists): evidence tiers, auditing, and contributing corrections
- [Independent Review](Independent-Review): bounded review command and evidence map
- [Limitations](Limitations): boundaries of evidence, licensing, accuracy, and scope
