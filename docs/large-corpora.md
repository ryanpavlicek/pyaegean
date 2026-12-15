# Large corpora — memory model and streaming boundaries

A short design note on how pyaegean handles corpus size today, what's already
memory-friendly, which neural sentence path streams, and which whole-document
operations still collect their results.

## Today: in-memory documents

`Corpus` holds its `Document`s in a list, and each `Document` holds its `Token`s.
This is the right trade-off for everything the package currently ships and
fetches:

| Corpus | Documents | Order of magnitude |
| --- | --- | --- |
| Linear A (bundled) | 1,721 | tens of thousands of tokens |
| DAMOS Linear B (`load("damos")`) | 5,932 | tens of thousands of tokens |
| SigLA Linear A (`load("sigla")`) | 802 | sign-level |
| A single Greek work (`greek.load_work`) | 1 work | the Iliad is ~127k tokens |
| Greek inscriptions (`isicily`, `iip`, `iospe`, `igcyr`, `aphrodisias`, `crete`, `edh`) | 600–2,855 each | tens of thousands of tokens each |
| Greek New Testament (`load("nt")`) & Swete Septuagint (`load("lxx")`) | 260 / 1,149 chapters (56 LXX books) | ~138K / ~592K tokens |
| Literary & scholia corpora (`homer-scholia`, `byzantine`, `apostolic-fathers`, `pseudepigrapha`) | 12–54 each | 65K–331K tokens each |
| *Patrologia Graeca* (`load("patrologia")`) | 33 volumes | ~6.79M words; per-volume loading and lazy FTS5/semantic sidecars |
| 8 Greek library collections (`chrysostom`, `church-fathers-early`, `church-fathers-late`, `classical-greek`, `hellenistic-greek`, `imperial-greek`, `late-antique-greek`, `byzantine-lit`) | 3,844 works total (155–1,078 per collection) | 64.35M tokens total; load single works (`load_collection_work`) or search via lazy FTS5 and semantic sidecar indexes |
| DDbDP papyri (`load("ddbdp")`) | 57,331 | ~4.4M tokens; SQLite-hosted, streamed via `aegean.db.stream` |

Smaller corpora fit comfortably in memory, keeping the API simple, random-access
(`corpus.get(id)`), and analysable without a database. Larger archives (DDbDP,
*Patrologia Graeca*, and the 8 categorized Greek library collections) are handled
via SQLite streaming, single-work loading, and lazy FTS5 and semantic vector sidecar
indexes.

## Building a bigger corpus

Two paths assemble a larger working corpus from these in-memory pieces, both offline once
the source texts are in hand:

- **Discover, then load.** `greek.catalog()` is a bundled, offline index of all 1,778 works
  with a Greek (`-grc`) edition in Perseus canonical-greekLit + First1KGreek: search it by
  author/title/source, then pass any `id` to `greek.load_work`. Alongside it,
  `greek.collections()` and `greek.collection_works()` search the bundled offline metadata
  index of **3,844 open-licensed works** across the 8 categorized Ancient, Classical,
  Patristic, and Byzantine Greek collections (8th c. BCE–1453 CE), loading individual works
  on demand with `greek.load_collection_work(work_id)` or `aegean.open("ogc...")`. Both
  indexes are metadata only; the texts stay fetched-on-demand, never bundled.
- **Combine into one.** `aegean.combine` (and `Corpus.merge`) concatenates several corpora
  (loaded works, imported texts, or saved `.json`/`.db` files) into a single `Corpus`, with
  explicit duplicate-id handling (`dedupe="error"|"first"|"last"|"suffix"`) and a merged
  provenance that names every source. From the CLI:

  ```console
  $ aegean combine tlg0012.tlg001 tlg0012.tlg002 -o homer.db   # all of Homer in one db
  ```

  The result is still held in memory when loaded; combining many large works hits the same
  ceiling discussed below, which is the case streaming and sidecar indexes address.

### Import your own text

Material that isn't in the bundled scripts or the Greek loaders comes in through
`aegean.io`'s import side: `from_text` / `from_text_file` / `from_text_dir` / `from_csv`
(CLI: `aegean import`) turn a string, a `.txt` file, a folder of texts, or a CSV into a
`Corpus` with the full analyse/query/export API. Greek text is tokenized with the Greek
tokenizer, preserving decoded source text and nonword tokens by default; other scripts
split on whitespace. `--token-view words` retains word tokens only, without source
alignment or nonword tokens.
`--split whole|paragraph|line` chooses how a text
becomes documents. A folder of per-work text files plus `aegean combine` is the simplest
way to stand up a custom multi-work corpus: each file still loads one work at a time, so
the per-document memory profile is unchanged.

## Already memory-friendly

- **Iterator views.** `Corpus.iter_documents()` iterates the already materialized
  document list; `iter_tokens()` and `iter_words()` are true generators, so they
  process that corpus token-by-token without building a second all-tokens list.
  `word_frequencies()` itself streams through `iter_words()` into a `Counter`.
- **Lazy frequency input.** `find_morphological_clusters` accepts any iterable of
  `(word, count)` pairs, so it never needs the corpus materialised twice.
- **The fetch-to-cache data layer** streams downloads to disk (chunked sha256),
  so a large model or collection archive never lands wholly in memory during fetch.
- **Lazy FTS5, syntactic, and semantic sidecar indexes.** `aegean.search` builds
  on-demand SQLite FTS5 full-text sidecars per cached corpus; `aegean.db.build_syntactic_index()`
  adds trigger-invalidated morpho-syntactic pre-filtering on SQLite databases; and
  `greek.build_semantic_index()` stores compact Matryoshka 256-dimensional vector
  sidecars for `grc-embed-v1` semantic and hybrid RRF search.
- **The opt-in analysis cache** (`aegean.cache`) keeps repeated heavy analyses
  off the hot path entirely.

## Streaming analysis: the precise boundary

Two independent streaming seams are available:

- `aegean.db.stream(path)` yields a SQLite corpus's `Document`s one at a time
  without building a `Corpus`. It retains the ordered document-ID list, but not
  every document and token; this is the recommended storage path for DDbDP.
- `aegean.greek.iter_analyze_sentences(sentences)` consumes an iterable of
  pre-tokenized Greek sentences and yields one `SentenceAnalysis` at a time. Its
  default is canonical sequential inference. `batch_size=N` holds at most one
  N-sentence chunk before yielding it in source order:

  ```python
  from aegean import greek

  greek.use_neural_pipeline()

  def sentence_source():
      yield ["μῆνιν", "ἄειδε", "θεὰ"]
      yield ["ἄνδρα", "μοι", "ἔννεπε", "Μοῦσα"]

  for analysis in greek.iter_analyze_sentences(sentence_source(), batch_size=2):
      print(analysis.lemma, analysis.receipt.sha256 if analysis.receipt else None)
  ```

The iterator applies synchronous backpressure. Creating it pulls nothing. Pausing
the consumer pulls nothing further. Closing it closes a source generator. It
captures one backend/configuration, documentary state, and (when requested)
confidence calibration at construction. It copies each sentence before analysis.
It preserves order and per-sentence receipts. It never retries. A backend
failure yields nothing from that chunk; already yielded chunks remain valid. A
source failure while a batch is being filled likewise leaves that partial chunk
unyielded. Memory is bounded with respect to the number of corpus sentences by
the batch and the largest individual sentence; it is not a fixed byte ceiling for
an arbitrarily large single sentence. Batched/GPU execution remains a throughput
option; published measurements use canonical sequential CPU inference.

`greek.analyze_sentences(..., length_bucket=True)` groups similar-length sentences
together for faster batched throughput while returning results in exact input order;
`iter_analyze_sentences(...)` is the incremental iterator form. An isolated
`GreekPipeline` has the matching `iter_analyze_sentences(...)` method.

From the shell, `aegean greek stream INPUT` reads those tokenized sentences as
JSONL (one JSON string array per line; `-` means stdin) and emits one flushed
`SentenceAnalysis` JSON object per line. It activates the neural backend itself;
`--batch-size`, long-input, and confidence controls mirror the Python iterator.

## Durable, resumable SQLite corpus annotation

For large Greek corpora stored in SQLite (including working copies of DDbDP or
multi-work collections), **`aegean.db.annotate_sqlite_job()`** (CLI:
**`aegean db annotate`**) bridges streaming storage and annotation without loading the
whole corpus into memory:

```bash
aegean db annotate corpus.db -o annotated.db --job-dir ./job --neural
# If interrupted, resume safely from the last committed document:
aegean db annotate corpus.db -o annotated.db --job-dir ./job --neural --resume
aegean db job-status ./job --json
```

Each job freezes a read-consistent snapshot of the source database, walks documents
forward one by one, commits each annotated document alongside its progress checkpoint,
verifies on resume that the source, settings, and backend have not changed, and writes
the finished database atomically only when all documents succeed.

In-memory `greek.pipeline(text)`, `GreekPipeline.analyze(text)`,
`greek.annotate_corpus(...)`, CoNLL-U parsing/serialization/evaluation, and whole-vocabulary
statistics (dispersion, keyness, morphological clustering) still collect results in memory.

For searching DDbDP (`aegean.load("ddbdp")`, 57,331 documentary papyri, ~4.4M tokens)
without loading it into memory, use `aegean.db.stream(ddbdp_db())` to read one papyrus at
a time and `aegean.db.search()` (CLI: `aegean db search ddbdp "..."`) for instant
full-text search; on any writable local SQLite copy, `aegean.db.build_lexical_index()`
(CLI: `aegean db index`) adds fast exact surface, normalized, and lemma lookup, and
`aegean.db.build_syntactic_index()` (CLI: `aegean db index-syntax`) accelerates structural
dependency search. For cross-corpus full-text and semantic retrieval without loading whole
archives, `aegean.search.search_text()` builds lazy FTS5 sidecars automatically, and
`greek.build_semantic_index()` (CLI: `aegean greek index-semantic`) materializes compact
Matryoshka 256d vector sidecars for `grc-embed-v1` semantic and hybrid RRF queries.
`aegean.load("ddbdp")` still returns the whole in-memory `Corpus` if you have the RAM.
