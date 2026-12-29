# Benchmarks

This page collects pyaegean's measured Greek NLP results, evaluation protocol, and
cited comparison numbers from the literature. Every figure matches the canonical
record in `docs/benchmarks.md` and `training/results/published-claims.json`, which
per-commit tests verify automatically. See [Reproduce the numbers](#reproduce-the-numbers)
to run any evaluation locally.

## Metric definitions

All Universal Dependencies (UD) scores are percentages (CoNLL 2018 F1) against
human-annotated gold text:

| Metric | Plain-English meaning |
| --- | --- |
| **UPOS** | Basic part of speech (noun, verb, adjective, preposition) from Universal Dependencies' 17-tag set. |
| **XPOS** | Finer treebank-specific part-of-speech tag; marked `n/a` when two treebanks use incompatible tagsets. |
| **UFeats** | Full grammatical form of a word (case, number, gender, tense, mood, voice, person). Counts as right only when every feature matches. |
| **Lemma** | Dictionary headword (`λέγει` → `λέγω`, `ἀνθρώπους` → `ἄνθρωπος`). |
| **UAS** | Unlabeled Attachment Score: how often each word attaches to the right parent word in the sentence's grammar tree. |
| **LAS** | Labeled Attachment Score: same as UAS, plus getting the grammatical role right (subject, object, modifier, and so on). |
| **CLAS** | Content-word LAS: LAS scored on content words, excluding punctuation and function words. |

95% confidence intervals (for example `[85.75, 87.14]`) estimate the plausible score
range across sentence resamples (`greek.bootstrap_ud()`, 999 resamples).

## The neural pipeline (shipped)

The shipped joint model (`grc-joint-v4`, activated by `greek.use_neural_pipeline()`,
`[neural]` extra) is a single domain-adapted GreBerta-512 ONNX checkpoint with 18
output heads: UPOS, 9-position AGDT XPOS, UD FEATS, five PROIEL auxiliary feature
heads (`Definite`, `PronType`, `Polarity`, `Reflex`, `Poss`), single-root
Chu-Liu/Edmonds MST dependency trees, and preverb-aware edit-script lemmas. It
supports five annotation schemas (`agdt_perseus`, `gorman`, `pedalion`,
`documentary`, `koine_proiel`), diplomatic orthography augmentation, and 5-teacher
probability-space distillation over leakage-filtered open Greek text on top of the
audited AGDT, Gorman, and Pedalion treebanks. Measured once on CPU sequential with
gold tokenization and the official CoNLL 2018 evaluator (evidence:
`training/results/v4-locked-test-qualification-2026-11-30.json`):

| Test fold | Lemma | UAS | LAS | UPOS | UFeats | XPOS |
| --- | --- | --- | --- | --- | --- | --- |
| **UD Perseus** | **95.02** | **90.89** | **86.47** | **97.36** | **96.55** | **94.36** |
| UD PROIEL (`schema="koine_proiel"`) | 91.15 | 82.66 | 74.37 | 87.94 | 88.10 | n/a |
| UD PROIEL (default `agdt_perseus`) | 91.21 | 82.66 | 63.64 | 87.36 | 59.40 | n/a |

UD PROIEL is an **out-of-domain** fold with zero PROIEL training data (see
[Leakage controls](#leakage-controls)). Passing `schema="koine_proiel"` on the same
checkpoint lifts PROIEL UFeats from 59.40 to 88.10 (+28.70) and LAS from 63.64 to
74.37 (+10.73).

UD Perseus scores with 95% sentence-level percentile bootstrap confidence intervals
(999 resamples, `greek.bootstrap_ud()` default) beside the highest published result
per category:

| Metric | pyaegean | 95% CI | Cited comparison | Margin |
| --- | --- | --- | --- | --- |
| UPOS | **97.36** | [97.09, 97.59] | 95.83 (2023) | +1.53 |
| XPOS | **94.36** | [93.98, 94.70] | 91.09 (2023) | +3.27 |
| UFeats | **96.55** | [96.27, 96.82] | 92.56 (odyCy 2023) | +3.99 |
| Lemma | **95.02** | [94.68, 95.33] | 91.14 (GreTa+Chars 2023) | +3.88 |
| UAS | **90.89** | [90.29, 91.51] | 88.20 (2023) | +2.69 |
| LAS | **86.47** | [85.75, 87.14] | 83.98 (2023) | +2.49 |

The 95% lower bounds (85.75 LAS, 90.29 UAS, 94.68 lemma) stay above the cited
comparison numbers across all six metrics; CLAS is 86.30. On raw text end to end
(pyaegean's own tokenizer, tokens F1 99.97, sentences F1 98.70), `grc-joint-v4`
scores LAS 86.37, UAS 90.78, UPOS 97.31, and lemma 94.99 (95.42 with the opt-in OOV
reranker). Full citations live in
[Cross-tool comparison](#cross-tool-comparison-with-citations).

**Historical seed replication.** Five decoder-v1 training runs of the earlier
`v2`/`v3` recipe averaged **LAS 85.58 ± 0.10**, UAS 90.15 ± 0.12, UPOS
97.00 ± 0.06, UFeats 96.06 ± 0.04, lemma 94.30 ± 0.02, and XPOS 93.52 ± 0.05
(PROIEL LAS 63.50 ± 0.04). These runs document earlier `v2`/`v3` seed stability.

## Legacy aggregate calibration

Schema-1 aggregate calibration remains available via `use_calibration()` and the
legacy flat confidence fields. It applies temperature scaling fitted on the UD
Perseus **dev** fold (one scalar temperature per head) as an unscoped UPOS and
composed-lemma proxy for `grc-joint-v4`:

| Head | Temperature | Dev ECE (raw → calibrated) | Test ECE (calibrated) |
| --- | --- | --- | --- |
| UPOS | 1.61 | 0.96% → 0.21% | 0.82% (raw was 1.94%) |
| Lemma | 1.26 | 2.39% → 2.73% | 3.51% (raw was 3.49%) |

The lemma row calibrates the edit-script head against composed-lemma accuracy;
because `grc-joint-v4` is already well-calibrated on Perseus prose, a single
scalar temperature does not improve over raw lemma ECE, whereas the route-aware
Schema-2 registry below cuts Perseus lemma ECE15 from 3.49% to 2.39%. Offline
lexicon, rule, seed, and paradigm outputs carry no neural confidence. Full
protocol details are in `docs/benchmarks.md`; evidence is stored in
`training/results/v4-locked-test-qualification-2026-11-30.json`.

The typed confidence API (`token_confidence`, `sentence_confidence`) attaches
task, source, and domain scope together with explicit unavailability reasons. A
locked-test-qualified **Schema-2 calibration registry**
(`calibration_registry_v2.json`, loaded via `greek.use_calibration_registry()`)
is bundled for `grc-joint-v4` (preserving entries for historical `grc-joint-v3`).
Its logit-affine parameters were fitted strictly on development folds (`literary`
on UD Perseus dev and `documentary_native` on PapyGreek dev) across all six
tasks (`upos`, `xpos`, `feats`, `lemma`, `head`, `relation`) and all lemma
routes, then evaluated once on the five locked test folds
(`training/results/v4-locked-test-qualification-2026-11-30.json`). No default
abstention threshold is bundled; callers set thresholds via `AbstentionPolicy`
or rank review sheets with `priority="calibrated_risk", budget=N`.

| Locked test fold (`confidence_domain`) | Lemma ECE15 (raw → calibrated) | Lemma Brier (raw → calibrated) | Top-10% review recall (raw → calibrated) |
| --- | --- | --- | --- |
| UD Perseus test (`literary`) | 3.49% → **2.39%** | 0.0457 → **0.0380** | 54.1% → **55.7%** |
| UD PROIEL test, `koine_proiel` (`literary`) | 5.74% → **4.47%** | 0.0747 → **0.0678** | 40.0% → **42.6%** |
| Tragedy, *Bacchae* (`literary`) | 4.17% → **3.35%** | 0.0629 → **0.0552** | 59.5% → **63.3%** |
| PapyGreek `reg` (`documentary_native`) | 3.52% → **2.06%** | 0.0620 → **0.0465** | 52.3% → **66.3%** |
| PapyGreek `orig` (`documentary_native`) | 4.57% → **2.26%** | 0.0774 → **0.0556** | 45.9% → **62.2%** |

## Opt-in weighted OOV lemma reranker

`greek.use_oov_lemma_reranker(config="weighted")` enables a bundled opt-in
post-processor (`oov_lemma_reranker_v1.json`) that leaves `grc-joint-v4` weights
untouched and incurs zero overhead when inactive. For out-of-vocabulary words,
it combines the joint model's top-10 edit-script predictions with train-only
orthographic, Koine phonetic, and preverb-stripped candidates using frozen
dev-fitted weights with no external dictionary leakage. Across all 79,462 tokens
of the five locked test folds, it corrected 839 lemmas while regressing 74
(net +765 tokens, 11.3:1 win/loss ratio; evidence in
`training/results/v4-locked-test-qualification-2026-11-30.json`):

| Locked test fold | `grc-joint-v4` default Lemma | + weighted OOV reranker | Gain (pp) |
| --- | --- | --- | --- |
| UD Perseus test | 95.02 | **95.44** | +0.42 |
| UD PROIEL test (`koine_proiel`) | 91.15 | **91.82** | +0.67 |
| Tragedy (*Bacchae* 1–169) | 89.25 | **90.20** | +0.95 |
| PapyGreek (`reg`) | 91.32 | **92.39** | +1.07 |
| PapyGreek (`orig` diplomatic) | 88.68 | **90.21** | +1.53 |

## Out of domain: Koine / New Testament

`greek.evaluate_on_nt()` scores the shipped neural pipeline against the
**Nestle 1904** New Testament's own gold lemmas and morphology. Because the
model trains on AGDT, Gorman, and Pedalion (plus leakage-filtered non-NT open
silver text) and never on the NT, this provides an out-of-domain Koine check
independent of PROIEL's NT annotation.

| Test set | Lemma | Lemma (+ OOV reranker) | UPOS (reconciled) | scored tokens |
| --- | --- | --- | --- | --- |
| Nestle 1904 NT (whole) | 90.20 | 90.97 | 89.68 | 137,303 |

Nestle 1904 lemma accuracy sits slightly below the PROIEL-NT row (91.15) mainly
because Nestle 1904 lemma conventions differ from AGDT (principal-part choices,
proper-noun citation forms, movable-nu). UPOS is reconciled (`PROPN` → `NOUN`,
`SCONJ` → `CCONJ`, `AUX` → `VERB`) to isolate genuine POS errors from
Robinson-versus-UD tagset differences. UFeats, UAS, and LAS are omitted because
Robinson morphology does not map one-to-one onto UD FEATS and Nestle 1904 has no
dependency trees. For out-of-domain Koine parsing, the UD PROIEL test fold
above (mostly New Testament text, UAS 82.66, LAS 74.37 under
`schema="koine_proiel"`) is the closest measured figure.

## Documentary Koine: the PapyGreek fold

Documentary Greek parsing is measured on 1,551 sentences (22,227 tokens) of
papyrus letters and petitions from the PapyGreek Treebanks (CC BY-SA), converted
to the same AGDT scheme used in training.

The primary row scores PapyGreek's **regularized** (`reg`) layer, where editors
normalized spelling toward standard Koine. The raw diplomatic (`orig`) layer,
retaining phonetic spellings and itacism, is evaluated on its own fold via
`evaluate_on_papygreek(layer="orig")` over the same sentences and gold
annotations (reported in the next section).

Of 4,557 annotated source sentences, 1,551 remain after filtering: 1,793 are
excluded for artificial elliptic or inserted nodes that gold tokenization cannot
score, 678 for incomplete annotations, 354 for sentence-form overlap with
training data, 145 for belonging to Trismegistos works present in Pedalion
training, and 36 that fail to yield a clean reading. Work-level exclusions are
applied before exact and punctuation-stripped NFC sentence-form guards. The
earlier 24,105-token row (which retained 145 sentences from 29 overlapping
works) is historical. Excluding elliptic sentences skews the fold toward
complete clauses. Full accounting is in
`training/results/papygreek-fold-manifest.json`.

| Test set | UPOS | XPOS | UFeats | Lemma | UAS | LAS | CLAS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| PapyGreek (documentary Koine) | 93.77 | 83.11 | 91.52 | 91.32 | 86.42 | 81.11 | 76.98 |

Reproduce with `aegean greek eval papygreek`. Evaluation runs CPU-sequential
(`batch_size=None`) with whole-word windowing for sentences exceeding the
single-pass token limit; partial placeholder tails are never scored.

In the historical `grc-joint-v3` convention decomposition (`aegean greek eval
papygreek --drift`), 4.98 of `v3`'s 8.47 UPOS gap points (58.79% of all UPOS
errors) fell on coordinating conjunctions alone (`καί`, `δέ`, `τε`), and 13.31
of `v3`'s 22.81 XPOS gap points came from convention or encoding mismatches
(forgiving those three buckets brought `v3` XPOS to 90.50%). `grc-joint-v4`
resolves most of that coordinator and `APOS`→`appos` drift directly in the
model weights (lifting baseline PapyGreek UPOS from 91.53 to 93.77 and XPOS from
77.19 to 83.11).

### Opt-in documentary levers

Two opt-in, default-off post-processing layers adjust neural output for
documentary Greek while keeping default output byte-identical to `grc-joint-v4`.
Each carries its own registry variant row so the baseline PapyGreek row remains
untouched.

- **Lever A** (`greek.use_documentary_reconciliation()`) relabels the closed
  coordinator class (`καί`, `δέ`, `τε`, …) only when the model outputs the
  invalid `X`/`b` tag. On `grc-joint-v4`, it modifies 102 UPOS and 99 XPOS
  cells (+0.42 UPOS to 94.19, +0.40 XPOS to 83.51; down from 775/783 cells on
  `v3`) while leaving all other fields identical. The aggressive `ADV`/`d`
  option regresses literary text and is recommended against.
- **Lever B** (`greek.use_documentary_lemma_rescue()`) looks up unresolved
  neural lemmas in the guarded seed and paradigm tables only (ending-stripping
  rules are excluded because they break even on documentary text and regress
  literary text), recording the result under `SEED` or `PARADIGM` rather than
  `NEURAL`. For OOV lemmatization on `grc-joint-v4`, use the opt-in weighted
  OOV reranker above (+1.07 pp on `reg`, +1.53 pp on `orig`).

Measured sequentially with full coverage on the pinned fold:

| Variant on the PapyGreek fold (`grc-joint-v4`) | UPOS / XPOS / UFeats / Lemma / UAS / LAS / CLAS |
| --- | --- |
| + Lever A (coordinator reconciliation, conservative) | 94.19 / 83.51 / 91.52 / 91.32 / 86.42 / 81.11 / 76.98 |

## Diplomatic orthography and Byzantine verse

The diplomatic (`orig`) PapyGreek fold (identical sentences and gold, 1,453
surface form differences) measures the effect of unregularized documentary
spelling: UPOS 93.16 / XPOS 80.76 / UFeats 89.18 / lemma 88.68 / UAS 85.58 /
LAS 79.73 / CLAS 75.36, compared with 93.77 / 83.11 / 91.52 / 91.32 / 86.42 /
81.11 / 76.98 on `reg`. `grc-joint-v4` on unregularized diplomatic `orig` text
now outperforms `grc-joint-v3` on editorially regularized `reg` text, and the
opt-in weighted OOV reranker above lifts diplomatic lemma further to 90.21.

On the DBBE Byzantine book-epigram fold (9,191 tokens of unedited medieval
verse, tagging only), `grc-joint-v4` scores UPOS 87.94 / XPOS 77.34 /
UFeats 86.53 / lemma 84.25 (85.39 with the opt-in weighted OOV reranker).
Reproduce with `aegean greek eval papygreek --layer orig` and
`aegean greek eval dbbe`.

## Verse, out of domain: tragedy

The verse fold (manual gold from UNESP Trees, CC BY-SA 4.0; Euripides *Bacchae*
1–169, leakage-checked against training) is a leakage-clean tragedy evaluation;
no prior one is known to us. Because the sample is small (735 tokens), it
carries wide confidence intervals and should be read alongside its sample size
and CI: UPOS 92.79 / XPOS 85.17 / UFeats 93.06 / lemma 89.25 (90.20 with OOV
reranker) / UAS 81.36 / LAS 74.15 / CLAS 70.70 (LAS 95% CI [69.98, 78.68]).
Tragedy parses roughly 7 LAS points below the documentary fold due to poetic
word order. Reproduce with `aegean greek eval verse --track tragedy`.

## Pure-Python offline baseline (historical)

The retired pure-Python trained stack (the historical `use_treebank() +
use_tagger() + use_lemmatizer() + use_parser()` cascade) ran without optional
neural dependencies; its pinned historical numbers are retained below for
continuity:

| Fold | UPOS | Lemma | UAS |
| --- | --- | --- | --- |
| Perseus test ⚠ | 86.73 | 97.65 ⚠ | 37.43 |
| PROIEL test | 78.84 | 85.63 (90.38 with the legacy standalone neural lemmatizer) | 35.44 |

Cells marked ⚠ are **in-training upper bounds**: the historical lookup, tagger,
edit-tree lemmatizer, and arc-eager parser built from the full AGDT, which
includes the UD-Perseus test sentences (97.65 Perseus lemma reflects lookup
memorization). PROIEL gives the leakage-free baseline. LAS is omitted because
the historical arc-eager parser emitted Prague labels. (Perseus: 1,306 sentences
/ 20,959 words; PROIEL: 1,047 sentences / 13,314 words.)

On the **full New Testament** (137,303 tokens), the current bare offline
lemmatizer (`greek.lemmatize` with no backends active) scores **66.98%**
(**71.21%** with the opt-in `greek.use_paradigms()` backend, whose ambiguity
guards leave capitalized surfaces and multi-lemma forms unresolved when
ambiguous). This is the "~67% on the full NT" figure cited in
[Limitations](Limitations); the offline-stack guard re-measures it when code
changes.

## Held-out generalization (historical retired backends)

The retired standalone pure-Python tagger, edit-tree lemmatizer, and GreTa
seq2seq lemmatizer were evaluated in context on a leakage-free 90/10 AGDT
sentence split, reporting the **unseen-form** subset (forms absent from the
training split) separately:

| POS: held-out AGDT (≈54k tokens) | overall | unseen forms |
| --- | --- | --- |
| pyaegean tagger (historical pure Python, averaged perceptron) | 84.4% | 83.6% |

| Lemma: held-out AGDT | overall | unseen forms |
| --- | --- | --- |
| pyaegean lemmatizer (historical pure Python, edit-tree) | 84.5% | 40.3% |
| pyaegean `[neural]` lemmatizer (historical GreTa seq2seq) | ~92% | **76.3%** |

A bare treebank lookup scores 0% on unseen forms. Because unseen Greek lemmas
frequently involve stem or accent changes beyond suffix rewrites, the current
2-tier stack pairs the zero-dependency rule/treebank/paradigm baseline directly
with the joint `grc-joint-v4` neural pipeline ([Greek NLP](Greek-NLP)).

## Evaluation protocol

- **Test sets.** `UD_Ancient_Greek-Perseus` (commit `331ddef`, CC BY-NC-SA 2.5)
  and `UD_Ancient_Greek-PROIEL` (commit `a4ab8d4`, CC BY-NC-SA 3.0), fetched to
  the local cache for evaluation only, never bundled or trained on.
- **Scorer.** Official CoNLL 2018 shared-task evaluator (`conll18_ud_eval.py`,
  MPL 2.0), fetched and verified against SHA-256
  `1072e02af00b1a56205b5e8216d51dee9b8944a104d80744afaccc78859fcb16`. Reported
  figures are CoNLL F1 percentages.
- **Gold tokenization.** Primary scores run on each fold's gold `FORM` column to
  separate tagging, lemmatization, and parsing from tokenization. End-to-end
  evaluation from raw text through pyaegean's tokenizer achieves tokens F1 99.97
  and LAS 86.37 on Perseus, tracking gold-tokenization accuracy closely.
- **No tagset reconciliation.** UPOS and lemmas on UD folds are scored verbatim.
  Convention differences count as errors here (unlike `greek.evaluate_on_proiel`,
  which reconciles tagsets).
- **Train / dev / test separation.** Training uses AGDT, Gorman, and Pedalion
  minus the UD exclusion manifest, plus leakage-filtered open CC-licensed Greek
  corpora for continued pretraining and 5-teacher silver distillation.
  Development folds control early stopping, checkpoint selection, reranker and
  calibration fitting, and quantization parity gates; locked test folds are
  scored once on the finished checkpoint. Full training protocol is in
  [`training/README.md`](https://github.com/ryanpavlicek/pyaegean/blob/main/training/README.md).
- **Lemma scoring.** UD folds use exact string match with no post-normalization
  (UD gold is NFC without homograph digits). Native checks (`evaluate_on_nt`,
  `evaluate_on_proiel`) apply NFC normalization and strip `#N` homograph digits
  because those native files are not pre-normalized.
- **Bootstrap CIs.** `greek.bootstrap_ud()` computes sentence-level percentile
  intervals over 999 resamples by default.

### Leakage controls

Because UD Perseus is derived from AGDT, naive training on AGDT leaks the test
set. Two controls prevent leakage in the neural pipeline:

- **UD-Perseus exclusion manifest.** `aegean.greek.ud.agdt_ud_overlap()` maps every
  UD-Perseus `dev` and `test` sentence to its AGDT source and verifies identity
  by NFC form-sequence match: **2,443 sentences across 5 AGDT files, all
  form-identical**. All of them are removed before training.
- **PROIEL held out completely.** No pyaegean model trains on PROIEL. For the
  combined training set (AGDT + Gorman + Pedalion, CC BY-SA 4.0), the overlap
  audit removed 1,591 Gorman and 155 Pedalion sentences matching either
  evaluation fold, and excluded Gorman's Herodotus files (shared with PROIEL's
  `hdt.xml`) at source.

This leakage exclusion applies to the neural pipeline; the legacy pure-Python
baseline trains on the full AGDT and its Perseus-fold scores are marked ⚠ as an
in-training upper bound.

## Cross-tool comparison (with citations)

From Kostkan, Kardos, Mortensen & Nielbo, *"OdyCy: A general-purpose NLP
pipeline for Ancient Greek"*, LaTeCH-CLfL 2023
([PDF](https://aclanthology.org/2023.latechclfl-1.14.pdf)), Tables 1–2. Each
pipeline runs its own tokenizer and is scored with spaCy evaluation scripts.
Best per metric in **bold**.

**UD Perseus test fold:**

| Pipeline | POS | Morph | Lemma | UAS | LAS |
| --- | --- | --- | --- | --- | --- |
| odyCy (joint) | **95.39** | **92.56** | 83.20 | **78.80** | **73.09** |
| odyCy (perseus) | 95.00 | 91.98 | 82.56 | 76.71 | 70.31 |
| greCy (perseus) | 93.50 | 90.59 | 75.10 | 76.34 | 70.20 |
| Stanza (perseus) | 91.05 | 91.03 | **87.58** | 78.69 | 71.82 |
| UDPipe (perseus) | 80.95 | 85.70 | 82.73 | 63.97 | 55.81 |
| CLTK | 80.50 | 61.49 | 79.46 | 33.05 | 24.25 |

**UD PROIEL test fold:**

| Pipeline | POS | Morph | Lemma | UAS | LAS |
| --- | --- | --- | --- | --- | --- |
| greCy (proiel) | **98.23** | **94.05** | **98.06** | **85.74** | **82.28** |
| odyCy (joint) | 97.81 | 93.46 | 94.41 | 83.17 | 79.03 |
| Stanza (proiel) | 97.39 | 92.20 | 97.21 | 81.51 | 77.48 |
| CLTK | 96.95 | 90.76 | 96.50 | 57.61 | 54.57 |
| UDPipe (proiel) | 95.97 | 88.62 | 93.17 | 72.40 | 67.48 |

The same paper documents steep cross-treebank drops (for example, Stanza-perseus
scores 59.00 UAS on PROIEL), motivating out-of-domain and unseen-form reporting
alongside in-domain results.

Riemenschneider & Frank (2023), *"Exploring Large Language Models for Classical
Philology"* ([ACL](https://aclanthology.org/2023.acl-long.846/)), report UD
Perseus test scores (trained on UD 2.10 train, gold tokenization, official CoNLL
evaluator, mean of three seeds): GreBERTa **UAS 88.20 / LAS 83.98**, UPOS 95.83,
XPOS 91.09, and GreTa seq2seq lemma **91.14**. Those are the "2023" comparison
entries in the CI table above.

Celano (2025), *"A State-of-the-Art Morphosyntactic Parser and Lemmatizer for
Ancient Greek"* (LM4DH 2025,
[arXiv:2410.12055](https://arxiv.org/abs/2410.12055)), fine-tunes Trankit and
GreTa on AGDT + Gorman + Pedalion (~1.26 M tokens normalized to the AGDT scheme)
and evaluates on his own splits (Trankit UAS 82.28 / LAS 76.67; GreTa lemma
91.17), reproducing Riemenschneider & Frank's UD rows only as a loose reference
across different schemes. pyaegean's joint model uses the same CC BY-SA 4.0
AGDT + Gorman + Pedalion training sources.

Two additional reference points, each measured under its own protocol:

- **Stanza published scores**
  ([performance page](https://stanfordnlp.github.io/stanza/performance.html)),
  under Stanza's own tokenization: **grc_perseus** UPOS 92.41 / UFeats 91.11 /
  lemma 87.86 / UAS 79.46 / LAS 73.97, and **grc_proiel** (in-domain) UPOS
  97.42 / lemma 97.18 / LAS 79.02.
- **DILEMMA** ([repository](https://github.com/ciscoriordan/dilemma)) uses a
  similar torch-free ONNX inference path for Greek tagging and lemmatization. It
  publishes accuracy on its own multi-period datasets (93.7% equiv-adjusted on
  DiGreC, 99.7% on Classical Greek) with no UD Perseus parsing numbers.

**Out-of-domain comparison.** Published PROIEL-trained models train on PROIEL
directly, whereas pyaegean never does. Comparing Perseus-trained systems on the
PROIEL test fold gives 82.66 UAS for pyaegean versus 59.00 UAS for
Stanza-perseus (~24 UAS higher).

## Model size and throughput

The shipped `grc-joint-v4` checkpoint is quantized to about **179 MB** (`tar.gz`,
171.2 MiB; **190 MB** uncompressed `model.onnx`), roughly 3× smaller than the
uncompressed fp32 reference (**579 MB** `model.onnx`). On 200 Perseus dev
sentences (3,931 tokens), quantization preserved **99.92% minimum parity across
all 18 output heads**, **100.00% parity** on all five `koine_proiel` auxiliary
feature heads, **100.00% dynamic batch-4 parity**, and **100.00% GPU-vs-CPU
parity**. Quantization applies weight-only int8 (`onnxruntime` `MatMulNBits`,
block size 128, symmetric) plus fp16 on remaining tensors while keeping
activations in fp32. Full int8 activation quantization breaks the GreBerta
encoder due to activation outliers (dropping UPOS to 16–32 and LAS to 1–13).
The shipped bundle requires **`onnxruntime >= 1.23`** (the `[neural]` floor);
historical `grc-joint-v3` and fp32 `grc-joint-v2` releases remain hosted for
reproducibility.

On plain laptop CPU, weight-only int8 kernels run slower than fp32: roughly
**20–70 words/s** quantized versus roughly **300 words/s** fp32 on the
development machine, depending on sentence length. Throughput depends on CPU
architecture, core count, and input length, so treat this as an
order-of-magnitude estimate.

## Dense semantic and intertextual retrieval (`grc-embed-v1`)

The opt-in dense semantic encoder (`grc-embed-v1`, dataset `grc-embed`,
activated via `greek.use_embedder()`, `[neural]` extra) is a GreBerta-512
bi-encoder producing L2-normalized 768-dimensional embeddings with Matryoshka
truncation at `128`, `256` (default vector sidecar dimension), `384`, and `768`.
It ships as a **115 MB** `tar.gz` (110.1 MiB; **128 MB** / 121.7 MiB
uncompressed int8 `model.onnx`, down from 478.5 MiB fp32; 0.9996 mean cosine and
98.5% top-10 overlap vs. fp32 PyTorch; 1.0000 mean cosine for batch-1 vs.
batch-8 and CPU vs. CUDA).

Trained leakage-clean on 121,078 work-disjoint pairs from open-licensed (PD,
CC0, CC BY, CC BY-SA) Ancient Greek corpora, parallel English translations, and
lexica, then evaluated once on the held-out locked test split (`6,531` pairs,
`6,483`-passage gallery, zero train/dev/test overlap; evidence:
`training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`):

| System | MRR@10 | R@1 (%) | R@5 (%) | R@10 (%) | nDCG@10 | Hard-Neg Win (%) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **`grc-embed-v1` (ONNX int8, 768d)** | **0.7955** | **73.60** | **87.21** | **90.86** | **0.8230** | **98.22** |
| Diacritic-folded TF-IDF lexical baseline | 0.2086 | 19.05 | 23.20 | 24.88 | 0.2182 | 26.17 |

Matryoshka truncation on the same frozen ONNX model (`n = 6,531`):

| Dimension | MRR@10 | % of 768d | R@5 (%) | R@10 (%) | Hard-Neg Win (%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 128d | 0.7701 | 96.8% | 85.96 | 90.08 | 97.93 |
| **256d (default sidecar)** | **0.7868** | **98.9%** | **86.83** | **90.69** | **98.19** |
| 384d | 0.7913 | 99.5% | 87.02 | 90.58 | 98.16 |
| 768d | 0.7955 | 100.0% | 87.21 | 90.86 | 98.22 |

Per-source locked-test MRR@10 highlights why `mode="hybrid"` (Reciprocal Rank
Fusion of dense cosine ranking and SQLite FTS5 lexical ranking) is recommended
for Greek-to-Greek search: dense embeddings dominate cross-lingual queries
(`bible_grc_en` **0.8874** vs. 0.0000; `classical_grc_en` **0.8271** vs.
0.0000), thematic discourse continuity (`discourse_adjacent` **0.7359** vs.
0.3497), and lexicon glosses (`lexicon_grc_en` **0.5636** vs. 0.4077), whereas
diacritic-folded lexical retrieval stays stronger on verbatim Greek quotations
(`patristic_quotation` 0.9806 vs. 0.8754), orthographic variants (`1.0000` vs.
0.9562), and rare-n-gram echoes (`intertextual_cross_author` 0.9744 vs. 0.5591;
`patristic_paraphrase` 0.8039 vs. 0.5588). Full per-source metrics appear in
`docs/benchmarks.md`.

## Exploratory epigraphic and papyrological lacuna restoration (`grc-restore-v1`)

Trained on 148,252 strictly attested `certain`-only spans across 51,116 document
groups from five open-licensed corpora (DDbDP papyri, I.Sicily, IOSPE,
Aphrodisias IAph2007, and EDH; zero NonCommercial corpora and zero editorial
restorations), then evaluated once on the document- and Trismegistos-ID-disjoint
locked test split (`5,725` spans / `42,846` target chars + matched `1,000`-span
diplomatic uppercase view; evidence:
`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`):

| System | Poly CER (%) | Poly Top-1 (%) | Poly Top-5 (%) | Top-1 ECE | Folded CER (%) | Folded Top-5 (%) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **`grc-restore-v1` (ONNX int8, beam 5)** | **55.05** | **37.40** | **47.86** | **0.2139** | **51.91** | **48.59** |
| Exact-length 5-gram lexical baseline | 70.95 | 25.68 | 29.07 | 0.4992 | 67.22 | 30.43 |

*(All `grc-restore-v1` outputs carry `exploratory=True` and enforce 100.0% exact length compliance over 1 to 20 NFC characters. Release archive: **134 MB** / 128.1 MiB `tar.gz`; **140.8 MiB** uncompressed two-graph ONNX with 100.00% CPU vs. CUDA EP parity.)*

By domain, length bucket, and diplomatic uppercase view on the locked test split:

- **Papyrus (`ddbdp-corpus`, `n = 4,598`):** **53.49%** poly CER (**50.52%** folded), **39.13%** Top-1, **49.15%** poly Top-5 (**49.72%** folded) vs. 69.32% CER / 30.67% Top-5 lexical.
- **Epigraphy (I.Sicily, IAph2007, IOSPE, EDH, `n = 1,127`):** **62.38%** poly CER (**58.43%** folded), **30.35%** Top-1, **42.59%** poly Top-5 (**44.01%** folded) vs. 78.69% CER / 22.54% Top-5 lexical.
- **Length scaling (polytonic CER / Top-5):** `1–3` chars (`n = 1,705`) **27.39%** / **84.93%**; `4–6` (`1,327`) **40.42%** / **57.65%**; `7–10` (`1,112`) **52.80%** / **32.46%**; `11–15` (`861`) **59.55%** / **15.10%**; `16–20` (`720`) **67.30%** / **5.00%**.
- **Diplomatic uppercase stone view (matched `n = 1,000`, folded epigraphic):** **56.87%** CER / **32.50%** Top-1 / **42.10%** Top-5 (**46.39%** Top-5 oracle CER) vs. 88.20% CER / 6.20% Top-5 for the polytonic-trained 5-gram baseline.

Full per-corpus and span-boundary breakdowns appear in `docs/benchmarks.md`.

## Exploratory local Ancient Greek translation (`pyaegean-grc-gemma4-12b`)

`pyaegean-grc-gemma4-12b` (`aegean.translate.translate_local()`, `aegean ai translate-local`,
Hugging Face `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`) is an Apache-2.0 fine-tune of
`google/gemma-4-12B-it` with an extended 270,336-token polytonic Greek BPE vocabulary
(+8,192 Greek tokens, tied embeddings) exported to four GGUF quantizations for local
inference on Ollama, LM Studio, `llama-server`, or optional `llama-cpp-python`. Release `v3`
(default in `v0.87.0`) covers all nine Greek registers with six-lexicon and epic/discourse
grounding, supports Clear Modern and Traditional / Literary English styles, and generates
plain-English Study Notes. Every output carries `exploratory=True`.

Evaluated once on the same frozen work-disjoint balanced locked-test slice (`n = 360` passages:
40 per register across 9 registers and 60 unseen works; `llama-server --jinja`, greedy decoding,
`enable_thinking=false`, `max_tokens=640`; zero empty outputs across all three `v3` quantization
tiers and zero template leaks across all models; evidence:
`training/results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json`):

| Model (GGUF) | Size | Raw chrF++ | Raw BLEU | Grounded chrF++ | Grounded BLEU | Grounded Probe Fidelity | Study Notes (`27`) | Traps-35 (swaps) | Speed* (raw / grounded tok/s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stock `google/gemma-4-12B-it` (`Q4_K_M`) | 6.87 GiB | 42.07 | 13.97 | 42.28 | 13.87 | 83.5% | 27/27 (6 trunc) | n/a | 68.2 / 56.1 (L4) |
| `pyaegean-grc-gemma4-12b` `v2` (`Q5_K_M`, prior) | 7.98 GiB | **47.38** | 20.37 | **48.13** | **21.30** | **96.7%** | **27/27 (0 trunc)** | n/a | 66.5 / 55.4 (L4) |
| `pyaegean-grc-gemma4-12b` `v3` (`Q4_K_M`) | 6.90 GiB | 46.45 | 20.07 | 46.78 | 20.18 | 92.3% | 26/27 (3 trunc) | 27/35 (0) | 180.6 / 112.2 (A100) |
| **`pyaegean-grc-gemma4-12b` `v3` (`Q5_K_M`, default)** | **7.98 GiB** | 46.85 | 20.00 | 47.69 | 20.68 | 93.4% | **27/27** (4 trunc) | 25/35 (0) | 179.1 / 111.4 (A100) |
| `pyaegean-grc-gemma4-12b` `v3` (`Q8_0`) | 11.83 GiB | 47.12 | **20.42** | 47.49 | 20.58 | **96.7%** | **27/27** (3 trunc) | **29/35 (0)** | 190.9 / 118.5 (A100) |

*Throughput hardware note: Stock and `v2` were timed on NVIDIA L4; `v3` was timed on NVIDIA
A100-SXM4-80GB with `--parallel 8`.

Grounded per-register scores (`v3 Q5_K_M` vs. `v2 Q5_K_M` and stock `Q4_K_M`, `n = 40` each):
Epic verse **45.90** / **14.49** (vs. 45.26 / 13.63 `v2` and 40.07 / 8.47 stock); New Testament
Koine **68.99** / **53.30** (vs. 65.33 / 48.62 and 59.76 / 39.16); Septuagint Koine 61.51 /
**45.00** (vs. 62.33 / 44.87 and 50.01 / 26.47); Documentary papyri and inscriptions 53.98 /
25.30 (vs. 55.67 / 29.12 and 42.28 / 13.42); Patristic 54.69 / 26.95 (vs. 54.81 / 27.36 and
49.69 / 20.18); Technical prose 49.32 / 19.03 (vs. 50.37 / 20.01 and 44.91 / 14.04); Philosophy
and oratory 48.01 / 21.07 (vs. 48.52 / 21.64 and 42.71 / 12.89); Drama 38.47 / 9.96 (vs. 39.66 /
11.03 and 36.38 / 6.58); History prose 36.59 / 12.22 (vs. 37.06 / 12.82 and 32.33 / 7.44). Full
quantization tiers (`Q4_K_M`, `Q5_K_M`, `Q6_K` 9.14 GiB, `Q8_0`), style controls, contextual
Epic scores, and `v3` vs. `v2` trade-offs appear in `docs/benchmarks.md`.

## Reproduce the numbers

Score the shipped neural pipeline with gold tokenization on the UD, NT,
documentary, and verse folds:

```python
from aegean import greek
greek.use_neural_pipeline()
greek.evaluate_on_ud("perseus", "test")                        # {'upos': …, 'ufeats': …, 'lemma': …, 'uas': …, 'las': …, 'xpos': …}
greek.evaluate_on_ud("proiel", "test", schema="koine_proiel")  # out of domain (PROIEL schema)
greek.evaluate_on_nt()                                         # whole Nestle 1904 NT
greek.evaluate_on_papygreek()                                  # documentary papyri (reg; pass layer="orig" for diplomatic)
greek.evaluate_on_dbbe()                                       # Byzantine book epigrams (tagging only)
greek.evaluate_on_verse()                                      # small-sample tragedy fold
greek.bootstrap_ud("perseus", "test")                          # percentile CIs, 999 resamples
```

From the shell (`pip install "pyaegean[cli,neural]"`):

```bash
aegean greek eval ud --fold perseus --split test --neural
aegean greek eval ud --fold proiel --split test --schema koine_proiel --neural
aegean greek eval nt --neural
aegean greek eval papygreek --neural
aegean greek eval papygreek --layer orig --neural
aegean greek eval dbbe --neural
aegean greek eval verse --neural
```

The locked-test retrieval, restoration, and local translation protocols, hashes,
and slice breakdowns are recorded in
`training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`
(`grc-embed-v1`),
`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`
(`grc-restore-v1`), and
`training/results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json`
(`pyaegean-grc-gemma4-12b` `v3`; historical `v2` and `v1` in
`training/results/grc-local-mt-v2-locked-test-qualification-2026-12-17.json` and
`training/results/grc-local-mt-v1-locked-test-qualification-2026-12-10.json`).
Current offline-baseline NT scores reproduce by running `aegean greek eval nt`
without `--neural` (historical held-out pure-Python rows remain archived in
`training/results/published-claims.json`). See
[Greek NLP](Greek-NLP#standard-benchmark-evaluation-universal-dependencies) and
[Evaluation](Evaluation) for all `aegean greek eval` targets. These commands
fetch gold data on first use, so run them when reproducing benchmarks.

## A note on the Aegean scripts

The accuracy tables above cover Ancient Greek NLP. Linear B and Cypriot include
Greek-reading bridges, while **Linear A and Cypro-Minoan are undeciphered**, so
there is no gold reading to score translations against and pyaegean never
presents exploratory analyses as ground truth. Aegean-script tooling is verified
by corpus-fidelity and round-trip invariants (see [Linear A](Linear-A),
[Cypriot](Cypriot), and [Limitations](Limitations)).

## Where this lives (canonical source)

`docs/benchmarks.md` in the repository is the canonical, registry-pinned record
for every number on this page. Published values are stored in
`training/results/published-claims.json`; `tests/test_benchmark_claims.py`
verifies on every commit that the docs, README, and wiki match the registry
exactly, and `scripts/check_benchmarks.py --measure` re-runs the offline-stack
rows against it. Any re-measurement updates the registry, evidence file, and
documentation in a single commit.

Related pages: [Methodology](Methodology),
[Greek NLP](Greek-NLP#reproduce-the-numbers-from-the-shell),
[For Specialists](For-Specialists),
[Data and Provenance](Data-and-Provenance), and
[Limitations](Limitations).
