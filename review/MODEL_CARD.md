# Model card: `grc-joint-v4`

## Summary

`grc-joint-v4` is the currently shipped optional Ancient Greek neural artifact. A
single domain-adapted GreBerta-512 encoder with multi-schema conditioning serves
18 output heads: UPOS, 9-position AGDT XPOS, Universal Dependencies features,
five PROIEL-schema auxiliary morphological feature heads (`Definite`, `PronType`,
`Polarity`, `Reflex`, `Poss`), dependency parsing, and preverb-aware
lemmatization. The inference bundle uses weight-only int8 MatMulNBits for matrix
weights, fp16 elsewhere, and fp32 activations. It is fetched to the user's cache
and is not included in the Python wheel.

The stable runtime label `default` resolves to this exact artifact. `fast`, `compact`,
and `balanced` are reserved and unavailable unless a future artifact earns them under
the checked-in measurement policy. The canonical identity and hashes are in
[`neural-runtime-variants.json`](../src/aegean/data/bundled/greek/neural-runtime-variants.json).

## Intended use

- Contextual analysis of tokenized Ancient Greek: part of speech, morphology,
  dictionary headword, and dependency structure across literary, Koine/Biblical,
  and documentary registers.
- Research assistance where users inspect predictions against the source and the
  stated domain and annotation limits.
- Reproducible evaluation through pyaegean's public package API and recorded
  benchmark protocol.

The model is not intended to establish a unique philological reading, replace an
edition or expert annotation, translate undeciphered scripts, or provide calibrated
confidence outside the scope carried by the returned confidence record.

## Architecture and output

| Component | Function |
| --- | --- |
| Domain-adapted GreBerta-512 encoder | Shared contextual word representation |
| Multi-schema conditioning | Explicit schema selection (`agdt_perseus`, `gorman`, `pedalion`, `documentary`, `koine_proiel`) |
| Joint tagging and feature heads | UPOS, 9-position AGDT XPOS, UD features, and 5 PROIEL-schema auxiliary features |
| Biaffine parser | Dependency arcs and relation labels |
| Single-root Chu-Liu/Edmonds decoder | Complete, potentially non-projective dependency tree |
| Preverb-aware edit-script lemma head plus train-only lookup | Composed dictionary headword (`PreverbStemCodec`) |

Inference is ONNX-based and does not require PyTorch. Gold-token evaluation uses
pretokenized input, sequential CPU inference, and the pinned CoNLL 2018 evaluator.
Long sentences use complete-word overlap windows (`long_input="windowed"`). Two
locked-test-qualified opt-in presets are bundled on top of the unchanged
`grc-joint-v4` weights: the weighted top-10 OOV lemma reranker
(`oov_lemma_reranker_v1.json`, via `use_oov_lemma_reranker(config="weighted")`)
and the Schema-2 calibration registry (`calibration_registry_v2.json`, via
`use_calibration_registry()`, preserving historical `grc-joint-v3` entries); both
remain off by default and record their provenance on Schema-4 receipts
(`training/results/v4-locked-test-qualification-2026-11-30.json`).
See [Methodology](../docs/methodology.md) for the full runtime and evaluation account.

## Training and evaluation

Training uses permitted AGDT, Gorman, and Pedalion material (after exclusion of
UD Perseus development and test sentences by normalized form-sequence identity
and all PROIEL/Herodotus/PapyGreek work-level overlaps), combined with continued
pretraining on open CC-licensed Greek corpora and 5-teacher probability-space
distillation over leakage-filtered open Greek silver text. Development folds
(UD Perseus dev and PapyGreek dev) control model selection, OOV reranker weight
fitting, calibration fitting, and quantization gating. Locked test folds are
report-only after the candidate is frozen. PROIEL is never a training source and
is reported separately as out-of-domain evidence. See the [data card](DATA_CARD.md)
for licenses, partitions, and additional evaluation domains.

The authoritative measured values, sample sizes, protocols, confidence intervals,
and comparison caveats are in [`docs/benchmarks.md`](../docs/benchmarks.md). The
machine-readable registry is
[`published-claims.json`](../training/results/published-claims.json). This card does
not duplicate that registry because a copied number can drift from its evidence.

## Quantization and artifact identity

Weight-only quantization (int8 `MatMulNBits` + fp16 weights, fp32 activations)
was accepted by comparing decoded predictions across all 18 output heads against
the fp32 reference (`99.92%` minimum 18-head parity on 200 Perseus dev sentences,
`100.00%` on all five `koine_proiel` feature heads, `100.00%` dynamic batch-4
parity, and `100.00%` GPU-vs-CPU parity). A full-int8-activation attempt failed
its quality gate and was rejected (`gate-report.json`). The `grc-joint-v4`
quantization sizes and parity checks are recorded in
[`v4-locked-test-qualification-2026-11-30.json`](../training/results/v4-locked-test-qualification-2026-11-30.json).

The archive is approximately 179 MB (`tar.gz`, 171.2 MiB; 190 MB uncompressed
`model.onnx`). Its content identity is not its filename: reviewers should use
the asset and bundle-manifest SHA-256 values in the runtime registry. The
[one-command review](README.md) hashes the registry and supporting evidence but
intentionally does not download or execute the model.

## Limitations and risks

- Results are strongest on in-family literary prose and weaker in some out-of-domain
  registers (tragedy, Byzantine book epigrams, unregularized diplomatic orthography)
  and treebanks.
- XPOS, UFeats, and dependency labels can differ because annotation traditions differ,
  not only because linguistic predictions differ (pass `schema="koine_proiel"` when
  evaluating against PROIEL conventions).
- Calibration is empirical and scoped. It is not a universal probability of scholarly
  correctness.
- Model output can inherit errors and representational limits from its annotated data.
- Tokenization and source normalization remain separate decisions from the model heads.

The maintained, fuller register is the wiki's
[Limitations](https://github.com/ryanpavlicek/pyaegean/wiki/Limitations) page.

## License and citation

The model bundle is CC BY-SA 4.0 because its training data carries ShareAlike terms.
The package code is Apache-2.0. Artifact citation and upstream attributions travel in
the fetched bundle manifest and package notices; consult [`NOTICE`](../NOTICE) and
[`training/README.md`](../training/README.md) before redistribution.

## Review status

The component datasets and methods rest on outside scholarship, but pyaegean's model,
integration, and reported conclusions have not undergone formal external scholarly
peer review or an external software audit. Independent reproduction and critical
findings are invited through the [review kit](README.md).
