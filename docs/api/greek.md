# aegean.greek

Ancient Greek text utilities, phonology, scansion, lexica, syntax, and corpus
discovery. The active Greek NLP stack pairs the zero-dependency offline baseline
(curated rules, `use_treebank()`, `use_paradigms()`, and 9 lexica) with three
opt-in torch-free ONNX neural models (`[neural]` extra): the unified
`grc-joint-v4` tagger/lemmatizer/parser (`use_neural_pipeline()`), the
`grc-embed-v1` semantic encoder (`use_embedder()`), and the exploratory
`grc-restore-v1` lacuna restorer (`use_restorer()`).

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
for diagnostic comparison only; they do not perform source-compatible conversion. The UD-PROIEL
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

## Morpho-syntactic search and verb valency profiling

`search_syntax(source, pattern, *, limit=100, offset=0, period=None, site=None, doc_id=None, use_index=True, offline=False)`
matches structural dependency patterns against a SQLite corpus database, a
canonical pre-parsed syntax corpus key (`"nt-syntax"`, `"lxx-syntax"`,
`"classical-core-syntax"`, `"apostolic-fathers-syntax"`,
`"patristic-core-syntax"`, or `"hellenistic-imperial-syntax"`, fetched on demand
into the local cache or resolved strictly offline with `offline=True`), a
CoNLL-U file, a `Corpus`, a `Document`, a `UDDocument`, or a sequence of
`UDSentence` or `SentenceAnalysis` records, returning `list[SyntacticMatch]`.

Pass a `SyntacticNode` directly or a compact query string parsed by
`parse_syntax_query(query)`. Queries support node predicates (`lemma`, `form`,
`upos`, `deprel`, `xpos`, `role`, `min_distance`, `max_distance`, and any UD
feature such as `Case=Gen` or `Voice=Mid|Pass`), alternatives (`|`), negation
(`!`), nested children (`> [...]`), negated children (`!> [...]`), parent
constraints (`< [...]`), and nine built-in named patterns prefixed with `@`
(`named_pattern(name)`, `list_named_patterns()`, `NAMED_SYNTACTIC_PATTERNS`):
`@genitive_absolute`, `@articular_infinitive`, `@accusative_infinitive`,
`@periphrastic`, `@conditional_protasis`, `@purpose_clause`,
`@indirect_statement_hoti`, `@dative_instrumental`, and `@verb_with_preposition`.

For SQLite databases, building the optional materialized index via
`build_syntactic_index()` (also exported on `aegean.db`; inspect with
`syntactic_index_status()`) accelerates candidate pre-filtering across Python
versions while keeping read-only fallback scans when no current index is present.
`PREBUILT_SYNTACTIC_CORPORA`, `syntax_db_path(name, *, offline=False, force=False)`,
and `syntax_db_status()` inspect and resolve the 6 SHA-256-pinned canonical
pre-parsed SQLite syntax databases (`nt-syntax-db`, `lxx-syntax-db`,
`classical-core-syntax-db`, `apostolic-fathers-syntax-db`,
`patristic-core-syntax-db`, `hellenistic-imperial-syntax-db`, 5.10M indexed
tokens total, installable together via `aegean library install syntax` and built
reproducibly with `scripts/build_syntax_indexes.py`).

`profile_valency(source, lemma, *, max_examples=3, label="", offline=False)`
returns a `ValencyProfile` of `ValencyFrame` counts, case/preposition/voice
distributions, and example snippets for a verb lemma.
`compare_valency(lemma, sources, *, max_examples=2, offline=False)` returns a
`ValencyComparison` contrasting complementation frames across multiple corpora
or registers. When comparing corpora parsed under different schemas
(`agdt_perseus` vs. `koine_proiel`), bare dative and genitive verbal
complements are labeled `obj` under `agdt_perseus` and `obl` under
`koine_proiel`.

## Grammatical construction recognition and lexicon sense narrowing

`recognize_constructions(sentence, *, kinds=None)` inspects a dependency-parsed
sentence (`UDSentence`, `SentenceAnalysis`, `DepTree`, or token mapping sequence)
and returns `list[ConstructionMatch]` across the 23 canonical constructions in
`CONSTRUCTION_CATALOG` (covering participles, infinitives, conditionals, purpose,
result, and indirect-statement clauses, attributive/predicative positions, and
dative functions). Each `ConstructionMatch` carries its `kind`, `label`,
`category`, `smyth_ref`, `bdf_ref`, `head_index`, `token_indices`, `span_text`,
and plain-language `explanation`.

`extract_valency_context(sentence, token_index)` builds a `TokenValencyContext`
capturing a token's grammatical voice, mood, complement cases, prepositional
phrases, infinitive/participle complements, and clause markers.
`narrow_lexicon_senses(entry, context, *, top_n=None)` scores and flags senses
of an `LSJEntry`, `LexEntry`, or browser lexicon dictionary against that frame,
returning a `NarrowedLexiconEntry` of `SenseMatch` items in original entry order
while inheriting parent-level LSJ voice headings (such as `Med.`). Sense
narrowing highlights frame-compatible candidate senses and does not certify the
author's intended meaning.

## SVG dependency and clause-indentation diagrams

`diagram_sentence(sentence, *, constructions=(), theme="light", ...)` renders a
parsed sentence with zero third-party dependencies, returning a `SentenceDiagram`
containing `dependency_svg`, `clause_svg`, `clause_text`, standalone `html`,
nested `clauses` (`ClauseNode`), `token_count`, and `has_dependencies`.

Individual renderers are exported directly: `render_dependency_svg()`,
`render_clause_diagram_svg()`, `render_clause_diagram_text()`,
`render_sentence_html()`, and `build_clause_tree()`. Options support `"light"`,
`"dark"`, and `"print"` themes, lemma/morphology/gloss rows, construction
overlays, and `highlight_uncertainty_below` to call out tokens whose calibrated
confidence falls beneath a caller-chosen threshold.

## Exploratory cross-sentence discourse tracking

`track_discourse(passage, *, max_sentence_distance=5)` analyzes a sequence of
parsed sentences (or a `UDDocument`, `Corpus`, or `Document`) and returns a
`DiscourseAnalysis` containing `mentions` (`EntityMention`),
`pro_drop_subjects` (`ProDropSubject`), `anaphora_links` (`AnaphoraLink`), and
`entity_chains` (`EntityChain`), together with `exploratory=True` and an
explicit provenance note. `render_discourse_report(analysis)` formats a readable
text report.

Pro-drop subject recovery, pronoun anaphora linking, and Centering-salience
entity chains are exploratory rule-based hypotheses derived from morphological
agreement and syntactic roles.

## Dense semantic embeddings and intertextual parallels

The opt-in `grc-embed-v1` model (dataset `grc-embed`, `[neural]` extra, ~115 MB `tar.gz` /
110.1 MiB; 128 MB uncompressed int8 ONNX) is a torch-free GreBerta-512 Matryoshka
bi-encoder producing L2-normalized embeddings at dimensions `128`, `256` (default sidecar
index dimension), `384`, and `768`.

- **Lifecycle and inspection:** `use_embedder(*, path=None, offline=False, force=False,
  providers=None, verify_sha256=True)` fetches and activates a `GreekEmbedder` instance;
  `get_embedder(offline=False, auto_load=True)` returns the active embedder;
  `disable_embedder()` clears it; and `embed_backend_info()` reports active model
  metadata, ONNX SHA-256, and runtime provider without triggering a download.
- **Encoding and similarity:** `embed_text(text, *, dim=768, ...)` and
  `embed_texts(texts, *, dim=768, batch_size=32, ...)` return L2-normalized vectors
  (truncated to the requested Matryoshka dimension), and
  `semantic_similarity(text_a, text_b, *, dim=768, ...)` computes cosine similarity.
- **Sidecar vector indexes:** `build_semantic_index(target, *, dim=256, ...)` builds a
  content-stamped 256d Matryoshka sidecar index for a registered corpus or local file;
  `semantic_index_status(target, *, dim=256, ...)` returns a `SemanticIndexStatus` record
  (`ready`, `rows`, `dim`, `model_id`, `onnx_sha256`, `bytes`, `stale`);
  `semantic_index_path()` resolves the sidecar location; and `clear_semantic_cache()`
  reclaims cached vector sidecars.
- **Semantic search, hybrid RRF, and parallels:** `semantic_search(query, target="nt", *,
  limit=25, dim=256, ...)` returns `list[SemanticHit]`. `fuse_rrf(lexical_hits,
  semantic_hits, *, limit=25, rrf_k=60, ...)` combines SQLite FTS5 lexical hits with
  dense semantic hits via Reciprocal Rank Fusion (also exposed through
  `aegean.search.search_text(..., mode="hybrid")`), which is recommended for
  Greek-to-Greek queries because dense retrieval alone trails lexical matching on
  verbatim quotations and rare n-grams. `find_parallels(passage, target="nt", *,
  top_k=10, dim=256, min_similarity=0.25, ...)` returns `list[ParallelHit]` enriched with
  shared Greek stems and character spans computed by `highlight_greek_overlap(query_text,
  target_text)`. Retrieved parallels are discovery leads to inspect against the editions.

## Exploratory epigraphic and papyrological lacuna restoration

The opt-in `grc-restore-v1` model (dataset `grc-restore`, `[neural]` extra, ~134 MB
`tar.gz` / 128.1 MiB; 140.8 MiB uncompressed two-graph int8-weight ONNX encoder +
autoregressive countdown decoder) proposes ranked, exact-length (1 to 20 NFC characters)
Ancient Greek character restorations for damaged inscriptions and documentary papyri.

- **Lifecycle and inspection:** `use_restorer(*, path=None, offline=False, force=False,
  providers=None, verify_sha256=True)` fetches and activates a `GreekRestorer` instance;
  `get_restorer(offline=False, auto_load=True)` returns the active restorer;
  `disable_restorer()` clears it; and `restore_backend_info()` reports active model
  metadata, ONNX SHA-256 digests, and runtime provider without triggering a download.
- **Restoration entry points:** `restore_leiden(masked_text, *, domain="unknown",
  beam_size=5, top_k=5, temperature=None, ...)` parses a single Leiden-bracketed lacuna
  (`[....]`, `[N]`, or `[..N..]`) via `parse_leiden_lacuna()` and returns a
  `RestorationResult`; `restore_lacuna(left_context, right_context, lacuna_length, *,
  domain="unknown", beam_size=5, top_k=5, temperature=None, ...)` takes explicit
  left/right context and an exact character length (`1..20`) with `domain` in
  `("unknown", "papyrus", "epigraphy", "diplomatic_upper")`.
- **Epigraphic normalization helpers:** `fold_greek_epigraphic(text)` folds Ancient Greek
  text to uppercase, diacritic-stripped, sigma-unified stone form (`Σ`), and
  `make_diplomatic_uppercase(text)` applies that folding while preserving `[…]` context
  gaps for `domain="diplomatic_upper"`.
- **Mandatory exploratory provenance:** every `RestorationResult` and
  `RestorationCandidate` carries `exploratory=True` and `exploratory_note`
  (`EXPLORATORY_RESTORATION_NOTE`) to mark neural proposals as ranked hypotheses
  conditioned on surrounding context and an exact character count.

## Real-time Latin-to-Greek transliteration and predictive suggestions

`aegean.greek.transliterate` (re-exported on `aegean.greek`) converts phonetic
Latin (`logos`, `agape`, `anthropos`, `menis`) and TLG/Perseus Beta Code
(`mh=nin`, `qeo/s`, `*a)qh/nh`) into Unicode Greek (NFC) and provides
sub-millisecond offline prefix completion using the Python standard library.

- **`latin_to_greek(text, *, mode="auto")`:** transliterates phonetic Latin or
  Beta Code to NFC Greek (`mode` accepts `"auto"`, `"phonetic"`, or
  `"betacode"`), preserving existing Greek letters and Leiden editorial brackets
  (`[...]`, `<...>`).
- **`suggest_greek(query, *, limit=8, include_installed=True, cache_root=None)`:**
  returns ranked `list[GreekSuggestion]` candidates (`greek`, `lemma`, `gloss`,
  `skeleton`, `source`, `exact`, `score`) via binary-search prefix matching over
  a lazily cached phonetic-skeleton index. The index merges the bundled Dodson
  lexicon and `lemmata.json` with any locally cached hosted lexica (LSJ, Middle
  Liddell, Cunliffe, Autenrieth, Bétant, Mather & Hewitt, Thayer, Abbott-Smith,
  and AGDT) without triggering network downloads.
- **`resolve_greek_query(query, *, include_installed=True, cache_root=None)`:**
  resolves an ASCII Latin or Beta Code search query into `(greek_text, changed)`
  using exact lexicon matches first and phonetic transliteration as fallback.
  Lexicon lookups (`aegean.greek.lexicons`, `koine`), biblical concordances
  (`bible.search_bible`), syntactic queries (`lemma=` and `form=`), and Greek
  corpus search (`aegean.search.search_text`) apply this automatically while
  leaving Aegean syllabic corpora unchanged.
- **`greek_phonetic_skeleton(text)`:** computes a vowel-length-agnostic ASCII
  phonetic key (folding `ε`/`η` to `e`, `ο`/`ω` to `o`, accents, and sigma
  variants) for consistent prefix lookup across Greek and Latin inputs.
- **`clear_transliteration_cache()`:** clears the cached suggestion index so
  newly installed local lexica are picked up in the same process.

## Greek collection discovery, title lookup, and passage slicing

The eight categorized Greek library collections (3,844 works across 1,414
authors, 64.35M tokens) ship with an offline bundled index enriched with English
and Greek titles and authors for 1,255 TLG-linked works:

- **`collections()`** returns metadata and install status for all eight
  collections (`chrysostom`, `church-fathers-early`, `church-fathers-late`,
  `classical-greek`, `hellenistic-greek`, `imperial-greek`,
  `late-antique-greek`, `byzantine-lit`).
- **`collection_works(collection_id=None, *, author=None, query=None, limit=0)`**
  searches offline across `work_id`, `tlg`, Latin OGC titles/authors (`Ilias`,
  `Respublica`), English titles/authors (`"Iliad"`, `"Republic"`,
  `"Nicomachean Ethics"`, `"Homer"`), and Greek titles (`"Ἰλιάς"`,
  `"Πολιτεία"`).
- **`resolve_collection_work(spec, *, collection_id=None)`** resolves an
  `ogc...` ID, a TLG ID (`"tlg0012.tlg001"`), an English title (`"Iliad"`,
  `"Republic"`, `"Nicomachean Ethics"`), a Greek title (`"Ἰλιάς"`), a Latin
  title, or a `"collection:title"` specifier to one catalogued work (using an
  `O(1)` index for exact IDs and titles).
- **`load_collection_work(work_spec, *, collection_id=None, ref=None, offline=False, force=False)`**
  and **`load_collection(collection_id, *, work=None, author=None, ref=None, offline=False, force=False)`**
  load a single work or slice canonical passages via `ref=` (accepting a book
  prefix such as `"1"`, a single locus such as `"1.1"`, or a range such as
  `"1.1-5"` or `"1.1-50"` with dot or colon separators). For example,
  `greek.load_collection_work("Iliad", ref="1.1-5")` returns lines 1 to 5 of
  Book 1 directly from `classical-greek-corpus`. In the local visual browser
  (`aegean browse` and `aegean.browser.document_payload`), Quick Jump also
  parses inline title-and-ref strings such as `"Iliad 1.1-5"`.


