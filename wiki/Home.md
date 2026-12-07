# pyaegean

**A Python toolkit for Ancient Greek and the Aegean syllabic scripts**:
alphabetic Greek, Linear A, Linear B, Cypriot, and Cypro-Minoan. It combines a
script-agnostic corpus layer, Greek NLP, quantitative analysis tools, grounded
translation, and an optional multi-provider AI layer.

> **Latest PyPI release: v0.81.1 (beta).** The API may still shift before 1.0.
> This wiki documents the current release. See the
> [changelog](https://github.com/ryanpavlicek/pyaegean/blob/main/CHANGELOG.md)
> for release history.

The opt-in `grc-joint-v4` neural pipeline holds the best published scores in the
world across every category on the UD Ancient Greek (Perseus) test fold
(**97.4 UPOS, 94.4 XPOS, 96.5 UFeats, 95.0 lemma, 95.4 +OOV, 90.9 UAS, and
86.5 LAS**) without PyTorch, alongside out-of-domain coverage on PROIEL Koine,
the New Testament, documentary papyri, and Byzantine epigrams. See
[Benchmarks](Benchmarks), [Data & Provenance](Data-and-Provenance), and
[Limitations](Limitations) for full tables, sources, and scope.

## Choose where to start

- **New to Python or pyaegean?** [Getting Started](Getting-Started) goes from
  installation to a first result without assuming programming experience.
- **Working on a research question?** [Choosing a Workflow](Choosing-a-Workflow)
  maps tasks to tools, and [Tutorial](Tutorial) plus [Recipes](Recipes) provide
  complete examples.
- **Prefer the terminal?** Install `pyaegean[cli]`, run `aegean quickstart`, and
  use the [CLI guide](CLI) or [CLI cheatsheet](CLI-Cheatsheet). The `[tui]`
  extra adds the 9-screen terminal UI (`aegean tui`), including interactive
  annotation and conflict review (`aegean tui --review`).
- **Browsing available texts and corpora?** [Corpus Catalog](Catalog) lists every
  registered corpus, Greek library collection (3,844 works), biblical book, manuscript
  witness, patristic commentary, inscription archive, lexicon, and Perseus/First1KGreek
  TEI edition by category.
- **Choosing a Greek backend?** [Choosing a Pipeline](Choosing-a-Pipeline)
  compares the deterministic, treebank, pure-Python, and neural options before
  the full [Greek NLP](Greek-NLP) reference.
- **Reviewing evidence or considering maintenance?** [Independent Review](Independent-Review)
  begins with one offline verification command and links the model card, data
  card, receipts, discrepancy form, and bounded ownership tasks.
- **Something not working?** [FAQ & Troubleshooting](FAQ) covers common
  install, data, model, Unicode, and network failures.

## Quick start

```python
import aegean

corpus = aegean.load("lineara")          # 1,721 inscriptions, bundled, offline
print(len(corpus))                       # 1721

ht = corpus.filter(site="Haghia Triada") # filter by metadata (site name)
corpus.word_frequencies()[:5]            # most common words

from aegean.analysis import balance_check, word_matches_sign_pattern
checks = balance_check(corpus.get("HT13"))          # KU-RO accounting reconciliation
hits = [w for w, _ in corpus.word_frequencies()
        if word_matches_sign_pattern(w, "KU-*-RO")] # wildcard sign search
```

```python
from aegean import greek
greek.betacode_to_unicode("mh=nin")          # 'μῆνιν'
greek.syllabify("ἄνθρωπος")                  # ['ἄν', 'θρω', 'πος']
greek.accentuation("λόγος").classification    # 'paroxytone'
```

## What's here

| Module | What it does |
| --- | --- |
| [`aegean.core`](Architecture) | Script-agnostic model: `Corpus`, `Document`, `Token`, `Sign`, `SignInventory`, `Numeral`, the `Script` plugin registry, provenance, lossless JSON and SQLite storage, typed `SourceAlignment` and `TokenFormState`, unified `aegean.open()`, and a compound `query()` |
| [Linear A](Linear-A) | Bundled 1,721-inscription corpus, 342-sign Unicode inventory (50 carry conventional sound values), sign-to-sound map, transliteration |
| [Linear B](Linear-B) | Mycenaean Greek: 211-sign Unicode inventory, transliteration, Greek-reading bridge (`po-me → ποιμήν`), accounting checks, and the full DAMOS corpus on demand (`aegean.load("damos")`, ~5,900 tablets) |
| [Cypriot](Cypriot) | Chiefly Arcado-Cypriot Greek (with Eteocypriot and undetermined material): 55-sign Unicode syllabary, transliteration, Greek-reading bridge (`pa-si-le-u-se → βασιλεύς`), and a bundled **178-inscription corpus** (*Inscriptiones Graecae* XV 1, BBAW, CC BY 4.0) plus two illustrative samples (**180 documents** total) |
| [Cypro-Minoan](Cypro-Minoan) | Undeciphered Bronze Age Cyprus: 99-sign Unicode inventory and sign-sequence tokenization (no phonetics or Greek bridge) |
| [Analysis](Analysis) | Accounting checks, sign-pattern and phonetic search, cross-script comparison, clustering, collocation and corpus statistics, structure detection, lexical/semantic/hybrid Greek search (`aegean.search`), and a compound query engine |
| [Greek NLP](Greek-NLP) | Text utilities, real-time predictive Latin-to-Greek transliteration (`aegean.greek.transliterate`), named source-preserving sentence policies, metre, IPA, tagging, morphology, lemmatization, parsing, morpho-syntactic corpus search and verb valency profiling, 23 Smyth/BDF grammatical constructions, frame-based LSJ/Abbott-Smith sense narrowing, pure-stdlib SVG arc and clause-indentation diagrams, exploratory cross-sentence pro-drop/anaphora tracking, dense semantic/hybrid search and intertextual parallel discovery (`grc-embed-v1`, measured at 0.796 MRR@10 / 87.2% R@5 / 98.2% hard-negative win vs. 0.209 lexical), exploratory epigraphic and papyrological lacuna restoration (`grc-restore-v1`, `exploratory=True`, measured at 55.0% CER / 47.9% Top-5 vs. 71.0% CER lexical on 5,725 locked test spans), 9 dictionaries, 1,778 Perseus/First1KGreek works, and 3,844 categorized Greek collection works; optional treebank, pure-Python, and multi-schema neural (`grc-joint-v4`) backends, with the neural pipeline measured at 97.4 UPOS / 96.5 UFeats / 95.0 lemma / 90.9 UAS / 86.5 LAS on the UD Perseus test fold |
| [Biblical & Koine Greek](New-Testament) | `aegean.greek.bible`, `aegean bible`, `aegean tui` (`b`), and MCP tools: **9 Greek NT editions** (`nestle1904`, `sblgnt`, `srgnt`, `bhp`, `tisch`, `wh`, `byz`, `antoniades`, `tr`) with word-level collation, **13 early 2nd–5th c. CE manuscripts** (`01`–`05`, `032`, `P45`–`P75`) with *nomina sacra* expansion, **Extended Strong's** (11,142 entries + root trees), the **complete 56-book Septuagint (LXX)** (`lxx-corpus-v2`, incl. Ecclesiastes, inline refs, Masoretic Psalm numbering, and automatic offline interlinear), and **112 Greek patristic commentaries** across 11 Church Fathers/traditions (First1KGreek, 26 John Chrysostom homily series, and *Patrologia Graeca*) |
| Greek corpora ([Data & Provenance](Data-and-Provenance)) | Beyond the bundled sample: **8 categorized Greek library collections** (3,844 open-licensed works, 1,414 authors, 64.35M tokens, 8th c. BCE–1453 CE: John Chrysostom, Early & Nicene Fathers, Post-Nicene & Eastern Fathers, Classical, Hellenistic, Imperial, Late Antique, and Byzantine Literature), gold-annotated **Greek New Testament** (`nt`), **Septuagint** (`lxx`, 56 books), **Patrologia Graeca** (33 volumes, 6.79M words), **Open Apostolic Fathers** (15 works), **Greek OT Pseudepigrapha** (44 works), seven epigraphic corpora (**I.Sicily**, **IIP**, **IOSPE**, **IGCyr/GVCyr**, **Aphrodisias**, **Crete**, **EDH**), **DDbDP documentary papyri** (57,331 texts / ~4.4M tokens, SQLite FTS), **Byzantine Vernacular Greek** (12 works), and **Homer Multitext Venetus A *Iliad* & *Scholia*** (54 docs) |
| [`aegean.io`](Architecture) | Import and export: load plain text or CSV (`from_text` / `from_text_file` / `from_text_dir` / `from_csv`, `aegean import`); export to EpiDoc (TEI), CSV, Parquet, CoNLL-U, Turtle, JSON-LD, workbench JSON bundles, and zero-dependency LaTeX, Markdown, OOXML DOCX, and BibTeX handouts/commentaries; [loss-aware adapters](Interoperability) preserve analyses across spaCy, Stanza, and CLTK |
| [`aegean.bundle`](Data-and-Provenance) | Portable, SHA-256-verified, license-clean research bundles (`aegean.bundle` / `aegean bundle create\|inspect\|verify\|extract\|hydrate`) packaging redistributable corpora (or retrieval pointers for NC-licensed datasets), citations, editable review tables, and analysis receipts into one `.zip` archive |
| [CLI & TUI](CLI) | Interactive shell (bare `aegean`) with predictive completion, `aegean quickstart`, one-stop staged downloader (`aegean setup`), 9-screen TUI (`aegean tui`) with interactive annotation and conflict review (`r` / `aegean tui --review`) and browser launch (`v`), unified resource manager (`aegean library`), search (`aegean find`), bundles (`aegean bundle`), diagnostics (`aegean doctor`), JSON output, and stdin piping |
| [Greek Visual Browser](Greek-Browser) | `aegean.browser` / `aegean browse`: zero-dependency loopback Greek reader and scholarly workspace with interlinear glosses, parallel translations, universal predictive autocomplete across all 13 search and filter inputs, English/Greek title lookup (such as `"Iliad 1.1-5"`), bounded-memory batched neural reading, calibrated uncertainty highlighting, SVG arc/clause diagrams, Smyth/BDF construction chips, frame-narrowed LSJ/Abbott-Smith senses, exploratory discourse tracking, and inline annotation editing (saved to SQLite or `aegean.bundle`). Includes lexical/semantic/hybrid search, an Intertextual Parallels drawer, an exploratory Restore Lacuna drawer (`grc-restore-v1`), syntax search, LaTeX/Markdown/DOCX/BibTeX exports, Strong's/commentary inspectors, metrical scansion, live NLP toggles, and a collapsible 6-tab Library Explorer with One-Stop Staged Setup |
| [MCP Server](MCP) | `aegean-mcp` (`[mcp]` extra): Model Context Protocol server exposing 31 read, search, corpus, lexicon, transliteration, and analysis tools over stdio |
| [`aegean.library`](Data-and-Provenance) | Primary resource manager across Python, CLI (`aegean library`, `aegean setup`), TUI (`l`), and browser (`aegean browse`), alongside low-level `aegean data`: inspect bundled vs downloaded items, search hosted datasets, 3,844 Greek collection works, 1,778 Perseus/First1KGreek works, 112 commentaries, 9 lexica, and models, install **12 named packs** (`biblical`, `church-fathers`, `patristic`, `ancient-greek`, `byzantine-pack`, `aegean`, `epigraphy`, `literary`, `lexica`, `translations`, `neural`, `syntax`) or run 8-stage setup (`setup()`), and remove cached files |
| [Geography](Geography) | `aegean.geo`: convert a corpus into a geopandas GeoDataFrame (per-inscription or per-site points) from a bundled, Pleiades-aligned Mediterranean and Aegean gazetteer (`144` sites, `unmapped_sites()` coverage audit) |
| `aegean.viz` ([Analysis](Analysis)) | One-line plots (`[viz]` extra): frequency bars, dispersion/keyness charts, co-occurrence networks, accounting diagonals, scansion grids, and `aegean plot` |
| [AI Layer](AI-Layer) | Multi-provider clients (Anthropic, OpenAI, Grok, Gemini, OpenRouter, and a local Ollama/LM Studio/llama.cpp option), grounding, caching, exploratory-labeled outputs, hybrid translation, and multi-register translation fidelity evaluation |
| [Data & Provenance](Data-and-Provenance) | Bundled data, 58 remote datasets (SHA-256-pinned on download), citation and licensing |

The **[API reference](https://pyaegean.xyz/api/)** documents the supported facade modules,
with public classes and functions generated from docstrings and type hints.

## Install

```bash
pip install pyaegean            # core + Linear A + Greek
pip install "pyaegean[cli]"     # + the `aegean` command line
pip install "pyaegean[tui]"     # + the `aegean tui` terminal UI (including annotation review)
pip install "pyaegean[neural]"  # + local ONNX neural models (parsing, embeddings, lacuna restoration)
pip install "pyaegean[ai]"      # + Anthropic / OpenAI / Grok / Gemini / OpenRouter clients (openai also drives local Ollama)
pip install "pyaegean[mcp]"     # + the `aegean-mcp` Model Context Protocol server (31 tools)
pip install "pyaegean[interop]" # + Python adapters; combine with [cli] for interop CLI commands
pip install "pyaegean[all]"     # bundled runtime extras, including neural (excludes Parquet, viz-interactive, and framework adapters)
```

See [Installation](Installation) for the full extras matrix, and
[Development](Development) to build from source and run the test suite.

## Roadmap

The [changelog](https://github.com/ryanpavlicek/pyaegean/blob/main/CHANGELOG.md) records released
changes and completed work. Only open tracks remain below.

### Current priorities

- [ ] **Pre-parsed canonical syntax databases (next waves):** expand beyond the first three
  pre-parsed SQLite databases (`syntax-db-v1`: NT, LXX, and 37 core Classical Greek works) to
  Apostolic Fathers, Patristic, Hellenistic, and Imperial Greek authors.
- [ ] **Expand adjudicated Greek gold:** adjudicate passages from the two archived full
  tragedy treebanks (*Philoctetes* and *Iphigenia in Tauris*) to broaden held-out verse
  evaluation beyond Euripides' *Bacchae*.
  [Greek development sources](https://github.com/ryanpavlicek/pyaegean/tree/main/training/sources/greek-development-v1)

### Later tracks

- [ ] **More Aegean syllabic data:** broader open Linear B and Cypro-Minoan corpora as
  open-licensed editions become available, alongside deeper cross-script structural analysis
  and explicit null baselines.
- [ ] **Runtime model variants:** offer calibrated `fast`, `compact`, and `balanced` ONNX
  variants via quantization-aware training or distillation once candidate artifacts pass
  cross-domain accuracy and measured size, latency, and memory gates.
- [ ] **Parse-grounded local Ancient Greek translation and philology model:** build an optional,
  locally runnable translation and grammatical-commentary model grounded on `grc-joint-v4` parses,
  lexicon senses, and semantic translation memory, targeting untranslated patristic, documentary,
  and technical Greek.
- [ ] **1.0 API stability:** finalize public schemas, deprecation guarantees, and documentation
  ahead of `1.0.0`.

## For specialists

Aegean epigrapher, Mycenologist, philologist, or historical linguist? See
**[For Specialists](For-Specialists)** for established vs. exploratory surfaces
and how to file a correction, validate an exploratory result, or contribute a
sourced fact.

## License

Apache-2.0 (code and the bundled Linear A corpus JSON). The Linear A corpus data
is GORILA (Godart & Olivier 1976–1985) via mwenge/lineara.xyz; facsimile imagery
remains © École Française d'Athènes and is fetched from upstream on demand. Other
corpora and datasets, bundled and fetch-on-demand alike, each carry their own
license. See [Data & Provenance](Data-and-Provenance).
