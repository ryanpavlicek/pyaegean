# `aegean.browser`

Local zero-dependency Greek visual corpus browser server and JSON analysis
service (`serve`, `create_server`, `BrowserServer`), launched via `aegean browse`.
It serves an interactive three-pane web reader over loopback backed by native ES
modules (`core.js`, `drawers.js`, `events.js`, `inspector.js`, `library.js`,
`lineara.js`, `reading.js`, `search.js`) with no JavaScript build step. It opens
any bundled, cached, or open-licensed Greek text in pyaegean with toggleable
interlinear glosses, parallel translations, hover dependency and calibrated
uncertainty highlighting, Smyth/BDF grammatical construction chips, and SVG
dependency arc and clause-indentation diagrams. For Linear A tablets, plates,
and Younger commentary, it includes a built-in Linear A archive view alongside
the dedicated `aegean workbench` server.

Inspector tabs cover parallel grammar, frame-narrowed LSJ/Abbott-Smith lexicon
senses, Strong's root trees, patristic commentary, exploratory discourse tracking,
metrical scansion, context, and corpus stats, alongside inline annotation editing
persisted transactionally to SQLite or `aegean.bundle` archives. Built-in search
supports FTS5 lexical, structural syntactic, dense semantic (`grc-embed-v1`), and
hybrid Reciprocal Rank Fusion queries, paired with an Intertextual Parallels
drawer with shared-stem highlighting, an exploratory Restore Lacuna drawer
(`grc-restore-v1`), an exploratory Local AI Draft translation drawer
(`pyaegean-grc-gemma4-12b` with automatic long-passage chunking, token streaming,
and opt-in offline translation memory), live NLP engine toggles, a collapsible
full-width Library Explorer (`/api/explorer`, `/api/setup/plan`), and CoNLL-U,
CSV, JSON, LaTeX, Markdown, DOCX, BibTeX, HTML, SVG, and `.zip` research bundle
exports.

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
