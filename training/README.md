# training/ — Greek NLP model training

Training code for the Greek NLP models. Nothing in this directory ships in the wheel;
trained artifacts are published as GitHub release assets or Hugging Face GGUF weights and
fetched to the cache, never bundled. The evaluation protocol and all benchmark numbers are
in `docs/benchmarks.md`. The public [independent review kit](../review/README.md) provides
the one-command evidence receipt plus the shipped model and data cards.

## Shipped models

Three optional Greek ONNX neural models ship as SHA-256-pinned GitHub release archives,
and one optional local Ancient Greek translator ships as SHA-256-pinned GGUF weights on
Hugging Face:

- **`grc-joint-v4`** (dataset `grc-joint`, ~179 MB `tar.gz` / 171.2 MiB; 190 MB uncompressed
  `model.onnx`): a domain-adapted GreBerta-512 encoder with 18 output heads, explicit
  multi-schema conditioning (`agdt_perseus`, `gorman`, `pedalion`, `documentary`,
  `koine_proiel`), five PROIEL-schema auxiliary feature heads, biaffine dependency parsing
  with single-root Chu-Liu/Edmonds MST decoding, and preverb-aware lemmatization
  (`PreverbStemCodec`). Quantized weight-only (int8 `MatMulNBits`, block 128, symmetric on
  MatMul weights; fp16 elsewhere; fp32 activations). On the UD Ancient Greek (Perseus) test
  fold it scores lemma 95.02 (95.44 with the opt-in weighted OOV reranker) / UAS 90.89 /
  LAS 86.47 / UPOS 97.36 / UFeats 96.55 / XPOS 94.36. On UD PROIEL (out of domain, never
  trained on PROIEL) with `schema="koine_proiel"`, it scores LAS 74.37 / UFeats 88.10 /
  lemma 91.15 / UAS 82.66 / UPOS 87.94. Locked-test qualification record:
  `results/v4-locked-test-qualification-2026-11-30.json`.
- **`grc-embed-v1`** (dataset `grc-embed`, ~115 MB `tar.gz` / 110.1 MiB; 128 MB / 121.7 MiB
  uncompressed `model.onnx`): a GreBerta-512 768-dimensional Matryoshka bi-encoder
  (`128/256/384/768`, 256d default sidecar index dimension) quantized weight-only with int8
  `MatMulNBits` plus int8 word embeddings and fp16 non-MatMul weights (fp32 activations). On
  the 6,531-pair work-disjoint locked test split (6,483-passage gallery), it scores 0.7955
  MRR@10 (R@5 87.21%, hard-negative win 98.22%) versus 0.2086 for the diacritic-folded TF-IDF
  lexical baseline, with 256d Matryoshka truncation at 0.7868 MRR@10. Locked-test
  qualification record: `results/grc-embed-v1-locked-test-qualification-2026-12-03.json`.
- **`grc-restore-v1`** (dataset `grc-restore`, ~134 MB `tar.gz` / 128.1 MiB; 140.8 MiB
  uncompressed across `encoder.onnx` 131.9 MiB and `decoder.onnx` 8.9 MiB, `EXPLORATORY`):
  a two-graph GreBerta-512 + 3-layer 97-character local boundary encoder paired with a
  4-layer exact-length countdown character decoder (`1..20` NFC characters, 100.0% length
  compliance), quantized weight-only with 8-bit `MatMulNBits` + per-row int8 BPE embeddings
  and pure IEEE-754 fp32 activations (100.00% CPU vs. CUDA EP parity). On the 5,725-span
  document-disjoint locked test split (42,846 target chars, strictly attested `certain`
  targets across DDbDP, I.Sicily, IOSPE, IAph2007, and EDH), it scores 55.05% polytonic CER
  (47.86% Top-5; 51.91% folded CER / 48.59% folded Top-5) versus 70.95% / 29.07% for the
  exact-length 5-gram lexical baseline, and 56.87% CER / 42.10% Top-5 on the matched
  1,000-span diplomatic uppercase slice. Locked-test qualification record:
  `results/grc-restore-v1-locked-test-qualification-2026-12-04.json`.
- **`pyaegean-grc-gemma4-12b` `v3`** (Apache-2.0, Hugging Face
  `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`, `EXPLORATORY`): a local Ancient
  Greek-to-English translator fine-tuned from `google/gemma-4-12B-it` with 8,192 added
  polytonic Greek BPE tokens (270,336 total vocabulary, tied embeddings, 4/4 top-1 merge
  logit parity) across nine open-licensed Greek domains (zero NC sources), published in four
  SHA-256-pinned GGUF quantizations (`Q4_K_M` 6.90 GiB, `Q5_K_M` 7.98 GiB default, `Q6_K`
  9.14 GiB, `Q8_0` 11.83 GiB). On the frozen balanced 360-passage work-disjoint locked test
  across 9 registers and 60 unseen works, grounded `v3 Q5_K_M` scores 47.69 chrF++ (+5.41
  over stock `google/gemma-4-12B-it`), 20.68 BLEU (+6.81 over stock), 93.4% philological
  probe fidelity (96.7% on `Q8_0`), 27/27 valid Study Notes with zero raw UD-tag leaks, zero
  empty outputs across all three evaluated quantization tiers, and 29/35 on Traps-35 (`Q8_0`)
  with zero numeral errors or entity swaps. Locked-test qualification record:
  `results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json` (historical `v2` and
  `v1` records remain archived in
  `results/grc-local-mt-v2-locked-test-qualification-2026-12-17.json` and
  `results/grc-local-mt-v1-locked-test-qualification-2026-12-10.json`).

Historical `grc-joint-v3` (~173 MB, quantized) and fp32 `grc-joint-v2` (~518 MB) remain hosted
at their immutable release tags for reproducibility. Five historical decoder-v1 training seeds
of the v2/v3 recipe averaged LAS 85.58 ± 0.10 / UAS 90.15 ± 0.12; that record documents
historical training stability for `v2`/`v3` and does not measure `grc-joint-v4` replication.

## Pipeline

`results/` holds the shipped-model evidence (locked-test qualification records for
`grc-joint-v4`, `grc-embed-v1`, `grc-restore-v1`, and `pyaegean-grc-gemma4-12b` `v3`, plus
historical `grc-local-mt` `v2`/`v1` records, `grc-joint-v2` seed replicates, the export gate
report, and bootstrap CIs).

### Historical `grc-joint-v2` / `grc-joint-v3` stage recipe

Each stage in the original v2/v3 build has a dataset builder and training script in this
directory:

- **Stage A: encoder selection.** Fine-tune UPOS on each candidate encoder under an
  identical budget; pick on dev accuracy, generalization to unseen forms, size, and
  license. GreBerta (RoBERTa, Ancient Greek, Apache-2.0) is the shipped encoder.
- **Stage B: joint tagger.** UPOS + XPOS + UD FEATS on the GreBerta encoder, trained on
  UD-convention labels from the AGDT→UD converter (`agdt_ud.py`).
- **Stage C: biaffine parser.** Dozat–Manning arc and relation scorers on the shared
  encoder, with single-root Chu-Liu/Edmonds MST decoding at evaluation (non-projective
  trees handled natively). Trees come from the AGDT→UD dependency converter
  (`agdt_ud_deps.py`).
- **Stage D: lemmas.** A word-level edit-script classifier (Chrupała edit trees) plus a
  train-only lookup, on the same checkpoint. The result is one model serving tags, trees,
  and lemmas.
- **Stage E: export and quantize.** Export the checkpoint to ONNX (fp32, torch-free at
  inference; this is the reproducibility `grc-joint-v2` asset), then quantize weight-only
  (int8 MatMulNBits + fp16) with `quantize_grc_joint.py` to produce the historical
  `grc-joint-v3` asset (~173 MB, lossless within ±0.02 on the UD Perseus metrics). The
  alternative full int8 with *quantized activations* was gated on a ≤0.3-point drop and
  rejected: the GreBerta encoder's activation outliers collapse under 8-bit activations
  (UPOS 97→16–32). Keeping activations fp32 and quantizing only the weights ships the size
  win at no accuracy cost.

### `grc-joint-v4`, `grc-embed-v1`, and `grc-restore-v1` additions

- **`grc-joint-v4` multi-schema pipeline.** Extends the joint GreBerta-512 recipe with
  continued pretraining on leakage-filtered open CC-licensed Greek corpora, 5-teacher
  probability-space silver distillation, explicit multi-schema conditioning across five
  annotation schemas (including five auxiliary PROIEL feature heads), diplomatic orthographic
  augmentation for documentary texts, and `PreverbStemCodec` for preverb-aware edit-script
  lemmatization. Weight-only int8 `MatMulNBits` + fp16 quantization verified at 99.92%
  minimum 18-head parity on Perseus dev and 100.00% dynamic batch-4 and GPU-vs-CPU parity.
- **`grc-embed-v1` dense semantic encoder.** Fine-tunes GreBerta-512 as a mean-pooled,
  L2-normalized bi-encoder using contrastive Multiple Negatives Ranking (MNR) loss with hard
  negatives and Matryoshka loss across dimensions `128`, `256`, `384`, and `768` on 121,078
  work-disjoint open-licensed pairs (7,843 dev, 6,531 locked test; zero NC sources). Exported
  to ONNX with weight-only int8 `MatMulNBits` + int8 word embeddings + fp16 non-MatMul
  weights (fp32 activations), verified at 0.9996 mean cosine parity vs. fp32 PyTorch.
- **`grc-restore-v1` exploratory lacuna restorer.** Pairs GreBerta-512 and a 3-layer
  97-character local boundary encoder (direct boundary-edge conditioning) with a 4-layer
  exact-length countdown character decoder (`1..20` NFC chars) trained on 148,252
  document-disjoint `certain`-only epigraphic and papyrological spans (5,526 dev, 5,725
  locked test; zero NC sources; zero editorial restorations). Exported as two ONNX graphs
  with weight-only 8-bit `MatMulNBits` + int8 BPE embeddings and pure fp32 activations
  (100.00% CPU vs. CUDA EP parity; all outputs marked `exploratory=True`).
- **Post-hoc calibration and OOV lemma reranking.** `calibrate_temperature.py` fits Scalar
  (Schema-1) and per-task/per-route logit-affine (Schema-2) calibrations strictly on
  development folds. The locked-test qualification record for the bundled `grc-joint-v4`
  Schema-2 calibration registry (`calibration_registry_v2.json`, which retains historical
  `grc-joint-v3` entries) and bundled weighted top-10 OOV lemma reranker
  (`oov_lemma_reranker_v1.json`) is `results/v4-locked-test-qualification-2026-11-30.json`;
  the historical `grc-joint-v3` qualification record remains archived in
  `results/stage1-oov-rerank-and-calibration-2026-11-24.json`.

### `pyaegean-grc-gemma4-12b` `v3` local translator

Fine-tunes `google/gemma-4-12B-it` (Apache-2.0) with 8,192 added polytonic Greek BPE tokens
(270,336-token extended vocabulary with tied embeddings and 4/4 top-1 merge logit parity) on
work-disjoint open-licensed (PD, CC BY, CC BY-SA; zero NC) parallel corpora spanning 9 Ancient
Greek domains, paired with live `grc-joint-v4` morphosyntactic scaffolds, six offline lexica,
Clear Modern / Traditional English style prompts, and plain-English Study Notes. Exported and
quantized to four SHA-256-pinned GGUF files (`Q4_K_M`, `Q5_K_M` default, `Q6_K`, `Q8_0`) on
Hugging Face (`ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`) and qualified one-shot on the
frozen 360-passage work-disjoint locked test (`results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json`;
historical `v2` and `v1` records in
`results/grc-local-mt-v2-locked-test-qualification-2026-12-17.json` and
`results/grc-local-mt-v1-locked-test-qualification-2026-12-10.json`). Every generated output
carries `exploratory=True`.

## Data protocol

Training data is leakage-clean against the evaluation folds:

- **train** = AGDT + Gorman + Pedalion, minus every sentence in the UD-Perseus dev+test
  exclusion manifest (`greek.agdt_ud_overlap`).
- **dev** = the AGDT sentences behind the UD-Perseus dev fold.
- **test** = in neither train nor dev; final numbers come only from
  `greek.evaluate_on_ud("perseus", "test")` against a finished model.

`training/data/` and `training/out/` are gitignored; datasets rebuild deterministically
from the cache.

`build_full_dataset.py --with-extras` reads an exact, commit-pinned source inventory and
applies `canonicalization-policy-v4.json`. The policy records each corpus's annotation
profile and the deliberately narrow source-to-canonical corrections. Every output sentence
keeps its source identity and token ids plus a SHA-256 binding to its original source labels;
the pinned source remains the authority for recovering those labels.

Each build also writes `training-data-manifest.json`, which binds the policy, every source
file, every generated file, split counts, overlap exclusions, and aggregate label
transformations by SHA-256. The builder verifies that manifest before it reports success.
This makes a corrected training input reviewable and reproducible without publishing model
selection results or reading the locked test labels.

Correcting a converter or rebuilding training inputs does not update hosted model
weights. Existing predictions retain the selected model's limitations until a
separately trained and validated artifact replaces it.

## Development evaluation contract

`development_manifest.py`, `run_development_evaluation.py`, and
`development_report.py` define the model-selection and regression-gate population without
touching a locked test fold. The checked-in
`results/development-source-manifest.json` is a **non-performance** source contract: 1,344
unique items (1,030 Perseus and 314 PapyGreek), covering 26,610 tagging tokens and 21,622
parsing tokens. Every item records its source, work/document/sentence identity, tasks,
annotation profile, frequency/OOV context, content digest, and exposure status.

At the time this manifest was frozen, it had no eligible development items for
tragedy/poetry, New Testament, Byzantine Greek, or diplomatic PapyGreek. The
[Greek development source collection](sources/greek-development-v1/README.md)
now supplies approved native diplomatic labels and a human-annotated tragedy passage,
along with two plays undergoing editorial review. Its source and exposure records
are available for designing a successor development manifest.

The legacy development runner activates `grc-joint-v3` as the frozen v3 baseline (while
`grc-joint-v4` and `grc-embed-v1` are now the shipped release artifacts), uses CPU-sequential
inference and complete-word overlap windows, and verifies that every selected gold token
receives a prediction. Its report recomputes UPOS, XPOS, UFeats, lemma, UAS, LAS, and
official CLAS F1, then requires exact parity with the CoNLL-2018 evaluator. Predictions,
performance values, error samples, and development reports remain private and gitignored;
only the source manifest is public. This freezes an auditable gate population without turning
development performance into a published benchmark claim.

## Declarative candidate selection

`model-selection-gate-v3.json` replaces an implicit checkpoint score with a frozen,
content-addressed policy for successor-model experiments. It is bound to the checked-in
development manifest and requires the package's sequential, complete-window, single-root MST
decoder. The reference policy protects UPOS, XPOS, UFeats, lemma, UAS, LAS, and CLAS globally
and on both available sources, plus per-token OOV-lemma accuracy (the `lemma@oov-token` band).
Earlier gate versions stay checked in as historical evidence. Each protected value may fall no more
than 0.01 percentage point below its baseline. Literary Perseus and documentary PapyGreek each
receive half of the target weight, so a gain on the larger source cannot silently erase a loss
on the smaller one.

`model_selection.py` consumes the actual verified manifest, one baseline descriptor, and one
or more candidate descriptors. Each descriptor embeds a verified development report and binds
the selection-gate and completed training-receipt digests plus measurements under the gate's
named operational profile. The selector recomputes every score from integer item counts,
rejects manifest/decoder/profile mismatches and hard regressions, forms Pareto fronts across
all target task/source values, then applies only the recorded deterministic tie breakers. It
does not load a model, run inference, or inspect a locked test fold.

```bash
python training/model_selection.py \
    --gate training/model-selection-gate-v3.json \
    --manifest training/results/development-source-manifest.json \
    --baseline training/out/selection/baseline.json \
    --candidate training/out/selection/candidate-seed-1.json \
    --candidate training/out/selection/candidate-seed-2.json \
    --output training/out/selection/result.json
```

The output records every rejection and the deterministic ranking under the exact gate digest;
it remains development-only evidence. The old `(LAS + lemma) / 2` local field in
`train_full.py` belongs to the historical v3 recipe and is not a valid successor-model
selection or release gate.

## Integrated artifact qualification

`artifact-qualification-gate-v3.json` binds export and optimization to the development
manifest and current selection policy. `export_onnx.py` and `quantize_grc_joint.py` build in a
private staging directory and create the final directory and deterministic archive only after an
isolated qualification process returns a reproducible `qualified=true` decision. Failed candidates
remain staged working material and are never presented as release artifacts.

The v1 and v2 gate files remain available to verify earlier evidence.
New evaluations and qualification commands use the v3 gates and corrected decoder identity.

Qualification rebuilds both development reports from gold plus their prediction artifacts. It
checks every protected task/source/OOV metric and separately compares decoded UPOS, XPOS, UFeats,
lemma, head, and dependency-relation values, so compensating errors cannot disappear inside an
aggregate score. Framework export requires exact decoded parity. Artifact optimization retains the
selection-policy regression ceilings, limits disagreement in every output field, and must reduce
total artifact bytes.

The operational record measures CPU-sequential, complete-window inference over the whole
development manifest after warm-up. It records latency per 100 scored tokens, total and model bytes,
resident memory, runtime versions, and the active provider. CPU is mandatory. CUDA is probed when
installed; an absent optional provider is recorded without failing, while an installed provider
must run and remain inside the same decoded-output limit. The absolute size, latency,
and memory ceilings act as safety bounds and make no performance claim. In particular,
weight-only quantization is not called fast merely because it is smaller; runtime labels
require the separate award below.

Reference and candidate preprocessing/output contracts must match. Runtime evidence is bound to
the report's model identity and complete artifact digest, and optimization also requires
the supplied source artifact to match the reference operational record exactly. Candidate reports,
predictions, timings, and rejected artifacts stay in the gitignored `training/out/` tree. The gate
does not read a locked test fold and does not change the published `grc-joint-v4` or
`grc-joint-v3` artifacts or their measurements.

For a frozen candidate, the command sequence is:

```bash
# First produce a verified development report and predictions for the trained PyTorch candidate.
python training/export_onnx.py \
    --checkpoint training/out/full/model \
    --model-id grc-joint-candidate-fp32 \
    --perseus-dev-source training/data/grc_perseus-ud-dev.conllu \
    --papygreek-tagging-source training/data/papygreek-dev-tagging.conllu \
    --papygreek-parse-source training/data/papygreek-dev-parse.conllu \
    --reference-report training/out/reference/development-report.json \
    --reference-predictions training/out/reference/predictions-SHA256.json

# Optimize only the fp32 artifact that produced the supplied operational evidence.
python training/quantize_grc_joint.py \
    training/out/export/grc-joint-candidate-fp32 \
    --model-id grc-joint-candidate-compact \
    --perseus-dev-source training/data/grc_perseus-ud-dev.conllu \
    --papygreek-tagging-source training/data/papygreek-dev-tagging.conllu \
    --papygreek-parse-source training/data/papygreek-dev-parse.conllu \
    --reference-report training/out/qualification/grc-joint-candidate-fp32-export/development-report.json \
    --reference-predictions training/out/qualification/grc-joint-candidate-fp32-export/predictions-SHA256.json \
    --reference-operational training/out/qualification/grc-joint-candidate-fp32-export/operational-evidence.json
```

The source paths and content-addressed prediction filename are examples; use the exact private
artifacts emitted by the frozen run.

## Runtime variant awards

`runtime-variant-policy-v1.json` freezes the operational meaning of `fast`, `compact`, and
optional `balanced`; `default` is the release-selected artifact and makes no speed or size
claim. `runtime_variant_award.py` accepts only a passing `optimization` qualification and
the exact complete-CPU operational records bound to it. It checks artifact identity, manifest,
development population, provider, environment, repetition count, and every label threshold,
then writes a deterministic content-addressed award.

```bash
python training/runtime_variant_award.py \
    --label compact \
    --qualification training/out/qualification/candidate/qualification-report.json \
    --reference-operational training/out/reference/operational-evidence.json \
    --candidate-operational training/out/qualification/candidate/operational-evidence.json \
    --output training/out/qualification/candidate/compact-award.json
```

`compact` uses one deterministic size pair. `fast` and `balanced` require exactly five
same-environment records for both reference and candidate, supplied by repeating the two
operational options. The tool emits only operational summaries and hashes; development task
scores, predictions, rejected artifacts, and raw timing series stay out of the output. A report does not activate a
label by itself: a released artifact must also receive its own immutable dataset key and asset
pin, and the package registry must bind the exact qualification, award, bundle, and asset
digests. Until then, `fast`, `compact`, and `balanced` remain reserved and unavailable.

## Shared preprocessing contract

Candidate joint checkpoints use the dependency-free
`aegean.greek.neural_preprocessing` contract in both training and package inference. Its
version is saved in `labels.json` together with the canonical annotation profile
`pyaegean-canonical-v1`, NFC
normalization, pretokenized segmentation, Roberta special-token policy, and subword limit.
The same implementation performs first-subword alignment, removes a final word split by
right truncation, builds tag/dependency/edit-script supervision, and composes lookup,
edit-script, lowercase, and identity lemma paths. This prevents a training checkpoint and
its exported runtime from silently interpreting the same token sequence differently.

`export_onnx.py` requires an explicit new candidate identity. It refuses already
shipped release identities (such as `grc-joint-v3` and `grc-joint-v4`), validates the
checkpoint metadata against the saved tokenizer, and writes a schema-1 content manifest
for each exported graph variant. Reusing an output directory with stale artifact files
is refused. The shipped `grc-joint-v4` archive carries a native schema-1 manifest, while
the historical `grc-joint-v3` archive retains its exact legacy manifest and preprocessing
behavior.

## Reproducible training contract

`environment-lock.json` is a prospective training-environment **template** separate from
the captured Colab environment. It records `verification.state = "unverified-template"`,
`dependencies.scope = "direct-requirements"`, and `dependencies.complete = false`; the
validator therefore reports `ready_for_training = false` and refuses to bind a completed
run receipt to it. The nine direct versions were subsequently resolved together in the
reviewed live capture, but the reusable template remains separate from that environment-specific
validated lock and complete transitive closure.

The template's Python/Linux/libc values and CUDA 12.8 reference came from
`results/gpu-verify-2026-07-10.json`, a prior runtime/provider check for pyaegean 0.32.0
that preceded the live training-environment capture. Driver, CUDA runtime, and cuDNN are deliberately not
frozen from that result. The allocation policy is G4-class RTX PRO 6000 Blackwell preferred,
with NVIDIA A100 fallback; the completed receipt must record the exact allocated GPU,
memory, compute capability, driver, CUDA runtime and Torch build, cuDNN, and precision.
Candidate capture inspects the live G4/A100 allocation and freezes its driver, CUDA runtime,
Torch CUDA build, cuDNN, exact device names/count, per-device VRAM and compute capability,
and the selected bf16/fp16 precision; captured and validated locks require every field.

Before training, the live allocation must resolve the complete training dependency closure
and capture a normalized resolver manifest: resolver tool/version, direct roots, every
resolved distribution/version, and the manifest's file record and content digest. The
captured candidate uses `scope = "training-dependency-closure"` and `complete = true`.
Preflight compares every member of that closure but ignores unrelated Colab preinstalls;
`full-environment` remains available when whole-image identity is desired. Missing,
additional, or version-divergent closure members and absent/tampered resolver evidence fail
closed.

The transition is automated and content-addressed. `environment_definition_sha256` hashes
only the frozen Python/platform/dependencies/accelerator/backbone definition. A preflight
receipt binds that stable digest. Promotion adds the receipt digest and changes
`captured-candidate` to `validated`, then recomputes the document `lock_sha256` without
changing the definition digest; this avoids a self-hash cycle. CUDA runtime is queried from
the loaded `libcudart` API independently of the Torch CUDA build value. The GreBerta encoder
and tokenizer are already pinned to the immutable Git commit in `backbone.revision`;
training code and notebooks must pass that value as the Hugging Face `revision`, never
resolve mutable `main`. This prospective contract does not rebuild or change the
identity/evidence of already shipped artifacts (`grc-joint-v3`, `grc-joint-v4`, or
`grc-embed-v1`).

Promotion revalidates the receipt's full observation against a fresh live probe: exact
Python, platform, all nine direct roots and their resolved closure, the required clean source
commit, allowed non-null GPU allocation, and every frozen accelerator field. An `ok` flag with
missing or hand-authored observations is insufficient.

The live environment capture is complete. The reviewed normalized records in
`results/a17-environment/` contain the resolver manifest, successful preflight, validated lock,
immutable GreBerta metadata proof, deterministic fixture output and completed-run receipt, plus a
content-addressed summary. The capture used CPython 3.12.13 on one NVIDIA RTX PRO 6000 Blackwell
Server Edition, CUDA runtime and Torch CUDA 12.8, cuDNN 9.10.2, compute capability 12.0, bf16,
and a 96 GB-class allocation. The source workflow used an external venv, bootstrapped pinned pip
without relying on `ensurepip`, and resolved all nine direct roots in one operation. It downloaded
no model weights and performed no training, inference, or linguistic evaluation. The raw pip
report and full operator archive are retained privately because package metadata contains a large
set of unrelated project URLs; no credentials or credential-like values were found in review.

The standard-library-only validator performs no download, training, or model inference:

```bash
# Validate the template structure, immutable revisions, provenance, and lock digest.
# This succeeds structurally but reports ready_for_training=false.
python training/validate_reproducibility.py lock

# Normalize a complete pip --report (generated with the full intended roots/closure).
python training/validate_reproducibility.py resolver-manifest \
    --pip-report training/out/RUN/pip-report.json \
    --output training/out/RUN/resolver-manifest.json

# Verify the exact closure and capture the live platform plus approved CUDA allocation.
python training/validate_reproducibility.py capture \
    --resolver-manifest training/out/RUN/resolver-manifest.json \
    --output training/out/RUN/environment-candidate.json --repository-root .

# Compare closure, resolver evidence, frozen accelerator fields, allocation, and clean Git.
python training/validate_reproducibility.py preflight \
    --lock training/out/RUN/environment-candidate.json --repository-root . \
    --expected-commit "$CANDIDATE_SHA" \
    --output training/out/RUN/preflight.json

# Bind the successful receipt without changing the stable environment-definition digest.
python training/validate_reproducibility.py promote \
    --lock training/out/RUN/environment-candidate.json \
    --preflight training/out/RUN/preflight.json \
    --output training/out/RUN/environment-validated.json \
    --repository-root . --expected-commit "$CANDIDATE_SHA"

# After a run writes a completed receipt, verify its digest and re-hash every recorded
# lock, config, generated dataset, and output artifact.
python training/validate_reproducibility.py receipt training/out/RUN/run-receipt.json \
    --lock training/out/RUN/environment-validated.json --repository-root .

# After inspecting the raw archive, summarize only normalized records for publication.
python training/a17_colab.py reviewed-summary \
    --evidence-dir training/out/RUN --repository-root . \
    --output training/out/RUN/reviewed-evidence-summary.json
```

The exact schemas are `contracts/environment-lock.schema.json`,
`contracts/resolver-manifest.schema.json`, `contracts/preflight.schema.json`,
`contracts/run-receipt.schema.json`, `contracts/run-receipt-v2.schema.json`,
`contracts/model-selection-gate.schema.json`, `contracts/backbone-resolution.schema.json`,
and `contracts/evidence-summary.schema.json`. `reproducibility.py` supplies canonical hashing,
repository-relative file records, resolver normalization, capture/promotion, package/Git and
CUDA metadata capture, completed-receipt construction, and offline verification. A validated
lock requires a complete evidence-bound training closure or full environment. A completed
receipt must record the identical inventory, a clean repository commit, exact backbone and
corpus commits, command/config/seed, generated-data/output hashes, allocated hardware, and the
selection gate's file and canonical digest. New model-training receipts use schema 2. Schema 1
remains readable only for the already-reviewed inference-free environment fixture.

## Running

The `training/` scripts are not in the wheel, so clone the repo and run them from the
clone. Training runs on a single GPU (the scripts auto-detect bf16/fp16); datasets fetch
the AGDT and UD folds to the cache on first build. The commands below describe the historical
v2/v3 single-stage flow only (`grc-joint-v4` and `grc-embed-v1` are the shipped release
artifacts). They are not compliant with the current reproducibility and selection contracts
until an orchestrating script or notebook reads `backbone.revision` from the lock, passes it
to every `from_pretrained` call, writes a schema-2 training receipt, and applies the frozen
development gate. The test command is shown only to reproduce the historical recipe; a new
candidate must not use a locked test fold for selection.

```bash
# The candidate direct versions in the template are not yet a runnable environment lock.
git clone https://github.com/ryanpavlicek/pyaegean.git
python pyaegean/training/build_full_dataset.py --with-extras
python pyaegean/training/train_full.py --model bowphs/GreBerta
python pyaegean/training/eval_full_ud.py \
    --checkpoint pyaegean/training/out/full/model --treebank perseus --split test
```
