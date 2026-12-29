# Greek NLP benchmarks

Locked-test accuracy for pyaegean's neural models (`grc-joint-v4`, `grc-embed-v1`,
`grc-restore-v1`, and `pyaegean-grc-gemma4-12b`) and pure-Python baseline, followed by
published numbers from other pipelines, the evaluation protocol, and leakage controls.

## Metric definitions

All Universal Dependencies (UD) scores are percentages (CoNLL 2018 F1) against
human-annotated gold text:

| Metric | Plain-English meaning |
|---|---|
| **UPOS** | Basic part of speech (noun, verb, adjective, preposition) from Universal Dependencies' 17-tag set. |
| **XPOS** | Finer treebank-specific part-of-speech tag; marked `n/a` when two treebanks use incompatible tagsets. |
| **UFeats** | Full grammatical form of a word (case, number, gender, tense, mood, voice, person). Counts as right only when every feature matches. |
| **Lemma** | Dictionary headword (`λέγει` → `λέγω`, `ἀνθρώπους` → `ἄνθρωπος`). |
| **UAS** | Unlabeled Attachment Score: how often each word attaches to the right parent word in the sentence's grammar tree. |
| **LAS** | Labeled Attachment Score: same as UAS, plus getting the grammatical role right (subject, object, modifier, and so on). |
| **CLAS** | Content-word LAS: LAS scored on content words, excluding punctuation and function words. |

95% confidence intervals (for example `[85.75, 87.14]`) estimate the plausible score
range across sentence resamples (`greek.bootstrap_ud()`, 999 resamples).

## Neural parser, tagger, and lemmatizer (`grc-joint-v4`)

`grc-joint-v4` (`greek.use_neural_pipeline()`, `[neural]` extra) is a single domain-adapted
GreBerta-512 ONNX checkpoint with 18 output heads: UPOS, 9-position AGDT XPOS, UD FEATS,
five PROIEL auxiliary feature heads (`Definite`, `PronType`, `Polarity`, `Reflex`, `Poss`),
biaffine dependency trees decoded with single-root Chu-Liu/Edmonds MST, and preverb-aware
edit-script lemmas. It supports five annotation schemas (`agdt_perseus`, `gorman`, `pedalion`,
`documentary`, `koine_proiel`), diplomatic spelling augmentation, and 5-teacher
probability-space distillation over leakage-filtered open Greek corpora on top of the audited
AGDT, Gorman, and Pedalion treebanks.

All figures below were measured once through pyaegean's CPU inference path (`CPUExecutionProvider`,
sequential, windowed coverage, gold tokenization, official CoNLL 2018 evaluator; evidence:
`training/results/v4-locked-test-qualification-2026-11-30.json`):

| Test fold | UPOS | XPOS | UFeats | Lemma | UAS | LAS |
|---|---:|---:|---:|---:|---:|---:|
| **UD Perseus** | **97.36** | **94.36** | **96.55** | **95.02** | **90.89** | **86.47** |
| UD PROIEL (`schema="koine_proiel"`) | 87.94 | n/a | 88.10 | 91.15 | 82.66 | 74.37 |
| UD PROIEL (default `agdt_perseus`) | 87.36 | n/a | 59.40 | 91.21 | 82.66 | 63.64 |

UD Perseus scores with 95% sentence-level percentile bootstrap confidence intervals
(999 resamples, `greek.bootstrap_ud()` default) beside the highest published result per
category:

| Metric | pyaegean | 95% CI | Cited comparison | Margin |
|---|---:|---|---:|---:|
| UPOS | **97.36** | [97.09, 97.59] | 95.83 (GreBERTa, ACL 2023) | +1.53 |
| XPOS | **94.36** | [93.98, 94.70] | 91.09 (GreBERTa, ACL 2023) | +3.27 |
| UFeats | **96.55** | [96.27, 96.82] | 92.56 (odyCy, 2023) | +3.99 |
| Lemma | **95.02** | [94.68, 95.33] | 91.14 (GreTa+Chars, ACL 2023) | +3.88 |
| UAS | **90.89** | [90.29, 91.51] | 88.20 (GreBERTa, ACL 2023) | +2.69 |
| LAS | **86.47** | [85.75, 87.14] | 83.98 (GreBERTa, ACL 2023) | +2.49 |

On UD Perseus test, `grc-joint-v4` also scores **86.30 CLAS** and **95.44 lemma** with the
opt-in weighted OOV reranker. End to end from raw text through pyaegean's tokenizer
(tokens F1 99.97, sentences F1 98.70), `grc-joint-v4` reaches UPOS 97.31, XPOS 94.31,
UFeats 96.51, Lemma 94.99 (95.42 with the OOV reranker), UAS 90.78, and LAS 86.37.

Key context on these numbers:

- **Training data scope.** The 95% lower bounds on UD Perseus (85.75 LAS, 90.29 UAS,
  94.68 lemma) exceed the cited 2023 scores on every metric. The 2023 GreBERTa and GreTa
  baselines trained on the UD Perseus train split alone; `grc-joint-v4` trains on the larger
  license-clean AGDT + Gorman + Pedalion combination (matching Celano 2025's sources) plus
  continued pretraining and open-corpus distillation, with all 2,443 UD Perseus dev and test
  sentences excluded by NFC form-sequence match.
- **PROIEL is out of domain.** No pyaegean model trains on PROIEL (0 PROIEL training
  sentences), while the published PROIEL models below train on PROIEL directly. Compared with
  the Perseus-trained Stanza baseline on PROIEL (59.00 UAS), `grc-joint-v4` reaches 82.66 UAS
  (~24 UAS higher). Under the default `agdt_perseus` schema, treebank convention differences
  cap PROIEL LAS (63.64) and UFeats (59.40); switching to `schema="koine_proiel"` activates
  the five PROIEL auxiliary heads and relation mapping, raising UFeats to 88.10 (+28.70) and
  LAS to 74.37 (+10.73).
- **Seed variance (archived).** The historical decoder-v1 training replication covered five
  seeds of the earlier `v2`/`v3` recipe: UD Perseus mean ± standard deviation was
  **LAS 85.58 ± 0.10**, UAS 90.15 ± 0.12, UPOS 97.00 ± 0.06, UFeats 96.06 ± 0.04,
  lemma 94.30 ± 0.02, XPOS 93.52 ± 0.05 (PROIEL LAS 63.50 ± 0.04). This records earlier
  training stability and applies to `v2`/`v3`.

### Model size, quantization, and throughput

`grc-joint-v4` ships quantized at **179 MB** (`tar.gz`, 171.2 MiB; **190 MB** uncompressed
`model.onnx`), about 3× smaller than the **579 MB** uncompressed fp32 export. The recipe
quantizes MatMul weights to 8-bit (`onnxruntime` `MatMulNBits`, block 128, symmetric) and
remaining weights (including word embeddings) to fp16 while keeping activations in fp32.
Full int8 activation quantization breaks the GreBerta encoder because of activation outliers
(recorded dynamic and static runs dropped UPOS to 16–32 and LAS to 1–13, including a dev run
dropping UPOS from 98.30 to 23.34).

Verification checks on the shipped bundle (`training/results/v4-locked-test-qualification-2026-11-30.json`;
earlier `v3` records in `training/results/v3-quantize-report.json` and `gate-report.json`):

- **99.92%** minimum parity across all 18 heads on 200 Perseus dev sentences (3,931 tokens)
- **100.00%** parity on all five `koine_proiel` auxiliary heads on 200 PROIEL dev sentences (2,941 tokens)
- **100.00%** dynamic batch-4 parity and **100.00%** GPU-vs-CPU parity

CPU throughput is roughly **20–70 words/s** quantized on a laptop CPU versus roughly
**300 words/s** for the historical fp32 `grc-joint-v2` model on the same machine, because
int8 `MatMulNBits` CPU kernels run slower than fp32 MatMul. Throughput is hardware-dependent
and illustrative, scaling with CPU architecture, core count, and sentence length. The
quantized bundle requires **`onnxruntime >= 1.23`**. Historical `grc-joint-v3` and fp32
`grc-joint-v2` releases remain hosted for reproducibility.

### Out-of-domain and specialist folds

#### Koine / New Testament (Nestle 1904)

`greek.evaluate_on_nt()` (`aegean greek eval nt`) evaluates all 27 books of Nestle 1904
(gold-tokenized, CPU sequential; evidence: `training/results/v4-locked-test-qualification-2026-11-30.json`).
No New Testament text appears in training.

| Test set | Lemma | Lemma (+ OOV reranker) | UPOS (reconciled) | Scored tokens |
|---|---:|---:|---:|---:|
| Nestle 1904 NT (whole) | 90.20 | 90.97 | 89.68 | 137,303 |

- **Lemma** runs slightly under PROIEL-NT (91.15) largely because Nestle 1904 citation
  conventions differ from AGDT (principal parts, proper-noun forms, movable-nu); scoring
  normalizes only NFC and homograph digits.
- **UPOS** reconciles Robinson and UD tagsets (`PROPN→NOUN`, `SCONJ→CCONJ`, `AUX→VERB`);
  suffixed Robinson closed-class tags map to their real UPOS since 0.15.0.
- **UFeats, UAS, and LAS** are omitted because Robinson tags do not align one-to-one with UD
  FEATS and Nestle 1904 has no UD dependency trees.
- **Model progression:** `grc-joint-v1` (0.8.1) scored 87.04 / 87.57 on pre-correction gold;
  `grc-joint-v3` (0.10.0, with the 0.32.0 lowercase-lookup fix in
  `training/results/lemma-remeasure-2026-07-09.json`) scored 87.96 lemma and 86.75 reconciled
  UPOS; `grc-joint-v4` reaches 90.20 lemma (90.97 with OOV reranker) and 89.68 UPOS.

#### Documentary Koine (PapyGreek regularized and diplomatic)

`greek.evaluate_on_papygreek()` (`aegean greek eval papygreek`) scores 1,551 sentences
(22,227 tokens) of documentary papyri (letters, petitions, receipts) converted from the
PapyGreek Treebanks (CC BY-SA 4.0) through the same AGDT→UD pipeline used in training. Both
the editorially regularized spelling layer (`reg`) and the raw diplomatic scribal reading
(`orig`, via `layer="orig"`, differing on 1,453 tokens) share the same sentences and gold
annotations (CPU sequential, complete-word windowing; evidence:
`training/results/v4-locked-test-qualification-2026-11-30.json`):

| Fold | UPOS | XPOS | UFeats | Lemma | UAS | LAS | CLAS | Scored tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| PapyGreek, regularized (`reg`) | 93.77 | 83.11 | 91.52 | 91.32 | 86.42 | 81.11 | 76.98 | 22,227 |
| PapyGreek, diplomatic (`orig`) | 93.16 | 80.76 | 89.18 | 88.68 | 85.58 | 79.73 | 75.36 | 22,227 |
| Regularized + Lever A (opt-in) | 94.19 | 83.51 | 91.52 | 91.32 | 86.42 | 81.11 | 76.98 | 22,227 |

- **Diplomatic cost (`orig` vs. `reg`).** The 1,453 differing tokens include scribal
  orthography (itacism, vowel-quantity confusion, nasal assimilation, voicing, gemination)
  and editorial morphosyntactic regularizations (case, number, `εἰς`/`ἐν` substitution).
  Lemma takes the largest drop (**−2.64 points**, down from −4.00 under `grc-joint-v3` thanks
  to diplomatic training augmentation and `PreverbStemCodec`), morphology drops 2.34, and
  attachment drops the least. `grc-joint-v4` on diplomatic `orig` text (79.73 LAS, 93.16
  UPOS, 89.18 UFeats) beats `grc-joint-v3` on regularized `reg` text (79.57 LAS, 91.53 UPOS,
  88.73 UFeats), and the opt-in weighted OOV reranker lifts `reg` lemma to 92.39 and `orig`
  lemma to 90.21.
- **Exclusion accounting (`training/results/papygreek-fold-manifest.json`).** Of 4,557
  annotated source sentences, 1,551 remain after excluding 1,793 sentences with artificial
  elliptic or inserted nodes, 678 with incomplete annotations, 354 sentence-form overlaps
  with training data, 145 sentences from Trismegistos works present in Pedalion training, and
  36 without a clean reading after apparatus stripping. Work-level exclusion runs before the
  full and punctuation-stripped NFC sentence-form guards; the earlier 24,105-token row
  retained 145 sentences from 29 overlapping works and is archived as historical. Dropping
  elliptic sentences skews the fold toward syntactically complete clauses.
- **Opt-in documentary levers.** Both levers are off by default and require
  `greek.use_neural_pipeline()` first; `disable_*` restores exact baseline output.
  - **Lever A (`greek.use_documentary_reconciliation()`):** relabels the closed coordinator
    set (`καί`, `δέ`, `τε`, `ἀλλά`, `ἤ`, `οὐδέ`, `οὔτε`, `μηδέ`, `μήτε`) when the model emits
    the invalid `X`/`b` tag. On `grc-joint-v4` it updates 102 UPOS cells (+0.42 to 94.19) and
    99 XPOS cells (+0.40 to 83.51; down from 775/783 on `v3`) while leaving all other fields
    unchanged. Avoid the aggressive `ADV`/`d` variant.
  - **Lever B (`greek.use_documentary_lemma_rescue()`):** falls back to the guarded bundled
    seed and UniMorph paradigm tables (excluding ending-stripping rules) when a neural lemma
    passes through unchanged. On the corrected `v3` fold it added no further rescues beyond
    Lever A (`training/results/apparatus-lemma-remeasure-2026-08-11.json`); for OOV lemmas on
    `grc-joint-v4`, use `greek.use_oov_lemma_reranker(config="weighted")` below.

#### Verse tragedy (*Bacchae* 1–169) and Byzantine epigrams (DBBE)

| Test set | UPOS | XPOS | UFeats | Lemma | UAS | LAS | CLAS | Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Tragedy (*Bacchae* 1–169) | 92.79 | 85.17 | 93.06 | 89.25 | 81.36 | 74.15 | 70.70 | 735 |
| Byzantine epigrams (DBBE, tagging only) | 87.94 | 77.34 | 86.53 | 84.25 | n/a | n/a | n/a | 9,191 |

- **Tragedy (`aegean greek eval verse --track tragedy`):** 36 sentences (735 tokens) from
  UNESP Trees (Perseids/Arethusa manual annotation, CC BY-SA 4.0, 0 training overlaps; the
  only Euripides work in training is *Medea*). Gold build v2 removed a 25-token Maximus prose
  paraphrase sliver, corrected 15 leaf `cc` relations to `appos`, and repaired 11 malformed
  gold lemmas. This is a small-sample datapoint with wide 95% CIs (999 resamples): UPOS
  [91.07, 94.31], lemma [86.76, 91.38], UAS [77.20, 86.10], LAS [69.98, 78.68]. Poetic word
  order and hyperbaton hold tragedy LAS (~74) well below documentary prose (~81); the OOV
  reranker lifts tragedy lemma to 90.20.
- **DBBE (`greek.evaluate_on_dbbe()`, `aegean greek eval dbbe`):** 825 sentences (9,191
  tokens) of unedited 7th–15th c. medieval book epigrams in scribal orthography (Swaelens,
  De Vos & Lefever, LRE 2025; CC BY 4.0; 0 training overlaps). DBBE carries POS and
  Attic-normalized headwords with no dependency trees (tagging only). The weighted OOV
  reranker lifts DBBE lemma to **85.39** (+8.70 over `grc-joint-v3`).

#### Genre composition of the UD Perseus splits

`greek.evaluate_by_genre("perseus", "test")` (`aegean greek eval ud --by-genre --neural`)
groups UD sentences by author genre:

| Fold | Genre composition | Authors |
|---|---|---|
| UD Perseus **test** | 100% prose | Athenaeus (`tlg0008`) |
| UD Perseus **dev** | 100% prose | Thucydides, Plutarch, Athenaeus |
| UD Perseus **train** | epic, tragedy, prose | Homer, Sophocles, Hesiod, Aeschylus, Herodotus, and others |

Epic and tragic works sit inside the Perseus training split, so every UD Perseus test score
measures literary prose (specifically Athenaeus). Held-out verse is covered only by the small
*Bacchae* tragedy fold above; no leakage-clean epic gold treebank is currently available.
Comparing Perseus lemma (95.02) with Nestle 1904 NT lemma (90.20) conflates Koine register
with annotation-project conventions and domain.

### Opt-in OOV lemma reranker (weighted top-10)

`greek.use_oov_lemma_reranker(config="weighted")` is off by default and leaves exact
training-table lookups untouched. For out-of-vocabulary forms, it reranks the model's top-10
neural edit-script predictions using orthographic, Koine phonetic (itacism, vowel length,
gemination, final `-ν`), and preverb indices built solely from the model's training tables
(frozen dev-fitted weights SHA-256
`f00513884b20230cfd8757d722c5f30b32fea96b831967b8156a47ead19dff53`; evidence:
`training/results/v4-locked-test-qualification-2026-11-30.json`):

| Held-out test fold | Tokens | `grc-joint-v4` baseline | Unique (`config="unique"`) | Weighted (`config="weighted"`) | Helped / Harmed (net) |
|---|---:|---:|---:|---:|---:|
| UD Perseus test | 20,959 | 95.02 | 95.00 | **95.44** | +102 / -13 (+89) |
| UD PROIEL test (`koine_proiel`) | 13,314 | 91.15 | 90.93 | **91.82** | +103 / -14 (+89) |
| Verse tragedy (*Bacchae*) | 735 | 89.25 | 88.84 | **90.20** | +9 / -2 (+7) |
| PapyGreek regularized (`reg`) | 22,227 | 91.32 | 91.18 | **92.39** | +261 / -22 (+239) |
| PapyGreek diplomatic (`orig`) | 22,227 | 88.68 | 88.81 | **90.21** | +364 / -23 (+341) |

Across all 79,462 tokens, `config="weighted"` fixed 839 errors and introduced 74 regressions
(net +765, 11.3:1 win/loss ratio), improving every fold. Unweighted `config="unique"` is
slightly net-negative on three folds against `grc-joint-v4`, so use `config="weighted"`. On
Nestle 1904 NT it lifts lemma from 90.20 to **90.97** (+1,290 / -231, net +1,059); on DBBE it
lifts lemma from 84.25 to **85.39**.

### Confidence calibration

#### Domain- and route-scoped calibration (Schema-2 registry)

`greek.use_calibration_registry()` loads bundled dev-fitted logit-affine calibrators for all
six annotation layers (`upos`, `xpos`, `feats`, `lemma`, `head`, `relation`), scoped by genre
(`literary` on UD Perseus dev, `documentary_native` on PapyGreek dev) and lemma route (exact
lookup, neural edit script, fallback), keeping entries for both `grc-joint-v4` and historical
`grc-joint-v3`. Missing scopes return an explicit unavailability reason.

One-shot locked-test results across five held-out folds (79,462 tokens, CPU sequential;
evidence: `training/results/v4-locked-test-qualification-2026-11-30.json`):

| Held-out test fold | Domain | Lemma ECE15 (raw → cal.) | Lemma Brier (raw → cal.) | Lemma errors in top-10% review queue (raw → cal.) |
|---|---|---|---|---|
| UD Perseus test (20,959 tokens) | `literary` | 3.49% → **2.39%** | 0.0457 → **0.0380** | 54.1% → **55.7%** |
| UD PROIEL test, `koine_proiel` (13,314 tokens) | `literary` | 5.74% → **4.47%** | 0.0747 → **0.0678** | 40.0% → **42.6%** |
| Verse tragedy, *Bacchae* (735 tokens) | `literary` | 4.17% → **3.35%** | 0.0629 → **0.0552** | 59.5% → **63.3%** |
| PapyGreek regularized (22,227 tokens) | `documentary_native` | 3.52% → **2.06%** | 0.0620 → **0.0465** | 52.3% → **66.3%** |
| PapyGreek diplomatic (22,227 tokens) | `documentary_native` | 4.57% → **2.26%** | 0.0774 → **0.0556** | 45.9% → **62.2%** |

Ranking tokens with `to_review_table(..., priority="calibrated_risk", budget=N)` (CLI:
`aegean review export corpus.json -o review.csv --annotate --neural --with-confidence --confidence-domain literary --priority calibrated-risk --budget N`)
catches 43% to 66% of lemmatization errors inside the lowest-confidence 10% slice while
lowering ECE15 and Brier score on all five folds.

#### Legacy aggregate calibration (Schema-1)

`greek.use_calibration()` preserves the scalar temperature-scaling API (`upos_confidence`,
`lemma_confidence`) fitted on UD Perseus dev only (dev n = 22,135; test n = 20,959;
evidence: `training/results/v4-locked-test-qualification-2026-11-30.json`):

| Head | Temperature | Dev ECE (raw → calibrated) | Test ECE (calibrated) |
|---|---:|---|---|
| UPOS | 1.61 | 0.96% → 0.21% | 0.82% (raw was 1.94%) |
| Lemma | 1.26 | 2.39% → 2.73% | 3.51% (raw was 3.49%) |

Because `grc-joint-v4`'s raw lemma probabilities are already close to calibrated on Perseus
prose, a single scalar temperature does not beat raw lemma ECE; Schema-2 above reduces
Perseus lemma ECE15 from 3.49% to 2.39%. Offline backends emit no neural confidence, and
Perseus-fitted calibration applies to literary prose.

### Historical `grc-joint-v3` convention diagnostics

Archived error decompositions on `grc-joint-v3` explain the convention gaps that `grc-joint-v4`
addressed directly:

- **PapyGreek (`greek.papygreek_convention_report()`, `training/results/papygreek-convention-decomp-v2-2026-07-15.json`):**
  On `v3`, 4.98 of the 8.47 UPOS gap points (58.79% of all UPOS errors) fell on coordinating
  conjunctions (`καί`, `δέ`, `τε`), and 13.31 of the 22.81 XPOS gap points came from
  convention or encoding differences (coordinator pos-code 5.01, common-gender `c` vs.
  specific gender 5.69, literal `_` vs. `-` 2.61; forgiving those three put `v3` XPOS at
  90.50%, leaving 9.50 points of real morphology error). Version 0.44.0 also fixed the
  AGDT→UD converter to map leaf `APOS` to `appos` (previously `cc`). `grc-joint-v4` trained
  directly on the fixed conversion, lifting baseline PapyGreek UPOS from 91.53 to 93.77 and
  XPOS from 77.19 to 83.11.
- **PROIEL (`greek.proiel_convention_report()`, `training/results/proiel-convention-decomp-2026-07-11.json` and `training/results/decoder-v2-remeasure-2026-07-18.json`):**
  Measured on 13,314 words in a batch-size-32 diagnostic run whose UAS (82.4771) differed by
  one token (0.0075 points) from `v3`'s sequential headline (82.4696). Of `v3`'s 40.6-point
  UFeats gap, 24.2 points were the five UD features absent from AGDT (`PronType`, `Definite`,
  `Polarity`, `Reflex`, `Poss`, present on 3,224 words) and 16.4 points were errors inside
  the shared schema (`v3` scored **78.4** on the 10,090 shared-schema words). Of `v3`'s
  36.5-point LAS gap, 17.5 points were attachment errors and 19.0 points (2,526 tokens) were
  label-only errors, with 68.9% concentrated in five mappings (`discourse → advmod` 24.1%,
  `det → nmod` 17.6%, `obl → obj` 11.0% and `obl → iobj` 3.2%, `amod → nmod` 8.2%,
  `cc → advmod` 8.1%). Adding `schema="koine_proiel"` and the five auxiliary heads in
  `grc-joint-v4` raised PROIEL UFeats from 59.40 to 88.10 and LAS from 63.64 to 74.37.

## Dense semantic and intertextual retrieval (`grc-embed-v1`)

`grc-embed-v1` (`greek.use_embedder()`, dataset `grc-embed`, `[neural]` extra) is a
GreBerta-512 bi-encoder producing L2-normalized 768d embeddings with Matryoshka truncation
at `128`, `256` (default sidecar dimension), `384`, and `768`. It powers
`aegean.search.search_text(..., mode="semantic" | "hybrid")`, `greek.find_parallels()`,
`aegean greek embed | parallels | index-semantic`, and the Intertextual Parallels drawer in
`aegean browse`.

Locked-test retrieval (`n = 6,531` work-disjoint pairs, `6,483`-passage gallery, CPU ONNX
`max_length=256`, length-bucketed; evidence:
`training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`):

| System | MRR@10 | R@1 (%) | R@5 (%) | R@10 (%) | nDCG@10 | Hard-Neg Win (%) |
|---|---:|---:|---:|---:|---:|---:|
| **`grc-embed-v1` (ONNX int8, 768d)** | **0.7955** | **73.60** | **87.21** | **90.86** | **0.8230** | **98.22** |
| Diacritic-folded TF-IDF lexical baseline | 0.2086 | 19.05 | 23.20 | 24.88 | 0.2182 | 26.17 |

Matryoshka truncation on the same frozen ONNX bundle (`n = 6,531`):

| Dimension | MRR@10 | % of 768d | R@5 (%) | R@10 (%) | Hard-Neg Win (%) |
|---|---:|---:|---:|---:|---:|
| 128d | 0.7701 | 96.8% | 85.96 | 90.08 | 97.93 |
| **256d (default sidecar)** | **0.7868** | **98.9%** | **86.83** | **90.69** | **98.19** |
| 384d | 0.7913 | 99.5% | 87.02 | 90.58 | 98.16 |
| 768d | 0.7955 | 100.0% | 87.21 | 90.86 | 98.22 |

Per-source locked-test MRR@10 (ONNX 768d vs. lexical baseline):

| Source category | Pairs | `grc-embed-v1` MRR@10 | Lexical MRR@10 | Notes |
|---|---:|---:|---:|---|
| Biblical Greek-English (`bible_grc_en`) | 1,857 | **0.8874** | 0.0000 | Cross-lingual retrieval (R@5 95.58%) |
| Classical/Patristic Greek-English (`classical_grc_en`) | 1,857 | **0.8271** | 0.0000 | Cross-lingual retrieval (R@5 91.38%) |
| Adjacent discourse (`discourse_adjacent`) | 1,495 | **0.7359** | 0.3497 | Thematic continuity without lexical overlap |
| Lexicon definitions (`lexicon_grc_en`) | 789 | **0.5636** | 0.4077 | Hard-neg win 96.96% vs. 47.28% lexical |
| Patristic quotations (`patristic_quotation`) | 215 | 0.8754 | **0.9806** | High verbatim Greek token overlap |
| NT edition variants (`nt_edition_variant`) | 120 | **0.9958** | **0.9958** | R@5 100.00% |
| Orthographic variants (`orthographic_view`) | 111 | 0.9562 | **1.0000** | Diacritic-folded TF-IDF sees exact match |
| Cross-author rare-n-gram echoes (`intertextual_cross_author`) | 39 | 0.5591 | **0.9744** | Mined via shared rare Greek n-grams |
| Patristic paraphrases (`patristic_paraphrase`) | 34 | 0.5588 | **0.8039** | Hard-neg win 97.06% vs. 94.12% lexical |

Small-sample categories (fewer than 10 pairs): `synoptic_parallel` (n=6, 1.0000 vs. 1.0000),
`lxx_nt_quotation` (n=5, 1.0000 vs. 1.0000), and `lexicon_idiom_grc_en` (n=3, 0.3750 vs. 0.0000).

- **Hybrid search recommendation.** Dense embeddings lead cross-lingual queries, discourse
  links, and lexicon glosses (+0.5869 overall MRR@10), while diacritic-folded lexical search
  leads verbatim quotations, orthographic variants, and rare-n-gram echoes. Use `mode="hybrid"`
  in `search_text()` or `aegean find` to fuse dense cosine and SQLite FTS5 ranks via
  Reciprocal Rank Fusion (`k=60`).
- **Training and leakage isolation.** Trained contrastively (Multiple Negatives Ranking with
  hard negatives and Matryoshka loss) on 121,078 work-disjoint pairs from open-licensed (PD,
  CC0, CC BY, CC BY-SA) Greek corpora, English translations, and lexica. Work-level and
  exact/folded text-and-reference isolation kept train (121,078), dev (7,843), and locked
  test (6,531) strictly disjoint.
- **Size and parity.** Ships as a **115 MB** `tar.gz` (110.1 MiB; **128 MB** / 121.7 MiB
  uncompressed `model.onnx`, down from 478.5 MiB fp32; weight-only 8-bit `MatMulNBits`
  block 128 + 8-bit embeddings + fp16 remaining weights, fp32 activations). Quantized CPU
  ONNX matches fp32 PyTorch at **0.9996 mean cosine** (98.5% top-10 overlap, `n=400`, dev
  MRR@10 0.7804 vs. 0.7807 fp32), batch-1 vs. batch-8 at **1.0000 mean cosine** (`n=64`),
  and CPU vs. CUDA at **1.0000 mean cosine** (`n=128`).

## Exploratory epigraphic and papyrological lacuna restoration (`grc-restore-v1`)

`grc-restore-v1` (`greek.use_restorer()`, dataset `grc-restore`, `[neural]` extra) is a
two-graph ONNX encoder-decoder pairing GreBerta-512 and a 3-layer 97-character boundary
encoder (48 characters per side) with a 4-layer exact-length countdown character decoder
(296-token NFC Greek vocabulary, 284 outputs). Constrained beam search enforces 100.0% exact
character length over 1 to 20 NFC characters across four domain settings (`unknown`,
`papyrus`, `epigraphy`, `diplomatic_upper`). Every `RestorationResult` and
`RestorationCandidate` carries `exploratory=True` and `EXPLORATORY_RESTORATION_NOTE`; verify
any candidate against attested parallels, prosopography, letter traces, and stoichedon
spacing before citing.

Locked-test restoration (`n = 5,725` spans / `42,846` target chars across 1,908 document
groups; CPU ONNX `beam_size=5`, `top_k=5`; `100.0%` exact length compliance; evidence:
`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`):

| System | Poly CER (%) | Poly Top-1 (%) | Poly Top-5 (%) | Poly Top-5 Oracle CER (%) | Top-1 ECE | Folded CER (%) | Folded Top-1 (%) | Folded Top-5 (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`grc-restore-v1` (ONNX int8, beam 5)** | **55.05** | **37.40** | **47.86** | **45.28** | **0.2139** | **51.91** | **38.22** | **48.59** |
| Exact-length 5-gram lexical baseline | 70.95 | 25.68 | 29.07 | 63.60 | 0.4992 | 67.22 | 26.52 | 30.43 |

Lower CER and ECE are better. Macro polytonic CER: **44.29%** vs. 59.84% lexical; macro
folded epigraphic CER: **41.82%** vs. 56.73% lexical; folded Top-5 oracle CER: **42.09%** vs.
59.06% lexical.

By domain and corpus (`n = 5,725` locked test):

| Slice | Spans | Poly CER (%) | Lexical Poly CER (%) | Poly Top-1 (%) | Poly Top-5 (%) | Folded CER (%) | Folded Top-5 (%) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Papyrus (`ddbdp-corpus`)** | 4,598 | **53.49** | 69.32 | **39.13** | **49.15** | **50.52** | **49.72** |
| **Epigraphy (4 open corpora)** | 1,127 | **62.38** | 78.69 | **30.35** | **42.59** | **58.43** | **44.01** |
| I.Sicily (`isicily-corpus`) | 476 | 63.41 | 78.57 | 31.09 | 44.75 | 59.75 | 46.22 |
| Aphrodisias (`aphrodisias-corpus`) | 347 | 59.97 | 78.82 | 30.84 | 42.36 | 55.69 | 42.65 |
| IOSPE (`iospe-corpus`) | 159 | 64.42 | 78.68 | 26.42 | 40.25 | 60.61 | 44.65 |
| EDH (`edh-corpus`) | 145 | 63.68 | 78.71 | 31.03 | 38.62 | 59.57 | 39.31 |

By lacuna length bucket (`n = 5,725` locked test, polytonic):

| Length (NFC chars) | Spans | `grc-restore-v1` CER (%) | Lexical CER (%) | `grc-restore-v1` Top-1 (%) | `grc-restore-v1` Top-5 (%) | Lexical Top-5 (%) |
|---|---:|---:|---:|---:|---:|---:|
| 1 to 3 | 1,705 | **27.39** | 41.67 | **68.62** | **84.93** | 63.05 |
| 4 to 6 | 1,327 | **40.42** | 57.95 | **43.78** | **57.65** | 30.90 |
| 7 to 10 | 1,112 | **52.80** | 71.05 | **24.01** | **32.46** | 12.14 |
| 11 to 15 | 861 | **59.55** | 76.24 | **11.03** | **15.10** | 4.06 |
| 16 to 20 | 720 | **67.30** | 80.44 | **3.89** | **5.00** | 1.25 |

- **Span boundaries:** within-word (`n = 2,419`) reaches **39.77%** poly CER / **73.67%**
  Top-5 (53.04% / 55.19% lexical); whole-word (`n = 503`) reaches **64.63%** / **44.93%**
  (75.98% / 24.45% lexical); cross-word (`n = 2,803`) reaches **58.08%** / **26.11%**
  (75.04% / 7.35% lexical).
- **Diplomatic uppercase stone view (matched `n = 1,000` spans / `7,459` chars, folded
  epigraphic):** with uppercase diacritic-stripped input and `domain="diplomatic_upper"`,
  `grc-restore-v1` scores **56.87% CER**, **32.50% Top-1**, **42.10% Top-5**, and
  **46.39% Top-5 oracle CER** vs. 88.20% CER / 3.10% Top-1 / 6.20% Top-5 for the
  polytonic-trained 5-gram baseline (which lacks uppercase augmentation).
- **Training and leakage isolation.** Trained on 148,252 strictly attested `certain`-only
  spans across 51,116 document groups from five open-licensed corpora (DDbDP CC BY 3.0,
  I.Sicily CC BY 4.0, IOSPE CC BY 4.0, Aphrodisias IAph2007 CC BY 2.5, EDH CC BY-SA 4.0;
  zero NonCommercial corpora and zero editorial `[restored]` text). Physical document and
  Trismegistos work-ID partitioning, sentence-hash and 8-gram decontamination, and window
  deduplication separated train (148,252), dev (5,526), and locked test (5,725).
- **Size and parity.** Ships as a **134 MB** `tar.gz` (128.1 MiB; **140.8 MiB** uncompressed
  across `encoder.onnx` 131.9 MiB and `decoder.onnx` 8.9 MiB, down from 534.9 MiB fp32;
  8-bit `MatMulNBits` block 128 + int8 BPE embeddings, fp32 activations). On the 200-span
  dev parity slice, CPU ONNX matches CUDA EP at **100.00% top-1** (200/200), **100.00%
  top-5** (1,000/1,000), and **0.00 pp CER drift**; against fp32 PyTorch it reaches **96.0%
  top-1**, **96.3% top-5**, and **0.33 pp** polytonic (**0.26 pp** folded) CER drift.

## Exploratory local Ancient Greek translation (`pyaegean-grc-gemma4-12b`)

`pyaegean-grc-gemma4-12b` (`aegean.translate.translate_local()`, `aegean ai translate-local`,
Hugging Face `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`, Apache-2.0) is a local Ancient
Greek-to-English translator fine-tuned from `google/gemma-4-12B-it` with an extended
270,336-token polytonic Greek BPE vocabulary (+8,192 Greek tokens, tied embeddings, 4/4 top-1
merge logit parity). Release `v3` (default in `v0.87.0`) covers all nine Greek registers with
six-lexicon (`Dodson`, `Abbott-Smith`, `Cunliffe`, `Autenrieth`, `Middle Liddell`, `LSJ`) and
epic/discourse grounding, supports Clear Modern English and Traditional / Literary English style
switching, and generates plain-English grammatical Study Notes. Every output carries
`exploratory=True`; verify wording, syntax, study notes, and technical terminology against
primary editions and lexica.

One-shot `v3` locked-test qualification on the same frozen work-disjoint balanced slice (`n = 360`
passages: 40 per register across 9 registers and 60 unseen works, zero work or text overlap with
`v2` or `v3` training and development; `llama-server --jinja`, greedy decoding,
`enable_thinking=false`, `max_tokens=640`, zero empty outputs across all three `v3` quantization
tiers and zero template leaks across all models; evidence:
`training/results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json`):

| Model (GGUF) | Size | Raw chrF++ | Raw BLEU | Grounded chrF++ | Grounded BLEU | Grounded Probe Fidelity | Study Notes (`27`) | Traps-35 (swaps) | Speed* (raw / grounded tok/s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Stock `google/gemma-4-12B-it` (`Q4_K_M`) | 6.87 GiB | 42.07 | 13.97 | 42.28 | 13.87 | 83.5% | 27/27 (6 trunc) | n/a | 68.2 / 56.1 (L4) |
| `pyaegean-grc-gemma4-12b` `v2` (`Q5_K_M`, prior) | 7.98 GiB | **47.38** | 20.37 | **48.13** | **21.30** | **96.7%** | **27/27 (0 trunc)** | n/a | 66.5 / 55.4 (L4) |
| `pyaegean-grc-gemma4-12b` `v3` (`Q4_K_M`) | 6.90 GiB | 46.45 | 20.07 | 46.78 | 20.18 | 92.3% | 26/27 (3 trunc) | 27/35 (0) | 180.6 / 112.2 (A100) |
| **`pyaegean-grc-gemma4-12b` `v3` (`Q5_K_M`, default)** | **7.98 GiB** | 46.85 | 20.00 | 47.69 | 20.68 | 93.4% | **27/27** (4 trunc) | 25/35 (0) | 179.1 / 111.4 (A100) |
| `pyaegean-grc-gemma4-12b` `v3` (`Q8_0`) | 11.83 GiB | 47.12 | **20.42** | 47.49 | 20.58 | **96.7%** | **27/27** (3 trunc) | **29/35 (0)** | 190.9 / 118.5 (A100) |

*Throughput hardware note: Stock and `v2` runs were timed on NVIDIA L4; `v3` runs were timed on
NVIDIA A100-SXM4-80GB with `--parallel 8`. Compare throughput only within the same hardware column.

Grounded per-register scores (`n = 40` per register; `grc-joint-v4` morphosyntactic parse +
six offline lexica and epic/discourse hints on `v3`, with 0/8,577 broken scaffold glosses):

| Register | Stock `Q4_K_M` chrF++ / BLEU | `v2 Q5_K_M` chrF++ / BLEU | **`v3 Q5_K_M` chrF++ / BLEU** | `v3` vs. Stock | `v3` vs. `v2` |
|---|---:|---:|---:|---:|---:|
| Epic verse (`epic_verse`) | 40.07 / 8.47 | 45.26 / 13.63 | **45.90 / 14.49** | +5.83 / +6.02 | +0.64 / +0.86 |
| New Testament Koine (`koine_nt`) | 59.76 / 39.16 | 65.33 / 48.62 | **68.99 / 53.30** | +9.24 / +14.14 | +3.66 / +4.68 |
| Septuagint Koine (`lxx_koine`) | 50.01 / 26.47 | **62.33** / 44.87 | 61.51 / **45.00** | +11.50 / +18.53 | -0.82 / +0.13 |
| Documentary (`documentary`, papyri and inscriptions) | 42.28 / 13.42 | **55.67 / 29.12** | 53.98 / 25.30 | +11.70 / +11.88 | -1.69 / -3.83 |
| Patristic (`patristic`, Church Fathers) | 49.69 / 20.18 | **54.81 / 27.36** | 54.69 / 26.95 | +5.00 / +6.77 | -0.12 / -0.41 |
| Technical (`technical`, medical and scientific) | 44.91 / 14.04 | **50.37 / 20.01** | 49.32 / 19.03 | +4.41 / +4.99 | -1.05 / -0.98 |
| Philosophy and oratory (`philosophy_oratory`) | 42.71 / 12.89 | **48.52 / 21.64** | 48.01 / 21.07 | +5.31 / +8.18 | -0.51 / -0.57 |
| Drama (`drama`) | 36.38 / 6.58 | **39.66 / 11.03** | 38.47 / 9.96 | +2.09 / +3.38 | -1.19 / -1.07 |
| History prose (`history_prose`) | 32.33 / 7.44 | **37.06 / 12.82** | 36.59 / 12.22 | +4.26 / +4.78 | -0.46 / -0.60 |

- **Trade-offs across `v3` and `v2`:** `v3` raises unseen `epic_verse` (`45.90` chrF++ / `14.49`
  BLEU) and `koine_nt` (`68.99` / `53.30`), eliminates greedy empty outputs across all three
  quantization tiers (`0/360` on `Q4_K_M`, `Q5_K_M`, and `Q8_0`, compared with `4/360` empties on
  `v2 Q4_K_M` and `v2 Q8_0`), and passes **29/35** (`82.9%`) on `Q8_0` (`27/35` on `Q4_K_M`,
  `25/35` on `Q5_K_M`) on the 35-case Epic and Cross-Genre philological trap suite with zero
  numeral errors and zero entity swaps across all three tiers. On the 120-passage contextual Epic
  suite, `v3 Q5_K_M` scores `44.09` chrF++ / `16.86` BLEU (`100%` QA pass) and `v3 Q8_0` scores
  `44.06` / `16.28` (`100%` QA pass). Across all 9 registers combined, `v3 Q5_K_M` scores `47.69`
  grounded chrF++ / `20.68` BLEU (`+5.41` / `+6.81` over stock; `51.45` 8-domain non-epic macro
  chrF++), slightly below `v2 Q5_K_M` (`48.13` / `21.30`) on documentary, drama, and technical
  prose. Historical `v2` GGUF files remain hosted on the same repository for users who want `v2`
  on those prose genres.
- **Style control, Study Notes, and empty-output guard:** on the 242 Modern-style locked-test
  passages, grounded `v3 Q5_K_M` emits `0.8%` archaic forms (`2/242`; `v3 Q8_0` emits `0.4%`,
  `1/242`) while reaching `51.7%` on the 118 Traditional-style passages. On the 27 unseen Study
  Notes passages (3 per register), `v3 Q5_K_M` and `v3 Q8_0` each produce `27/27` valid structured notes with zero
  raw UD-tag leaks (`4` and `3` responses hit the `640`-token evaluation cap due to longer
  grammatical notes; `v3 Q4_K_M` formats `26/27`). `translate_local()` and
  `translate_local_stream()` also retain one automatic low-temperature (`0.15`) retry if any
  quantized tier emits empty greedy text.
- **Quantization tiers and hardware guidance:** four SHA-256-pinned `v3` GGUF files are hosted on
  Hugging Face (`aegean ai local-setup --download --quant <TIER>`): `Q4_K_M` (**6.90 GiB**,
  8 GB VRAM or 16 GB RAM), `Q5_K_M` (**7.98 GiB**, recommended default, 10 to 12 GB VRAM or 16 GB
  RAM), `Q6_K` (**9.14 GiB**, 12 to 16 GB VRAM or 24 GB RAM), and `Q8_0` (**11.83 GiB**, highest
  probe and trap fidelity, 16 to 24 GB VRAM or 32 GB RAM). Historical `v2` and `v1` GGUF files and
  their qualification records
  (`training/results/grc-local-mt-v2-locked-test-qualification-2026-12-17.json`,
  `training/results/grc-local-mt-v1-locked-test-qualification-2026-12-10.json`) remain archived on
  the same repository for prior-release reproducibility.
- **Local runtimes:** connects over pure stdlib HTTP (`LocalClient`) to Ollama, LM Studio, or
  `llama-server` with zero extra Python packages, or runs in-process via optional
  `pip install "pyaegean[local-mt]"` (`llama-cpp-python`).

## Pure-Python offline baseline

Zero-dependency stack (`use_treebank() + use_tagger() + use_lemmatizer() + use_parser()`),
scored on Perseus (1,306 sentences / 20,959 words) and PROIEL (1,047 sentences / 13,314 words):

| Fold | UPOS | Lemma | UAS |
|---|---:|---:|---:|
| Perseus test ⚠ | 86.73 | 97.65 ⚠ | 37.43 |
| PROIEL test | 78.84 | 85.63 (90.38 with the neural lemmatizer) | 35.44 |

Cells marked ⚠ are in-training upper bounds because the pure-Python lookup, tagger,
edit-tree lemmatizer, and arc-eager parser build from the full AGDT (which contains UD
Perseus test; 97.65 lemma reflects lookup memorization). PROIEL is the held-out baseline
score. LAS is omitted because the arc-eager parser emits Prague labels.

## Published results from other pipelines

From Kostkan, Kardos, Mortensen & Nielbo, *"OdyCy: A general-purpose NLP pipeline for
Ancient Greek"*, LaTeCH-CLfL 2023 (<https://aclanthology.org/2023.latechclfl-1.14.pdf>),
Tables 1–2 (each pipeline's own tokenization, spaCy evaluation scripts; best per metric in
**bold**):

**UD Perseus test fold:**

| Pipeline | POS | Morph | Lemma | UAS | LAS |
|---|---:|---:|---:|---:|---:|
| odyCy (joint) | **95.39** | **92.56** | 83.20 | **78.80** | **73.09** |
| odyCy (perseus) | 95.00 | 91.98 | 82.56 | 76.71 | 70.31 |
| greCy (perseus) | 93.50 | 90.59 | 75.10 | 76.34 | 70.20 |
| Stanza (perseus) | 91.05 | 91.03 | **87.58** | 78.69 | 71.82 |
| UDPipe (perseus) | 80.95 | 85.70 | 82.73 | 63.97 | 55.81 |
| CLTK | 80.50 | 61.49 | 79.46 | 33.05 | 24.25 |

**UD PROIEL test fold (in-domain for PROIEL-trained models):**

| Pipeline | POS | Morph | Lemma | UAS | LAS |
|---|---:|---:|---:|---:|---:|
| greCy (proiel) | **98.23** | **94.05** | **98.06** | **85.74** | **82.28** |
| odyCy (joint) | 97.81 | 93.46 | 94.41 | 83.17 | 79.03 |
| Stanza (proiel) | 97.39 | 92.20 | 97.21 | 81.51 | 77.48 |
| CLTK | 96.95 | 90.76 | 96.50 | 57.61 | 54.57 |
| UDPipe (proiel) | 95.97 | 88.62 | 93.17 | 72.40 | 67.48 |

Cross-treebank drops in the same paper are steep (for example, Stanza-perseus scores 59.00
UAS on PROIEL).

Other published benchmarks:

- **Riemenschneider & Frank (ACL 2023)**, *"Exploring Large Language Models for Classical
  Philology"* (<https://aclanthology.org/2023.acl-long.846/>), on UD Perseus test (UD 2.10,
  gold tokenization, CoNLL evaluator, 3-seed mean): GreBERTa **UPOS 95.83 / XPOS 91.09 /
  UAS 88.20 / LAS 83.98**; GreTa+Chars seq2seq lemmatizer **91.14**.
- **Celano (LM4DH 2025)**, *"A State-of-the-Art Morphosyntactic Parser and Lemmatizer for
  Ancient Greek"* (<https://arxiv.org/abs/2410.12055>), fine-tunes Trankit and GreTa on
  AGDT + Gorman + Pedalion (~1.26M tokens in the AGDT scheme) and reports on his own splits
  (Trankit UAS 82.28 / LAS 76.67; GreTa lemma 91.17).
- **Stanza published performance** (<https://stanfordnlp.github.io/stanza/performance.html>,
  own tokenization): `grc_perseus` UPOS 92.41 / UFeats 91.11 / lemma 87.86 / UAS 79.46 /
  LAS 73.97; `grc_proiel` (in-domain) UPOS 97.42 / lemma 97.18 / LAS 79.02.
- **DILEMMA** (<https://github.com/ciscoriordan/dilemma>) also runs torch-free ONNX for
  Greek tagging and lemmatization and publishes on its own multi-period datasets (93.7%
  equiv-adjusted on DiGreC, 99.7% on Classical Greek) with no UD Perseus parsing numbers.

## Protocol and leakage controls

### Evaluation protocol

- **Test sets:** `UD_Ancient_Greek-Perseus` (commit `331ddef`, CC BY-NC-SA 2.5) and
  `UD_Ancient_Greek-PROIEL` (commit `a4ab8d4`, CC BY-NC-SA 3.0), fetched on demand for
  evaluation only (never bundled or trained on).
- **Scorer:** official CoNLL 2018 shared-task evaluator (`conll18_ud_eval.py`, MPL 2.0),
  fetched SHA-256-pinned
  (`1072e02af00b1a56205b5e8216d51dee9b8944a104d80744afaccc78859fcb16`). All table numbers are
  CoNLL F1 percentages.
- **Execution:** `CPUExecutionProvider`, sequential (one sentence per call). GPU and batched
  inference (`training/results/gpu-verify-2026-07-10.json`) require a full-fold identity
  check against sequential CPU before entering registry claims.
- **Tokenization:** primary UD rows run over gold `FORM` tokens; raw-text end-to-end scores
  appear alongside Perseus above and track gold tokenization within 0.12 LAS.
- **No tagset reconciliation on UD folds:** UPOS and lemmas score verbatim (exact string
  match, NFC, zero post-normalization), so AGDT-vs-PROIEL convention gaps count as errors.
  Native evaluations (`evaluate_on_nt`, `evaluate_on_proiel`) apply NFC and strip `#N`
  homograph digits because those native golds are not pre-normalized.
- **Train / dev / test discipline:** development folds (UD Perseus dev, PapyGreek dev)
  control early stopping, checkpoint selection, reranker weights, calibration, and
  quantization checks; locked test folds run once on the finished artifact. Full training
  details live in `training/README.md`.

Reproduce the shipped UD evaluations:

```python
from aegean import greek
greek.use_neural_pipeline()
greek.evaluate_on_ud("perseus", "test")
greek.evaluate_on_ud("proiel", "test", schema="koine_proiel")
```

To verify checked-in evidence SHA-256 digests and run a quick offline fixture check with no
downloads, run `python scripts/reproduce_review.py` from a clean checkout.

### Leakage controls

UD Perseus converts directly from AGDT, so neural training enforces two separation guards:

- **UD-Perseus exclusion manifest:** `greek.agdt_ud_overlap()` matches every UD Perseus dev
  and test sentence to its AGDT source by NFC form sequence (**2,443 sentences across 5 AGDT
  files, all form-identical**) and removes all of them from training (cached at
  `ud-grc/agdt-ud-exclusion.json`).
- **PROIEL held out completely:** no pyaegean model trains on PROIEL. For the combined
  training corpus (AGDT + Gorman + Pedalion, CC BY-SA 4.0), the overlap audit removed 1,591
  Gorman and 155 Pedalion sentences matching either evaluation fold and dropped Gorman's
  Herodotus files (shared with PROIEL's `hdt.xml`) at source.

These exclusions govern the neural pipeline; the legacy pure-Python baseline trains on the
full AGDT and marks its Perseus scores with ⚠.
