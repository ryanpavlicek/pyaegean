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

---

## CLI options

| Option | Default | Effect |
|---|---|---|
| `target` (positional) | `John 1:1-18` | Initial corpus id (`greek`, `nt`, `lxx`, `isicily`, …), NT/LXX reference (`"John 1:1-18"`, `"Gen 1:1-5"`, `"MT Ps 23"`), English or Greek work title with optional locus range (`"Iliad"`, `"Iliad 1.1-10"`, `"Ἰλιάς"`, `"Republic"`), collection or CTS work id (`ogc002060`, `tlg0012.tlg001`), *Patrologia Graeca* volume (`PG073`), or local file path. |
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
   - **Quick Jump, targets & corpora:** jump directly to NT/LXX passages
     (`"John 1:1-18"`, `"Gen 1:1-5"`, `"MT Ps 23"` with Masoretic/LXX Psalm
     mapping), English or Greek work titles with optional locus ranges
     (`"Iliad"`, `"Iliad 1.1-10"`, `"Ἰλιάς"`, `"Republic"`), collection or CTS
     IDs (`ogc001826`, `tlg0012.tlg001`), bundled or cached Greek corpora, and
     local text paste/upload.
   - **Universal predictive autocomplete (13 search and filter inputs):** all 13
     search and filter bars provide offline floating autocomplete popovers (`Tab`
     inserts the top match, `↑`/`↓` + `Enter` picks an item). Four Greek text
     and lemma inputs (Search, `lemma=`/`form=` inside Syntax Search, Restore
     Lacuna while preserving `[...]` Leiden brackets, and the Custom Passage
     sandbox) use `/api/transliterate-suggest` for real-time Latin-to-Greek
     transliteration (`logos` → `λόγος`, `anthr` → `ἄνθρωπος`, `agap` → `ἀγάπη`,
     `hag` → `ἅγιος`) with English glosses; pressing `Enter` alone keeps raw
     English or Latin text untouched, and lexical Greek searches on bare Latin
     words auto-resolve to Greek with a banner. Nine catalog and filter bars
     (Quick Jump, sidebar Works search, Library Explorer Works search, Author
     filter, Perseus/First1K search, Commentaries search, Datasets search,
     sidebar Corpora filter, and sidebar Library filter) use
     `/api/catalog-suggest` for instant offline prefix matching across Bible
     books, corpora, 3,844 collection works, 1,414 authors, 1,778 Perseus and
     First1KGreek works, 112 patristic commentaries, and datasets.
   - **Collections & Catalog:** search across all 3,844 categorized Greek library
     works (8 collections, with English and Greek titles for 1,255 TLG-linked
     works) and 1,778 Perseus/First1KGreek works.
   - **Search tab (Text, Hybrid/Semantic & Syntax / Constructions):** switch
     between **Lexical (FTS5)** diacritic-insensitive full-text search,
     **Hybrid (RRF)** and **Semantic (`grc-embed-v1`)** dense retrieval (accepting
     Greek paraphrases or English concepts when `[neural]` and `grc-embed` are
     installed), and structural dependency matching (**Syntax / Constructions**).
     Syntactic search offers one-click preset chips (`@genitive_absolute`,
     `@articular_infinitive`, `@accusative_infinitive`, `@conditional_protasis`,
     `@purpose_clause`), a custom structural query input (`lemma=logos` or
     `upos=VERB > [deprel=obj]`), and search over either the **Active Document
     (parsed)**, pre-parsed canonical syntactic databases, or a **Local `.db` /
     `.conllu` file**.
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
     12 themed one-click packs). Opening any text or pressing `Esc` collapses
     the explorer back to the reader.

2. **Center pane: Interactive Greek Text Reader**
   - **Full-work upgrade banners for seed excerpts:** when viewing a bundled
     excerpt from the seed `greek` corpus (Homer, Herodotus, Sappho, or John),
     the reader displays an upgrade banner with one-click actions to open the
     full text (from `classical-greek-corpus`, `homer-scholia`, or the NT
     Reader). Featured cards on the landing shelf link directly to full works
     whenever `classical-greek-corpus` is cached.
   - **Interlinear & POS toggles:** inline word-by-word lemma, POS, and cleaned
     English glosses drawn from the work's preferred lexica (for example,
     Autenrieth and Cunliffe on Homer, Middle Liddell and LSJ on classical
     prose, Thayer and Abbott-Smith on Biblical Greek), plus optional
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
   - **Local Greek Translator drawer (`Tools` → `Local AI Draft`, `AI DRAFT`):**
     runs `pyaegean-grc-gemma4-12b` privately on your computer against a
     detected loopback server (Ollama `:11434`, LM Studio `:1234`,
     `llama-server` `:8080`) or optional in-process `llama-cpp-python`
     (`GET /api/translate/local/status`, streaming
     `POST /api/translate/local/stream` via SSE with JSON fallback
     `POST /api/translate/local`). When no local model is running yet, the
     drawer opens a **3-step Setup Guide** with one-click SHA-256-verified
     download (`Q5_K_M` 8.0 GB recommended or `Q4_K_M` 6.9 GB smaller via
     `POST /api/translate/local/download` and
     `GET /api/translate/local/download-status`, blocked when started with
     `--offline`), a one-click **Set Up in Ollama** button
     (`POST /api/translate/local/ollama-register`), and a **Check Again**
     button. Everyday controls expose plain-English **Output** (`Translation`
     or `Translation + Study Notes`), **Style** (`Clear Modern` or
     `Traditional / Literary`), and 10 Greek types (from General Classical and
     Homer to Medicine/Science, Church Fathers, and Papyri/Inscriptions), with
     technical server and grounding controls tucked under collapsed **Advanced
     settings**. A dedicated **Study Notes** button
     (`POST /api/translate/local/study-notes`) produces instant offline
     grammar highlights (Smyth/BDF) and key-word meanings with zero AI
     download required. Streaming translations support **Cancel** (preserving
     partial output), **Copy**, and **Save .md**, while scholarly parallel
     translations stay intact and non-loopback `base_url` overrides are
     rejected with HTTP `400`.
   - **Parallel English translations & NT editions:** align cached open-licensed
     English translations inline beneath passages (`aegean library install
     translations`, covering the World English Bible NT, Updated Brenton
     Septuagint with native LXX Psalm numbering, and 584 Perseus Classical Greek
     works including Homer's *Iliad* and *Odyssey*, Herodotus, Thucydides,
     Plato, Aristotle, Sophocles, Euripides, and Xenophon) with range labels
     (such as `1.1–4`), a **Side-by-Side** (`c`) two-column toggle for reading
     Greek on the left and English on the right, and source/license attribution.
     When a passage lacks a cached translation, toggling **Translation**
     displays an explicit banner with a one-click Download button, a `Local AI
     Draft` button, and a `+ Custom Translation` shortcut. Also compare across 9
     Greek NT editions (`compare_editions`) and 13 early manuscript witnesses
     (`01`–`05`, `032`, `P45`–`P75`).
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
   - **Context-aware Lexicon & Strong's inspector:** automatically activates
     already-cached lexica suited to the open work's register or author
     (Homeric: Autenrieth, Cunliffe, Middle Liddell, LSJ; Thucydides: Bétant;
     Xenophon: Mather; NT/LXX: Thayer, Abbott-Smith, Dodson, Extended Strong's;
     Classical/Patristic: Middle Liddell, LSJ) without triggering background
     downloads. On non-Biblical texts, **Hosted Greek Dictionaries** appears
     first with the active register profile badge and hides empty Strong's
     notices. Clicking an active (`✓`) lexicon chip deactivates it
     (`POST /api/lexicon/deactivate`) and preserves that preference across
     subsequent page opens. Frame-narrowed LSJ and Abbott-Smith senses rank
     against syntactic valency context while preserving full entries. External
     Logeion links and an on-demand **Load NT & LXX Concordance** action
     (`word_study`) keep word clicks fast even on high-frequency particles.
   - **Context & exploratory discourse panel:** patristic commentaries matched
     to the current Biblical book (112 Greek commentaries across Chrysostom,
     Cyril, Origen, *Catenae*, and *Patrologia Graeca*), classical work metadata
     and parallel editions, and an on-demand **Analyze Pro-Drop & Anaphora**
     panel (`POST /api/discourse`) displaying heuristic pro-drop subject
     hypotheses, pronoun anaphora links, and entity chains clearly labeled as
     exploratory.
   - **Stats:** token, lemma, and UPOS distributions for the open passage or document.

4. **Linear A Archive overlay (`Linear A` button / shortcut `a`)**
   - Browse and search all 1,721 bundled Linear A inscriptions, 342 signs, and
     PyAegean accounting balance checks offline, or jump directly to any tablet
     by typing its ID (`HT31`, `HT13`, `APZa<3>`) into Quick Jump.
   - Install `lineara-images` (3,397 facsimiles and photographs, ~118 MB) and
     `lineara-commentary` (1,694 Younger commentaries, 42 inline vessel
     drawings, full-text index, and Noto Sans Linear A webfont, ~710 KB) with
     one click inside the overlay; both archives fetch from
     `ryanpavlicek/linearaworkbench` releases with SHA-256 verification.
   - Includes a full-screen lightbox viewer, clickable tablet cross-references
     inside commentary text, a filterable Plate Gallery, and a Sign Inventory
     browser.

---

## Performance & bounded-memory neural reading

When the neural pipeline (`--neural` or the live **Tools** menu toggle) is
enabled, the browser keeps interactive latency and RAM usage bounded:

- **Length-bucketed batched inference:** visible passage sentences run in
  chunks of up to 8 sentences with `length_bucket=True`, keeping exact
  token-level parity across equal-length buckets while speeding up CPU reads.
- **Page caching and cancellation:** enriched pages are cached in memory and
  invalidated automatically whenever NLP engines or active lexica change; rapid
  navigation cancels superseded browser requests via `AbortController` so stale
  pages finish promptly.
- **Isolated lexicon lookups:** inline glosses and word-inspector dictionary
  lookups probe active lexica directly without triggering single-token ONNX
  runs on dictionary misses.
- **Bounded ONNX Runtime memory defaults:** ONNX Runtime sessions disable the
  non-shrinking CPU memory arena, static memory-pattern cache, and intra-op
  worker busy-spinning by default, and cap unset default CPU intra-op threads
  at 4. Override these defaults with `PYAEGEAN_ORT_CPU_MEM_ARENA=1` (opt back
  into the CPU memory arena), `PYAEGEAN_ORT_INTRA_OP_THREADS=<N>` (explicit
  thread count), or `PYAEGEAN_ORT_PROVIDERS` (provider selection).

---

## Security & loopback guarantees

- The server binds **only** to loopback (`127.0.0.1`, `localhost`, or `::1`);
  attempting to pass a non-loopback host raises `ValueError`.
- State-changing and analysis `POST` endpoints (`POST /api/engine`,
  `/api/lexicon/activate`, `/api/lexicon/deactivate`, `/api/library/fetch`,
  `/api/library/remove`, `/api/annotations/edit`,
  `/api/annotations/save-sqlite`, `/api/annotations/export-bundle`,
  `/api/analyze-text`, `/api/scan`, `/api/word`, `/api/diagram`,
  `/api/discourse`, `/api/search/syntax`, `/api/parallels`, `/api/restore`,
  `/api/translate/local`, `/api/translate/local/stream`, `/api/export`) verify
  same-origin loopback `Origin` headers and never delete bundled core data.
- Passing `--offline` disables all remote fetches from the UI and API.

---

## See also

- [`aegean.browser` API reference](https://pyaegean.xyz/api/browser/): Python
  server and JSON payload functions.
- [The CLI](CLI) and [CLI Cheatsheet](CLI-Cheatsheet): `aegean browse` alongside
  the rest of the CLI.
- [Biblical & Koine Greek](New-Testament) and [Greek NLP](Greek-NLP): underlying
  editions, lexica, commentaries, and NLP backends.
