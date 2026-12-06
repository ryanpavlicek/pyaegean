# `aegean.browser`

Local Greek visual corpus browser server and JSON analysis service
(`serve`, `create_server`, `BrowserServer`). It serves an interactive three-pane
web reader over loopback for any bundled, cached, or open-licensed Greek text in
pyaegean, with toggleable interlinear glosses, parallel translations, hover
dependency and calibrated uncertainty highlighting, Smyth/BDF grammatical
construction chips, and SVG dependency arc and clause-indentation diagrams.

Inspector tabs cover parallel grammar, frame-narrowed LSJ/Abbott-Smith lexicon
senses, Strong's root trees, patristic commentary, exploratory discourse tracking,
metrical scansion, context, and corpus stats, alongside inline annotation editing
persisted transactionally to SQLite or `aegean.bundle` archives. Built-in search
supports FTS5 lexical, structural syntactic, dense semantic (`grc-embed-v1`), and
hybrid Reciprocal Rank Fusion queries, paired with an Intertextual Parallels
drawer with shared-stem highlighting, an exploratory Restore Lacuna drawer
(`grc-restore-v1`), live NLP engine toggles, a collapsible full-width Library
Explorer (`/api/explorer`, `/api/setup/plan`), and CoNLL-U, CSV, JSON, LaTeX,
Markdown, DOCX, BibTeX, HTML, and SVG exports.

All 13 search and filter bars offer offline predictive autocomplete: four Greek
inputs (Search, Syntax Search, Restore Lacuna, and the Custom Passage sandbox)
use `/api/transliterate-suggest`, and nine catalog and filter inputs (Quick Jump,
sidebar Works, Explorer Works, Author filter, Perseus/First1K, Commentaries,
Datasets, Corpora filter, and Library filter) use `/api/catalog-suggest`.
`document_payload()` and Quick Jump resolve English and Greek work titles with
optional inline locus ranges (`"Iliad"`, `"Iliad 1.1-10"`, `"Ἰλιάς"`,
`"John 1:1-18"`), and bundled `greek` seed excerpts attach `sample_upgrade`
full-work actions. Neural reading runs length-bucketed batches (`batch_size=8`,
`length_bucket=True`) with cached pages, request cancellation, isolated lexicon
lookups, and bounded ONNX Runtime CPU memory defaults (tunable via
`PYAEGEAN_ORT_CPU_MEM_ARENA=1` and `PYAEGEAN_ORT_INTRA_OP_THREADS`).

::: aegean.browser
