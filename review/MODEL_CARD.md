# Model cards: `grc-joint-v4`, `grc-embed-v1`, and `grc-restore-v1`

## Summary

pyaegean ships four optional Ancient Greek neural models (three ONNX bundles fetched from
GitHub Releases and one Apache-2.0 GGUF model hosted on Hugging Face), all downloaded to
the user's cache on demand and excluded from the Apache-2.0 Python wheel:

- **`grc-joint-v4`** (dataset `grc-joint`): a domain-adapted GreBerta-512 encoder with
  multi-schema conditioning serving 18 output heads: UPOS, 9-position AGDT XPOS, Universal
  Dependencies features, five PROIEL-schema auxiliary morphological feature heads
  (`Definite`, `PronType`, `Polarity`, `Reflex`, `Poss`), dependency parsing, and
  preverb-aware lemmatization. Quantized weight-only (int8 `MatMulNBits` for matrix
  weights, fp16 elsewhere, fp32 activations).
- **`grc-embed-v1`** (dataset `grc-embed`): a GreBerta-512 768-dimensional Matryoshka
  bi-encoder (`128/256/384/768`, 256d default sidecar index) for dense semantic search,
  hybrid Reciprocal Rank Fusion (RRF) search, and intertextual parallel discovery.
  Quantized weight-only (int8 `MatMulNBits` + int8 word embeddings + fp16 non-MatMul
  weights, fp32 activations).
- **`grc-restore-v1`** (dataset `grc-restore`, `EXPLORATORY`): a two-graph GreBerta-512 +
  character-boundary encoder paired with a 4-layer exact-length countdown character decoder
  for exploratory epigraphic and papyrological lacuna restoration (1 to 20 NFC characters).
  Quantized weight-only (int8 `MatMulNBits` + int8 BPE embeddings, pure fp32 activations).
- **`pyaegean-grc-gemma4-12b` `v3`** (Hugging Face `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`,
  Apache-2.0, `EXPLORATORY`): a 9-domain Ancient Greek-to-English local translator fine-tuned
  from `google/gemma-4-12B-it` with 8,192 added polytonic Greek BPE tokens, parse-grounded
  prompting, Clear Modern and Traditional styles, and Study Notes, published in four
  SHA-256-pinned GGUF quantizations (`Q4_K_M` to `Q8_0`).

For the joint pipeline, the stable runtime label `default` resolves to `grc-joint-v4`.
`fast`, `compact`, and `balanced` are reserved and unavailable unless a future artifact
earns them under the checked-in measurement policy. The canonical identity and hashes for
the joint runtime variants are in
[`neural-runtime-variants.json`](../src/aegean/data/bundled/greek/neural-runtime-variants.json).

## `grc-joint-v4` (joint Greek NLP pipeline)

### Intended use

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

### Architecture and output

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

### Training and evaluation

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

### Quantization and artifact identity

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
intentionally does not download or execute the models.

### Limitations and risks

- Results are strongest on in-family literary prose and weaker in some out-of-domain
  registers (tragedy, Byzantine book epigrams, unregularized diplomatic orthography)
  and treebanks.
- XPOS, UFeats, and dependency labels can diverge due to annotation-tradition
  differences as well as model predictions (pass `schema="koine_proiel"` when
  evaluating against PROIEL conventions).
- Calibration is empirical and scoped. It is not a universal probability of scholarly
  correctness.
- Model output can inherit errors and representational limits from its annotated data.
- Tokenization and source normalization remain separate decisions from the model heads.

## `grc-embed-v1` (dense semantic and intertextual encoder)

### Intended use and architecture

`grc-embed-v1` (`greek.use_embedder()`, dataset `grc-embed`) is a torch-free ONNX
GreBerta-512 bi-encoder using mean pooling and L2 normalization. It produces
768-dimensional embeddings with Matryoshka truncation at `128`, `256` (the default
sidecar index dimension), `384`, and `768` (context window up to 512 tokens;
locked-test evaluation ran at `max_length=256`).

It supports cross-lingual Greek-English retrieval, thematic passage search
(`aegean.search.search_text(..., mode="semantic" | "hybrid")`), intertextual
parallel discovery (`greek.find_parallels()`), and the Intertextual Parallels drawer
in `aegean browse`.

### Training, quantization, and artifact identity

`grc-embed-v1` was trained contrastively using Multiple Negatives Ranking (MNR) with
hard negatives and Matryoshka loss over 121,078 work-disjoint open-licensed pairs
(Public Domain, CC0, CC BY, CC BY-SA; zero NC data), with 7,843 development pairs and
6,531 locked test pairs (6,483-passage gallery) verified for zero split overlap and
exact/folded text-and-reference isolation. See the [data card](DATA_CARD.md) for pair
provenance and split controls.

The release archive is approximately 115 MB (`tar.gz`, 110.1 MiB; 128 MB / 121.7 MiB
uncompressed int8 `model.onnx`), quantized with weight-only int8 `MatMulNBits` (block
128, symmetric), int8 word embeddings, fp16 non-MatMul weights, and fp32 activations.
Quantization and runtime parity checks pass at `0.9996` mean cosine vs. fp32 PyTorch
(`98.5%` top-10 overlap, `n=400`), `1.0000` CPU batch-1 vs. batch-8 (`n=64`), and
`1.0000` CPU vs. CUDA (`n=128`), with 0.0003 dev MRR@10 drift. Complete locked-test
metrics, Matryoshka rows, per-source breakdowns, and artifact SHA-256 digests are
recorded in
[`grc-embed-v1-locked-test-qualification-2026-12-03.json`](../training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json),
[`docs/benchmarks.md`](../docs/benchmarks.md), and
[`published-claims.json`](../training/results/published-claims.json).

### Limitations and epistemic boundary

- Dense retrieval outperforms diacritic-folded lexical search on cross-lingual queries,
  thematic discourse continuity, and lexicon definitions, but trails lexical search on
  verbatim Greek quotations, orthographic variants, and rare-n-gram echoes where exact
  shared forms are a direct signal. Use `mode="hybrid"` (Reciprocal Rank Fusion over
  dense cosine and SQLite FTS5) for Greek-to-Greek queries.
- Candidate parallels returned by `semantic_search()` or `find_parallels()` provide
  discovery leads for scholarly inspection and cannot establish literary dependence,
  quotation, or chronological direction.
- Embeddings encode surface/contextual text similarity and do not replace critical
  apparatus, lexicography, or syntactic analysis.

The maintained, fuller register for all shipped models is the wiki's
[Limitations](https://github.com/ryanpavlicek/pyaegean/wiki/Limitations) page.

## `grc-restore-v1` (exploratory epigraphic and papyrological lacuna restorer)

### Intended use and architecture

`grc-restore-v1` (`greek.use_restorer()`, dataset `grc-restore`, `[neural]` extra) is a
torch-free two-graph ONNX encoder-decoder combining a GreBerta-512 context encoder and a
3-layer 97-character local boundary encoder (48 characters per side with direct
boundary-edge conditioning) with a 4-layer autoregressive exact-length countdown
character decoder (`296`-token canonical NFC Greek character vocabulary, `284` output
tokens). Constrained beam search guarantees 100% exact character-length compliance across
1 to 20 NFC characters for four domain settings (`unknown`, `papyrus`, `epigraphy`, and
`diplomatic_upper`).

It powers `greek.restore_leiden()`, `greek.restore_lacuna()`, `aegean greek restore`, and
the Restore Lacuna drawer in `aegean browse`.

### Training, quantization, and artifact identity

`grc-restore-v1` was trained on 148,252 strictly attested `certain`-only spans across
51,116 document groups from five open-licensed corpora (I.Sicily, IOSPE, IAph2007, EDH,
and DDbDP documentary papyri; zero NonCommercial sources and zero editorially restored
targets), with 5,526 development spans (1,856 groups) and 5,725 locked test spans (1,908
groups, plus a 1,000-span diplomatic uppercase view) verified document- and
Trismegistos-ID-disjoint with sentence-hash and 8-gram decontamination against all
evaluation folds. See the [data card](DATA_CARD.md) for provenance and leakage controls.

The release archive is approximately 134 MB (`tar.gz`, 128.1 MiB; 140.8 MiB uncompressed
across `encoder.onnx` 131.9 MiB and `decoder.onnx` 8.9 MiB), quantized with weight-only
8-bit `MatMulNBits` (block 128, symmetric) plus per-row int8 BPE embeddings and pure
IEEE-754 fp32 activations. Runtime parity checks pass at `100.00%` top-1 (`200/200`) and
`100.00%` top-5 (`1,000/1,000`) CPU vs. CUDA EP agreement (`0.0000` pp CER drift) and
`96.0%` top-1 / `96.3%` top-5 overlap vs. fp32 PyTorch (`0.33` pp polytonic / `0.26` pp
folded CER drift, `100.0%` exact length compliance). Complete locked-test metrics,
epigraphy/papyrus/diplomatic breakdowns, lexical baseline comparisons, and SHA-256
digests are recorded in
[`grc-restore-v1-locked-test-qualification-2026-12-04.json`](../training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json),
[`docs/benchmarks.md`](../docs/benchmarks.md), and
[`published-claims.json`](../training/results/published-claims.json).

### Limitations and epistemic boundary

- **Mandatory exploratory register:** every `RestorationResult` and
  `RestorationCandidate` carries `exploratory=True` and `EXPLORATORY_RESTORATION_NOTE`.
  Neural proposals are probabilistic hypotheses conditioned on surrounding context and an
  exact character count, never verified epigraphic or papyrological readings.
- **Exact length required:** requests require a target count of 1 to 20 NFC characters;
  uncertain physical break widths require exploring multiple lengths and consulting
  squeeze/photograph letter traces and stoichedon layouts.
- **Formulaic vs. non-formulaic accuracy:** character error rates are lowest on formulaic
  dating, legal, and administrative clauses and substantially higher on unique proper
  names, local offices, and longer breaks. Verify every proposal against attested
  parallels and prosopography before citing.

## `pyaegean-grc-gemma4-12b` (exploratory local Ancient Greek translator)

### Intended use and architecture

`pyaegean-grc-gemma4-12b` (`aegean.translate.translate_local()`, `aegean ai translate-local`,
Hugging Face `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`) is an exploratory local Ancient
Greek-to-English translation model fine-tuned from `google/gemma-4-12B-it` with an extended
270,336-token polytonic Greek BPE vocabulary (+8,192 Greek tokens, tied embeddings, 4/4 top-1
merge logit parity). Release `v3` (default in `v0.87.0`) spans nine Greek domains (documentary
papyri and inscriptions, epic verse, drama, history prose, philosophy and oratory, medical and
scientific technical prose, patristics, Septuagint Koine, and New Testament Koine), supports
Clear Modern English (`style="modern"`) and Traditional / Literary English
(`style="traditional"`), and pairs with offline `grc-joint-v4` morphosyntactic scaffolds,
six local lexica (Dodson, Abbott-Smith, Cunliffe, Autenrieth, Middle Liddell, LSJ), epic syntax
and discourse hints, opt-in `grc-embed-v1` translation memory, and plain-English Study Notes. It
runs locally through Ollama, LM Studio, or `llama-server` over Python's standard library HTTP
client, or in process via optional `pyaegean[local-mt]` (`llama-cpp-python`).

### Quantization, evaluation, and artifact identity

Four SHA-256-pinned `v3` GGUF quantizations are published (`Q4_K_M` 6.90 GiB, `Q5_K_M` 7.98 GiB
recommended default, `Q6_K` 9.14 GiB, `Q8_0` 11.83 GiB; historical `v2` and `v1` files remain
preserved on the same repository for prior releases). On the frozen balanced 360-passage
work-disjoint locked-test slice (40 passages x 9 registers across 60 unseen works, greedy decoding
with `enable_thinking=false`), `v3 Q5_K_M` scores `47.69` grounded chrF++ (`+5.41` vs. stock
`google/gemma-4-12B-it` `Q4_K_M` `42.28`), `20.68` grounded BLEU (`+6.81` vs. stock `13.87`),
`45.90` / `14.49` on unseen `epic_verse` (`+0.64` / `+0.86` vs. `v2`), `68.99` / `53.30` on
unseen `koine_nt` (`+3.66` / `+4.68` vs. `v2`), `93.4%` weighted philological probe fidelity
(`96.7%` on `Q8_0`), `27/27` valid structured unseen Study Notes with zero raw UD-tag leaks,
zero empty outputs across all three quantization tiers, zero template leaks, and `29/35`
(`82.9%`) on `Q8_0` (`27/35` on `Q4_K_M`, `25/35` on `Q5_K_M`) on the 35-case philological trap
suite with zero numeral errors and zero entity swaps. Complete locked-test metrics, nine-register
breakdowns, `v3` vs. `v2` trade-offs, and artifact SHA-256 digests are recorded in
[`grc-local-mt-v3-locked-test-qualification-2026-12-29.json`](../training/results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json)
(with historical `v2` and `v1` preserved in
[`grc-local-mt-v2-locked-test-qualification-2026-12-17.json`](../training/results/grc-local-mt-v2-locked-test-qualification-2026-12-17.json)
and
[`grc-local-mt-v1-locked-test-qualification-2026-12-10.json`](../training/results/grc-local-mt-v1-locked-test-qualification-2026-12-10.json)),
[`docs/benchmarks.md`](../docs/benchmarks.md), and
[`published-claims.json`](../training/results/published-claims.json).

### Limitations and epistemic boundary

- **Mandatory exploratory register:** every output carries `exploratory=True` and is a
  drafting aid for reading and comparison, never an authoritative translation or citable
  scholarly edition.
- **Verify translations and Study Notes against primary texts:** check morphology, syntax,
  grammatical construction labels (which can occasionally over-call constructions such as
  genitive absolutes in free-form notes), particles, proper names, and technical terminology
  against critical editions and lexica.

## License and citation

The three ONNX model bundles (`grc-joint-v4`, `grc-embed-v1`, and `grc-restore-v1`) are
distributed under CC BY-SA 4.0 because their training data carries ShareAlike terms.
`pyaegean-grc-gemma4-12b` is distributed under Apache-2.0 (matching its `google/gemma-4-12B-it`
base model). The package code is Apache-2.0. Artifact citation and upstream attributions
travel in each fetched bundle manifest and package notices; consult [`NOTICE`](../NOTICE)
and [`training/README.md`](../training/README.md) before redistribution.

## Review status

The component datasets and methods rest on outside scholarship, but pyaegean's models,
integration, and reported conclusions have not undergone formal external scholarly
peer review or an external software audit. Independent reproduction and critical
findings are invited through the [review kit](README.md).
