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
(`grc-restore-v1`), live NLP engine toggles, a visual Library Manager, and
CoNLL-U, CSV, JSON, LaTeX, Markdown, DOCX, BibTeX, HTML, and SVG exports.

::: aegean.browser
