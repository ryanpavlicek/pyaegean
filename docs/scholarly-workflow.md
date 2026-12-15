# A scholarly workflow

The source edition, analyzer predictions, and a scholar's decisions answer different questions. Keep
their provenance available throughout the workflow.

## Preserve the reading before analyzing it

```python
from aegean import io

corpus = io.from_text("ὁ παῖς ἀκούει. Latin 123\n", doc_id="example")
document = corpus.documents[0]
assert document.source_text == "ὁ παῖς ἀκούει. Latin 123\n"
document.validate_source_alignment()
print([token.text for token in document.words])
```

The default import retains decoded text and character offsets. Non-Greek words,
numerals, and punctuation remain accessible as tokens but do not enter Greek word
counts. `token_view="words"` retains word tokens only, without source alignment or
nonword tokens. File decoding can remove a BOM; decoded-text reconstruction is not a
promise of original file bytes. Archive the source file and its checksum separately.

Perseus `source_text` is the selected TEI reading, with its documented whitespace
normalization and apparatus selection, rather than raw XML. Structured speaker
labels retain their role and speech context. EpiDoc imports preserve supported
typed editorial forms and numeric carrier `@value`; semantic XML export does not
preserve arbitrary XML layout or every attribute. JSON and SQLite preserve the
complete supported corpus state. Record edition, passage, license, source hash,
and `corpus.cite()` alongside the archive.

## Choose analysis explicitly

```python
from aegean import greek

pipeline = greek.GreekPipeline.neural()  # requires [neural]; fetches the pinned model
records = pipeline.analyze("ὁ παῖς ἀκούει.")
print(pipeline.config.to_dict())
```

The no-extra baseline provides lightweight rule and lookup analysis. Neural
outputs are still model predictions even when a dependency tree is well-formed,
so keep the pipeline configuration and analysis receipts alongside exported
results. Choose a long-input policy explicitly and check token coverage on long
passages.
Two opt-in neural refinements are bundled without changing the default `grc-joint-v4`
weights: `greek.use_oov_lemma_reranker(config="weighted")` recovers unfamiliar, poetic,
and documentary spellings using the model's top-10 edit candidates plus train-only
indices, and `greek.use_calibration_registry()` enables domain-scoped probability
calibration across literary prose (`literary`) and documentary papyri
(`documentary_native`). Calibrated probabilities are estimated error rates for
prioritizing review, and regularized versus diplomatic papyrus spellings can
produce different parses. For large SQLite corpora,
`aegean.db.annotate_sqlite_job()` (`aegean db annotate`) checkpoints progress one
document at a time so long runs can pause and resume without losing work.

## Query syntax, constructions, diagrams, and handouts

Once passages are parsed, downstream philological helpers distinguish
deterministic rule output from exploratory inference:

- **Morpho-syntactic search and valency:** `greek.search_syntax()` (accelerated by
  `aegean.db.build_syntactic_index()` on SQLite corpora) matches structural dependency
  queries and nine named `@...` patterns, while `greek.profile_valency()` and
  `greek.compare_valency()` profile verb complementation frames across corpora or
  registers.
- **Grammatical constructions and sense narrowing:** `greek.recognize_constructions()`
  identifies 23 canonical Smyth/BDF constructions deterministically from a dependency
  parse, and `greek.narrow_lexicon_senses()` highlights LSJ or Abbott-Smith senses
  matching a verb's local valency frame as candidate readings.
- **Diagrams and exploratory discourse:** `greek.diagram_sentence()` renders
  zero-dependency SVG dependency arc and clause-indentation diagrams (`light`, `dark`,
  and `print` themes), while `greek.track_discourse()` proposes cross-sentence pro-drop
  subjects, pronoun anaphora links, and entity chains explicitly labeled
  `exploratory=True`.
- **Scholarly exports and interactive workspace:** `aegean.io.export_scholarly_handout()`
  (`export_latex`, `export_markdown`, `export_docx`, `export_bibtex`; CLI:
  `aegean greek handout`) writes interlinear or commentary drafts with zero
  third-party dependencies. For interactive reading and inline proofing,
  `aegean browse` (`aegean.browser`) brings uncertainty highlighting, SVG diagrams,
  construction chips, frame-narrowed senses, and transactional SQLite or `aegean.bundle`
  persistence into a local browser workspace.

## Search semantically and inspect intertextual parallels

With the `[neural]` extra, `greek.use_embedder()` activates the opt-in `grc-embed-v1`
Matryoshka bi-encoder for dense semantic retrieval (`aegean.search.search_text(...,
mode="semantic" | "hybrid")`) and cross-passage parallel discovery
(`greek.find_parallels()`, also available in the `aegean browse` Intertextual Parallels
drawer). For Greek-to-Greek queries, `mode="hybrid"` (Reciprocal Rank Fusion over
dense cosine and SQLite FTS5) surfaces both conceptual parallels and verbatim
quotations. Returned parallels are discovery leads to inspect against the editions.

For damaged inscriptions and documentary papyri with known or bounded lacuna lengths
(1 to 20 NFC characters), `greek.use_restorer()` / `greek.restore_leiden()` (also surfaced in
the `aegean browse` Restore Lacuna drawer) proposes ranked, exact-length Greek hypotheses
with `grc-restore-v1`. Every restoration carries `exploratory=True`: verify
candidates against attested parallels, prosopography, letter traces, and
stoichedon spacing before using them as editorial supplements.

## Review the evidence needed for the claim

Search, vocabulary exploration, provisional translation, and exploratory statistics
can proceed without a review gate. Before relying on an individual reading, review
the relevant lemma, POS, morphology, or dependency against its context and edition.
For aggregate research, audit a sample of ordinary outputs as well as flagged ones,
and measure precision/recall against independently annotated material.

The [review workflow](review.md) supports per-field acceptance, correction,
deferral, and rejection. Accepting an unchanged lemma is a real recorded decision;
it does not certify syntax or lexical sense. Reanalysis marks replaced decisions
stale. New CSV snapshots bind the available analysis identity and generation as
well as the source and predictions; regenerate them after replacing an analysis.
Use `layout="editable"` (`--layout editable`) for a compact spreadsheet that puts
your decision columns first and keeps full provenance in a `.companion.json`
sidecar. When you annotate with calibrated confidence
(`annotate_corpus(..., with_confidence=True, confidence_domain="literary")`),
`priority="calibrated_risk", budget=N` orders the spreadsheet so you inspect the
most uncertain predictions first within a fixed editorial budget. Field-specific
queues and seeded samples of unflagged results let a review focus on the claim
being investigated. Dependency decisions require complete sentence context and
validate the edited tree before applying it.

## State the population being counted

```python
surface = corpus.word_frequencies(view="surface")
normalized = corpus.word_frequencies(view="normalized")
secure_lemmas = corpus.word_frequencies(view="lemma", statuses=["certain"])
print(secure_lemmas.metadata, secure_lemmas.cite())
```

Lemma counts use existing annotations and exclude missing lemmas. Normalization
preserves accents and breathings; surface spelling remains accessible. Token and
document frequency have different denominators. Compare results with and without
restored or unclear readings when those choices affect the argument. See
[research semantics](research-semantics.md) for exact rules and account arithmetic.
An arithmetically exact total does not validate a damaged reading or a metrological
interpretation. Find-site and period labels pass through from source editions
verbatim and need archaeological verification before comparative claims.

## Compare translations with visible evidence

```python
from aegean import ai, translate

client = ai.get_client("openrouter", model="your/vendor-model-id")
result = translate.translate(
    document.source_text,
    greek_pipeline=pipeline,
    mode="morphology",
    grounding_failure="strict",
    client=client,
)
print(result.labeled())
print(result.trace())
```

Configure `OPENROUTER_API_KEY` securely. `ai.annotation_evidence(document.tokens)`
can provide existing field-level decisions as supplemental `grounding`; use
`source_annotated=True` only when those annotations actually come from the edition.
Prediction, source annotation, current human decision, and unclassified evidence
remain distinguishable in the prompt and trace. When active dictionaries are loaded,
`lexical_evidence="contextual"` includes bounded sense excerpts with construction cues,
and `source_context=...` passes surrounding lines separately from the passage being
translated.

For fully local, parse-grounded Ancient Greek translation with no external API
keys, `translate.translate_local()` and `translate.translate_local_stream()`
(CLI: `aegean ai translate-local`) connect to `pyaegean-grc-gemma4-12b` over
stdlib HTTP (Ollama, LM Studio, or `llama-server`) or in-process via
`pyaegean[local-mt]`. Long passages split automatically along sentence boundaries
(`chunk_chars=900`), streaming yields tokens incrementally, and
`translation_memory=True` injects similar cached parallel passages retrieved
offline via `grc-embed-v1` and cached English translation bundles. Every local
draft returns an `ExploratoryResult` with its provenance and grounding trace.

Compare `mode="none"`, baseline morphology, neural morphology, and `verify=True`
with the same model and passage. Verification asks the same provider to inspect
its draft using the evidence; it is not independent scholarly review. Pass
`check_policy="clauses"` (`--check-policy clauses`) to check grammatical roles,
negations, qualifications, and omissions clause by clause against the Greek. Checking
stays optional. With `verify=True`, `result.draft` retains the original reading,
notes and provenance. Structured `result.data` separates uncertainty from reported
changes and their reasons; neither is a human acceptance decision. Use
`style="annotated"` to display the notes, or `style="concise"` for a short reading
with the details retained in JSON and `trace()`. A malformed provider response is
marked unstructured and kept verbatim; unavailable notes are not treated as an
empty list of concerns. For structured multi-register experiments,
`translate.evaluate_translation_fidelity()` compares configurations across fidelity
test cases, logs exact check-level corrections and regressions relative to a baseline,
and attaches a deterministic SHA-256 report receipt. See [the translation guide](api/translate.md).

Keep complete
outputs, prompts, model identifiers, grounding, failures, latency, and cost. Blind
the condition labels for raters and assess meaning, syntax, lexical sense, omitted
or invented content, treatment of uncertainty, and readability separately. Use
more than one qualified reader and adjudicate disagreements. Familiar literary
passages can measure memorization as well as translation; include independently
selected material and constructed minimal pairs, labeled as such.

Treat textual variants as distinct readings unless the edition supports a
relationship between them. The prompt asks the model to avoid inventing a
revision history, author identity or bibliographic attribution. This instruction
does not verify its claims: check supporting evidence before citing them.

Operational tests establish preservation, routing, arithmetic, and interface
behavior. They cannot establish translation accuracy or replace independent gold
for dialect, period, meter, accentuation, phonology, or textual criticism.
