# aegean.greek

::: aegean.greek

## Lemma review fields

`needs_review(source)` and `TokenRecord.review_recommended` flag only `identity`
and `unresolved` lemma sources. They do not apply a confidence threshold or detect
all errors. On a pipeline `TokenRecord`, `lemma_resolved` records a decision and
`lemma_verified` is derived from the `user` lemma source. A resolved lemma can
still be wrong; these fields do not certify POS, morphology, or dependencies.

Corpus review records are separate: applying an explicit lemma `accept` decision
sets the token annotation `lemma_verified=true` while retaining the prediction's
original source. A lemma correction uses the `user` source. These decisions are
retained in the corpus annotations and audit history, rather than inferred from
the pipeline record's source-only property.

`annotate_corpus()` clears prior lemma evidence and neural coverage/warnings on
each word it re-annotates, then writes fresh evidence when enabled; pass
`with_dependencies=True` to store syntactic heads and relations and
`with_confidence=True` (with optional `confidence_domain=...`) to store
calibrated confidence for risk-prioritized review queues. Custom `tag_sentence`
callbacks carry no evidence class, and `with_evidence=False` leaves these fields
absent rather than retaining old verification. Historical review records and
unrelated source annotations remain intact.

## Neural runtime variants

`neural_variants()` returns the four stable runtime labels and their exact artifact/evidence
identities; pass `available_only=True` to hide reservations. `neural_variant(label)` inspects
one record without fetching a model. `default` resolves to the current `grc-joint-v4` artifact and
makes no speed or size claim. `fast`, `compact`, and `balanced` are reserved until a qualified
successor artifact earns the corresponding operational label.

Select explicitly with `use_neural_pipeline(variant=...)` or
`GreekPipeline.neural(variant=...)`. An unavailable label fails before dependency probing,
network access, or cache mutation and never falls back. `GreekPipelineConfig` schema 2 and
`AnalysisReceipt` schema 4 bind the selected label and registry digest; non-default available
artifacts also bind their qualification and runtime-variant award digests. Different artifact variants
use different dataset keys so their cached files coexist.

## Streaming neural sentence analysis

`iter_analyze_sentences(sentences, batch_size=None)` is the bounded-memory API for
an iterable of already tokenized Greek sentences. It captures the active neural
backend, opt-in documentary state, and (when requested) confidence calibration when
called, pulls and yields one sentence at a time by default, preserves
source order and each result's `AnalysisReceipt`, and applies synchronous
backpressure. A positive `batch_size` holds at most one transactional chunk; a
failed chunk yields nothing, while earlier yielded results remain valid.

`analyze_sentences(..., length_bucket=False)` is the compatibility collector over
that engine and still returns a complete list; pass `length_bucket=True` to group
similar-length sentences inside a batch to reduce padding overhead while
preserving exact input order. `GreekPipeline.iter_analyze_sentences(...)` provides
the same iterator against an isolated instance. These APIs do not make raw-text
`pipeline()`, corpus annotation, or CoNLL-U serialization streaming. Batching is a
throughput option; the published benchmark protocol remains sequential CPU inference.

## Sentence-policy registries

The facade also exports two immutable mappings that document the supported rule
contracts:

- `POLICY_IDS` maps each named policy to its stable identity. It also contains the
  `explicit` identity used when complete source `sentence_id` runs supply boundaries.
- `POLICY_RULES` maps the five inferred policies (`default`, `prose`, `verse`,
  `inscription`, and `papyrus`) to their plain-language rule descriptions.

Use these mappings for inspection and provenance; do not modify or interpret a rule
identity as a measured confidence value.

## Opt-in OOV lemma reranking

`use_oov_lemma_reranker(config="weighted")` activates the bundled,
locked-test-qualified OOV lemma reranker (`LemmaRerankerConfig.bundled()`) on
top of the active neural pipeline without modifying the `grc-joint-v4` weights.
When a word was not seen during training, the reranker gathers the joint model's
top-10 edit-script predictions together with train-only orthographic, Koine
phonetic, and preverb-stripped candidates and scores them with frozen
dev-fitted weights. Pass `config="unique"` for the conservative unique-match
fallback, or disable it with `disable_oov_lemma_reranker()`. When inactive, the
top-10 capture imposes zero overhead.

## Typed confidence and abstention

Call `use_calibration_registry()` with no arguments to load the bundled Schema-2
logit-affine calibration registry (`CalibrationRegistry.bundled()`), covering
`literary` and `documentary_native` domains across all six tasks (`upos`, `xpos`,
`feats`, `lemma`, `head`, `relation`) and all lemma routes (for both `grc-joint-v4`
and historical `grc-joint-v3`). Pass a custom
path or `CalibrationRegistry` instance to override it, or call
`disable_calibration()` to turn calibration off.

`pipeline()`/`pipeline_tokens()` and `GreekPipeline.analyze()` accept the additive
`confidence_domain=` and `confidence_policy=` arguments when confidence is requested.
Their `TokenRecord` results carry `TokenConfidence`/`SentenceConfidence` values with task,
source-path, domain, calibration, and explicit unavailable-reason fields. `AbstentionPolicy` thresholds are
caller-supplied and hashed into each decision; no default threshold or automatic OOD claim
is provided. For the shipped canonical runtime, schema-4 `AnalysisReceipt` output records
calibration/policy hashes together with the composed output and post-processing identity.
Schemas 1 through 3 remain readable where historical hosted evidence uses them, without
fabricating runtime-label provenance.

For development data, `fit_temperature(logits, correct)` fits a top-1 temperature and
`fit_logit_affine(probs, correct)` fits monotone `(slope, intercept)` parameters for a
logit-affine `CalibrationEntry`. Both are parameter-fitting helpers only: they do not select
domains, thresholds, or release evidence.

## Annotation, domain, and output profiles

The Greek facade exposes an immutable registry for annotation conventions and
descriptive domain scope:

```python
from aegean import greek

greek.list_annotation_profiles()            # tuple[AnnotationProfile, ...]
greek.list_domain_profiles()                # tuple[DomainProfile, ...]
greek.get_annotation_profile("pyaegean-canonical-v1")
greek.get_domain_profile("...")
greek.canonical_analysis_profile()          # shipped inference/output convention
```

The typed values are `AnnotationProfile`, `DomainProfile`, `LabelMapping`,
`AmbiguityDisclosure`, `ProfileEvidence`, `PostprocessingStep`, and
`AnalysisProfile`. Each profile has a stable `profile_id`, canonical compact
`to_json()` form, and SHA-256 `sha256` identity. Registry values are read-only;
these APIs inspect declared conventions and never infer a domain or alter model
predictions.

This registry is distinct from `TextProfile`/`profile_text`, which describe
observable input characters, and from the caller-supplied confidence `domain`,
which scopes calibration evidence. The canonical profile is the supported
inference/output convention. PROIEL and Perseus/AGDT differences are documented
diagnostics rather than a general source-compatible conversion mode. The UD-PROIEL
profile records POS, feature, token-row, and dependency differences that include
non-invertible losses. Separately, `evaluate_on_proiel()`'s native-XML projection
strips `#N` homograph suffixes, omits empty tokens, and receives presentation
punctuation outside token rows; exact UD-fold scoring does not use that cleanup.
PapyGreek's `orig` convention changes the diplomatic
`FORM` surface while retaining the regularized-layer gold analyses and its
documented fallbacks.

When a composed output profile or documentary post-processing chain is attached,
receipt schema 4 binds its output/composed profile ID and SHA-256 plus the ordered
post-processing identity and runtime-variant evidence. Receipt schemas 1 through 3
remain readable for historical hosted evidence, and historical `grc-joint-v3`
receipts remain verifiable.
