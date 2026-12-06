# Greek Visual Corpus Browser (`aegean browse`)

`aegean browse` launches a local, zero-dependency loopback web reader over
pyaegean's Greek corpora, Biblical editions, Greek library collections,
Perseus/First1KGreek works, lexica, commentaries, and NLP pipeline.

`aegean browse` is built for alphabetic Greek reading and grammatical inspection,
shipping inside the core wheel with no Node.js runtime or extra web framework
dependencies.

```bash
aegean browse                        # opens bundled John 1:1-18
aegean browse "Gen 1:1-5"            # bundled Septuagint Genesis sample
aegean browse greek                  # bundled classical/koine Greek samples
aegean browse "John 1:1-18" --neural # pre-activate grc-joint-v4 ONNX neural pipeline
aegean browse isicily --doc 0        # open a fetched epigraphic corpus
aegean browse ogc002060              # open an Open Greek Corpus work
aegean browse mytext.txt             # open a local UTF-8 Greek text file
```

From Python (`import aegean`, no `[cli]` extra required):

```python
import aegean

# Blocking server (opens system browser; Ctrl-C stops cleanly)
aegean.browser.serve("John 1:1-18")

# Non-blocking handle for notebooks or scripts
srv = aegean.browser.create_server("greek", port=8765, open_browser=False)
print(srv.url)
srv.stop()
```

From the terminal UI (`aegean tui`), press **`v`** (or open the Command Palette
with `ctrl+p` → **Launch Greek Visual Browser**) to start the local browser on
the currently open corpus or passage.

---

## CLI options

| Option | Default | Effect |
|---|---|---|
| `target` (positional) | `John 1:1-18` | Initial corpus id (`greek`, `nt`, `lxx`, `isicily`, …), NT/LXX reference (`"John 1:1-18"`, `"Gen 1:1-5"`, `"MT Ps 23"`), Greek collection work id (`ogc002060`), *Patrologia Graeca* volume (`PG073`), or local file path. |
| `-p`, `--port INT` | `8765` | Local HTTP port. |
| `--auto-port` / `--no-auto-port` | `--auto-port` | Pick the next free port automatically if `--port` is in use. |
| `--no-browser` | off | Print the local URL without opening a system browser window. |
| `--neural` | off | Pre-activate the opt-in ONNX neural Greek pipeline (`grc-joint-v4`) on startup. |
| `--offline` | off | Serve strictly from bundled and cached data without fetching missing corpora. |
| `-e`, `--edition TEXT` | `nestle1904` | Default Greek NT edition (`nestle1904`, `sblgnt`, `srgnt`, `bhp`, `tisch`, `wh`, `byz`, `antoniades`, `tr`). |
| `-d`, `--doc INT` | `0` | Initial document index for multi-document corpora. |
| `--host TEXT` | `127.0.0.1` | Loopback interface to bind. Non-loopback hosts are rejected. |

---

## Interface overview

The browser renders a three-pane scholarly reader:

1. **Left sidebar: Corpus, Works, Search & Library Navigation**
   - **Quick targets & corpora:** bundled and cached Greek corpora, NT/LXX
     passage bar (with Masoretic/LXX Psalm mapping), and local text paste/upload.
   - **Collections & Catalog:** search across all 3,844 categorized Greek library
     works (8 collections) and 1,778 Perseus/First1KGreek works.
   - **Search tab (Text, Hybrid/Semantic & Syntax / Constructions):** switch
     between **Lexical (FTS5)** diacritic-insensitive full-text search,
     **Hybrid (RRF)** and **Semantic (`grc-embed-v1`)** dense retrieval (accepting
     Greek paraphrases or English concepts when `[neural]` and `grc-embed` are
     installed), and structural dependency matching (**Syntax / Constructions**).
     All Greek inputs (Search, `lemma=`/`form=` inside Syntax Search, Restore
     Lacuna while preserving `[...]` Leiden brackets, and the Custom Passage
     sandbox) offer **real-time predictive Latin-to-Greek autocomplete** as you
     type (`logos` → `λόγος`, `anthr` → `ἄνθρωπος`, `agap` → `ἀγάπη`, `hag` →
     `ἅγιος`) with English glosses: press `Tab` or `↑`/`↓` + `Enter` to insert
     the exact polytonic Greek word, or press `Enter` alone to keep raw English
     or Latin input untouched. Lexical Greek searches on bare Latin words also
     auto-resolve to Greek with a clear banner. Syntactic search offers one-click
     preset chips (`@genitive_absolute`, `@articular_infinitive`,
     `@accusative_infinitive`, `@conditional_protasis`, `@purpose_clause`), a
     custom structural query input (`lemma=logos` or `upos=VERB > [deprel=obj]`),
     and search over either the **Active Document (parsed)**, pre-parsed canonical
     syntactic databases, or a **Local `.db` / `.conllu` file**.
   - **Library Manager tab & Collapsible Full-Width Library Explorer (`Explore Library` / `l`):**
     click **Explore Library** in the topbar (or **Expand ⤢** in the sidebar) to
     open a full-width overlay across six tabs: **Traditions & Collections** (9
     scholarly shelves and all 8 open Greek collections with clickable spotlight
     authors), **Authors & 3,844 Works** (1,414-author A–Z directory, collection
     and period facets, installed-only toggle, and sorting), **Biblical &
     Commentaries** (all 27 NT books across 9 editions, 56 LXX books, and 112
     patristic commentaries), **Perseus & First1K** (1,778 CTS works with A–Z
     author strip), **All Datasets** (multi-facet shelf, status, category, and
     license-tier filters), and **Curated Packs** (a **One-Stop Staged Setup**
     panel for downloading `Core`, `Scholar`, or `Install Everything` in
     predetermined order with live progress and a NonCommercial filter, plus all
     11 themed one-click packs). Opening any text or pressing `Esc` collapses
     the explorer back to the reader.

2. **Center pane: Interactive Greek Text Reader**
   - **Interlinear & POS toggles:** inline word-by-word lemma, POS, and glosses
     (Dodson, Extended Strong's, or active LSJ, Middle Liddell, Cunliffe,
     Autenrieth, Abbott-Smith, Thayer, Bétant, and Mather lexica), plus optional
     part-of-speech color coding.
   - **Calibrated uncertainty toggle (`u`):** highlights tokens whose calibrated
     neural confidence falls below threshold so low-confidence predictions stand
     out during reading and annotation review.
   - **SVG Arcs & Clause Tree drawer (`Syntax Arcs`):** inline sentence diagram
     panel with an **Arcs (SVG)** and **Clause Tree (SVG)** switcher, clickable
     **Smyth / BDF** grammatical construction chips showing span explanations,
     and **Download SVG** / **Download HTML** actions.
   - **Intertextual Parallels drawer (`Parallels`):** queries the active
     sentence or highlighted text against NT, LXX, Apostolic Fathers,
     Chrysostom, Classical Greek, or *Patrologia Graeca* using `grc-embed-v1`
     (`POST /api/parallels`), displaying side-by-side passages with shared Greek
     content-stem highlighting, cosine similarity, and verbal vs. thematic
     overlap badges.
   - **Exploratory Lacuna Restorer drawer (`Restore Lacuna`, `EXPLORATORY`):**
     restores exact-length (`1` to `20` character) epigraphic and papyrological
     lacunae marked with Leiden ASCII dots (`[.......]`) or explicit counts
     (`[..7..]`) using `grc-restore-v1` (`POST /api/restore`), with domain
     selection (`unknown`, `epigraphy`, `papyrus`, `diplomatic_upper`),
     diplomatic uppercase stone folding, calibrated confidence bars, inline
     Leiden previews, and mandatory `EXPLORATORY` warnings.
   - **Parallel translations & NT editions:** align bundled, fetched, or custom
     translations and compare across 9 Greek NT editions (`compare_editions`)
     and 13 early manuscript witnesses (`01`–`05`, `032`, `P45`–`P75`).
   - **Hover & click highlighting:** hovering over a token highlights the word
     and, when parsed, its syntactic head and dependents; clicking pins the word
     in the right inspector.
   - **Tools & Export menu (`Export ▾`):** switch live NLP settings (baseline
     vs. neural `grc-joint-v4`, OOV reranker, calibration registry, lexica) and
     toggle the metrical scansion overlay across all 10 supported metres. Export
     the open passage to CoNLL-U, CSV, JSON, **LaTeX Interlinear (`.tex`)**,
     **Markdown Handout (`.md`)**, **Word Handout (`.docx`)**, **Commentary
     Draft (`.md` / `.tex`)**, **BibTeX Citations (`.bib`)**, **Diagram Sheet
     (`.html`)**, or a **Research Bundle (`.zip`)**.

3. **Right pane: Parallel Word, Lexicon, Context & Stats Inspector**
   - **Grammar & inline annotation editor:** surface form, lemma and
     `LemmaSource`, UPOS, UD FEATS / XPOS, dependency head and relation,
     syllabification, accentuation, reconstructed Attic/Koine IPA, sandhi/crasis
     expansion, and rarity metrics. Expand **Edit Annotation** to edit lemma,
     UPOS, morphology, dependency head/relation, and scholar notes in place
     (`POST /api/annotations/edit`), then persist edits transactionally via
     **Save to SQLite…** (`POST /api/annotations/save-sqlite`) with reviewer
     attribution or package them via **Export Research Bundle (.zip)**
     (`POST /api/annotations/export-bundle`).
   - **Lexicon & Strong's:** inspect Dodson glosses, Extended Strong's numbers
     and root trees, and active multi-lexicon entries (LSJ, Abbott-Smith,
     Cunliffe, Autenrieth, Middle Liddell) with **frame-narrowed LSJ and
     Abbott-Smith senses** ranked against the token's syntactic valency context
     (preserving full entries in original order). External Logeion links and an
     on-demand **Load NT & LXX Concordance** action (`word_study`) keep word
     clicks instant even on high-frequency particles.
   - **Context & exploratory discourse panel:** patristic commentaries matched
     to the current Biblical book (112 Greek commentaries across Chrysostom,
     Cyril, Origen, *Catenae*, and *Patrologia Graeca*), classical work metadata
     and parallel editions, and an on-demand **Analyze Pro-Drop & Anaphora**
     panel (`POST /api/discourse`) displaying heuristic pro-drop subject
     hypotheses, pronoun anaphora links, and entity chains clearly labeled as
     exploratory.
   - **Stats:** token, lemma, and UPOS distributions for the open passage or document.

---

## Security & loopback guarantees

- The server binds **only** to loopback (`127.0.0.1`, `localhost`, or `::1`);
  attempting to pass a non-loopback host raises `ValueError`.
- State-changing and analysis `POST` endpoints (`POST /api/engine`,
  `/api/lexicon/activate`, `/api/library/fetch`, `/api/library/remove`,
  `/api/annotations/edit`, `/api/annotations/save-sqlite`,
  `/api/annotations/export-bundle`, `/api/analyze-text`, `/api/scan`,
  `/api/word`, `/api/diagram`, `/api/discourse`, `/api/search/syntax`,
  `/api/parallels`, `/api/restore`, `/api/export`) verify same-origin loopback
  `Origin` headers and never delete bundled core data.
- Passing `--offline` disables all remote fetches from the UI and API.

---

## See also

- [`aegean.browser` API reference](https://pyaegean.xyz/api/browser/): Python
  server and JSON payload functions.
- [The CLI](CLI) and [CLI Cheatsheet](CLI-Cheatsheet): `aegean browse` alongside
  the rest of the CLI.
- [The TUI](TUI): launching the browser from `aegean tui` with `v`.
- [Biblical & Koine Greek](New-Testament) and [Greek NLP](Greek-NLP): underlying
  editions, lexica, commentaries, and NLP backends.
