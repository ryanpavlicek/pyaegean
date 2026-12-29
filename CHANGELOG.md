# Changelog

All notable changes to pyaegean are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project follows
[Semantic Versioning](https://semver.org/).

## Unreleased

## 0.87.0 (2026-12-29)

### Added

- **`pyaegean-grc-gemma4-12b` `v3` nine-domain local translator**: published four SHA-256-verified `v3` GGUF exports (`Q4_K_M` 6.90 GiB, `Q5_K_M` 7.98 GiB default, `Q6_K` 9.14 GiB, `Q8_0` 11.83 GiB) on `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf` while preserving all historical `v2` and `v1` files on the same repository. Paired with full six-lexicon (`Dodson`, `Abbott-Smith`, `Cunliffe`, `Autenrieth`, `Middle Liddell`, `LSJ`) and epic/discourse grounding (`0/8,577` broken scaffold glosses), one-shot locked-test qualification (`n = 360` passages across 9 registers and 60 unseen works, `training/results/grc-local-mt-v3-locked-test-qualification-2026-12-29.json`) scores **47.69 chrF++** (+5.41 vs. stock Gemma 4 12B) and **20.68 BLEU** (+6.81 vs. stock) on default `Q5_K_M`, raises unseen `epic_verse` to **45.90 / 14.49** (+0.64 / +0.86 vs. `v2`) and unseen `koine_nt` to **68.99 / 53.30** (+3.66 / +4.68 vs. `v2`), reaches **93.4%** probe fidelity on `Q5_K_M` (**96.7%** on `Q8_0`), formats **27/27** unseen Study Notes with zero raw UD-tag leaks, eliminates empty greedy outputs across all three evaluated quantization tiers (`0/360`), and passes **29/35** (`82.9%`) on `Q8_0` (**27/35** on `Q4_K_M`, **25/35** on `Q5_K_M`) on the 35-case Epic and Cross-Genre philological trap suite with zero numeral errors and zero entity swaps.

### Changed

- **Local translation defaults and prompt version (`aegean.translate`, `aegean.cli._ai`)**: updated `LOCAL_MT_MODELS`, `LOCAL_MT_PROMPT_VERSION` (`"local-mt-v3"`), and generated Ollama `Modelfile` templates to `v3`, pinned `grc_local_mt_v3` in `training/results/published-claims.json` (preserving `grc_local_mt_v2` and `grc_local_mt_v1` as historical provenance), and refreshed `review/MODEL_CARD.md`, `review/review-manifest-v1.json`, `docs/benchmarks.md`, `wiki/Benchmarks.md`, `README.md`, and `wiki/Home.md`.

## 0.86.0 (2026-12-29)

### Ancient Greek Library

PyAegean now reads published editions directly from the [Ancient Greek Library](https://ancientgreeklibrary.github.io/). Search for a work, select an English translation, or save a catalog version for offline use. The Library can publish new works and translations independently of PyAegean releases.

```python
import aegean

release = aegean.agl.refresh()
works = aegean.agl.search("Rhetorius", release=release)
greek = aegean.open("agl:grws.rhetorius_planets", release=release)
verse = aegean.open("agl:John", translation="asv", ref="John.1.1", release=release)
```

- The initial catalog covers 4,493 entries with 1,942 human English selections and 103 separately labeled, opt-in AI draft selections.
- Use `aegean.agl.crosswalk()` to identify related native records and compare parallel editions. Ambiguous identifiers require an explicit edition choice.
- Verified downloads retain source credits, licensing, translation ranges and English-only references. Save the release ID and use `offline=True` to repeat an analysis from the cache.

See the [Library guide](https://pyaegean.xyz/ancient-greek-library/) for examples.

### Linear A research

- The local installer now provides Linear A Workbench 3.4.0 and retains earlier downloads. The bundled corpus preserves all 1,721 inscriptions with revised support labels, numeral readings, transcription lines and object links.
- Offline studies now support evidence review in SQLite, accounting across tablet faces, grouped uncertainty estimates, fraction comparisons and known-script controls. See the [research guide](https://github.com/ryanpavlicek/pyaegean/blob/v0.86.0/docs/linear-a-research.md).

### Greek analysis and translation

- Corrected aorist tag handling for PROIEL and improved accent-insensitive gloss lookup while preserving breathing distinctions.
- Improved contextual glosses for epic Greek, including compounds separated by tmesis.

## 0.85.3 (2026-12-22)

### Fixed

- **Papyrus line 0 preservation (`aegean.browser._service`, `aegean.browser._workspace`, `aegean.cli._bible`)**: preserved `line_no=0` as a distinct `L0` block instead of collapsing zero-indexed documentary papyrus header lines into line `1` across the browser reader, workspace persistence, and CLI helpers.
- **Corpus query boolean coercion and blank filter neutrality (`aegean.analysis.query`, `aegean.io.workbench`)**: preserved JSON booleans when loading saved workbench queries, added explicit `_as_bool()` parsing so string values such as `"false"` and `"0"` evaluate as `False`, and treated empty, whitespace-only, and negated blank filter rows as neutral across all query fields to match the Linear A Research Workbench.
- **Workbench export parity, `workbench-app-v2.1.2` pin, and Linear A facsimile list (`aegean.io.workbench`, `aegean.data`, `src/aegean/data/bundled/lineara/inscriptions.json`, `scripts/check_lineara_workbench_parity.py`)**: pinned `workbench-app` to `workbench-app-v2.1.2` (`sha256: ea21c942...`; `v2.1.1` preserved in `_REMOTE_HISTORY`), preserved empty-word Linear A records with clean empty `lines` lists during `to_workbench` / `from_workbench_export` round-trips, removed two nonexistent facsimile paths (`HTW231c-Facsimile.jpg` and `KNsceau-Facsimile.jpg`) to align with the hosted imagery archive (`3,414` image refs across `1,720` inscriptions with unchanged corpus parity hash), and added media-reference verification to `scripts/check_lineara_workbench_parity.py`.
- **Corpus token count reconciliation and cache isolation (`training/results/corpus-facts.json`, `scripts/check_corpus_facts.py`, `scripts/build_wiki_catalog.py`, `wiki/`)**: reconciled Septuagint (`592,443` tokens) and Greek library collection token counts with the spacing-diacritic tokenizer fix, sped up `scripts/check_corpus_facts.py`, and verified DAMOS cache resolution under custom `PYAEGEAN_CACHE` directories.

## 0.85.2 (2026-12-21)

### Added

- **Unified epic syntax, onomasticon, and discourse grounding (`aegean.translate`, `aegean.greek`)**: added epic syntactic pattern guidance, proper-name onomasticon hints, cross-passage discourse tracking, and contextual homograph disambiguation to offline local translation prompts.
- **Public offline asset and model readiness interfaces (`aegean.data`, `aegean.greek`, `aegean.greek.bible`)**: added `registered_assets()`, `asset_info()`, `neural_offline_status()`, `load_offline_neural_pipeline()`, `GreekPipeline.neural(offline=True)`, `restore_backend_info()`, `lxx_available_books(offline=True)`, and `lxx_book_chapters(book, offline=True)` so downstream tools can verify cached assets, licenses, and ONNX model integrity strictly offline without downloading or constructing sessions.
- **Edition-level collection indexing (`aegean.scripts.greek._collections`, `aegean.greek`)**: added `edition_candidates()`, `ambiguous_tlgs()`, exact `source_key` / `(collection, source_key)` lookup, and `strict=True` mode so colliding TLG editions remain distinct alongside collection-scoped and title lookups.
- **Paired Linear A corpus parity verification (`scripts/check_lineara_workbench_parity.py`)**: added a standalone release check comparing bundled `inscriptions.json`, `manifest.json`, `signs.json`, and built workbench exports across paired checkouts.

### Fixed

- **Workbench local backup concurrency, `workbench-app-v2.1.1` pin, and custom corpus provenance (`aegean.cli._workbench`, `aegean.io.workbench`, `aegean.data`)**: pinned `workbench-app` to `workbench-app-v2.1.1` (`sha256: 57e68a26...`; `v2.1.0` preserved in `_REMOTE_HISTORY`), added strong `ETag`, `If-Match`, and `If-None-Match: *` revision guards (`412 Precondition Failed` on stale writes) under a single file lock, and preserved sanitized `_meta` corpus provenance (`bundled`, `corpusSource`, `script`, `datasetId`, `edition`, `rights`, `sourceUrl`) on export and import without inferring bundled Linear A origin from script alone or leaking local paths.
- **Greek edition routing and per-edition license metadata (`aegean.browser._service`, `aegean.browser._server`, `aegean.browser.static.js.library`)**: routed explicit `source_key` selections directly to the chosen collection edition ahead of cached TEI files, and exposed separate `edition_license` and `collection_license` fields.
- **Classical translation alignment (`aegean.browser._translations`)**: added substantiated reference alignment for Hippocrates (`oath -> 1`), unique rhetorical-section `<Word>.<N>` labels (Andocides), and numeric parent-unit grouping with range labels across Epigrams, Pindar, Pseudo-Plutarch, Epictetus, and Polybius Books 1–5 while leaving structurally incompatible editions unmapped.
- **Septuagint chapter ordering and irregular sections (`aegean.greek.bible._lxx`)**: fixed `Odes` `iva` and `ivb` chapter ordering and inline `load_lxx("Odes iva")` reference parsing alongside `Esth prologue` and gapped chapter sequences.

## 0.85.1 (2026-12-20)

### Fixed

- **Offline lexical scaffolding for local Greek translation (`aegean.translate`)**: unified `_lookup_gloss_offline()` and `_load_cached_lexica_offline()` with Study Notes so `build_local_mt_prompt()` and `translate_local()` use all six cached offline lexica (`cunliffe`, `autenrieth`, `middle-liddell`, `lsj`, `abbott-smith`, and `dodson`) in register-specific order instead of naive semicolon-splitting on raw entries.
- **Dictionary gloss cleaning and 1-hop cross-reference resolution (`aegean.browser._service`, `aegean.translate._local`)**: added 1-hop cross-reference following for `= <lemma>` and `see <lemma>` entries (such as `ἑλώριον -> ἕλωρ` and `μολεῖν -> βλώσκω`), stripped Autenrieth morphological colons and bracketed etymology headers cleanly while preserving full Middle Liddell definitions, filtered Cunliffe/Middle Liddell/LSJ prosodic, tense-form, and bare-citation preambles, skipped single-word ellipsis-truncated snippets, and trimmed concise glosses on word boundaries without dangling tail words.

### Added

- **Optional sliding passage context on `build_local_mt_prompt()`**: added optional, backward-compatible `context_before` and `context_after` parameters so verse and short-passage callers can supply read-only neighboring lines for subject, pronoun, and narrative disambiguation.

## 0.85.0 (2026-12-17)

### Added

- **`pyaegean-grc-gemma4-12b` `v2` nine-domain local translator**: published four SHA-256-verified `v2` GGUF exports (`Q4_K_M` 6.90 GiB, `Q5_K_M` 7.98 GiB default, `Q6_K` 9.14 GiB, `Q8_0` 11.83 GiB) on `ryanpavlicek/pyaegean-grc-gemma4-12b-gguf` while preserving all four `v1` files for prior releases. Expanded coverage across all nine Greek domains (documentary papyri and inscriptions, epic verse, drama, history prose, philosophy and oratory, medical and scientific technical prose, patristics, Septuagint Koine, and New Testament Koine), with one-shot locked-test qualification (`n = 360` passages across 60 unseen works, `training/results/grc-local-mt-v2-locked-test-qualification-2026-12-17.json`) scoring **48.13 chrF++** (+5.85 vs. stock Gemma 4 12B, +1.25 vs. `v1`), **21.30 BLEU** (+7.43 vs. stock, +1.94 vs. `v1`), **96.7%** weighted philological probe fidelity (+13.2 points vs. stock), **27/27** cleanly formatted plain-English Study Notes with zero raw UD-tag leaks or truncations, zero empty outputs, and zero template leaks on the default `Q5_K_M` tier.
- **Automatic empty-completion retry guard**: `translate_local()` and `translate_local_stream()` now perform one automatic low-temperature (`0.15`, `top_p=0.95`, `top_k=20`) retry across both loopback HTTP servers and in-process `llama-cpp-python` if a quantized GGUF emits empty text under greedy `temperature=0.0` decoding.

### Changed

- **Local translation defaults and prompt alignment**: updated `LOCAL_MT_MODELS`, `LOCAL_MT_PROMPT_VERSION` (`"local-mt-v2"`), `LOCAL_MT_SYSTEM_PROMPT`, and generated Ollama `Modelfile` templates to `v2`, and defaulted `style="modern"` (`Clear Modern English`) on `translate_local()`, `translate_local_stream()`, and `aegean ai translate-local --style` (pass `style="traditional"` for `Traditional / Literary English` or `style=None` to omit the style directive).
- **Benchmarks and review kit**: pinned `grc_local_mt_v2` in `training/results/published-claims.json` (retaining `grc_local_mt_v1` as historical provenance), refreshed `review/MODEL_CARD.md`, `review/review-manifest-v1.json`, `docs/benchmarks.md`, `wiki/Benchmarks.md`, `README.md`, and `wiki/Home.md`.

## 0.84.1 (2026-12-16)

### Fixed

- **Neural `[neural]` extra compatibility with `tokenizers` 1.0+**: capped the optional dependency to `tokenizers>=0.20,<1` in `pyproject.toml`, `wiki/Installation.md`, and `packaging/conda-forge/README.md` because `tokenizers 1.0.0` removed the 0.x `Tokenizer.encode`, `encode_batch`, `is_pretokenized`, `Encoding.word_ids`, and truncation-control APIs used by `grc-joint-v4`, `grc-embed-v1`, and `grc-restore-v1`. Added fail-fast version checks with a direct install hint in `_JointModel`, `GreekEmbedder`, and `GreekRestorer`.
- **Type-checker compatibility with `mypy 2.5.0`**: added explicit local `dict[str, Any]` annotations for cached JSON payloads in `aegean.greek.bible` (`_editions.py`, `_lxx.py`, `_witnesses.py`).

### Added

- **Guided local translator setup, style presets, and offline Study Notes**:
  - Added translation style presets (`modern`, `literal`, `traditional`) and optional `study_notes=True` output to `translate_local()`, `translate_local_stream()`, `aegean ai translate-local` (`--style`, `--study-notes`), and the `aegean browse` Local AI Draft drawer.
  - Added guided local-runtime readiness inspection (`local_mt_preflight()`), one-click setup guidance in `aegean browse`, and offline grammatical Study Notes grounded in `grc-joint-v4` parses and bundled/cached lexica.

### Changed

- **12-card Ancient Greek-first browser demo and docs**: expanded the client-side Pyodide showcase at `pyaegean.xyz/demo/` from 6 cards to 12 cards (10 Ancient Greek capabilities plus 2 focused Aegean syllabary cards) and updated `README.md`, `docs/index.md`, and `wiki/Home.md` to lead with Ancient Greek examples.

## 0.84.0 (2026-12-15)

### Added

- **Long-passage chunking and incremental token streaming for local Greek translation**:
  - Added `chunk_greek_passage(text, max_chunk_chars=900)` and `translate_local_stream()` in [`aegean.translate`](src/aegean/translate/_local.py) to split long Ancient Greek inputs along paragraph and sentence boundaries and stream token deltas plus chunk/completion events.
  - Added `--stream` and `--chunk-chars` options to `aegean ai translate-local`.
  - Added SSE streaming endpoint `POST /api/translate/local/stream` in `aegean browse`, with **Cancel** (preserving partial output), **Copy**, **Export .md**, and JSON fallback in the **Local AI Draft** drawer.
- **Offline semantic translation memory (`grc-embed-v1`)**:
  - Added `retrieve_translation_memory()` in [`aegean.translate`](src/aegean/translate/_local.py), `translation_memory=True` on `translate_local()` / `translate_local_stream()`, `--translation-memory` on `aegean ai translate-local`, and a **Translation Memory** toggle plus `TM ready` badge in `aegean browse`. Retrieval runs strictly offline against cached `grc-embed-v1` and cached NT, LXX, and Classical English translation bundles with zero implicit downloads.
- **Historical dataset version pins in `aegean library`**:
  - Added `--version` to `aegean library install` and `aegean library remove`, and updated `aegean library remove --all` to clear historical versioned pins alongside current entries.

### Changed

- **Local translator hardware reliability and URL hardening**:
  - Sent `"reasoning_effort": "none"` alongside `"chat_template_kwargs": {"enable_thinking": False}` in `LocalClient` and `translate_local` / `translate_local_stream` so Ollama Gemma 4 serves translations with thinking output disabled and zero `<|channel>thought` leakage.
  - Raised `probe_local_servers()` default timeout to `2.0s` for reliable cold Ollama `/v1/models` detection and raised `translate_local()` / `translate_local_stream()` default timeout to `240.0s` to accommodate cold 8.57 GB `Q5_K_M` disk loads on slower storage.
  - Validated `base_url` via `_validate_http_url()` inside `_resolve_local_backend()` before probing, rejecting `file://` and other non-HTTP schemes.
- **Unified `aegean library` CLI**: consolidated `aegean data` subcommands (`store`, `versions`) and hints across `quickstart`, `repl`, `doctor`, and shell completions into `aegean library`.
- **Modular zero-build browser frontend**: split the monolithic `src/aegean/browser/static/app.js` into 9 native ES modules (`app.js` plus `js/{core,search,drawers,library,lineara,reading,inspector,events}.js`) served with strict path-traversal guards in `aegean.browser._server`.
- **Focused Pyodide web demo and curated `aegean.greek` facade**: trimmed `docs/demo/` to 6 focused interactive showcase cards and curated `aegean.greek.__all__` to 316 public symbols.

### Removed

- **Terminal UI (`aegean tui`, `[tui]` extra)**: removed in favor of the zero-dependency local visual browser (`aegean browse`) and spreadsheet review workflows (`aegean review`).
- **External NLP framework adapters (`[spacy]`, `[stanza]`, `[cltk]`, `[interop]`, `InteropBundle`, `aegean greek interop`)**: removed in favor of lossless stdlib CoNLL-U interchange (`aegean.io.from_conllu`, `aegean.io.to_conllu`, `aegean greek conllu`) and SHA-256-verified `.zip` research bundles (`aegean.bundle`).
- **Legacy pre-neural Greek NLP backends**: retired `tagger.py`, `neural_lemmatizer.py`, perceptron tagger/parser code paths, the `grc-lemma-neural` remote asset (remote registry is now 61 pinned datasets), and `--tagger` / `--lemmatizer` / `--neural-lemmatizer` / `--parser` / `--greek-variant` / `--neural-variant` CLI flags. Use the default zero-dependency rule/treebank baseline or `grc-joint-v4` (`greek.use_neural_pipeline()`, `--neural`).
- **Speculative Aegean analysis modules**: removed 15 exploratory `aegean.analysis` modules and `aegean analyze hands|hand|dossiers`, retaining the 12 core analysis modules (`accounting`, `align`, `collocation`, `commodity`, `compare`, `distance`, `morphology`, `patterns`, `query`, `significance`, `stats`, `structure`) plus `aegean.scripts.cypriot.analysis`.
- **Non-core visualization, geospatial, serialization, and generic AI wrappers**: removed `aegean.viz` (`aegean plot`, `[viz]`, `[viz-interactive]`), `aegean.geo` (`aegean geo`, `[geo]`, `geo_sites` MCP tool, bundled `geo/site_coordinates.json`; `aegean-mcp` now exposes 30 tools), `aegean.io.rdf` (`ttl`/`jsonld`), `to_parquet` (`[parquet]`), and generic `aegean.ai` wrappers (`ask`, `summarize`, `extract`).

## 0.83.0 (2026-12-15)

### Added

- **Local Ancient Greek-to-English specialist translator (`pyaegean-grc-gemma4-12b`)**:
  - Published four Apache-2.0, SHA-256-verified GGUF quantizations of `pyaegean-grc-gemma4-12b` on Hugging Face (`ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`): `Q4_K_M` (6.90 GiB), `Q5_K_M` (7.98 GiB, default), `Q6_K` (9.14 GiB), and `Q8_0` (11.83 GiB), fine-tuned from `google/gemma-4-12B-it` with 8,192 added polytonic Greek BPE tokens (270,336 tied vocabulary). On a work-disjoint 270-passage locked-test slice across 6 registers and 13 unseen works, `Q5_K_M` scores 46.74 chrF++ (+6.43 over stock Gemma 4 12B) and 20.86 BLEU (+8.50 over stock), with zero empty outputs and zero template leaks.
  - Added [`aegean.translate`](src/aegean/translate/_local.py) local translation helpers (`translate_local`, `build_local_mt_prompt`, `local_mt_models`, `local_mt_path`, `local_mt_status`, `probe_local_servers`, `download_local_mt_model`, `render_ollama_modelfile`, `LOCAL_MT_MODELS`, `LocalMTModelSpec`). Grounded prompts assemble offline `grc-joint-v4` morphosyntactic parses and cached Autenrieth, Middle Liddell, and Dodson lexica with zero implicit network fetches (falling back cleanly to the baseline analyzer when `grc-joint-v4` is absent). Every result returns an `ExploratoryResult` with `exploratory=True`.
  - Added CLI commands `aegean ai translate-local` and `aegean ai local-setup` (including loopback server detection, hardware-tier inspection, atomic SHA-256-verified GGUF download, Ollama `Modelfile` generation, and shell tab completions).
  - Added the **Local AI Draft (Exploratory)** drawer (`Tools` menu and translation banner) and loopback routes (`GET /api/translate/local/status`, `POST /api/translate/local`) in `aegean browse`, keeping scholarly parallel translations untouched and rejecting non-loopback `base_url` overrides with HTTP `400`.
  - Added optional `pyaegean[local-mt]` (`llama-cpp-python`, excluded from `[all]`) for in-process GGUF execution alongside automatic loopback server routing.
  - Added public qualification evidence (`training/results/grc-local-mt-v1-locked-test-qualification-2026-12-10.json`), pinned claims in `training/results/published-claims.json`, model-card documentation in `review/MODEL_CARD.md`, and benchmark tables across `docs/benchmarks.md` and `wiki/Benchmarks.md`.

### Changed

- **Zero-dependency stdlib HTTP for `LocalClient` (`pyaegean[local]`)**: `aegean.ai.providers.LocalClient` now talks directly to local OpenAI-compatible servers (Ollama, LM Studio, `llama-server`, vLLM) using Python's `urllib.request` with zero extra third-party packages (`[local]` extra now installs no dependencies), while preserving backward compatibility when the `openai` SDK is installed.

## 0.82.4 (2026-12-08)

### Added

- **Sidebar discoverability for Linear A Archive in `aegean browse`**: surfaced the bundled Linear A Archive (1,721 inscriptions, 342 signs, facsimiles, and Younger commentary) under both **Featured** and **Corpora** (including corpora autocomplete) in the default left sidebar, alongside the top-bar **Linear A** button (`a`), Quick Jump tablet IDs, and Library Explorer cards.

### Fixed

- **In-overlay Linear A asset download error toast**: replaced an undefined `refreshLibrary()` call inside `fetchLinearAAsset()` in `app.js` with `cachedLibrary` / `explorerData` state sync and `renderLibraryAll()`, added explicit `--offline` and `failed[]` error handling, and pinned executable Node.js contract coverage.
- **Browser security and parser hardening**:
  - Resolved cached Linear A imagery and commentary files strictly through a cached `os.scandir()` directory allowlist (rejecting symlinks that resolve outside the cache directory) so request strings never enter `Path` construction or file I/O sinks.
  - Replaced backtracking title-plus-reference (`_service.py`) and unanchored verse-reference (`transliterate.py`) regular expressions with strictly linear-time `O(n)` parsers, and bounded whitespace quantifiers in `_lineara._TABLET_REF_RE`.
  - Rejected non-loopback `Origin` and `Sec-Fetch-Site: cross-site` headers on loopback `GET` requests in `aegean.browser._server`.

## 0.82.3 (2026-12-08)

### Added

- **Built-in Linear A Archive in `aegean browse`**:
  - Added a dedicated Linear A Archive overlay (top-bar **Linear A** button, shortcut `a`, Library cards, or typing any tablet ID such as `HT31`, `HT13`, or `APZa<3>` into Quick Jump) covering all 1,721 bundled inscriptions, 342 signs, and PyAegean accounting balance checks offline.
  - Added one-click SHA-256-verified downloads from `ryanpavlicek/linearaworkbench` releases for `lineara-images` v2 (3,397 Windows-safe facsimiles and photographs, ~118 MB; v1 kept in `_REMOTE_HISTORY`) and `lineara-commentary` v1 (1,694 Younger commentaries, 42 inline vessel drawings, full-text search index, and Noto Sans Linear A webfont, ~710 KB), expanding the remote registry to 62 pinned datasets.
  - Added a full-screen plate lightbox, sanitized commentary HTML with clickable tablet cross-references, a filterable Plate Gallery, and a Sign Inventory browser.

### Fixed

- **Linear A AB21 (OVIS, sheep) / AB22 (CAP, goat) corpus errata (`#10`)**: corrected inverted sheep/goat readings inherited from `mwenge/lineara.xyz` across 16 bundled Linear A documents (`HT132`, `HT136a`, `HT20`, `HT38`, `HT64`, `KH6`, `KN28a`, `KNWc29`, `ZA9`, `ZA22`, `ZA26a`, `ZA26b`, `PH(?)31a`, `PH(?)31b`, `HTWc3024`, and `KHWc2063`) using directional rules corroborated against SigLA, John Younger's commentary, and GORILA plates, preserving already-correct `transcription` fields and matching `linearaworkbench` `paritySha256` `02285c9b8201faa639c5c7283a80b4a4cac67b6597e956e73a31c4e28e6da0cb`.
- **Quick Jump Open button while Library Explorer is open**: `openTarget()` now dismisses the Library Explorer, Linear A Archive, popovers, and autocomplete menus before opening any target so newly loaded passages appear immediately instead of behind the overlay.
- **Windows browser socket-abort noise**: suppressed expected client-abort socket errors (`ConnectionAbortedError` / `[WinError 10053]`, `BrokenPipeError`, `ConnectionResetError`) in `aegean.browser._server._send_bytes` when rapid navigation cancels an in-flight request.

## 0.82.2 (2026-12-08)

### Changed

- **Browser interface overhaul in `aegean browse`**:
  - Redesigned the top bar with a unified Quick Jump search input (`/` shortcut), inline vector icons, a Sun/Moon theme switcher, Focus Mode (`f`), a keyboard shortcuts modal (`?`), and clear action hierarchy (`Library`, `Scratchpad`, `Engine`, `Export`).
  - Consolidated the reading toolbar into a single row with a segmented view control (`Interlinear`, `Translation`, `Side-by-Side`), `Syntax` and `Scansion` toggles, a compact `Tools` popover with an active-count badge (grouping POS Colors, Uncertainty, Intertextual Parallels, Lacuna Restorer, and Custom Parallel Translation), and an `A-`/`A+` text size stepper.
  - Replaced heavy verse card borders and nested inspector boxes with hairline editorial dividers across warm light and dark paper themes, tucked punctuation cleanly next to words, hid Biblical Strong's markers on non-Biblical texts, and added bottom-right toast notifications with reduced-motion support.
  - Balanced the Library Explorer Shelves view into a 3x3 grid with readiness progress bars, added Resource Type filter pills and color-coded type badges, and cleaned dataset descriptions and license footers.

### Fixed

- **Missing action buttons on installed Library Explorer items**: classified all 66 library items in `aegean.browser._service.library_payload()` so every installed or bundled item displays either a direct action (`Open in Reader`, `Browse Works`, `Activate Lexicon` including `strongs-greek`, companion reader launchers for `nt-editions`/`nt-witnesses`/`nt-translations`/`lxx-translations`/`classical-translations`, `Search Syntax` pre-selected for all 6 canonical syntax databases, or `Engine Settings`/`Semantic Search`/`Open Lacuna Restorer` for NLP models) or an explicit plain-English note for CLI/API and Aegean script assets.
- **Complete Wave 2 syntax database selector and Explorer state sync**: added `apostolic-fathers-syntax`, `patristic-core-syntax`, and `hellenistic-imperial-syntax` to the browser Syntax Search dropdown, and synchronized cached collection card status immediately after installing or removing datasets in the Library Explorer.

## 0.82.1 (2026-12-08)

### Fixed

- **Browser hang on Classical Greek works containing multi-comma lexicon entries (e.g. `δεῖ` in `ogc000115`)**: replaced exponential-backtracking regular expressions in `aegean.browser._service._clean_concise_gloss` (and a sibling grammatical-label pattern in `aegean.ai.grounding._LABEL_ONLY`) with strictly linear-time prefix matching, eliminating CPU lockups when opening Classical works with neural parsing and Middle Liddell / LSJ active.

## 0.82.0 (2026-12-07)

### Added

- **Wave 2 pre-parsed canonical SQLite syntactic databases (`syntax-db-v2`, 6 canonical databases total, 5.10M indexed tokens)**:
  - Hosted and SHA-256-pinned three additional pre-parsed `grc-joint-v4` SQLite syntactic databases (`apostolic-fathers-syntax-db`: 59 works across the 15 Open Apostolic Fathers and 44 Greek OT Pseudepigrapha, 12,902 sentences, 236,250 indexed tokens, `koine_proiel`; `patristic-core-syntax-db`: 16 major Early, Nicene, and Chrysostom Patristic works from Justin Martyr to John Chrysostom, 40,857 sentences, 1,193,707 indexed tokens, `koine_proiel`; `hellenistic-imperial-syntax-db`: 19 major Hellenistic and Imperial Greek works from Polybius, Euclid, and Philo to Plutarch, Epictetus, Marcus Aurelius, Lucian, Pausanias, and Plotinus, 50,345 sentences, 1,499,601 indexed tokens, `agdt_perseus`), expanding the registry to 61 hosted datasets (60 downloadable).
  - Registered `apostolic-fathers-syntax`, `patristic-core-syntax`, and `hellenistic-imperial-syntax` (plus friendly aliases `af-syntax`, `patristic-syntax`, `hellenistic-syntax`, `imperial-syntax`) in `PREBUILT_SYNTACTIC_CORPORA`, the `syntax` library pack (`aegean library install syntax`), `scholar`/`all` staged setup, and `aegean browse` Syntax Search.
  - Added reproducible Wave 2 builders and unpunctuated verse-line segmentation to `scripts/build_syntax_indexes.py`.
- **Side-by-Side two-column translation layout in `aegean browse`**:
  - Added a **Side-by-Side (`c`)** toggle in the browser reading toolbar for displaying Greek on the left and English translations on the right on wide viewports (`>= 980px`), with `localStorage` persistence and Node.js frontend contract coverage.

### Fixed

- **Test isolation for process-global lexicons**: restored process-global lexicon registry and browser override state after browser and JS contract tests so auto-loaded cached lexicons cannot leak across test modules.

## 0.81.1 (2026-12-06)

### Added

- **Downloadable open-licensed parallel English translation pack (`english-translations-v1`, `translations` pack)**:
  - Hosted and SHA-256-pinned three open-licensed English translation bundles (`nt-translations`: 27-book World English Bible NT, 7,948 verses, Public Domain; `lxx-translations`: 54-book Updated Brenton Septuagint with native LXX Psalm numbering and Nehemiah/Daniel coverage, 27,650 verses, Public Domain / CC0-1.0; `classical-translations`: 584 Perseus Classical Greek English translations in a read-only indexed SQLite database, 79,179 passages including Homer's *Iliad* and *Odyssey*, Herodotus, Thucydides, Plato, Aristotle, Sophocles, Euripides, and Xenophon, CC BY-SA 4.0), expanding the registry to 58 hosted datasets and 12 curated packs (`aegean library install translations`), with `nt-translations` and `lxx-translations` included in `core` setup and `classical-translations` included in `scholar` setup.
  - Added `scripts/build_translations.py` for reproducible rebuilds from pinned BibleNLP and PerseusDL commits.
- **Category-aware automatic lexicon loading and deactivation in `aegean browse`**:
  - Added `recommended_lexica_for_context()` (8 register/author profiles covering NT/Koine, Septuagint, Homeric/Epic, Thucydides, Xenophon, Patristic, generic Biblical, and Classical/Literary texts) to automatically activate already-cached lexicons matching the open work without triggering background downloads.
  - Added `POST /api/lexicon/deactivate` and clickable active (`✓`) lexicon chips in the browser inspector so manual deactivations persist against re-auto-activation.

### Changed

- **Honest browser Translation toggle and inline range display**:
  - Updated `aegean browse` to align verse, section, Stephanus, and line-range translations (`1.1–4`, `1.5–9` on Homer; `1.1.0` to `1.1.pr` on Herodotus) inline beneath passages with a compact source and license bar, and to display an explicit status banner with a one-click Download button and `+ Custom Translation` shortcut whenever a passage has no cached translation.
- **Clean interlinear gloss extraction and context-aware Lexicon inspector**:
  - Cleaned interlinear dictionary glosses across Autenrieth, Cunliffe, Middle Liddell, and LSJ by stripping morphological preambles, Greek citation tails, etymology prefixes, and bare grammatical tags before truncating, eliminating garbled glosses on Homeric and classical texts.
  - Reordered the right-hand Lexicon inspector to show Hosted Greek Dictionaries with the active register profile badge first on literary works, hide empty Strong's notices on non-Biblical texts, and display clean dictionary glosses in the word hero.

### Fixed

- **Cold-cache autocomplete and search latency**: warmed installed lexicon indexes (`lsj-index`, `middle-liddell-index`, etc.) asynchronously in a background thread inside `aegean browse` search and transliteration endpoints and bounded gloss slicing in `aegean.greek.transliterate`, preventing 10+ second stalls on first keystroke when LSJ is cached locally.

## 0.81.0 (2026-12-06)

### Added

- **Universal predictive autocomplete and Greek title discovery in `aegean browse`**:
  - Added `GET /api/catalog-suggest` and wired real-time predictive autocomplete across all 13 search and filter inputs (Quick Jump, Library Explorer searches and author filters, Greek Works, Perseus/First1K, Commentaries, Corpora, Library datasets, plus Greek Search, Syntax, Restore Lacuna, and Sandbox).
  - Resolved English titles (such as `"Iliad"`, `"Republic"`, `"Nicomachean Ethics"`), Greek titles (`"Ἰλιάς"`), and TLG IDs (`"tlg0012.tlg001"`) directly in Quick Jump, featured cards, and collection loaders, with passage slicing (`"Iliad 1.1-5"`) and full-work upgrade banners on bundled sample excerpts.
- **Automated contract, browser frontend, parity, and usability release checks**:
  - Added `tests/test_contract_invariants.py`, `tests/test_browser_js_contract.py` (executing `app.js` in Node.js against a live loopback server), cross-surface transliteration/reference/TUI parity guards in `tests/test_propagation_parity.py`, and `scripts/smoke_release_usability.py`.

### Changed

- **Bounded memory and fast neural reading in `aegean browse` and `aegean.greek`**:
  - Disabled ONNX Runtime's non-shrinking CPU memory arena, static memory-pattern cache, and thread busy-spinning by default (opt-in via `PYAEGEAN_ORT_CPU_MEM_ARENA=1`), capped unset default CPU intra-op threads at 4, and eliminated double-parsing `lemma-lookup.json` at model startup.
  - Batched browser neural sentence analysis with length bucketing (`batch_size=8`), preserved enjambed literary sentences, isolated lexicon glossing and word-inspector lookups from active neural sessions (zero single-token ONNX calls on dictionary misses or word clicks), added bounded page caching with disk/engine invalidation, skipped redundant engine reloads, collected memory on disable, and wired `AbortController` request cancellation in `app.js`.
  - Indexed `resolve_collection_work()` in O(1), added fast `_meta` metadata extraction for `aegean info` and `aegean cite` on cached multi-million-token Greek collections, and lazy-loaded CLI export/fetch tables to cut CLI startup latency.
- **Documentation, wiki guides, and notebooks**:
  - Documented `aegean.greek.transliterate`, English and Greek collection work lookup with `ref=` slicing, universal browser autocomplete and bounded-memory neural reading, and `aegean setup` across `docs/api/`, `wiki/`, and `notebooks/getting-started.ipynb`; aligned dataset counts (55 hosted datasets) and lexicon tables (including Thayer, Bétant, and Mather & Hewitt).

### Fixed

- **Browser frontend and HTTP routes**: fixed `apiGet(url, params)` query parameter serialization in `app.js`, validated psalm direction in `/api/bible/psalm`, and mapped uncached syntax DB requests on `/api/search/syntax` to HTTP 503.
- **Biblical Greek, NT, and LXX**: accepted colon verse notation (`1:1-18`, `1:1-2:5`) in NT references; fixed LXX full-range (`1.1-1.5`, `15.58-15.60`) and cross-chapter (`1.30-2.2`) selection; unified Latin transliteration across `search_lxx`, `strongs_entry`, `word_study`, and `aegean bible search --corpus lxx`; added inflected LXX lemma matching and `ConcordanceHit.corpus`; normalized lunate sigma (`θϲ`, `ΘϹ`) and combining overlines (`θ̅ς`) in `expand_nomen_sacrum`; stripped whitespace in `DodsonLexicon.by_strongs`; rejected booleans and negative limits across biblical APIs; and validated witness options before cache checks.
- **Greek philology and NLP**: guarded empty strings and pure punctuation in `lemmatize_sourced` and `joint`; fixed Smyth §144 position length and macron/breve handling in `prosody` and `meter`; blocked accented elisions (`Δί'`, `ἄλλ'`, `πάρ'`) from matching proclitics in `sandhi`; fixed 3sg optative `-οι`, perispomena, and `-ει` stems in `accent_law`; restricted dative iota-subscript checks to final characters (`ζῷα`, `τραγῳδία`, `ᾠδή`), restored final `ς` on fallback lemmas, and added fem. gen. sg. `-ας` and 3sg subjunctive `-ῃ` in `morphology`; normalized elision marks in `TreebankLexicon`; accepted NumPy scalar dtypes in `confidence`; fixed inflector key cleaning and attestation-rank ordering (`λόγοις` ranked first for dative plural); fixed Koine post-nasal `γγ` (`/ŋɡ/`); added enclitic `εἰμί` forms to `pos`; accepted `list[TokenRecord]` and comma predicates (`[deprel=obj, Case=Acc]`) in `syntactic_search` and `discourse`; added velar nasal assimilation (`συν` + velar -> `συγ-`) in `_v4_codec`; and normalized NFC keraia `U+02B9` in `profile`.
- **Core, Aegean scripts, analysis, and storage**: enforced `script_id == "cypriot"` in Cypriot analysis helpers; fixed `keyness()` zero-count sign inversion with size-proportional smoothing; parsed abbreviated century periods (`"5th c. BCE"`, `"5th–4th c. BCE"`) in `viz.parse_period`; rejected vacuous single-pair Procrustes leave-one-out; validated `Corpus.from_dict`, `Corpus.from_records`, and `FilterRow.connector`; blocked path traversal in `load_bundled_json`; stopped `FileLock.is_locked` from creating empty `.lock` files; fixed multi-chapter `library.missing_for_bible` checks; added word-boundary NC detection in `is_redistributable_license`; added `VINa`/`VINb`/`*OLIV+TU` commodity recognition; capped `sigla.unmarshal` recursion depth; and added TSV support in `io.from_csv`.
- **CLI, TUI, REPL, and MCP**: rejected combining explicit targets with `--all` on `data remove` and `library remove`; checked `review merge --on-conflict error` before writing output; enforced non-negative numeric bounds across all 135 CLI commands and strict MCP tools; flushed `aegean workbench` startup output; validated `aegean tui --review` paths upfront; fixed `analyze cooccur` on Greek corpora, batched `greek lemmatize --neural`, skipped redundant neural reloads in `_activate`, and pre-validated arguments before loading ONNX models; passed `markup=False` to raw TUI data panes to prevent Leiden bracket crashes and tag stripping; and synced REPL completions and counts.

## 0.80.0 (2026-12-06)

### Added

- **Real-time predictive Latin-to-Greek transliteration (`aegean.greek.transliterate`, CLI, MCP, and `aegean browse`)**:
  - Added pure-stdlib phonetic and Beta Code Greek conversion plus sub-millisecond prefix completion (`GreekSuggestion`, `greek_phonetic_skeleton`, `latin_to_greek`, `suggest_greek`, `resolve_greek_query`, `clear_transliteration_cache`) over the bundled Dodson lexicon and any cached lexica on disk, with zero network I/O.
  - Wired automatic Latin-to-Greek query fallback into `aegean.greek.lexicons` (`gloss`, `entry`), `aegean.greek.koine` (`gloss_nt`, `lookup_nt`), `aegean.greek.bible.search_bible` (`lemma`/`text`), `aegean.greek.syntactic_search` (`lemma=`/`form=`), and `aegean.search.search_text` (Greek corpora only; Aegean syllabic corpora remain untouched).
  - Added `aegean greek transliterate` (`--mode`, `--suggest`, `--limit`/`--top`, `--json`), MCP `greek_transliterate` (bringing `aegean-mcp` to 31 tools), and real-time predictive autocomplete popovers (`GET /api/transliterate-suggest`) across Search, Syntax (`lemma=`/`form=`), Restore Lacuna (preserving `[...]` Leiden brackets), and Sandbox inputs in `aegean browse`, plus a transparent lexical search auto-resolve banner.
- **One-stop staged setup (`aegean setup`, `aegean library install --all`, `aegean.library.setup`, MCP, and `aegean browse`)**:
  - Added `aegean._setup` and re-exported `SETUP_PROFILES`, `SETUP_STAGES`, `SetupStage`, `SetupStagePlan`, `SetupPlan`, `SetupResult`, `setup_plan()`, and `setup()` on `aegean.library` to download all 54 hosted downloadable assets in 8 predetermined stages (`lexica`, `aegean`, `biblical`, `models-core`, `syntax`, `corpora-literary`, `corpora-documentary`, `extras`), skipping verified files so interrupted runs resume cleanly and skipping bring-your-own slots (`linearb-corpus`) as `byo-manual`.
  - Added top-level `aegean setup` (`--profile core|scholar|all`, `--exclude-nc`, `--dry-run`, `--force`, `--json`), `aegean library install --all`, read-only MCP `library_setup_plan`, and a **One-Stop Staged Setup** panel with live progress and cancellation inside `aegean browse` (`GET /api/setup/plan`).
- **Collapsible full-width Library Explorer in `aegean browse`**:
  - Added an expandable six-tab Library Explorer (**Traditions & Collections**, **Authors & 3,844 Works**, **Biblical & Commentaries**, **Perseus & First1K**, **All Datasets**, and **Curated Packs**) with multi-facet shelf, period, category, status, and license-tier filtering, clickable spotlight authors, A–Z strips, and instant passage opening.
- **Three additional hosted Ancient Greek lexica (`grc-lexica-v2`) and canonical reference ranges**:
  - Added SHA-256-pinned hosted indexes for Thayer's Greek-English Lexicon of the New Testament (`thayer-index`), Bétant's Lexicon Thucydideum (`betant-index`), and Mather's Glossary of the Greek New Testament (`mather-index`), expanding the registry to 55 hosted datasets and 9 lexica (8 hosted plus bundled Dodson).
  - Added Stephanus and Bekker milestone range addressing and alphanumeric verse-line parsing across Perseus and First1KGreek literary work loaders.

### Changed

- **Benchmarks and documentation prose**:
  - Placed plain-English metric definitions and headline numbers near the top of `docs/benchmarks.md`, tightened README benchmark summaries, and refreshed `NOTICE` digests in `review/review-manifest-v1.json`.

### Fixed

- **Stale unstamped `grc-joint-v3` cache refresh**: invalidated legacy unstamped `grc-joint-v3` local caches cleanly when upgrading to `grc-joint-v4`, eliminating silent neural pipeline load failures in `aegean browse` and Python sessions.
- **Unhosted BYO dataset cards in `aegean browse`**: hid the broken Download button on unhosted bring-your-own slots such as `linearb-corpus` and displayed explicit import/DAMOS guidance instead.
- **Negated NonCommercial license classification**: stripped negated clauses (such as `"zero NonCommercial"`) when classifying licenses in both `aegean._setup` and `aegean.browser._service`, keeping `classical-core-syntax-db` properly classified as CC BY-SA 4.0 under `--exclude-nc` and license-tier filters.

## 0.79.0 (2026-12-05)

### Added

- **Pre-parsed canonical Greek syntactic SQLite databases (`syntax-db-v1`, `syntax` library pack)**:
  - Hosted and SHA-256-pinned three ready-to-query SQLite syntactic databases (`nt-syntax-db`, `lxx-syntax-db`, `classical-core-syntax-db`; `2,169,511` total indexed tokens across `83,925` sentences, built reproducibly by `scripts/build_syntax_indexes.py` with `grc-joint-v4`, the bundled weighted OOV lemma reranker, Schema-2 literary calibration, SQLite FTS5, and materialized `syntactic_tokens` indexes):
    - `nt-syntax-db` (`~27.5 MB` `tar.gz`, `~181.5 MB` unpacked): 260 Greek New Testament chapters (`6,707` sentences, `157,608` indexed tokens, `koine_proiel`, preserving Nestle 1904 Strong's numbers, verse refs, gold morphology, and Dodson glosses).
    - `lxx-syntax-db` (`~99.6 MB` `tar.gz`, `~677.4 MB` unpacked): complete 56-book Swete Septuagint (`1,149` chapters, `25,910` sentences, `675,003` indexed tokens, `koine_proiel`).
    - `classical-core-syntax-db` (`~205.1 MB` `tar.gz`, `~1.33 GB` unpacked): 37 canonical CC BY-SA 4.0 Classical Greek works from Homer to Aristotle and the Attic Orators (`51,308` sentences, `1,336,900` indexed tokens, `agdt_perseus`).
  - Added `PREBUILT_SYNTACTIC_CORPORA`, `syntax_db_path()`, and `syntax_db_status()` (lazily re-exported from `aegean.greek`), transparent prebuilt corpus resolution (`"nt-syntax"`, `"lxx-syntax"`, `"classical-core-syntax"`) and `offline=False` support on `search_syntax()`, `profile_valency()`, and `compare_valency()`, CLI `--list-corpora` and `--offline` options on `aegean greek syntax-search` and `aegean greek valency`, browser Syntax Search dropdown integration, and the `syntax` pack in `aegean.library` (bringing the library to 52 hosted datasets and 11 named packs).

### Changed

- **Cross-Python portable syntactic indexes and SQLite query planner optimization (`aegean.greek.syntactic_search`)**:
  - Replaced Python-version-specific `unicodedata.unidata_version` index stamps with portable `"syntactic-2;fold=greek-nfd-v1"` (while remaining compatible with existing v2 `unicode=` stamps), so prebuilt SQLite syntactic indexes remain `current` across Python 3.10 through 3.14.
  - Pinned correlated child `EXISTS` subqueries in `_candidate_sentences_sql()` with `INDEXED BY idx_syntactic_sent`, avoiding full-table lemma-index scans on high-frequency words such as `ὁ` and speeding up `@articular_infinitive` queries on the pre-parsed NT database by over 600x.
- **Streamlined front-door README and wiki organization**:
  - Rewrote `README.md` in plain English with clearer audience pathways and highlighted `grc-joint-v4`'s UD Ancient Greek (Perseus) benchmark results near the top, moving extended CLI and API walkthroughs into dedicated wiki pages.

## 0.78.0 (2026-12-05)

### Added

- **Exploratory Ancient Greek epigraphic and papyrological lacuna restorer (`grc-restore-v1`, `aegean.greek.restore`, dataset `grc-restore`, `[neural]` extra)**:
  - Shipped the opt-in torch-free two-graph ONNX encoder-decoder (`grc-restore-v1`, `~134 MB` / `128.1 MiB` `tar.gz`, `140.8 MiB` uncompressed across `encoder.onnx` `131.9 MiB` and `decoder.onnx` `8.9 MiB`, quantized weight-only with 8-bit `MatMulNBits` plus per-row int8 BPE embeddings and pure IEEE-754 fp32 activations, SHA-256 pinned in `aegean.data._REMOTE["grc-restore"]` and tracked in `aegean.library` and `aegean doctor`).
  - Pairs a GreBerta-512 context encoder and a 3-layer 97-character local boundary encoder (48 characters per side with direct boundary-edge conditioning) with a 4-layer exact-length countdown autoregressive character decoder (`296`-token canonical NFC Greek character vocabulary, `284` output tokens), guaranteeing 100.0% exact character-length compliance over 1 to 20 NFC characters across four domains (`unknown`, `papyrus`, `epigraphy`, `diplomatic_upper`).
  - Serialized safely with a per-model `RLock` and sharing `aegean.greek._ort`, with strict SHA-256 and canonical `manifest_sha256` verification, strict `offline=True` cache resolution, and mandatory `exploratory=True` / `EXPLORATORY_RESTORATION_NOTE` provenance on every `RestorationResult` and `RestorationCandidate`.
  - Recorded one-shot canonical CPU locked-test qualification (`training/results/grc-restore-v1-locked-test-qualification-2026-12-04.json`, `5,725` document- and Trismegistos-ID-disjoint strictly attested `certain`-only spans / `42,846` target characters across DDbDP papyri and I.Sicily, IOSPE, Aphrodisias IAph2007, and EDH, plus a matched `1,000`-span diplomatic uppercase view; zero NC corpora and zero editorial restorations): **55.05% polytonic CER / 37.40% Top-1 / 47.86% Top-5 / 45.28% Top-5 oracle CER / 0.2139 ECE** (**51.91% folded CER / 48.59% folded Top-5**) vs. 70.95% CER / 25.68% Top-1 / 29.07% Top-5 for the exact-length 5-gram lexical baseline (`100.00%` CPU vs. CUDA EP top-1 and top-5 parity, `0.00 pp` CER drift; diplomatic uppercase `56.87%` CER / `42.10%` Top-5 vs. `88.20%` / `6.20%` lexical).
  - Added public APIs re-exported lazily from `aegean.greek`: `GreekRestorer`, `RestoreManifest`, `GreekRestoreVocab`, `RestorationCandidate`, `RestorationResult`, `RestorerNotLoadedError`, `RestoreBundleError`, `RESTORE_DATASET`, `RESTORE_DOMAINS`, `MAX_LACUNA_LENGTH`, `DEFAULT_BEAM_SIZE`, `DEFAULT_TOP_K`, `CONTEXT_GAP_TOKEN`, `EXPLORATORY_RESTORATION_NOTE`, `fold_greek_epigraphic`, `make_diplomatic_uppercase`, `parse_leiden_lacuna`, `length_constrained_beam_search`, `use_restorer`, `get_restorer`, `disable_restorer`, `restore_backend_info`, `restore_lacuna`, and `restore_leiden`.
- **CLI and visual browser lacuna restoration workspace (`aegean.cli`, `aegean.browser`)**:
  - Added `aegean greek restore` supporting Leiden-bracketed lacunae (`[....]`, `[4]`, `[..4..]`), explicit `--left`/`--right`/`-L/--length`, `-d/--domain`, `--diplomatic`, `-b/--beam`, `-k/--top/--limit` (`0 = all beam hypotheses`), `--status`, `--offline`, `-o/--output`, and `--json`, with REPL and shell tab completion.
  - Added `GET /api/restore/status` and `GET`/`POST /api/restore` to `aegean browse`, with an interactive **Restore Lacuna** drawer carrying a prominent `EXPLORATORY` warning banner, domain and diplomatic controls, active-passage loading, calibrated confidence bars, inline Leiden previews, and one-click Leiden copy.

### Changed

- **Registry, documentation, and review kit updates**:
  - Expanded the hosted dataset catalogue to 49 SHA-256-pinned remote assets (6 neural model bundles) across `aegean.library`, `aegean doctor`, MCP `library_status`, `scripts/surface-manifest.json`, `review/MODEL_CARD.md`, `review/DATA_CARD.md`, `review/README.md`, `review/review-manifest-v1.json`, `docs/`, `wiki/`, and `training/README.md`.

## 0.77.0 (2026-12-04)

### Added

- **Dense Ancient Greek semantic & intertextual encoder (`grc-embed-v1`, `aegean.greek.embed`, dataset `grc-embed`, `[neural]` extra)**:
  - Shipped the opt-in torch-free ONNX bi-encoder (`grc-embed-v1`, `~115 MB` / `110.1 MiB` `tar.gz`, `128 MB` / `121.7 MiB` uncompressed int8-weight + int8-embedding `model.onnx`, SHA-256 pinned in `aegean.data._REMOTE["grc-embed"]` and tracked in `aegean.library` and `aegean doctor`).
  - Produces unit-normalized 768-dimensional embeddings with Matryoshka truncation at `128`, `256` (default sidecar dimension), `384`, and `768`, serialized safely with a per-model `RLock` and sharing the unified ONNX Runtime execution provider resolver (`aegean.greek._ort`).
  - Recorded one-shot CPU locked-test qualification (`training/results/grc-embed-v1-locked-test-qualification-2026-12-03.json`, `6,531` work-disjoint pairs, `6,483`-passage gallery, zero train/dev/test overlap): **0.7955 MRR@10 / 73.60% R@1 / 87.21% R@5 / 90.86% R@10 / 0.8230 nDCG@10 / 98.22% hard-negative win** vs. 0.2086 MRR@10 for the diacritic-folded TF-IDF lexical baseline (`256d` retains `0.7868` MRR@10, 98.9% of `768d`; fp32 PyTorch vs. quantized CPU ONNX mean cosine `0.9996`, batch-1 vs. batch-8 `1.0000`, CPU vs. CUDA `1.0000`).
  - Added public APIs re-exported lazily from `aegean.greek`: `GreekEmbedder`, `EmbedManifest`, `SemanticHit`, `ParallelHit`, `SemanticIndexStatus`, `use_embedder`, `get_embedder`, `disable_embedder`, `embed_backend_info`, `embed_texts`, `embed_text`, `semantic_similarity`, `build_semantic_index`, `semantic_index_status`, `semantic_index_path`, `clear_semantic_cache`, `semantic_search`, `fuse_rrf`, `find_parallels`, and `highlight_greek_overlap`.
  - Added atomic `float16` SQLite vector sidecar caching under `PYAEGEAN_CACHE/embed/` (512 bytes per passage at `256d`, invalidated automatically on source or model digest changes).
- **Hybrid RRF search, CLI commands, and browser Intertextual Parallels workspace (`aegean.search`, `aegean.cli`, `aegean.browser`)**:
  - Extended `aegean.search.search_text()` and `search_corpus()` with `mode="lexical" | "semantic" | "hybrid"` (default `"lexical"` unchanged; `"hybrid"` fuses SQLite FTS5 lexical hits and dense `grc-embed-v1` cosine hits via Reciprocal Rank Fusion so both verbatim quotations and conceptual or cross-lingual parallels surface).
  - Added `--mode` and `--dim` to `aegean find`, plus three Greek CLI commands (`aegean greek embed`, `aegean greek parallels`, `aegean greek index-semantic`) with REPL and shell tab-completion support.
  - Added `GET /api/embed/status`, `GET /api/search?mode=...`, and `GET`/`POST /api/parallels` to `aegean browse`, with a Search mode switcher and an inline **Intertextual Parallels** drawer displaying side-by-side shared Greek content-stem diff highlighting (`<mark class="par-shared">`).

### Changed

- **Documentation, review kit, and notebook staleness sweep**:
  - Updated `review/MODEL_CARD.md`, `review/DATA_CARD.md`, `review/README.md`, `training/README.md`, `docs/`, `wiki/`, and all five Jupyter notebooks for `grc-joint-v4`, `grc-embed-v1`, 48 hosted datasets, and the v0.76.0 philology workbench features; refreshed `review/review-manifest-v1.json`.
  - Fixed broken CLI snippets (`aegean greek handout` positional source in `wiki/CLI.md`, `aegean db annotate` flags in `wiki/Recipes.md`, and `aegean bible read` in `notebooks/walkthrough-nt-koine.ipynb`) and corrected `strongs-greek` license and `nt-witnesses` size echoes in `wiki/Data-and-Provenance.md`.

### Fixed

- **`aegean.search.search_text` `Path` targets**: accepted `pathlib.Path` directly for `target=` alongside `str` across all search modes.
- **`aegean.greek.find_parallels` `top_k=0`**: honored `top_k=0` (`aegean greek parallels --top 0`) to return all parallels above `min_similarity` and rejected negative values cleanly.

## 0.76.0 (2026-12-01)

### Added

- **Morpho-syntactic corpus search and cross-register verb valency profiling (`aegean.greek.syntactic_search`, `aegean.db`, `aegean db index-syntax`, `aegean greek syntax-search`, `aegean greek valency`)**:
  - Materialized, trigger-invalidated SQLite syntactic index (`build_syntactic_index`, `syntactic_index_status`) storing normalized morphological features (`COLLATE NOCASE` B-tree indexes), dependency heads, and parent/child fields with read-only full-scan fallback.
  - Structural tree matcher (`SyntacticNode`, `parse_syntax_query`, `search_syntax`) with backtracking distinct-child matching, UD base-relation matching, negative constraints, and 9 named scholarly patterns (`@genitive_absolute`, `@articular_infinitive`, `@accusative_infinitive`, `@periphrastic`, `@conditional_protasis`, `@purpose_clause`, `@indirect_statement_hoti`, `@dative_instrumental`, `@verb_with_preposition`).
  - Verb valency profiler and cross-register comparator (`profile_valency`, `compare_valency`) extracting canonical voice and complementation frames (`obj[Case]`, `iobj[Case]`, `obl[prep+Case]`, `ccomp[mark]`, `xcomp[Inf|Part]`, `intransitive`) with share matrices and exact log-likelihood `G2` / `p` statistics.
- **Deterministic Greek grammatical construction recognition and lexicon sense narrowing (`aegean.greek.constructions`, `aegean greek constructions`)**:
  - Maps `grc-joint-v4`, UD, and AGDT dependency trees into 23 canonical construction kinds across 16 Smyth and BDF families (`recognize_constructions`, `CONSTRUCTION_CATALOG`): genitive and accusative absolutes, articular/complementary/AcI infinitives, circumstantial/supplementary/attributive/substantive participles, periphrastic tenses, four conditional classes, purpose/result/`ὅτι` clauses, attributive vs. predicative adjective position, substantive adjectives, and dative of possession, agent, and means/manner (with Perseus vs. PROIEL Aorist/Perfect disambiguation and multi-value UD feature handling).
  - Deterministic LSJ and Abbott-Smith sense narrowing (`extract_valency_context`, `narrow_lexicon_senses`) matching parsed argument frames (`c. gen.`, `c. dat.`, `c. acc.`, `c. inf.`, prepositions, voice) with parent-level LSJ voice heading inheritance while preserving all senses.
- **Zero-dependency SVG dependency and clause-indentation diagrams (`aegean.greek.diagrams`, `aegean greek diagram`)**:
  - Pure-stdlib SVG dependency arc renderer (`render_dependency_svg`) with `light`, `dark`, and monochrome `print` themes, crossing-arc lane packing, construction brackets, and calibrated uncertainty rings.
  - Clause-indentation phrasing trees (`build_clause_tree`, `render_clause_diagram_text`, `render_clause_diagram_svg`) and self-contained HTML / Jupyter `_repr_svg_()` and `_repr_html_()` renderers (`diagram_sentence`, `render_sentence_html`).
- **Zero-dependency scholarly handout and commentary exporter (`aegean.io.scholarly_export`, `aegean greek handout`)**:
  - Exports annotated passages and corpora to XeLaTeX/LuaLaTeX (`.tex`), Markdown (`.md`), pure-stdlib OOXML Word (`.docx`), and BibTeX (`.bib`) in `interlinear` and `commentary` templates (`export_latex`, `export_markdown`, `export_docx`, `export_bibtex`, `export_scholarly_handout`).
- **Interactive scholarly workspace in `aegean browse` (`aegean.browser`)**:
  - Added calibrated-confidence uncertainty highlighting (`Uncertainty` toggle / `u`, strictly Schema-2 calibrated probabilities), Arcs/Clause Tree SVG switcher with clickable Smyth/BDF construction chips and SVG/HTML downloads, frame-narrowed LSJ/Abbott-Smith senses in the Lexicon tab, exploratory discourse panel in the Context tab, Syntax/Constructions search mode with preset chips, and extended LaTeX/Markdown/DOCX/Commentary/BibTeX/HTML/SVG exports.
  - Added inline click-to-edit annotation forms with `aegean.io.review`-aligned reviewer provenance (`reviewer`, UTC `reviewed_at`, `lemma_source="user"`, `review_history`) persisted transactionally to SQLite (`POST /api/annotations/save-sqlite`, with symlink/schema preflight and FTS5 updates) or downloaded as verified `aegean-research-bundle/1` `.zip` archives (`POST /api/annotations/export-bundle`).
- **Exploratory cross-sentence discourse tracking and translation fidelity harness (`aegean.greek.discourse`, `aegean.translate.eval`, `aegean greek discourse`)**:
  - Rule-and-salience cross-sentence pro-drop subject resolution (including Attic neuter plural agreement and curated impersonal verb exclusion), relative/reflexive/personal/demonstrative anaphora linking, and entity chains (`track_discourse`, `render_discourse_report`, explicitly flagged `exploratory=True`).
  - Reproducible multi-register translation fidelity evaluation harness (`DEFAULT_FIDELITY_CASES`, `score_translation_case`, `evaluate_translation_fidelity`, `ConfigDelta`, `render_fidelity_report`) measuring corrections vs. regressions across six philological dimensions with deterministic SHA-256 receipts.

### Fixed

- **Browser pre-parsed dependency loading and security (`aegean.browser`)**: fixed string-encoded `"head"` parsing in `_enrich_tokens_and_sentences` so pre-parsed SQLite corpora render trees and constructions directly; guarded rendered URLs (`safeHref`) against non-`http(s)` URIs; fixed legacy `token_order`-less SQLite updates and cleared editable field removal; distinguished OS `PermissionError` from offline guards in `_server.py`.
- **Biblical bundle cache isolation (`aegean.greek.bible._lxx`, `_editions`)**: keyed in-memory `_LXX_CACHE` and `_EDITIONS_CACHE` by resolved file path, mtime, and size so changing `PYAEGEAN_CACHE` never serves stale bundles from another directory.

## 0.75.0 (2026-11-30)

### Added

- **Next-generation multi-schema joint Greek neural model (`grc-joint-v4`, `aegean.greek.joint`, `aegean.greek._v4_codec`)**:
  - Shipped `grc-joint-v4` as the new default `grc-joint` release asset (`~179 MB` / `171.2 MiB` SHA-256-pinned weight-only int8 + fp16 ONNX bundle; historical `grc-joint-v3` moved to `_REMOTE_HISTORY` and remains readable by existing receipts and Schema-2 calibration entries).
  - Upgraded the joint architecture to domain-adapted GreBerta-512 with 18 output heads: UPOS, 9-position AGDT XPOS, UD FEATS, five PROIEL-schema auxiliary morphological feature heads (`Definite`, `PronType`, `Polarity`, `Reflex`, `Poss`), biaffine single-root MST dependency parsing, and preverb-aware edit-script lemmatization (`PreverbStemCodec`).
  - Added explicit multi-schema conditioning (`schema="agdt_perseus" | "gorman" | "pedalion" | "documentary" | "koine_proiel"`) across `greek.pipeline_conllu()`, `greek.evaluate_on_ud()`, `greek.bootstrap_ud()`, `greek.evaluate_by_genre()`, `_JointModel.analyze_sentence()` / `analyze_batch()`, and `aegean greek eval ud --schema`.
  - Recorded one-shot CPU-sequential locked-test qualification (`training/results/v4-locked-test-qualification-2026-11-30.json`) improving across all six benchmarks over `grc-joint-v3`:
    - **UD Perseus test** (`20,959` tokens): **LAS 86.47** (+0.82), **UAS 90.89** (+0.65), **UPOS 97.36** (+0.34), **XPOS 94.36** (+0.89), **UFeats 96.55** (+0.52), **Lemma 95.02** (+0.75; **95.44** with opt-in weighted OOV reranker). Raw-text end-to-end: **LAS 86.37 / Lemma 94.99 (95.42 +OOV)**.
    - **UD PROIEL test** (`13,314` tokens, out of domain, zero PROIEL training): with `schema="koine_proiel"`, **LAS 74.37** (+10.87), **UFeats 88.10** (+28.67), **UPOS 87.94**, **UAS 82.66**, **Lemma 91.15** (**91.82** +OOV); default `agdt_perseus` schema **LAS 63.64 / UFeats 59.40 / Lemma 91.21**.
    - **Nestle 1904 NT** (`137,303` tokens, out of domain): **UPOS reconciled 89.68** (+2.93), **Lemma 90.20** (+2.24; **90.97** +OOV, +3.01 over `v3`).
    - **PapyGreek regularized** (`22,227` tokens, out of domain): **LAS 81.11** (+1.54), **UAS 86.42**, **UPOS 93.77** (**94.19** with Lever A), **XPOS 83.11**, **UFeats 91.52**, **Lemma 91.32** (**92.39** +OOV).
    - **PapyGreek diplomatic `orig`** (`22,227` tokens): **LAS 79.73** (+2.16, exceeding `grc-joint-v3` on regularized text), **UAS 85.58**, **UPOS 93.16**, **Lemma 88.68** (**90.21** +OOV).
    - **Euripides *Bacchae* tragedy** (`735` tokens, small sample): **LAS 74.15** (95% CI `[69.98, 78.68]`), **UAS 81.36**, **UPOS 92.79**, **UFeats 93.06**, **Lemma 89.25** (**90.20** +OOV).
    - **DBBE Byzantine book epigrams** (`9,191` tokens, tagging only): **UPOS 87.94**, **XPOS 77.34**, **UFeats 86.53**, **Lemma 84.25** (+7.56; **85.39** +OOV, +8.70 over `v3`).

### Changed

- **Bundled `grc-joint-v4` calibration and OOV reranker artifacts (`src/aegean/data/bundled/greek/`)**:
  - Updated `oov_lemma_reranker_v1.json` with development-fitted `grc-joint-v4` OOV weights (`+839` helped / `-74` harmed across `79,462` locked-test tokens, `11.3:1` win/loss ratio, plus `+1,290` / `-231` on the full Nestle 1904 NT).
  - Updated `calibration_registry_v2.json` (38 entries covering both `grc-joint-v4` and historical `grc-joint-v3`) and legacy scalar `calibration.json` (`T_upos = 1.61`, `T_lemma = 1.26`), cutting lemma ECE15 and Brier score across all five locked test folds.
  - Updated `neural-runtime-variants.json`, `annotation_profiles.py`, library metadata, browser/CLI/TUI labels, `published-claims.json`, and documentation to reflect `grc-joint-v4`.

## 0.74.0 (2026-11-26)

### Added

- **Local Greek Visual Corpus Browser (`aegean.browser`, `aegean browse`, TUI `v`)**:
  - Zero-dependency stdlib loopback web server (`aegean.browser.serve()`, `create_server()`, `BrowserServer`) strictly bound to `127.0.0.1` / `localhost` / `::1` with same-origin CSRF guards on state-changing `POST` endpoints, lazy-loaded via `aegean.__getattr__`.
  - Three-pane scholarly reader opening any bundled or cached Greek corpus, all 27 NT books across 9 editions, 56 Swete Septuagint (LXX) books (with Masoretic/LXX Psalm mapping), all 3,844 categorized open-licensed Greek library works, *Patrologia Graeca* (`PG*`), custom Greek / Beta Code input, or local UTF-8 files.
  - Interactive reading tools: toggleable interlinear glosses, curated public-domain and custom parallel translations, hover token + syntactic head/dependent highlighting, parallel Grammar / Lexicon / Context / Stats inspector, Strong's and clickable etymological root trees, multi-lexicon entries (LSJ, Middle Liddell, Cunliffe, Autenrieth, Abbott-Smith, Dodson) with on-demand NT & LXX concordance loading, NT edition collation and early manuscript witnesses, linked Greek patristic commentaries with inline excerpts, metrical scansion across all 10 metres, cross-corpus FTS5 search, live NLP engine toggles, and CoNLL-U / CSV / JSON export.
  - Full visual **Library Manager** tab displaying disk usage, store path, **Datasets** vs. **Packs (10)** segmented views, status and category filters, one-click Download / Install Pack / Open / Activate Lexicon, and two-step Remove (`POST /api/library/remove`, `library_remove_payload`).
  - Wired across CLI (`aegean browse`), TUI (`v` global key and Command Palette entry with clean server shutdown on exit), API docs (`docs/api/browser.md`), and wiki (`wiki/Greek-Browser.md`).
- **Live-verified Pleiades gazetteer expansion & spatial provenance (`aegean.geo`)**:
  - Expanded bundled `site_coordinates.json` from 94 → **144 sites** (78 → **128 Pleiades-aligned** across 9 regions, verified against live `pleiades.stoa.org` JSON records and pinned in `scripts/gazetteer_pins.json`), covering Aphrodisias (`1,437/1,471` docs), Cypriot *IG* XV 1 (`179/180`), Crete, DAMOS Linear B, SigLA, I.Sicily, IGCyr, and EDH.
  - Added backward-compatible `precision` (`"monument"|"site"|"region"`) and `location_role` fields on `SiteCoord`, plus zero-dependency `aegean.geo.unmapped_sites()`.
- **Source-cited Cypriot syllabary lexicon expansion (`aegean.scripts.cypriot`)**:
  - Expanded bundled `cypriot/lexicon.json` from 17 → **52 source-cited entries** verified against bundled Kurion/Marion *IG* XV 1 (CC BY 4.0) inscriptions and Masson's *ICS*, raising `bridge_coverage("cypriot")` from 33/572 (5.8%) → **100/572 (17.5%, 45 distinct forms)** while maintaining **0/193** false positives on Eteocypriot Amathus texts.
  - Added frozen `CypriotLexEntry`, `lexicon_entry()`, `lexicon_entries()`, and trailing sentence-period stripping in Cypriot lookup normalization.
- **Quantitative metrical scansion scoring & offline hard-input coverage ledger**:
  - Added non-raising `aegean.greek.score_scansion()` and `ScansionScore` reporting structural fit, caesura, dactyl ratio, spondaic fifth, resolution count, and lexical-override provenance (`synizesis_used`, `long_by_nature_used`).
  - Added deterministic offline `scripts/build_hard_input_ledger.py` and checked-in `training/results/hard-input-coverage-ledger-v1.json` covering OCR/lenient repair, Leiden/EpiDoc apparatus, crasis/iota-subscript safety, long periodic prose & sentence policies, 5 dialects/genres, and 8-line metrical scansion with explicit unevaluated gaps.
- **Packaging & onboarding**:
  - Added `conda-forge` v1 (`rattler-build`) recipe in `packaging/conda-forge/recipe.yaml` and submission guide in `packaging/conda-forge/README.md`.
  - Added 5-minute 100% offline quickstart notebook `notebooks/quickstart-offline.ipynb`.

### Changed

- **Context-sensitive lexical evidence selection (`aegean.translate._lexical_context`)**:
  - Added `VerbForm=Part`, `Mood=Sub`, and `Mood=Opt` cues, ranked co-occurring morphological construction clusters within a 180-character window, and snapped dictionary excerpts to sense-heading boundaries while preserving exact half-open code-point offsets and `contextual_sense_verified=False`.

### Fixed

- **GPU ONNX Runtime multi-threaded inference race (`aegean.greek.joint`, `neural_lemmatizer`)**:
  - Serialized per-session `InferenceSession.run()` and tokenizer calls with per-instance `RLock` guards (`_JointModel._session_lock`, `_NeuralModel._session_lock`), preventing multi-threaded `CUDAExecutionProvider` stream/arena corruption (`NaN`/`+Inf` arc logits) while preserving full GPU parity (`1,481/1,481` tokens exact vs. CPU).
- **Fresh-cache Septuagint interlinear POS (`aegean.greek.bible._lxx`)**:
  - Threaded `allow_fetch` into `enrich_lxx_interlinear()` so online calls pre-warm Extended Strong's on a fresh cache, and added a local closed-class Koine improper-preposition set (`ἐπάνω`, etc.) for strictly empty-cache offline calls without altering `aegean.greek.pos`.

## 0.73.1 (2026-11-26)

### Added

- **Dedicated Wiki Corpus Catalog**: added a 10-page categorized Corpus Catalog section in `wiki/` listing all 30 corpora and 3,844 open-licensed Greek library works.

### Changed

- **Runtime, TUI, and test/CI efficiency**:
  - Cached full-NT lemma frequency and JSON reads (`scripts/greek/nt.py`, `translate`, `ai/grounding.py`, `greek/rarity.py`: offline `translate.grounding_for()` `2.43 s → <1 ms`), added read-only NT search caching and memoized folding in `greek/bible/_study.py`, and switched `Corpus.copy()` to direct `Token`/`Sign` copying (`aegean.load("lineara")` `80 ms → 38 ms`).
  - Accelerated pure-Python linear algebra in `analysis/{seriation,procrustes,embeddings}.py` using stdlib `math.sumprod`, contiguous Jacobi rotations, and in-place Hotelling deflation.
  - Eliminated an `O(N²)` Textual markup stall in `CorpusList.set_corpora()` (`33.86 s → 0.21 s`), cached Click completion trees in `CommandConsoleScreen`, and added an offline cache guard for inline `PG*` previews in `BiblicalScreen`.
  - Refactored CI and pytest harness (parallelized `pytest -n auto --dist loadgroup`, `COVERAGE_CORE=sysmon` on Python 3.12, split `quality` job, scoped `geo` job, and eliminated ~260 MB of unintended live test downloads), cutting total CI runner time by `3.28×` with unchanged `85.34%` coverage.

### Fixed

- **Real-data SQLite FTS5 search indexing (`aegean.search`)**:
  - Fixed `_iter_json_rows()` to index the hosted *Patrologia Graeca* `dict`-keyed `volumes` schema (in addition to legacy `list` fixtures), restoring `aegean find` / `search_text()` across `PG073` and all 33 PG volumes.
  - Fixed Swete Septuagint (`lxx`) indexing to unwrap nested `books[code]["verses"]` maps into individual verse rows instead of stringifying book dictionaries.
  - Added native FTS5 indexing for DAMOS Linear B tablet `content` and SigLA Linear A sign `attestations` (reconstructing hyphen-joined words).
  - Coerced `Path(source_path)` in `fts_index_path()` so string paths work cleanly, and bumped FTS5 sidecar `_SCHEMA_VERSION` to `"3"` so stale cached sidecars rebuild automatically.
- **Septuagint offline interlinear POS (`aegean.greek.bible._lxx`)**:
  - Updated `enrich_lxx_interlinear()` to prefer curated Strong's part-of-speech metadata and resolved-lemma POS over surface suffix heuristics, fixing unaccented all-caps openings (`ΕΝ → ADP`) and `-ω` preposition/adverb traps (`ἐπάνω → ADP`, `ἀόρατος → ADJ`).

## 0.73.0 (2026-11-26)

### Added

- **3,844 open-licensed Ancient, Classical, Patristic & Byzantine Greek works across 8 categorized release collections (64.35M tokens, 1,414 authors, 8th c. BCE–1453 CE)**:
  - Hosted 8 deterministic, SHA-256-pinned `.json.gz` release assets (`_REMOTE` expanded from 39 → 47 datasets; 100% verified Public Domain, CC BY 4.0, or CC BY-SA 4.0 with full provenance in `NOTICE`, zero NonCommercial or proprietary material):
    - `chrysostom` (`chrysostom-corpus-v1`, 155 works, 3.74M tokens): John Chrysostom complete open Greek corpus (homilies, sermons, biblical commentaries, treatises, and letters).
    - `church-fathers-early` (`church-fathers-early-corpus-v1`, 432 works, 58 authors, 6.22M tokens): Ante-Nicene & Nicene Church Fathers (Athanasius, Basil the Great, Gregory of Nazianzus, Gregory of Nyssa, Origen, Eusebius, Clement of Alexandria, Irenaeus, Justin Martyr, Epiphanius).
    - `church-fathers-late` (`church-fathers-late-corpus-v1`, 280 works, 38 authors, 7.96M tokens): Post-Nicene, Eastern & Byzantine Church Fathers and Saints (Cyril of Alexandria, Theodoret, Maximus the Confessor, John of Damascus, Theodore the Studite, Photius, Symeon the New Theologian, Gregory Palamas).
    - `classical-greek` (`classical-greek-corpus-v1`, 684 works, 246 authors, 5.09M tokens): Archaic & Classical Greek poetry, drama, history, philosophy, oratory, and medicine (Homer, Hesiod, Pindar, Aeschylus, Sophocles, Euripides, Aristophanes, Herodotus, Thucydides, Xenophon, Plato, Aristotle, Demosthenes, Hippocrates).
    - `hellenistic-greek` (`hellenistic-greek-corpus-v1`, 740 works, 587 authors, 4.67M tokens): Hellenistic poetry, history, science, Jewish-Greek literature, and DFHG fragmentary historians (Polybius, Callimachus, Apollonius, Theocritus, Euclid, Archimedes, Diodorus, Philo, Strabo).
    - `imperial-greek` (`imperial-greek-corpus-v1`, 1,078 works, 373 authors, 14.66M tokens): Imperial-era literature, philosophy, medicine, and rhetoric (Plutarch, Galen, Lucian, Josephus, Epictetus, Marcus Aurelius, Cassius Dio, Pausanias, Athenaeus, Sextus Empiricus).
    - `late-antique-greek` (`late-antique-greek-corpus-v1`, 290 works, 82 authors, 11.33M tokens): Late Antique Neoplatonism, rhetoric, poetry, and scholia (Plotinus, Porphyry, Iamblichus, Proclus, Libanius, Julian, Nonnus, Simplicius, John Philoponus).
    - `byzantine-lit` (`byzantine-lit-corpus-v1`, 185 works, 94 authors, 10.68M tokens): Byzantine historiography, literature, and lexicography through 1453 (Procopius, Anna Comnena, Michael Psellus, Eustathius of Thessalonica, Suda, Photius, Niketas Choniates, Constantine VII, George Sphrantzes).
  - Bundled a compact plain-JSON offline work index (`collections_index.json`, 292 KB uncompressed / ~80 KB in the wheel) supporting instant offline discovery via `aegean.greek.collections()`, `aegean.greek.collection_works()`, `aegean.greek.resolve_collection_work()`, `aegean greek collections [COLLECTION]`, and `aegean library search`.
  - Wired work-level loading and diacritic-insensitive FTS5 search directly into `aegean.open("ogc002060")`, `aegean.open("chrysostom:In Matthaeum")`, `aegean.search.search_text(query, "chrysostom" | "ogc002060")`, `aegean greek work ogc002060`, and `aegean.library` (new categories `patristics`, `classical`, `byzantine`; 10 named packs adding `church-fathers`, `ancient-greek`, and `byzantine-pack`).
  - Expanded `patristic_commentaries()` from 86 → **112 indexed Greek patristic biblical commentaries** across 11 Church Fathers and traditions by adding 26 John Chrysostom biblical homily and commentary series (`kind="chrysostom"`, Genesis through Hebrews).
- **First-class Septuagint (LXX) parity & complete 56-book corpus (`lxx-corpus-v2`)**:
  - Published `lxx-corpus-v2` (`sha256: 8efd72c7...`; `lxx-corpus-v1` preserved in `_REMOTE_HISTORY`), adding the missing 56th book **Ecclesiastes** (`Eccl`, `tlg0527.tlg030`, 222 verses) for 29,470 verses and 592,436 word tokens across all 56 Septuagint books.
  - Registered `"lxx"` as a top-level corpus (`aegean.load("lxx")`, `aegean.open("lxx")`, `aegean.open("Gen 1:1-5")`, `aegean.open("MT Ps 23")`).
  - Added inline reference parsing (`load_lxx("Gen 1:1-5")`), Masoretic Psalm numbering (`load_lxx("Ps", ref="23", numbering="mt")` / `aegean bible read Ps 23 --mt`), and automatic offline interlinear glossing (`load_lxx(..., interlinear=True)`, `enrich_lxx_interlinear()`, `aegean bible read Gen 1:1-5 --interlinear`), explicitly tagged `annotation_source="auto-lexicon"`.
  - Unified `search_bible(..., corpus="auto"|"nt"|"lxx"|"both")` (`--corpus` on `aegean bible search`) and `word_study(..., include_lxx=...)` (`lxx_total`, `lxx_scope`, `lxx_by_book`, `lxx_occurrences`) across both Testaments.
  - Split the TUI Biblical screen (`aegean tui` key `b`) into 6 dedicated tabs with separate **Septuagint (LXX)** and **Patristics** tabs, automatic LXX interlinear rendering, and inline John Chrysostom (`ogc*`) and *Patrologia Graeca* (`PG*`) reading/search.

### Fixed

- `aegean.search._resolve_cached_asset(..., offline=True)` now returns the cached path directly via `present_paths()` instead of calling `fetch()`, preventing unintended network downloads when `offline=True` is requested.
- `aegean.greek.bible.search_bible(..., corpus="both")` now balances its hit budget between the New Testament and the Septuagint when `limit > 0`, so common NT words no longer crowd out LXX matches.

## 0.72.0 (2026-11-26)

### Added

- **Multi-script Aegean workbench bridge (`workbench-app-v2.1.0`, `aegean.io.to_workbench_bundle`)**:
  - Pinned `workbench-app` to **`workbench-app-v2.1.0`** (`sha256: 9cdb0e28...`; `v2.0.0` and `v1.6.1` preserved in `_REMOTE_HISTORY`), bundling self-hosted SIL OFL 1.1 Noto Sans fonts for Linear A, Linear B, Cypriot Syllabic, and Cypro-Minoan plus Linear B `to-so` / `o-pe-ro` accounting reconciliation.
  - Added `aegean.io.to_workbench_bundle(corpus, path=None)` emitting a schema-v1 multi-script envelope (`_meta.script`, `inscriptions`, `signs`, `phoneticMap`). Updated `from_workbench_export()` to infer `script_id` from `_meta.script` and attach the matching script sign inventory.
  - Updated `aegean workbench --corpus <id-or-path>` to serve the multi-script bundle at `/api/local/corpus.json` and append `?script=<script_id>` automatically for Linear B, Cypriot, and Cypro-Minoan corpora.
- **Interactive annotation & conflict review in `aegean tui` (`ReviewScreen`)**:
  - Added `ReviewScreen` (`r` key, command palette `"Go to Annotation review"`, and CLI shortcuts `aegean tui --review <csv> [--review <csv> ...] [--corpus <id-or-path>]`) backed by the headless `ReviewSession` adapter (`aegean.tui._review_data`).
  - Loads single review CSVs (`full` and `editable` with `.companion.json` snapshot verification), multi-reviewer conflict merges (`merge_review_tables(..., on_conflict="report")`), and live calibrated-risk queues (`to_review_table(..., priority="calibrated_risk")`).
  - Supports filterable token queues (`all` / `unresolved` / `conflicts` / `flagged`), highlighted sentence context, diplomatic/regularized form display, offline lexicon evidence, and one-key actions (`a` accept, `e` edit fields/note/evidence, `1`/`2`/`3` pick reviewer option on conflict, `d` defer, `x` reject, `n`/`p` next/prev unresolved, `f` cycle filter, `s` save back atomically without mutating immutable snapshot hashes).
- **Portable, reproducible research bundles (`aegean.bundle` & `aegean bundle`)**:
  - Added zero-dependency `aegean.bundle` (`create_bundle`, `inspect_bundle`, `verify_bundle`, `extract_bundle`, `hydrate_bundle`, `is_redistributable_license`) and CLI commands `aegean bundle create|inspect|verify|extract|hydrate` (all supporting `--json`).
  - Produces deterministic `.zip` archives (`aegean-research-bundle/1`) containing SHA-256-verified `manifest.json`, `citations.json` + `CITATIONS.bib` + `CITATIONS.txt`, optional `workbench-state.json`, `review/*` (auto-bundling editable `.companion.json` snapshots), `receipts/*`, and optional `corpus.json.gz`.
  - Enforces a strict non-commercial (NC) license guard by default (`embed_corpus="auto"`): CC BY-NC* and restricted corpora are referenced via a `CorpusReference` retrieval pointer rather than embedded so public research bundles remain redistributable; `embed_corpus="always"` marks `redistributable=False` with an explicit notice.

### Changed

- **Complete 46-page wiki editorial overhaul & staleness cleanup**:
  - Rewrote prose across all 46 pages in `wiki/` to remove hedging and formulaic filler, unified Biblical/New Testament Python examples onto the canonical `aegean.greek.bible` facade (`bible.load_nt`, `bible.nt_books`, `bible.strongs_entry`) and `aegean bible` CLI, and updated version pins and examples to `0.72.0`.
  - Neural inference, calibration, OOV reranking, and evaluation modules are untouched; independent review reproduction (`scripts/reproduce_review.py`) remains bit-for-bit identical.

## 0.71.0 (2026-11-26)

### Added

- **Bidirectional `linearaworkbench v2.0.0` bridge (`aegean workbench` & `aegean.io`)**:
  - Pinned `workbench-app` to **`workbench-app-v2.0.0`** (`sha256: 3ade03b2...`; `v1.6.1` preserved in `_REMOTE_HISTORY`).
  - Upgraded `aegean workbench` with `--corpus <id-or-path>` (serves any pyaegean corpus or local JSON export at `/api/local/corpus.json`), `--site` / `--period` / `--scribe` / `--support` (pre-scoped launch), `--module <id>` / `--doc <id>` (direct deep-link), `--damos` (auto-mounts cached DAMOS Linear B frequencies at `/api/local/damos-corpus.json`), `--state <workspace.json>` (loopback-only `/api/local/backup` `GET`/`PUT` with origin guard and atomic writes), `--dir <path>` (serve a local workbench build), and `--auto-port` (OS-assigned ephemeral port).
  - Added `WorkbenchBackup`, `load_workbench_backup()`, and `save_workbench_backup()` (plus `BACKUP_KIND`, `BACKUP_VERSION`, and `WorkbenchBackup.to_filter_rows()`) to `aegean.io` for lossless round-tripping of workbench workspace backups (`linear-a-workbench-backup` v1: annotations, collections, findings, notes, saved hypotheses, saved queries, tablet categories, custom wordlists, and pins).

### Fixed

- **Linear A cross-repo parity with `linearaworkbench v2.0.0`**:
  - `aegean.scripts.lineara.commodities.is_lexical_word()` now treats `NI` inside hyphenated words as the syllabogram `ni` rather than the figs logogram, recovering 45 clean Linear A lexical words (57 tokens) and fixing `NI = 0` in `build_lb_divergence()`.
  - `aegean.analysis.lb_divergence.build_lb_divergence()` bridges Linear A phonetic values `kwa`/`kwe`/`dza`/`dze`/`dzo` to DAMOS Linear B transliterations `qa`/`qe`/`za`/`ze`/`zo`.
  - `aegean.analysis.structure.classify_structure()` now syncs all 14 attested `LIBATION_WORDS`, uses fraction-aware `parse_value()` for numerals (built-up, vulgar, ASCII, and `≈` readings), and recognizes `KU-RA` and `PO-TO-KU-RO` alongside `KU-RO`.
  - Added `"WE": "we"` and `"WO": "wo"` to bundled `lineara/phonetic_map.json` (50 → 52 entries) and reconciled 4 Cretan site coordinates (`Arkhalkhori`, `Kardamoutsa`, `Psykhro`, `Syme`) in `geo/site_coordinates.json`.
  - `aegean.io.from_workbench_export()` now classifies `script_id="lineara"` tokens through `aegean.scripts.lineara.loader.classify()` (preserving inline erased `𐝫` `ReadingStatus.LOST`, bracketed `UNCLEAR`, logograms, separators, and fractions), attaches `linear_a_inventory()`, and preserves `imageRights` / `imageRightsURL` across round-trips.

## 0.70.0 (2026-11-25)

### Added

- **Declarative corpus catalog (`aegean.core.catalog`)**: Single zero-dependency source of truth (`CORPORA`, `CorpusSpec`, `make_json_corpus_loader()`) driving all 21 registered corpus loaders, `aegean.library` metadata, `aegean.tui.data` browser IDs/blurbs/assets, and `aegean.cli._data` fetch hints — eliminating 11 copy-pasted Greek corpus loader modules and preventing cross-surface drift.
- **Unified diacritic-insensitive full-text search with lazy SQLite FTS5 sidecars (`aegean.search` & `aegean find`)**:
  - Added [`aegean.search`](https://pyaegean.xyz/api/search/) (`search_text()`, `search_corpus()`, `SearchHit`, `fold_greek()`, `fts_index_path()`, `clear_fts_cache()`) building automatic, mtime/size-validated SQLite FTS5 sidecar indexes under `PYAEGEAN_CACHE/fts/` for instant (<50 ms) Greek diacritic-insensitive search across all 33 *Patrologia Graeca* volumes (`patrologia` / `PG073`), the 55-book Swete Septuagint (`lxx`), all 9 Greek NT editions (`nt` / `nt-editions`), epigraphic/literary corpora, DDbDP SQLite papyri, Perseus/First1KGreek works, and local `.json`/`.json.gz`/`.db` files.
  - Added `aegean find QUERY [TARGET]` CLI command (`--book`, `--edition`, `--limit`, `--exact`, `--offline`, `--json`) wired into the REPL/TUI predictive completion engine (`aegean.cli._complete`).
- **Unified Python front door & fluent `Corpus` API**:
  - Added `aegean.open(spec, *, ref=None, edition=None, offline=False)` (`aegean.core.resolve.open_corpus`) resolving registered corpora, *Patrologia Graeca* volumes (`PG073`), Perseus/First1KGreek CTS work IDs (`tlg0012.tlg001`), Greek NT books (`John`), Swete LXX books (`Gen`), and local `.json`/`.json.gz`/`.db`/`.xml` (EpiDoc) files in one call. Upgraded `read_corpus()` to accept `PG*` volume IDs and `.json.gz` files directly.
  - Added fluent `Corpus.search()`, `Corpus.annotate()`, and `Corpus.export()` (auto-detecting `.json`, `.csv`, `.parquet`, `.db`, `.xml`/`.epidoc`, `.ttl`, `.jsonld`).
- **Full MCP parity (23 → 29 tools) & modular MCP package (`aegean.mcp`)**:
  - Split the 1,103-line `aegean.mcp_server` monolith into domain modules (`aegean.mcp.{_common,_corpora,_greek,_bible,_library}`) behind a slim facade.
  - Added 6 new parity tools: `search_text` (strictly path-safe, offline FTS5 search), `library_status`, `library_search`, `biblical_compare_editions`, `biblical_witnesses`, and `biblical_commentary`; exported `biblical_lxx` in `__all__`.

### Changed

- **TUI Biblical & Patristic upgrade (`aegean tui` key `b`)**:
  - Expanded `BiblicalScreen` edition selector from 5 → all **9 Greek NT editions** (`nestle1904`, `sblgnt`, `srgnt`, `bhp`, `tisch`, `wh`, `byz`, `antoniades`, `tr`).
  - Upgraded the fifth tab to **LXX & Patristics**, adding inline *Patrologia Graeca* reading (`PG073`) and FTS5 search (`PG073 λόγος`) alongside all 55 Swete Septuagint books and 86 Greek patristic commentaries across 10 Church Fathers/traditions.
- **Non-neural monolith decomposition (zero changes to frozen neural/benchmark modules)**:
  - Extracted `aegean.core._codec` from `aegean.core.corpus`, `aegean._library_meta` from `aegean.library`, `aegean.tui._library_data` from `aegean.tui.data`, and `aegean._db_lexical` from `aegean.db` with full backward-compatible facade re-exports.
  - Neural inference, calibration, OOV reranking, and evaluation modules remain completely unchanged; benchmark measurements are bit-for-bit identical.

## 0.68.0 (2026-11-25)

### Added

- **Major open-licensed Greek, Biblical, Patristic, Epigraphic, Byzantine & Homeric corpus expansion** (all hosted as SHA-256-pinned on-demand release assets, keeping the Apache-2.0 core wheel lightweight):
  - **Expanded Greek New Testament editions (`nt-editions-v2`, 5 → 9 editions)**: Added Biblical Humanities Open GNT (`bhp`, CC BY 4.0), Tischendorf 8th Critical Edition (`tisch`, Public Domain), Westcott–Hort 1881 (`wh`, Public Domain), and the 1904 Patriarchal Text of Constantinople (`antoniades`, Public Domain) alongside `nestle1904`, `sblgnt`, `srgnt`, `byz`, and `tr`. `nt-editions-v1` is preserved in `_REMOTE_HISTORY`.
  - **Expanded Greek Patristic biblical commentaries (48 → 86 indexed works across 10 Church Fathers / traditions)**: Added 23 additional Origen works (`tlg2042.*`), 6 First1KGreek Fathers (Cyril of Alexandria, Methodius, Eusebius, Clement of Alexandria, *Vitae Prophetarum*/Hesychius), and 9 *Patrologia Graeca* commentary volumes (`PG071`, `PG073` Cyril of Alexandria on John; `PG087_1` Procopius of Gaza; `PG101` Photius; `PG118` Oecumenius; `PG123`–`PG126` Theophylact of Bulgaria) accessible via `aegean.greek.bible.commentary_excerpt()`, `load_commentary()`, and `aegean bible commentary <BOOK|PG073>`.
  - **7 new downloadable Greek corpora** (`_REMOTE` registry expanded from 32 → 39 datasets):
    - `patrologia` (`patrologia-graeca-corpus-v1`, CC BY 4.0): 33 Migne *Patrologia Graeca* volumes (6,787,292 words, automated OCR via CGPG, `edition_fidelity="ocr"`), with volume-scoped `load_patrologia(volume="PG073")` and `patrologia_volumes()`.
    - `apostolic-fathers` (`apostolic-fathers-corpus-v1`, CC BY-SA 4.0): 15 Apostolic Fathers works (64,944 tokens; 1–2 Clement, Ignatius, Polycarp, Didache, Barnabas, Hermas, Martyrdom of Polycarp, Diognetus).
    - `pseudepigrapha` (`pseudepigrapha-corpus-v1`, CC BY 4.0): 44 Greek Second Temple / OT Pseudepigrapha works (171,306 tokens; 1 Enoch, Psalms of Solomon, Testaments of the 12 Patriarchs, Aristeas, Sibylline Oracles, 3–4 Baruch, 3–4 Maccabees, etc.).
    - `aphrodisias` (`aphrodisias-corpus-v1`, CC BY 2.5): 1,471 Greek EpiDoc inscriptions from *Inscriptions of Aphrodisias 2007* (38,556 tokens, apparatus-preserved).
    - `crete` (`crete-corpus-v1`, CC BY-NC-SA 4.0): 600 Archaic–Hellenistic Greek EpiDoc inscriptions of Crete (50,995 tokens, apparatus-preserved).
    - `byzantine` (`byzantine-corpus-v1`, Public Domain / CC BY-SA 3.0): 12 medieval/early-modern vernacular Greek works (189,375 tokens; *Digenes Akritas*, *Chronicle of Moreas*, *Ptochoprodromika*, *Erotokritos*, etc.).
    - `homer-scholia` (`homer-scholia-corpus-v1`, CC BY-NC 4.0): 54 Homer Multitext Archive documents (331,365 tokens; 24 books normalized Venetus A *Iliad* + 24 books Main Scholia + interlinear, intermarginal, interior, exterior, Venetus B, and Escorial Upsilon 1.1 scholia).
  - **Library packs & TUI integration**: Expanded `aegean.library.PACKS` from 5 → 7 packs (adding `patristic` and `literary`, expanding `epigraphy` to 7 corpora), expanded TUI `CorpusBrowserScreen` from 13 → 19 browsable corpora, and added deterministic release-asset builder workflow `.github/workflows/greek-corpora-assets.yml`.
- **Transparent gzip support in `Corpus.from_json()`**: `.json.gz` corpus bundles load seamlessly without manual decompression.
- **Automatic `nt-editions` v1 → v2 cache upgrade**: Requesting a v2-only NT edition (`bhp`, `tisch`, `wh`, `antoniades`) when an older `nt-editions-v1` cache is present re-fetches `v2` automatically when online or raises an actionable `DataNotAvailableError` offline.

### Changed

- **Documentation staleness sweep & wiki reorganization**:
  - Updated `README.md`, `docs/`, `NOTICE`, `training/results/corpus-facts.json`, and all wiki pages for the 39 hosted datasets, 9 NT editions, 86 patristic commentaries, 7 library packs, 8 TUI screens, and 19 browsable TUI corpora.
  - Reorganized `wiki/_Sidebar.md` into 6 categories (combining CLI, TUI, MCP, and AI Layer under **Command Line & Interfaces**), eliminated duplicated dataset/extras/MCP tables across `Installation`, `FAQ`, `CLI-Corpora`, `CLI-AI`, and `CLI-Cheatsheet`, fixed broken wiki anchors and `[all]` extras notes (`viz-interactive`, Python `3.10–3.14` for `[neural]`/`[all]`), and removed repetitive hedging prose across `docs/` and `wiki/`.

## 0.67.0 (2026-11-25)

### Added

- **Unified Corpus & Text Library Manager across Python, CLI, REPL, and TUI**:
  - Added [`aegean.library`](https://pyaegean.xyz/api/library/) (lazily exported on `aegean`) and
    `aegean library` (`status`, `packs`, `list`, `search`, `info`, `install`, `remove`) as one
    interface for every bundled corpus, downloadable Aegean/Greek epigraphy corpus, Biblical &
    Koine Greek bundle, ~1,778 Perseus/First1KGreek literary works, 48 patristic commentaries,
    hosted dictionaries, and neural models.
  - Added 5 named resource packs (`biblical`, `aegean`, `epigraphy`, `lexica`, `neural`) and
    friendly target resolution by pack name, alias (`editions`, `byz`, `lxx`, `strongs`,
    `witnesses`, `damos`, `lsj`), work title (`Iliad`, `Republic`), CTS TLG ID, `author:<name>`,
    and `commentary:<book>`.
  - Added `aegean bible status` and `aegean bible install` (defaults to all 5 Biblical bundles, or
    accepts friendly targets like `editions`, `lxx`, `witnesses`, `strongs`, `nt`, or
    `commentary:<book>`), wired into predictive completion and shell tab-completion.
  - Added the unified TUI **Library Manager** screen (`l` in `aegean tui`) with Packs, Installed,
    Corpora & Biblical, Works & Commentaries, and Lexica & Models tabs (`f` download, `o` open,
    `x` remove), plus safe `remove_dataset()` in `aegean.data` and a **Remove (`x`)** action in
    `DataStoreScreen` (`d`).
  - Added contextual inline one-click **Download** bars directly inside `BiblicalScreen` (`b`) and
    `CorpusBrowserScreen` (`c`): selecting an uninstalled edition, manuscript set, LXX book, or
    corpus lets you download the exact missing bundle (or the full Biblical Pack) in the background
    and automatically reloads the view upon completion.

### Changed

- **Unified Biblical & Koine Greek namespace (`aegean.greek.bible`) and CLI ergonomics**:
  - Moved `aegean.biblical` cleanly to `aegean.greek.bible` and unified `aegean.greek.load_nt`
    onto `aegean.greek.bible.load_nt` (supporting all 5 NT editions). Removed the overlapping
    `aegean greek nt`, `aegean greek nt-books`, and `aegean greek gloss-nt` subcommands in favor of
    `aegean bible`.
  - Simplified `aegean bible`: `bible commentary` now accepts `read`/`search`/`list` verbs, book
    names, and direct TLG work IDs (`tlg4102.tlg001`); `bible read` and `bible search` auto-detect
    Septuagint (LXX) books and accept colon notation (`1:1-5`); `bible read` supports `-o/--output`
    to `.json`/`.db`; `bible books all` summarizes all four catalogues; and predictive completion
    prioritizes `read`/`search`/`list` verbs and books.
- **TUI and documentation**:
  - Removed the TUI `#home-banner` and `DetailPane` disclaimer banners and tightened repetitive
    hedging prose across `README.md`, `docs/`, and the wiki while preserving factual accuracy.
  - Split the CLI wiki documentation into a dedicated top-level **Command Line (CLI)** sidebar
    category (`CLI`, `CLI-Cheatsheet`, `CLI-Corpora`, `CLI-Greek`, `CLI-Bible`, `CLI-AI`).

## 0.66.0 (2026-11-25)

### Added

- **Default interactive REPL (`aegean`) and unified predictive completion across CLI, REPL, and TUI**:
  - Running bare `aegean` in an interactive terminal now launches the interactive shell directly
    (`aegean --help` or non-TTY/piped invocations continue to print the command map, and
    `aegean repl` remains available for explicit or scripted sessions).
  - Added a unified context-aware completion and inline-prediction engine (`aegean.cli._complete`)
    powering the interactive shell (`aegean` / `aegean repl`), the TUI command console (`:`), and
    native Click/Typer shell completion (`aegean --install-completion`), covering all 1-, 2-, and
    3-level nested commands (including `aegean bible` and `aegean greek interop`/`conllu`/
    `annotation-profiles`), deduplicated `--flag` options, and offline domain values (corpora,
    fetchable datasets, 27 NT books, 55 Septuagint books, 5 NT editions, comma-separated
    manuscript sigla and editions, 10 Greek meters, 6 dictionaries, output formats, review
    layouts, and AI providers).
  - Added fish-style dim inline ghost-text suggestions (`Right`/`End` to accept) backed by
    persistent history plus live context-aware predictions in the interactive shell and TUI
    command console, and added offline `bible` starter lines to `:examples`.

### Changed

- **Faster startup and runtime caching**:
  - Made top-level `aegean` subpackages (`ai`, `cache`, `geo`, `greek`, `io`, `translate`) and
    `aegean.scripts.greek.load_work` lazy via PEP 562 `__getattr__`, and deferred the Greek
    tokenizer import inside `aegean.scripts.greek.loader`, cutting cold `import aegean` time by
    more than 3× while preserving 100% public-API and static-typing parity.
  - Added pre-folded search indexes for Septuagint (`search_lxx`) and Strong's/Dodson
    (`search_strongs`) queries, and added a bounded, mtime-validated per-session read-only corpus
    cache in the interactive shell and TUI console so repeated commands avoid re-parsing the same
    corpus.
- **Internal modularization and documentation**:
  - Modularized the remote dataset registry (`aegean.data._registry`), Greek CLI command groups
    (`_greek_interop`, `_greek_works`, `_greek_eval`), and TUI biblical screen adapters
    (`aegean.tui._bible_data`) with full re-export compatibility.
  - Documented the Biblical & Koine Greek specialist suite and interactive shell / predictive
    completion across `README.md`, `docs/index.md`, `docs/api/index.md`, and the full wiki
    (`Home`, `_Sidebar`, `CLI`, `CLI-Cheatsheet`, `TUI`, `Installation`, `New-Testament`, and
    `Development`).

## 0.65.0 (2026-11-24)

### Added

- **Hosted Septuagint (LXX) corpus, concordance search, and patristic commentary reader**:
  - Registered the SHA-256-pinned `lxx-corpus` release asset in `aegean.data` (32 remote datasets
    total; built deterministically by `scripts/build_lxx_corpus.py`), packaging all 55 Greek
    Septuagint books (29,248 verses, ~1.7 MB gzipped) from Henry Barclay Swete's *The Old Testament
    in Greek according to the Septuagint* (1887–1894, Public Domain Greek base text; First1KGreek
    TEI digitization CC BY-SA 4.0), including LXX-plus sub-verses and prologues.
  - Added verse-indexed `aegean.biblical.load_lxx(..., offline=...)` (with a bundled Swete 1887
    offline sample for Genesis 1:1–5 and LXX Psalm 22:1–6 [MT Psalm 23]), `lxx_loaded()`,
    accent/case-insensitive Greek Septuagint concordance search `search_lxx()` (`LxxHit`),
    patristic *Catenae* and Origen section reading/search `commentary_excerpt()`
    (`CommentaryExcerpt`), structured `convert_psalm()`, and sentence-level `expand_nomina_sacra()`.
  - Extended `aegean bible` CLI with `aegean bible read ... --lxx --offline`,
    `aegean bible search ... --lxx [--section ...]`, and
    `aegean bible commentary BOOK --read / --search TERM`; enhanced the TUI Biblical Greek screen
    with seamless LXX passage reading and inline Septuagint Greek concordance search.
- **Biblical & Koine Greek across MCP, browser demo, and notebooks**:
  - Added 6 offline-safe read/analysis tools to `aegean-mcp` (`biblical_strongs`,
    `biblical_word_study`, `biblical_psalm`, `biblical_nomina_sacra`, `biblical_catalog`, and
    `biblical_lxx`; 23 MCP tools total).
  - Added 4 interactive Koine & Biblical Greek cards to the Pyodide browser demo
    (`biblical_word_study`, `biblical_psalm`, `biblical_nomina_sacra`, `biblical_lxx`), added an
    offline `aegean.biblical` walkthrough section to `notebooks/walkthrough-nt-koine.ipynb`, and
    recorded all 6 capabilities in `scripts/surface-manifest.json`.

## 0.64.0 (2026-11-24)

### Added

- **Biblical & Koine Greek specialist suite** across Python, CLI, and TUI:
  - Lazily exported `aegean.biblical` package for multi-edition Greek New Testament reading and
    word-level variant collation (`load_nt`, `compare_editions` across SBLGNT, CNTR Statistical
    Restoration GNT, Robinson–Pierpont Byzantine Majority Text, Textus Receptus, and Nestle 1904),
    2nd–5th century CE manuscript witness comparison (`load_witness`, `compare_witnesses`,
    `expand_nomen_sacrum` over CNTR Class 1 transcriptions including Sinaiticus `01`, Vaticanus
    `03`, Alexandrinus `02`, Bezae `05`, and P45/P46/P66/P72/P75), Strong's & Extended Strong's
    Greek Lexicon lookup and recursive etymological root tracing (`strongs_entry`, `search_strongs`,
    `strongs_roots`), unified word studies and NT concordance search (`word_study`, `search_bible`,
    `study_verse`), Septuagint (LXX) catalog & Masoretic↔LXX Psalm number conversion
    (`psalm_mt_to_lxx`, `psalm_lxx_to_mt`), and patristic Catenae / Origen commentary catalogs.
  - Three SHA-256-pinned GitHub Release assets registered in `aegean.data` (`strongs-greek`,
    `nt-editions`, `nt-witnesses`; 31 remote datasets total) with deterministic build scripts
    (`scripts/build_strongs_greek.py`, `scripts/build_nt_editions.py`,
    `scripts/build_nt_witnesses.py`), keeping the core wheel under 6 MiB and zero-dependency.
  - Dedicated `aegean bible` CLI command group with 9 subcommands (`read`, `compare`, `witnesses`,
    `strongs`, `word-study`, `search`, `commentary`, `books`, `psalm`), supporting both `--limit`
    and `--top` (with `0 = all`) plus `--json` and `--offline`.
  - Dedicated **Biblical Greek** TUI screen (`src/aegean/tui/screens/bible.py`) with interactive
    tabs for Passage & Edition Collation, Early Manuscript Witnesses, Strong's & Root Tree,
    Word Study & Concordance, and Patristic Commentaries & LXX Psalms.
- **Scholarly TUI upgrades**:
  - Corpus Reader word-level cursor (`←`/`→`), live token inspector bar (`#corpus-inspector`),
    and inline interlinear gloss toggle (`i`).
  - Line Analysis modal upgrades with lexicon glossing, automatic scansion, weighted OOV lemma
    reranking, and calibrated confidence display.
  - Greek Workbench live Beta Code toggle (`b`), all 10 classical meters, and a Lexicon lookup tab.
- **Instance-scoped post-processing and calibration options on `GreekPipeline`**:
  - `GreekPipeline.neural(...)` and the new chainable `GreekPipeline.with_options(...)` accept
    `oov_reranker`, `documentary_reconciliation`, `documentary_reconciliation_aggressive`,
    `documentary_lemma_rescue`, `calibration`, and `calibration_registry` directly on a pipeline
    instance without mutating process-wide module globals or reloading ONNX weights.
  - Added read-only introspection properties (`oov_reranker_active`,
    `documentary_reconciliation_active`, `documentary_lemma_rescue_active`, `calibration_active`)
    and ContextVar-scoped calibration binding so concurrent pipelines remain completely isolated.
- **Python 3.15 core support**: added Python 3.15 to the core CI matrix and package classifiers
  (`3.10–3.15` for core and optional extras; `[neural]`/`[all]` remain `3.10–3.14` pending upstream
  `onnxruntime` Python 3.15 wheels).

### Changed

- Modularized `src/aegean/greek/joint.py` into focused internal submodules (`_joint_types.py`,
  `_joint_confidence.py`, `_joint_windowing.py`, `_joint_streaming.py`) while preserving 100% of
  public and internal exports on `aegean.greek.joint`.
- Fixed `_DocumentaryModel._snapshot_for_stream()` to recursively snapshot nested backend wrappers
  (such as `_OovRerankModel`) during lazy `iter_analyze_sentences` streaming.

## 0.63.0 (2026-11-24)

### Added

- Durable, resumable SQLite corpus annotation jobs
  (`aegean.db.annotate_sqlite_job`, `aegean.db.job_status`, `JobStatus`,
  `JobConflictError`, `JobCancelledError`, and CLI `aegean db annotate` /
  `aegean db job-status`). Each job freezes a WAL-safe source snapshot, reads
  documents forward by keyset pagination without loading an ID list, shares the
  same per-document annotation engine and logical `analysis_generation` across
  resumes, commits each document and its checkpoint in a single SQLite
  transaction under an exclusive file lock, rejects altered source, snapshot,
  configuration, or backend identity on resume, and publishes the finished
  database atomically only when all documents complete.
- Opt-in calibrated confidence persistence on `annotate_corpus(..., with_confidence=True, confidence_domain=...)`
  and calibrated-risk review queue prioritization (`to_review_table(..., priority="calibrated_risk", budget=N)`
  plus CLI `aegean review export --layout editable --priority calibrated-risk --budget N --with-confidence`).
  Orders review queues by ascending calibrated confidence (lowest confidence / highest estimated risk
  first) while preserving natural token order inside dependency sentences and keeping review CSV schemas
  backward-compatible.
- Bundled, locked-test-qualified opt-in presets for OOV lemma reranking and Schema-2 confidence calibration:
  `aegean.greek.use_oov_lemma_reranker(config="weighted")` (plus `LemmaRerankerConfig.bundled()`) now
  automatically captures top-10 neural edit-script candidates from the active joint model (zero overhead when
  inactive) and combines them with train-only orthographic, Koine phonetic, and preverb indices (+0.69 pp on
  UD Perseus, +0.96 pp on UD PROIEL/NT, +1.50 pp on tragedy, +2.03 pp on regularized papyri, +3.43 pp on
  diplomatic papyri across 79,462 locked test tokens; 1,645 fixed vs 145 harmed).
  `aegean.greek.use_calibration_registry()` (no arguments) and `CalibrationRegistry.bundled()` now load the
  bundled Schema-2 logit-affine calibration registry (`literary` and `documentary_native` domains across all
  six tasks), cutting lemma calibration error (ECE15) by 51%–76% across all five locked test folds, and
  `aegean review export --annotate --with-confidence` auto-loads the matching bundled calibration when none
  is active.

### Changed

- Expanded the client-side Pyodide browser demo with six new interactive cards (editable review CSV preview,
  Koine/documentary phonetic folding, Greek sentence segmentation, offline NT concordance search, translation
  grounding preview, and Linear A morphological clusters) and upgraded six existing cards with richer outputs.
- Updated all four Colab/Jupyter notebooks, documentation, wiki pages, module docstrings, and `sigla-corpus`
  metadata to cover the current release features and verified dataset counts.

## 0.62.0 (2026-11-24)

### Added

- Optional clause checking records source and translation quotations, role,
  negation, qualification, omission, and speech-act findings. Local validation reports
  exact span alignment, missing mappings, explicit clause omissions, and literal
  coverage gaps while retaining invalid reports; it does not certify semantic
  correctness. Select `check_policy="clauses"` (CLI `--check-policy clauses`)
  with Greek checking.
- Translation grounding can select bounded contextual dictionary excerpts with
  alternative senses, construction cues and exact source provenance. Coverage
  reports expose unavailable evidence and budget omissions. The option uses
  already active dictionaries and the selected analysis; defaults are unchanged.
  Repeatable CLI `--dictionary` options explicitly activate dictionaries for a
  translation command, fetching their caches on first use if needed.
- Translation and optional checking accept separately supplied source context.
  Saved results retain it, later checking inherits it, and conflicting context
  is rejected before a provider call. CLI translation accepts inline context or
  a UTF-8 context file, keeping surrounding material separate from the target.
  The Greek corpus reader supplies document-local neighboring lines and available
  source, speaker, and editorial metadata automatically.
- Translation and checking expose a positive `max_tokens` allowance per call
  (CLI `--max-tokens`), defaulting to 2,048 tokens to leave more room for
  uncertainty and change notes. No automatic repair or retry calls are added.
- Review queues can select unverified annotation fields or a seeded sample of
  unflagged rows, with inclusion reasons. New snapshots bind source, predictions,
  analysis generation, and available model/configuration identity. Annotation
  exports save their exact source analysis for later merge and application.
- Editable-first review CSV layout (`layout="editable"`) places reviewer
  decision and correction columns first and stores immutable provenance in a
  SHA-256-bound `.companion.json` sidecar snapshot, detected automatically on
  apply and merge (CLI `--layout editable` added in 0.63.0).
- Dependency head and relation review includes complete sentence context and
  validates head ranges, sentence ownership, root structure, and cycles before
  applying changes. Dependency annotation is explicitly selected; ordinary
  annotation preserves its lemma/POS behavior.
- Optional SQLite lexical indexes accelerate exact surface, normalized, and
  lemma searches with the existing reading-status semantics and hit order.
  `db.build_lexical_index` and `aegean db index` build or refresh them explicitly;
  status inspection and searches remain read-only. Token edits invalidate the
  index, and searches fall back to scanning until it is refreshed.
- Opt-in OOV-gated Greek lemma candidate generation and reranking
  (`aegean.greek.use_oov_lemma_reranker()`, `disable_oov_lemma_reranker()`,
  `oov_lemma_reranker_active()`, `rerank_analysis()`, `LemmaRerankerConfig`, and
  `TrainOnlyLemmaIndex`) integrates with the neural pipeline and records
  post-processing provenance on analysis receipts; the default `grc-joint-v3`
  runtime behavior is unchanged.
- Opt-in length-bucketed batching (`length_bucket=True`) on
  `analyze_sentences()` reduces padding overhead on mixed-length batches while
  preserving exact input order.
- SQLite-backed AI `ResponseCache` (`backend="auto"|"json"|"sqlite"`) provides
  WAL-mode O(1) per-key lookups while remaining compatible with existing `.json`
  caches.
- MCP list tools support bounded pagination (`limit`, `offset`, `total`,
  `has_more`, and `next_offset`).
- Greek development evaluation sources archive 5,317 grouped native diplomatic
  papyrus lemmas, 44 basic-UD sentences, and audited tragedy source records.

### Changed

- `DiskCache` replaces pickle serialization with a typed JSON codec
  (`AEGEAN-CACHE-V2`) restricted to allowlisted types, sets owner-only (`0o600`)
  file permissions, and cleanly invalidates legacy pickle entries.
- Fresh corpus loads (`Corpus.load()` / `aegean.load()`) avoid redundant
  deep-copy overhead, and SQLite corpus reads load documents in a single scan
  with read-only and hardlink fallback support.
- The terminal UI (`aegean tui`) loads corpora asynchronously without blocking
  the interface and synchronizes shared state explicitly.
- Framework interop adapters index sentence token lengths in linear time,
  `aegean.greek.__dir__()` surfaces lazy exports cleanly, source distributions
  exclude non-runtime development files, and `NOTICE` includes complete
  third-party attributions.

### Fixed

- Edited translation results no longer display clause alignment or exact-comparison
  claims calculated for previous wording as current. Original reports remain available
  in saved results and traces.
- Rechecking a saved translation carries earlier draft notes into the next check
  and retains their uncertainty in the displayed history.
- Corpus-reader translations display model-reported uncertainty and malformed-response
  notices. Source text and analysis output preserve literal square brackets.
- SQLite lexical searches retain their partial-index query path on SQLite 3.45,
  including status-filtered legacy searches, without a storage schema change.
- Greek dictionary lookup resolves unambiguous headwords whose source keys carry
  editorial numbers or a leading dagger. Accent and breathing distinctions,
  exact source keys, and original entries are preserved. Genuine homonym
  ambiguity stays unresolved, while marked inflected forms still lemmatize.
- Non-root dependency relation confidence scores the emitted relation from the
  selected head rather than the pre-decoding maximum, and development temperature
  calibration collects probabilities on the matching path.
- Browser demo errors render as plain text; AI prompt boundaries and provider
  defaults drop retired models; and Perseus work-ID validation and tar extraction
  reject unsafe paths and archive members.
- EpiDoc import/export fixes expansion and apparatus extraction; Linear B EpiDoc
  import preserves document structure; Cypriot single-sign tokens and *IG* XV 1
  Latin apparatus markers classify accurately; framework adapters preserve
  unparsed dependency heads; RDF export handles site coordinates cleanly; and
  review merges validate dependency trees before apply.
- Greek text and philology fixes across case folding, iota-subscript handling,
  rule morphology, and metrical scansion.

## 0.61.0 (2026-10-11)

### Changed

- Translation results separate the reading, uncertainty notes, and model-reported
  changes with reasons/evidence. Optional checking retains the original draft and
  its provenance in `result.draft`, JSON and traces. `style="annotated"` (default)
  and `style="concise"` are available through the API and CLI `--style`; concise
  output keeps notes accessible. Structured `result.text` contains the translation
  only. Malformed provider output is kept verbatim and marked unstructured, with
  unavailable notes distinguished from empty notes; no automatic paid repair
  request is added. A single complete Markdown JSON fence is accepted locally
  while its original response is retained. Exact differences between structured draft and final text
  are flagged when the model reports no changes. Earlier saved results continue
  to load.
- Translation prompts ask for evidence before assigning editorial history,
  identities or bibliographic attributions. Greek clause evidence includes
  subordinate predicates and coordinated subjects, preserving supplied predictions.
  Morphological past tags are distinguished from temporal past, with raw UD
  features retained and no inferred aorist when aspect evidence is missing.

- Text imports default to `token_view="all"`, preserving decoded source text,
  punctuation, foreign text, numerals, and character alignment. Lexical accessors
  still return words; `token_view="words"` / `--token-view words` retain the former
  lossy import behavior. Perseus imports retain speaker context and exclude
  structured speaker labels from word counts. NT selection citations name the
  selected passage and reject unavailable chapter ranges.
- Review CSVs support explicit per-field `accept`, `correct`, `defer`, and `reject`
  decisions, including acceptance of unchanged predictions, reviewer evidence,
  merged attribution, and audit history. Reanalysis marks affected decisions stale.
  Blank decisions keep the legacy correction-only behavior. Old CSVs do not
  independently bind identical predictions to a model revision.
- Word frequencies, queries, and SQLite search expose surface/normalized/lemma
  views and reading-status filters. Frequency/query metadata records denominators,
  exclusions, and token versus document counting. Exact rational account checks
  are opt-in; the existing tolerance rule remains available and explicit.
- Translation prompts and traces distinguish source annotations, predictions,
  current field-level review decisions, and unclassified evidence. Backend identity,
  unavailable stages, and coverage travel with grounding. `ai.annotation_evidence`
  builds evidence from corpus annotations; translation accepts supplemental evidence.
  Provider endpoints are frozen per client and participate in cache identity;
  the prompt-version change deliberately invalidates older ambiguous cache entries.

### Fixed

- Translation `.txt` exports automatically include the audit trace, preserving
  draft and notes even when the selected display style is concise.
- SQLite replacement uses a transaction for existing databases, preserving live
  WAL-reader snapshots and preventing old pages from contaminating replacements.
  New files publish atomically without clobbering concurrent creations.
- CoNLL-U metadata keys match exactly; extension comments and document boundary
  comments survive canonical editing. Review merges preserve alignment whitespace,
  and replay hints preserve backend arguments and quote paths.
- EpiDoc numeric carrier `@value` survives import and semantic export as the
  literal `epidoc:num_value` source annotation, without assuming numeric validity.
- Sentence segmentation handles NFC keraia at sentence boundaries; Beta Code
  roundtrips explicit noncontextual sigma forms. Hexameter considers optional
  `θεοί` synizesis with a bounded candidate search and ambiguity reporting.
- Clause grounding keeps dependencies within each sentence. Pylos' Linear B
  find-site now points to the Palace of Nestor at Epano Englianos (Pleiades
  156116232), correcting a link to Classical Pylos/Koryphasion about 8.9 km away.

## 0.60.0 (2026-10-10)

### Changed

- Review export accepts `selection="all"`, `"flagged"`, or `"unverified"` in
  `to_review_table`, and `--selection` in the CLI. The default still exports all
  eligible word rows. `flagged` replaces `only_needs_review=True` and
  `--only-needs-review`; `unverified` includes words without an explicit
  `lemma_verified=true`, even when their lemmas are resolved. Selection does not
  change the CSV's review flags or certify POS, morphology, or dependencies.
- The notebooks and reference documentation distinguish lemma provenance from
  human verification and describe the current cache, optional-backend, and
  serialization limitations.

### Fixed

- Re-annotating a corpus clears the previous lemma's evidence and neural coverage
  metadata before writing new predictions. Custom taggers and
  `with_evidence=False` no longer retain old human-verification flags, and complete
  or baseline annotations no longer inherit obsolete neural warnings. Source
  morphology and historical review records remain intact.

## 0.59.0 (2026-08-12)

### Changed

- The `aegean-mcp` server is ported to the MCP SDK 2.0 API, and the `mcp` extra now
  requires `mcp>=2` (the `<2` cap 0.58.0 added is lifted). Version 2.0 removed
  `mcp.server.fastmcp`; the server is built on its replacement,
  `mcp.server.mcpserver.MCPServer`. No SDK release ships both APIs, so the extra declares
  a floor rather than branching to support both generations. The tool surface is
  unchanged: the same seventeen tools, the same names and input schemas, the same
  names-only safety property, and the same structured-error convention (a domain miss is
  a normal result carrying `{"error": ...}`, never a raised `ToolError`). MCP SDK 2.0
  supports Python 3.10 and up, so the floor costs no supported interpreter.

- Editorial apparatus in the DAMOS Linear B corpus is no longer counted as signs the
  scribe wrote. A Mycenaean edition prints its own notation in the transliteration line:
  the Leiden brackets, and Latin abbreviations for the state of the object (`mut.`
  mutila, `vest.` vestigia, `vac.` vacat, `v.` verso, and the rest). These were read as
  unread signs, which put them at the top of every sign frequency, dispersion and keyness
  table: the three most frequent "signs" in the corpus were `[`, `]` and `mut.`. A token
  that is apparatus now carries no signs and keeps its expansion in
  `annotations["apparatus"]`; a marker for text that is destroyed or unread reads
  `UNKNOWN`/`LOST`, and a marker that records something else about the object (a stretch
  left blank, a side, an erasure) reads `SEPARATOR`. 12,167 items leave the sign stream,
  which falls from 73,637 to 61,470, and the ten most frequent are now all syllabograms.
  The token set, and therefore the document, token and word counts, are unchanged.

- Qualified ideograms in DAMOS are read as logograms. An ideogram may carry a qualifier
  after its label: `:` and the sex of an animal (`OVIS:m`), or `;` and the numbered
  variant of the sign (`TELA;1`), optionally followed by a ligature (`TELA;1+TE`). The
  pattern allowed no qualifier, so 1,758 tokens across 57 distinct forms were invisible to
  every logogram-aware operation. The qualified form stays one token with one sign label,
  because it is a distinct written sign.

- An unresolved sign position is not counted as an attested sign. SigLA records a sign it
  could not identify as a `*?` blank, and the Cypriot edition marks the direction the next
  stretch is written in with an arrow; both reached the sign stream through the token text,
  where `*?` was the third most frequent "sign" in SigLA at 2.9 per cent. A blank position
  now reads `LOST` and a direction marker `SEPARATOR`, matching how Linear B reads the same
  two situations. Document, token and word counts are unchanged for both corpora.

- One sign rule serves every consumer. `analysis.clustering` filtered by token kind alone
  while `analysis.stats` also excluded unattested readings, so editorial apparatus entered
  Brown class induction but not the frequency tables. Both now read the same predicate and
  the same label decomposition.

- `seriate` reports the similarity blocks it found rather than one flat sequence.
  Documents that share no sign with the rest are joined by no similarity evidence, so an
  assemblage resolves into one or more blocks; `SeriationResult` now carries `components`
  and `ambiguous`, and a sequence holds only within a block.

- `seriate` derives its solver budgets from the size of the block when the caller names
  none, and `max_iter` defaults to `None` accordingly. The fixed budget it replaced settled
  a small block and stopped short on a larger one, returning an axis that was wherever the
  unsettled vector happened to be: on a 161-row block the ordering depended on the order the
  rows were supplied in, which the function's own contract rules out. The dense solver's
  sweep budget had the same shape and could return eigenvalues from an unfinished solve with
  no way for a caller to tell; it now reports that it did not finish. A caller who names
  `max_iter` still gets exactly that budget, and every block that settled under the old
  budget keeps exactly the axis it had. A large block that never settles now works longer
  before saying so, and says which budget ran out.

- `label_propagation` derives its round budget from the size of the graph and warns when
  the budget rather than the graph decided the answer. At 100 nodes, inside its documented
  scale, the fixed budget returned four communities where the settled answer is one.

- The analysis layer accepts a query's results wherever it accepts a corpus.
  `Corpus.query` returns `QueryResults`, whose matched documents are its `inscriptions`;
  ten entry points across accounting, profiling, scribal analysis, hands, segmentation,
  apparatus, rarity, grounding, structure and the Cypriot analyses coerced only a corpus.
  `variant_groups` still takes a script id, because it reports a script's sign inventory
  rather than a body of text. Grounding's co-occurrence evidence had returned an empty
  list rather than refusing, so a queried subset came back with no evidence instead of an
  error.

### Fixed

- Epigraphic corpus text is normalized to NFC, so a search finds every spelling of a word.
  The five epigraphic corpora were built from editions transcribed in a mix of composed and
  decomposed Unicode, so one word was stored under two spellings: byte comparison split the
  frequency counts, and searching EDH for the commonest funerary formula word returned one
  inscription of ninety-eight. The shared EpiDoc extractor now normalizes where a token is
  built, and the hosted assets are re-pinned to normalized builds. Documents, tokens and
  words are unchanged; only the Unicode composition of word forms differs.

- A corpus search waits for a concurrent write instead of failing. The read-only search
  connection now sets a 30 second busy timeout; the default 5 seconds could expire on a
  loaded machine while a write transaction held the database.

- CoNLL-U input is validated strictly by default, and a malformed file is reported by what
  is wrong with it rather than by where the parse happened to fail.

- Malformed corpus JSON is reported by document and field. A hand-edited or third-party
  file raised a bare `KeyError`, `AttributeError` or `TypeError` from inside the reader,
  which the CLI surfaced as a lone key name; the reader now names the document, the field
  and what arrived, and reports every malformed field as a `ValueError` so one `except`
  clause covers the file. An unknown `schemaVersion` is refused rather than silently
  dropping the state it describes.

- An error naming malformed input is bounded. A single 500,000-character field produced a
  message of the same length, written to the terminal in full; values are truncated and a
  long list of rejected field names is counted rather than printed, while the field, the
  document and the guidance stay whole.

- A UTF-8 byte-order mark no longer refuses a file. `Corpus.from_json`, `read_corpus`,
  `from_workbench_export`, the text and CSV importers, the REPL's corpus probe,
  `aegean greek conllu inspect`, `aegean greek stream`, and the gold folds that
  `evaluate_on_ud`, `bootstrap_ud`, `evaluate_by_genre`, `evaluate_on_verse` and
  `evaluate_on_papygreek` accept all read a BOM as the encoding marker it is. On a BOM'd
  gold fold the CoNLL-U parser had reported a column-count fault on a comment line, and
  `conllu inspect --json` had returned a comment count that disagreed with its own
  per-sentence block.

- A corpus file whose name opens like JSON loads again. `Corpus.from_json` and
  `from_workbench_export` read a string beginning with `{` or `[` as JSON, so a relative
  path such as `[draft].json` was parsed as a malformed payload; a string that fails to
  parse now falls back to the path when a file of that name exists.

- `Corpus.filter` reports an unknown metadata field instead of returning an empty corpus,
  so a mistyped field name is no longer indistinguishable from a filter that matched
  nothing.

- `aegean import` reports the rows it skipped when a CSV text column is empty, matching the
  `.txt` path, which already errored on the same condition.

- The browser demo's seriation card reports the blocks a site resolves into rather than
  presenting unrelated fragments as one sequence, marks a largest block only when one is
  larger than the rest, and states plainly that Haghia Triada is more than the page will
  work through. Its Linear A statistics card no longer answers a blank site box with a
  table over the documents that record no site.

## 0.58.0 (2026-08-11)

### Added

- CoNLL-U files with no dependency layer are read and written. A word whose HEAD and
  DEPREL are both `_` is now a supported unannotated state rather than a parse error, and
  `to_conllu` writes that state for text that has been tagged but not parsed. `UDToken.head`
  is `int | None` accordingly. A row that annotates one column and not the other is still
  rejected, in both directions.

### Fixed

- Dictionary lookup no longer answers an accented query with a differently accented
  headword. A miss used to fall back on an accent-stripped key and return whichever entry
  was indexed first, so `εἰ` returned the entry for `εἷ` and `λαός` returned `λᾶος`. A fold
  is now accepted only when the headword's accents are compatible with the query: identical,
  a grave where the dictionary has an acute, or one additional acute (the enclitic
  throwback). An unaccented query still folds, but only onto an unambiguous headword. The
  same correction applies to the LSJ, index-backed, and Dodson lexica.
- The concise gloss cascade reports a meaning rather than dictionary apparatus. A line
  opening with a paradigm, prosody, dialect, or cross-reference note now yields nothing, so
  the cascade falls through to a dictionary that leads with the definition; `εἰμί` glosses
  as "to be" instead of "The whole of the pres. ind".
- Lemmatization of majuscule text returns a Greek word. The rule tier spliced a lowercase
  citation ending onto an uppercase stem, so `ΛΟΓΟΥ` produced `ΛΟΓος`; the stem is now
  case-normalized first, and a capitalized proper noun keeps its capital.
- The treebank lexicon no longer answers a one- or two-letter tokenization fragment with a
  whole word's lemma. An analysis is refused only when the form carries no diacritic and the
  lemma is implausibly longer, so elided forms, unaccented enclitics, and punctuation are
  unaffected.
- Editorial apparatus no longer corrupts neural lemma composition. A form carrying the
  combining underdot (a damaged but legible reading) missed the lookup tables and fell
  through to an edit script that had not been trained on the mark; the mark is now removed
  before both steps.
- Invisible Unicode format characters are repaired by `normalize(lenient=True)`. A
  zero-width space, soft hyphen, word joiner, or byte-order mark picked up when copying text
  blocked every lexicon lookup while leaving the word visually unchanged.
- `normalize(lenient=True)` leaves editorial parentheses alone. A balanced parenthesis is
  editorial, and a breathing can only sit on the first vowel or rho of a word, so
  `Αὐρ(ήλιος)` is no longer read as Beta-Code markup and reduced to `Αὐῥήλιος)`.
- Sentence projection removes only a trailing terminal mark. It previously removed the last
  mark found anywhere in the span, so a citation such as `Choer.489,12` lost its period and
  fused into one token. A closing quote, bracket, or dash after the mark is still
  re-attached.
- Corpus database search folds case without folding a diacritic. `str.casefold` decomposes
  the iota subscript, so a dative singular matched a nominative plural and the result
  depended on whether the database carried a full-text index. Both build modes now agree,
  and a substring hit always contains the query.
- The neural parser emits a valid dependency tree. A token could carry the relation `root`
  while its head pointed at another word; the relation for an attached token is now chosen
  from the non-root labels, leaving exactly one root per sentence.
- `import aegean.viz` works in a fresh interpreter. A cycle between the visualization and
  analysis modules made the documented import fail unless another module was imported first.
- `seriate` keeps every document when given a generator. Classifying the input consumed the
  first element of a one-shot iterator, so the natural filtering idiom seriated one
  assemblage fewer than it was given.
- Wildcard sign-pattern matching is linear in the pattern length. Each additional `**`
  multiplied the work, so a pattern with several wildcards could take minutes on a bundled
  corpus, and a very long pattern exhausted the stack.
- Command-line arguments reach commands as typed on Windows. A quoted sign pattern or
  `--glob` value was expanded against the working directory, so a search returned different
  results depending on which files were present.
- A corpus read from standard input is parsed as JSON. Non-JSON input was treated as a file
  path, so piping a filename analysed that file; the failure is now one clear message.
- A review table whose position column cannot be read now reports the row instead of
  discarding it. Spreadsheets readily retype an integer column, and a correction in such a
  row was previously dropped in silence. The same check applies when merging tables.
- Held-out scoring aborts when a tagger returns the wrong number of predictions, instead of
  scoring the tokens it did return and reporting accuracy over a reduced denominator.
- The PapyGreek convention report scores the whole pinned fold. It used the strict
  long-input policy while the evaluator it mirrors uses the windowed one, so it failed on a
  sentence longer than the model's budget.
- An evaluation receipt identifies the evaluation rather than the machine. Whether a dataset
  happened to be cached locally was part of the receipt identity, so the same evaluation
  produced a different identifier elsewhere.

### Changed

- The `mcp` extra requires `mcp>=1.2,<2`. Version 2.0 removes
  `mcp.server.fastmcp`, which the `aegean-mcp` server is built on, so an
  uncapped install produced a server that could not start.
- PapyGreek lemma accuracy is remeasured at 89.63 on the regularized layer (was 86.10)
  and 85.62 on the diplomatic layer (was 82.05), because a form carrying the editorial
  dot below now reaches the lemma lookup tables. LAS and CLAS move by two and three
  tokens from the dependency-label correction; UPOS, XPOS, UFeats and UAS are
  byte-identical. The DBBE row is remeasured at UPOS 86.75 / XPOS 76.39 / lemma 76.69;
  those values had drifted by one token each and are unrelated to the corrections
  above, which score byte-identically on that fold. Model weights and fold identities
  are unchanged. Evidence:
  `training/results/apparatus-lemma-remeasure-2026-08-11.json` and
  `training/results/dbbe-remeasure-2026-08-11.json`.

## 0.57.2 (2026-07-22)

### Fixed

- Milesian numerals stay one token under NFC. The keraia (U+0374) canonically
  decomposes to U+02B9, which the tokenizer previously treated as punctuation, so
  the mandated canonical form split a numeral such as `δʹ` into two tokens. Both
  forms now count as word characters, and a numeral is never read as an elided
  coordinator.
- CoNLL-U interop sidecars survive Unicode line separators. A source text
  containing U+2028, U+2029, or U+0085 made `to_conllu` emit a file that
  `from_conllu` and the bundle builder refused, because the sidecar comment was
  split mid-JSON. The readers now split on ASCII newlines only, so every exported
  document re-imports.
- Single-root dependency decoding guards against float64 penalty absorption. On
  extreme mixed-magnitude arc scores the single-root penalty could round away a
  real ROOT-score difference; such inputs now take an exact per-root fallback.
  Scores from the shipped model never reach that range, so its predictions are
  unchanged.
- The independent-review manifest and expected-results files are pinned to LF
  line endings, so `python scripts/reproduce_review.py` verifies from a fresh
  Windows checkout with `core.autocrlf` enabled.
- Documentation accuracy corrections across the site and wiki: the rounded LAS
  echo (85.7), the MCP tool count (seventeen), the geography region count (nine),
  the evaluation-target lists, the neural headline's protocol label
  (gold tokenization), and stale version and count echoes, together with a
  prose clarity pass.

### Changed

- Successor-model selection and artifact qualification use gate v3: the
  out-of-vocabulary lemma protection now measures per-OOV-token lemma accuracy
  from the report's frequency band instead of whole-sentence accuracy over
  OOV-containing sentences. Training machinery only; no published number changed.
- Candidate checkpoint metadata, export validation, and the shared preprocessing
  contract accept one recorded soft POS/morphology parser-input architecture
  (`soft-upos-morph`). Existing bundles reconstruct encoder-only and the shipped
  `grc-joint-v3` artifact is unchanged.

## 0.57.1 (2026-07-18)

### Fixed

- Dependency decoding now finds the highest-scoring valid tree with exactly one root
  instead of repairing a multi-root optimum by keeping its strongest root edge. It
  rejects malformed, non-numeric, impossible, or non-finite score matrices with clear
  errors and handles empty sentences explicitly.
- Successor-model selection and artifact qualification now bind the corrected decoder
  identity and require the current v2 policy gates. The prior gates remain available
  only to verify evidence created with the earlier decoder.

### Changed

- Training evaluators, artifact commands, and runtime qualification consistently use
  the corrected single-root decoder and current content-addressed policy identities.
  Model weights, runtime defaults, and hosted assets are unchanged. Full-protocol
  remeasurement moves Perseus XPOS/UFeats and PROIEL UPOS/UAS down 0.01 point each,
  and PapyGreek UAS/LAS up 0.01 point each; the comparison conclusions are unchanged.

## 0.57.0 (2026-07-15)

### Added

- A clean source checkout can run `python scripts/reproduce_review.py` to verify a
  canonical SHA-256 manifest and reproduce a small, zero-dependency Greek result. The
  read-only receipt records package, interpreter, Git, manifest, evidence, and result
  identities without network access, model execution, bytecode, or cache writes.
- The independent-review kit includes a current `grc-joint-v3` model card, Greek neural
  data card, evidence and receipt map, architecture diagram, limitations matrix, exact
  expectations, and a structured discrepancy-report form.
- Prospective maintainers can define bounded ownership slices with explicit files,
  acceptance evidence, non-goals, risk profile, dependencies, and reviewer through the
  contributor guide and issue form.

### Changed

- The README, wiki, and Pages site now give independent review a visible entry point and
  distinguish the bounded offline receipt from the full neural benchmark protocol and
  from external scholarly review.
- Package metadata links directly to the public review kit. No model, runtime default,
  hosted asset, claims-registry value, or published benchmark number changed.

## 0.56.0 (2026-07-15)

### Added

- Neural runtime selection now has four stable labels: `default`, `fast`, `compact`, and
  `balanced`. `neural_variant()` / `neural_variants()`,
  `use_neural_pipeline(variant=...)`, and `GreekPipeline.neural(variant=...)` expose exact,
  dependency-free artifact and evidence identities without fetching a model.
- A content-addressed runtime-label policy and verifier award `compact`, `fast`, or `balanced`
  only from a passing artifact qualification and exact same-environment operational records.
  Public award reports contain operational summaries and hashes, never development task scores,
  predictions, rejected artifacts, or raw timing series.
- Greek CLI neural commands accept `--neural-variant`; translation accepts
  `--greek-backend neural --greek-variant LABEL`. Saved neural configuration and analysis
  receipts bind the label, registry, bundle, qualification, and award identities.

### Changed

- `default` remains the exact published `grc-joint-v3` artifact and makes no performance claim.
  The other three labels are reserved and unavailable until qualified successor artifacts exist;
  unavailable requests fail before dependency probing, network access, or cache mutation and
  never fall back. Variants with different artifact bytes must use distinct cache keys.
- `GreekPipelineConfig` uses schema 2 and `AnalysisReceipt` uses schema 4 for production neural
  provenance. Receipt schemas 1 through 3 remain readable for current hosted evidence without
  fabricating missing variant fields. No model, default, release asset, benchmark evidence, or
  published accuracy number changed, and no neural inference or locked-fold evaluation ran.

## 0.55.0 (2026-07-15)

### Added

- Export and optimization now share a content-addressed artifact-qualification gate bound to the
  frozen development manifest and successor-model selection policy. It independently rebuilds
  task/source reports, checks decoded-field parity, and records size, CPU latency, resident memory,
  runtime environment, and provider compatibility before an artifact can be promoted.
- Deliberately bad artifacts, compensating output drift, mismatched reference evidence, provider
  failures, hostile archives, duplicate/oversized JSON, and qualification bypass attempts have
  dedicated fail-closed tests. Qualified archives are byte-reproducible.

### Changed

- `export_onnx.py` produces only fp32 staged candidates; `quantize_grc_joint.py` performs the
  separately qualified weight-only/fp16 optimization. Both require explicit candidate identities
  and private reference evidence, and neither assumes that a smaller artifact is faster.
- Development runs can bind a caller-supplied candidate artifact identity while the default v3
  runner remains unchanged. The published `grc-joint-v3` asset, defaults, evidence, and benchmark
  measurements are unchanged; artifact qualification reads no locked test fold and publishes no
  development scores.
- The local release gate passes 4,028 tests with 18 expected skips and 5 known warnings, strict
  documentation, Ruff, strict mypy, public-API/import/footprint checks, all four notebooks, live
  asset integrity, build/Twine, and the unchanged 4,849 KB/224-file wheel.

## 0.54.0 (2026-07-15)

### Added

- Successor-model experiments now use a versioned, content-addressed selection gate over the
  frozen Perseus/PapyGreek development manifest. The gate protects all seven reported tasks
  globally and by source, protects OOV lemma behavior, balances the two source domains, and
  records operational limits and deterministic Pareto tie breakers.
- Candidate selection requires the actual verified development manifest, recomputes scores
  from integer item counts, rejects mismatched or unavailable evidence, and independently
  verifies the saved decision and ranking without model inference or locked-test access.
- Completed model-training receipts use schema 2 and bind the exact selection-gate file and
  digest. The reviewed inference-free environment fixture remains verifiable under schema 1.

### Changed

- The frozen reference gate permits at most 0.01 percentage point below baseline on each
  protected development value and requires non-negative weighted target gain. Historical v3
  scripts, model identity, runtime asset, defaults, and published measurements are unchanged.

## 0.53.0 (2026-07-15)

### Added

- A deterministic, leakage-audited development manifest now gives future Greek-model
  experiments one multi-domain selection contract across eligible Perseus and PapyGreek
  material. The public artifact records source membership and coverage without publishing
  private development predictions or performance.
- Development reporting provides official CoNLL-2018 metrics, paired comparisons, bootstrap
  intervals, coverage checks, and task/source/profile error anatomy from one canonical manifest.

### Changed

- The current PapyGreek regularized and diplomatic folds are work-disjoint from model training
  and cover all 1,551 sentences and 22,227 scored tokens. Published evidence, benchmark prose,
  annotation-profile provenance, and claim guards now point to the corrected immutable assets;
  the earlier overlapping 24,105-token measurements remain clearly identified as historical.
- Documentary reconciliation improves current regularized PapyGreek UPOS from 91.53 to 94.66
  and XPOS from 77.19 to 80.36 without changing other scored fields. The complete documentary
  profile is byte-identical on this fold, so no additional lemma lift is claimed.
- PapyGreek evaluation uses explicit windowed long-input inference and refuses incomplete
  prediction coverage instead of allowing truncated sentence tails to enter a score.
- CLAS reporting now uses the official CoNLL-2018 F1 definition over gold and predicted content
  words rather than treating it as gold-content accuracy.

## 0.52.0 (2026-07-14)

### Added

- The training-environment checkpoint is now complete. A guarded exact-source Colab workflow
  resolved the nine-root dependency closure in one isolated operation, captured the approved
  RTX PRO 6000 Blackwell hardware and CUDA stack, verified the immutable GreBerta revision without
  model weights, and produced content-addressed dry-run evidence. The normalized reviewed records
  are published under `training/results/a17-environment/`; raw resolver metadata remains private.

### Changed

- The Colab bootstrap no longer depends on the runtime image's optional `ensurepip` support.
  It creates the isolated venv without pip and installs version-pinned pip into that target before
  the single nine-root resolver operation.
- Environment preflight and completed-run receipts now bind direct roots, exact source SHA,
  GPU count/name/VRAM/compute capability/precision, fresh live promotion, resolver evidence,
  and the selected preflight receipt. The prospective template remains explicitly non-authorizing;
  the separately published validated lock records the reviewed live environment.
- Returned evidence verification is portable across Linux and Windows checkouts: fixed Colab
  command paths remain exact, while committed UTF-8 source inputs use Git's canonical LF bytes.

## 0.51.0 (2026-07-14)

### Added

- `aegean.greek` now exposes immutable, versioned annotation, domain, mapping,
  post-processing, and composed-analysis profile records. Canonical JSON and SHA-256
  identities make convention and resource choices inspectable without running a model.
- Built-in profiles describe the shipped canonical convention, Perseus/AGDT and PROIEL
  diagnostic differences, and PapyGreek regularized/diplomatic scope. The new
  `aegean greek annotation-profiles list|show` commands inspect the same registry.
- Analysis receipt schema 3 binds the complete returned output profile and ordered
  post-processing identity while retaining schema-1/2 readability and the unchanged
  `grc-joint-v3` model identity.

### Changed

- Opt-in documentary reconciliation and lemma rescue now record their configuration,
  evidence, seed-table identity, and active paradigm resource digest even when a
  particular sentence does not change.
- Interoperability documents require one inference and output-profile identity across
  their embedded analysis receipts. Exact UD-PROIEL scoring and the separate native-XML
  evaluation projection are now distinguished explicitly in the documentation.

## 0.50.0 (2026-07-14)

### Added

- `aegean.io` now provides an immutable `InteropDocument` envelope, typed conversion
  reports, strict schema/loss errors, and deterministic CoNLL-U conversion while retaining
  complete row structure, source alignment, editorial forms, confidence, receipts, profile
  identity, and provenance when present.
- Optional lazy adapters exchange analyses with spaCy `Doc`, Stanza `Document`, and CLTK
  `Doc` objects. Target-native annotations travel with a versioned, SHA-256-bound sidecar;
  explicit lossy imports disclose every unavailable field and omitted structural row.
- Portable JSON interoperability bundles bind the native projection, canonical sidecar, and
  report. `aegean greek interop export`, `import`, and `report` provide the same validated
  workflow from the command line.
- Separate `[spacy]`, `[stanza]`, `[cltk]`, and `[interop]` extras keep framework runtimes out
  of the zero-dependency core and the torch-free pyaegean `[neural]` installation.

### Changed

- `aegean doctor` reports each framework adapter and the combined interoperability extra.
  CI exercises real spaCy, Stanza, and CLTK objects on Python 3.14 in addition to the
  dependency-absent contract in the normal Python matrix.

## 0.49.0 (2026-07-14)

### Added

- `greek.iter_analyze_sentences` and the matching isolated-pipeline method provide
  backpressure-driven neural analysis for pre-tokenized sentence iterables. Sequential
  mode retains one sentence at a time; optional batching retains one transactional chunk
  and preserves source order and per-sentence analysis receipts.
- `aegean greek stream` reads tokenized sentences as JSONL from a file or standard input
  and emits each completed analysis as flushed JSONL. Long-input and calibrated-confidence
  controls match the Python iterator.

### Changed

- The existing `analyze_sentences` list API now collects the same bounded input engine.
  Streams capture their neural backend, calibration evidence, and opt-in documentary state
  when created, so later global changes cannot alter a stream in progress.
- Enabled documentary post-processing is restored automatically when the default neural
  pipeline is temporarily disabled and activated again.
- Package-version discovery no longer loads distribution metadata during top-level import;
  the bundled-data manifest uses the same release identity, and the analysis/visualization
  namespaces now load on first use.

### Fixed

- Neural batch analysis now rejects missing backend results instead of silently dropping
  sentences. Streaming also rejects malformed result counts, result types, and reordered or
  mutated tokens before yielding a failed chunk.
- Calibration activation now publishes legacy and typed-registry state atomically, preventing
  concurrent stream construction from observing mixed confidence evidence.

## 0.48.0 (2026-07-14)

### Added

- Neural training, evaluation, and package inference now share a dependency-free,
  versioned preprocessing contract for NFC forms, pretokenized Roberta alignment,
  whole-word truncation, label supervision, and lemma composition.
- Candidate joint-model checkpoints record their annotation profile, preprocessing version,
  tokenizer policy, and subword limit. The ONNX exporter requires a new model
  identity and produces a schema-1 content manifest under a distinct asset name.

### Changed

- Candidate joint-model training and evaluation configure and validate the serialized tokenizer
  once, use the same manifest-owned subword limit, and reject incompatible non-Roberta
  tokenizers before training.
- Export manifests retain model/license provenance, bind required sidecars and tokenizer
  bytes, and are refreshed for every exported graph variant.
  The published `grc-joint-v3` artifact, default, and measurements are unchanged.

### Fixed

- Training no longer supervises a final word split by subword truncation, accepts
  out-of-range lemma-script targets, or treats the CoNLL-U `_` placeholder and unchanged
  identity edits as resolved neural lemmas.
- New-model export refuses the existing `grc-joint` data key, immutable v3 identity,
  stale/foreign output directories, malformed checkpoint metadata, and mismatched
  preprocessing or tokenizer contracts.

## 0.47.0 (2026-07-14)

### Added

- Typed Greek confidence records now carry task, model, source path, optional domain,
  calibration identity, measured support, and explicit unavailable reasons. Caller-supplied
  `AbstentionPolicy` values produce hashed `accept`/`review`/`unavailable` decisions through
  Python (`confidence_domain` / `confidence_policy`) and the matching CLI options.
- Development-only fitting helpers now include `fit_temperature` and monotone
  `fit_logit_affine`; they fit caller-provided pairs and do not imply a domain calibration,
  threshold, or release claim.
- Neural analysis receipts use schema 2 when confidence calibration or policy hashes
  participate, while schema-1 receipts and the legacy flat confidence fields remain readable.
- Training reproducibility contracts now validate content-addressed environment locks,
  resolver-closure evidence, clean-repository closure-scoped preflight reports, and
  completed run receipts.
  The committed Colab lock remains an explicitly non-authorizing, unverified template until
  a live G4-preferred or A100-fallback environment is captured and promoted.

### Changed

- Lemma output records the exact composition path (`lookup_form_upos`, `lookup_form`,
  `edit_script`, `lookup_lower_fallback`, or `identity_fallback`). Typed confidence does not
  invent thresholds or out-of-domain claims; empirical source/task calibration remains
  evidence-gated.
- The 2026-07-10 GPU verification note now distinguishes the 0.33.0 release it supported
  from the captured runtime's structured 0.32.0 package version; measurements are unchanged.
- The live asset-integrity checker now uses the same verified Python 3.14 TLS compatibility
  path as package downloads; certificate and hostname verification remain enabled.

## 0.46.0 (2026-07-14)

A source-preserving Greek sentence-segmentation release. It separates the
document boundary policy selected for an analysis from the preprocessing
contract recorded by a pipeline backend, while preserving the published
`grc-joint-v3` model and its measured results.

### Added

- `segment_text()` and its `segment_sentences()` alias return immutable sentence
  boundaries with half-open source spans, stable policy identities, provenance,
  and strict JSON round trips.
- Named `default`, `prose`, `verse`, `inscription`, and `papyrus` policies expose
  their deterministic rules. A validated plugin seam accepts edition-specific
  segmenters without adding a runtime dependency or presenting rule scores as
  calibrated confidence.
- The Greek tokenize and pipeline commands accept `--sentence-policy`; sentence
  tokenization also offers `--rich` source-span and provenance output.

### Changed

- Raw and typed Greek analysis now use the same sentence-policy component.
  Complete, contiguous source `sentence_id` runs take precedence over inferred
  punctuation; partial, non-contiguous, and cross-document IDs are rejected.
- Terminal token records and shared interface rows carry boundary policy,
  provenance, optional confidence, and source spans when alignments prove them.
- `GreekPipelineConfig.segmentation` continues to identify backend preprocessing:
  the baseline records `pyaegean-punctuation-v1`, and the published neural bundle
  records `pretokenized`. Per-call `sentence_policy` independently chooses document
  boundaries before backend analysis.

### Fixed

- Sentence rules protect dotted abbreviations and numeric forms, keep punctuation
  clusters source-aligned, and avoid treating restored, unclear, or lost typed
  punctuation as observed boundary evidence.
- Baseline parser output with a token-count mismatch now fails with a clear error
  instead of producing misaligned records.

## 0.45.0 (2026-07-14)

A model-independent Greek foundation release. It makes runtime configuration,
long-input handling, source alignment, documentary form state, CoNLL-U structure,
analysis provenance, and the supported Python API explicit while preserving the
published `grc-joint-v3` model and its measured results.

### Added

- `GreekPipeline` instances isolate neural, treebank, lemmatizer, reconciliation,
  and profile configuration. Existing module-level helpers delegate to a default
  instance, while independent pipelines can run concurrently without changing one
  another.
- Neural analysis now returns a versioned contract with task support, completion
  status, warnings, confidence availability, and an exact analysis receipt. The
  receipt records model and asset identity, tokenizer and preprocessing versions,
  provider, profile, normalization, segmentation, and long-input behavior.
- Long neural inputs have explicit `strict`, `partial`, and `windowed` policies.
  Strict mode refuses overflow, partial mode marks omitted analysis, and windowed
  mode recombines overlapping windows with deterministic ownership and a valid
  single-root dependency tree.
- `SourceAlignment` records exact source slices, offsets, whitespace, normalization,
  and stable token identity. JSON, SQLite, tabular/review exports, CLI/MCP views, and
  Greek pipeline records preserve or display the alignment where applicable.
- CoNLL-U documents now preserve comments, multiword-token ranges, empty nodes,
  enhanced dependencies, and MISC fields. Predictive helpers remain word-only and
  refuse unsupported copied structures rather than presenting gold data as a model
  prediction.
- `TokenFormState`, `FormSegment`, and `SourceMarkupRef` distinguish diplomatic,
  regularized, normalized, and exact analyzer-input forms while retaining supplied,
  unclear, and lost segments with semantic markup provenance. Token-carrier EpiDoc,
  CoNLL-U, JSON, SQLite, CSV/Parquet, review files, CLI/MCP output, the TUI reader,
  and typed-token Greek analysis carry the distinction. Existing downloadable
  inscription and papyrus assets retain their legacy aggregate reading status.
- Lemma output now separates resolution, source, confidence, human verification,
  and review recommendation. Lookup, edit-script, identity fallback, and user
  correction remain distinct through runtime and review surfaces.
- The neural bundle manifest is versioned and authoritative for compatible runtime
  configuration. Corrupt, incomplete, or incompatible bundles fail before activation,
  while the existing v3 bundle retains its established behavior.
- `scripts/api-manifest.json` defines the reviewed facade modules and explicit public
  symbols. `scripts/check_api.py` protects all grandfathered names and signatures,
  rejects unsupported facade drift, and provides an explicit reviewed snapshot path
  after a completed deprecation cycle.

### Changed

- `pyaegean[all]` now includes the neural runtime. Translation can select deterministic
  or neural local grounding explicitly; provider generation remains separate from the
  local linguistic analysis supplied as grounding.
- Checkpoint validation uses risk profiles for documentation, code, persistence, and
  public-API changes. Documentation guards cover wiki integrity, help output, surface
  parity, benchmark claims, corpus facts, and a strict documentation-site build.

### Fixed

- `scripts/check_benchmarks.py --help` now exits after displaying help instead of
  continuing into benchmark checks.
- Checkpoint output configures UTF-8 before replaying captured command output, so
  box-drawing and Greek text do not crash a legacy Windows console.
- Neural activation and annotation preserve prior runtime state after both success and
  failure, and typed-token annotation retains the established rule-based behavior when
  no neural backend is active.
- Review-file integrity distinguishes an absent optional form from an explicitly empty
  form, and SQLite schema migration rolls back completely if an append fails.

## 0.44.2 (2026-07-12)

A correctness and crash-safety patch for caches, downloads, derived artifacts,
New Testament evaluation, and user-written outputs.

### Fixed

- Analysis-cache keys now distinguish lists from tuples, accept heterogeneous
  dictionary keys, and bypass unkeyable custom fingerprints. Independent SQLite
  cache instances use WAL/busy waiting and degrade to a cache miss or skipped write
  instead of surfacing lock contention to an analysis.
- Cross-process file locks now use kernel ownership on a persistent sentinel rather
  than check-then-unlink leases, closing the stale-holder/successor ABA race. Direct
  URL downloads also serialize by destination and recheck the completed artifact.
- Downloads reject negative `Content-Length` values. Tar extraction rejects device
  and FIFO members and caps both member count and expanded size.
- Derived models, indexes, extracted members, CLI results, GeoJSON, calibration,
  workbench, and exploratory-result files now replace their destination atomically.
  Failed extraction swaps restore the prior directory, including recovery from an
  interrupted swap that left it under `.old`.
- Default NT evaluation and error analysis refuse the bundled two-chapter sample as
  benchmark gold. Translation and AI rarity gates consult only an already-cached,
  SHA-256-verified full NT and never trigger a download for optional grounding.
- A documentary evaluation that implicitly activates the neural pipeline restores
  the previous off state on both success and failure.

## 0.44.1 (2026-07-12)

A reliability patch for downloads, persistent caches, offline lexical grounding,
and repeated evaluation in long-lived sessions.

### Fixed

- Downloads stop after the declared `Content-Length` instead of probing the socket
  once more, and a reset after a complete close-delimited response is accepted only
  when the assembled file matches its pinned SHA-256. Unpinned mirror responses
  remain strict and resumable rather than accepting potentially truncated content.
- Dataset and response-cache lock files gained ownership tokens and live-holder
  heartbeats, preventing a long active download from being mistaken for an abandoned
  lock. Version 0.44.2 subsequently replaced that lease design with kernel ownership
  to close its remaining check/unlink race.
- Persistent AI response caches merge each writer's changed keys over the latest
  complete on-disk generation, so independent clients no longer erase one another's
  cached completions.
- Newly extracted datasets embed their source checksum inside the atomically swapped
  directory while retaining the compatibility sidecar. A process interruption between
  the directory swap and sidecar write can no longer make stale content look like a
  trusted legacy extraction after an asset is re-pinned.
- The translation rarity gate no longer treats the bundled John 1 + Philemon sample
  as a representative New Testament frequency corpus. When the full corpus is
  unavailable it reports no rarity signal and degrades to ordinary content glossing.
- `aegean greek eval --documentary` restores reconciliation, lemma-rescue, and
  paradigm state even when scoring fails, and preserves settings that were already
  active in a long-lived REPL session.
- SQLite corpus appends update only the affected full-text rows inside the append
  transaction instead of dropping and recreating the FTS table, so concurrent searches
  no longer fail intermittently with `database is locked`.

## 0.44.0 (2026-07-11)

A correctness and fidelity release: every evaluation fold's gold reviewed and
corrected where defective, the affected rows re-measured, and a set of fixes
across the documentary levers, the CLI, the data store, and the docs.

### Fixed — gold data and conversion

- **AGDT→UD conversion, leaf apposition.** The converter mapped a leaf `APOS`
  relation to `cc`, a label UD reserves for coordinating-conjunction words; it
  now emits `appos`. The AGDT-derived folds were rebuilt on the corrected
  conversion — 73 DEPREL cells in the PapyGreek fold (v3) and its orig layer
  (v2), 15 in the verse fold (v2), 54 across the dev tracks (v2) — with every
  other cell byte-identical. The shipped model was trained under the old
  convention and now shows the confusion as a measured error (see
  `docs/benchmarks.md` and the wiki Limitations page).
- **The verse fold is tragedy-only (v2).** The 3-sentence sliver previously
  labeled hexameter is the Maximus *prose paraphrase* (the sentences do not
  scan) and was removed; `--track hexameter` is rejected with the reason. 11
  malformed gold lemmas (Latin homoglyph vowels, LSJ citation-form tails) were
  repaired, and the build now validates every emitted lemma is a clean Greek
  headword.
- **The DBBE fold drops mis-tagged marker glyphs (v2).** 11 non-linguistic
  glyphs (crosses, dividers, a koronis) that the gold mis-filed as words are
  now excluded like their mirror class, and a standalone `+` segments by form,
  splitting one 59-token run-on: 825 sentences / 9,191 tokens. The register
  wording follows DBBE's documented 7th–15th c. scope.
- **Re-measured rows** (sequential, one-shot; unchanged-by-construction metrics
  came back byte-identical): verse tragedy lemma 87.89 / LAS 73.33 (LAS CI
  [69.75, 78.28]); DBBE UPOS 86.74 / XPOS 76.40 / UFeats 85.86 / lemma 76.71;
  PapyGreek LAS 79.85 (reg, both lever variants) and 77.61 (orig) — the
  apposition correction prices the trained-in `cc` reading into LAS honestly.

### Fixed — documentary levers

- The Greek numeral sign (keraia) is no longer folded into the elision-mark
  set, so Milesian numerals (δʹ, τʹ) can never be relabeled CCONJ by the
  coordinator reconciliation.
- Lemma-rescue results now carry their true SEED/PARADIGM evidence class on
  every surface (pipeline records, explain, review export, `lemmatize_sourced`)
  instead of an incorrect IDENTITY "surface form unchanged" note, via the
  additive `SentenceAnalysis.lemma_source_override` channel; default-off output
  is byte-identical.
- `aegean greek eval --documentary` now activates the paradigm table, so the
  CLI reproduces the registry `documentary_full` lemma row; the rescue-cascade
  docstring names the real tiers (seed → paradigm).

### Fixed — CLI, evaluation entrances, data store, TUI

- `greek eval verse --drift` is rejected before any model load; `eval
  papygreek` and `eval nt` reject the ud-only `--bootstrap`/`--by-genre`
  instead of silently ignoring them; the `--batch-size`/`--documentary` option
  help lists the real target sets.
- An empty fold or empty track raises a clean error naming the track and
  source instead of a misleading evaluator crash.
- `greek work --ref` prints a follow-up that actually works for
  milestone/nested/range/comma refs, and a comma-list hint carries the full
  ref.
- `aegean data list` now counts, and `aegean data remove` now reclaims, the
  decompressed CoNLL-U the evaluation folds materialize (previously invisible
  and orphaned); `data fetch --version` prints a load hint only for corpora
  `aegean.load(version=)` supports; `aegean.load("sigla", version=...)` no
  longer falsely reports that no historical pins exist.
- The TUI console's `:exit`/`:quit`/`:q`/`exit`/`quit` now leave the console.

### Documentation and attribution

- NOTICE gains the verse-fold (UNESP Trees, CC BY-SA 4.0) attribution and
  corrects the DBBE author initial (C. Swaelens).
- Bekker addressing is documented with its real semantics: a line ref opens
  the span to the next *marked* line (Perseus marks every ~5th line; unmarked
  line numbers resolve to nothing), `1447a` is a page-column, and the whole
  page is the comma list `1447a,1447b`; the worked example cites the *Poetics*
  (tlg0086.tlg034). The MCP `greek_work` docstring documents milestone and
  comma-list refs.
- The orig-layer framing states the reg/orig pair measures raw documentary
  usage (orthography plus a minority of morphosyntactic regularizations); the
  Data-and-Provenance table carries every fetchable dataset, with a guard
  pinning table completeness.

## 0.43.0 (2026-07-11)

Two more firsts for the evaluation record: the cost of scribal orthography,
measured, and Byzantine verse.

### Added
- **The diplomatic-orthography row**: `greek.evaluate_on_papygreek(layer="orig")`
  (CLI: `aegean greek eval papygreek --layer orig`) scores the same 1,696
  sentences and gold as the published PapyGreek row, with the FORM column
  carrying the scribes' actual spellings (1,637 tokens differ: itacism,
  vowel-quantity confusion, nasal assimilation). Measured once, sequentially:
  UPOS 90.00 / UFeats 85.90 / lemma 81.80 / UAS 84.33 / LAS 77.64 against the
  regularized row's 91.05 / 88.57 / 86.13 / 85.71 / 79.89 — the pair isolates
  what documentary orthography costs, and lemma composition takes the largest
  hit. The fold is a pure form-swap of the regularized one (gold columns
  byte-identical, leakage re-checked on the diplomatic forms).
- **Byzantine verse tagging**: `greek.evaluate_on_dbbe()` (CLI: `aegean greek
  eval dbbe`) scores the pipeline against the DBBE gold standard (Swaelens,
  De Vos & Lefever, Language Resources and Evaluation 2025; CC BY 4.0): 822
  sentences / 9,203 tokens of unedited medieval book epigrams in scribal
  orthography, gold POS and lemma, leakage-checked. Measured once: UPOS 86.61 /
  XPOS 76.34 / UFeats 85.87 / lemma 76.74, with the mapped-tagset and
  Attic-lemma caveats stated. Tagging only: the gold carries no trees.
- **Margin-milestone addressing**: `--ref 17a` opens a Stephanus sub-page and
  `--ref 1447a10` a Bekker line, read generically from each edition's declared
  milestone markup; every existing ref form is unchanged.
- **Parity machinery hardening**: notebook coverage claims are now
  machine-checked (each carries a marker asserted to appear in a code cell of
  the named notebook), and the documentation site's navigation joined the
  tracked surfaces.

### Fixed
- The catalogue build script's GitHub-token gate now requires an exact
  `api.github.com` hostname rather than a substring match, and a legacy test's
  deprecated `tempfile.mktemp` calls are replaced; seven code-scanning false
  positives were dismissed with written justifications.

## 0.42.0 (2026-07-11)

The first leakage-clean tragedy evaluation.

### Added
- **The verse fold** (`greek.evaluate_on_verse`, CLI `aegean greek eval verse
  [--track tragedy|hexameter|all]`): gold manual dependency annotation of
  Euripides, *Bacchae* 1-169 from the UNESP Trees project (Perseids/Arethusa,
  CC BY-SA 4.0), found by a deep multi-avenue search after every known treebank
  avenue had been verified blocked, converted through the same machinery as every
  other fold, and leakage-checked sentence-by-sentence in its build (0 overlaps
  with training; the only Euripides the model trains on is *Medea*). The gold
  survived a close scholarly spot-check before any number was pinned. Measured
  (CPU sequential): tragedy UPOS 90.88 / UFeats 92.79 / lemma 87.35 / UAS 79.73 /
  LAS 73.06 over 735 tokens, with wide bootstrap confidence intervals disclosed —
  a small-sample genre-conditioned datapoint, never a headline number, and the
  first honest tragedy accuracy anywhere. The substantive finding: tragedy parses
  ~7 LAS points below documentary papyri — poetic word order and hyperbaton are
  materially harder than either prose register. A directional sliver of didactic
  hexameter (Maximus, 25 tokens) rides along as a footnote, deliberately unpinned.

## 0.41.0 (2026-07-11)

The documentary levers land with their measured rows, SigLA grows to 802
documents, and the work-addressing, lexicon, and distribution surfaces each take
a step.

### Added
- **Opt-in documentary levers, measured**: `greek.use_documentary_reconciliation()`
  relabels the closed coordinator class (καί, δέ, τε, ...) only where the model
  emitted the always-wrong `X` reading, and `greek.use_documentary_lemma_rescue()`
  consults the curated offline tiers (seed, then the guarded paradigm table; the
  ending rules deliberately excluded by measurement) for lemmas the model honestly
  left unresolved, each rescue carrying its own evidence class. Both are off by
  default and byte-identical when off; CLI: `greek eval --documentary`. Measured
  once, sequentially, on the pinned PapyGreek fold: reconciliation lifts the
  opt-in row to UPOS 94.31 / XPOS 80.06 (from 91.05 / 76.76) with every other
  metric byte-identical; adding the rescue lifts lemma to 86.36. On the literary
  dev fold the conservative reconciliation touched 9 of 22,135 tokens with zero
  regressions; the aggressive variant exists but is documented against. The
  published baseline row is unchanged: the levers earn their own registry rows.
- **SigLA corpus v4**: 802 documents (up from 781), adding the Thebes, Khania,
  Gournia, Knossos, Phaistos, and Kea pieces of the newer SigLA release; homophone
  subscripts and apparatus classification carried through; one upstream word
  re-division (PE 2) accepted as legitimate re-editing.
- **Citation-scheme awareness for fetched works**: `greek.citation_scheme(work)`
  reports how an edition addresses itself (book.line for verse, Stephanus sections
  for Plato, book.chapter.section for prose historians), read from each TEI's own
  declared structure; a `--ref` that does not resolve now names the work's scheme
  and suggests the exact comma list for sibling ranges.
- **The Suda** joins the lexicon registry as a deep-link entry (the Suda On Line;
  translations CC BY-NC-SA, the Adler Greek text public domain) alongside
  Montanari and Slater: 9 registry lexica (6 hosted, 3 deep-link).
- **The browser demo joins the documentation site's table of contents** ("Try it
  in your browser" on https://ryanpavlicek.github.io/pyaegean/), and a conda-forge
  recipe is prepared for submission.

### Fixed
- The four TEI choice-corpus builders share one extraction driver again
  (`choice_prefer` threaded through `build_greek_corpus`, byte-identical output
  proven against the conformance battery); the export-format registry is a single
  canonical constant (`aegean.io.EXPORT_FORMATS`); the paradigms, phonetic-compare,
  and visualization capabilities gained their missing notebook coverage.

## 0.40.0 (2026-07-11)

Documentary-Greek research infrastructure, a measured cross-script null result,
surface parity across the demo/MCP/notebooks, and the anti-drift machinery that
keeps every surface current from now on.

### Added
- **The PapyGreek convention decomposition**: `greek.papygreek_convention_report()`
  (CLI: `aegean greek eval papygreek --drift`) reproduces the published
  documentary-Koine row exactly, then partitions its two weakest cells. Of the
  8.95-point UPOS gap, 5.13 points (57.3% of all UPOS errors) sit on the
  coordinator class alone (καί, δέ, τε: tagged under three incompatible
  conventions in the merged training treebanks); of the 23.24-point XPOS gap,
  13.62 points are convention or encoding, and forgiving them XPOS would read
  90.38%. A measurement decomposition only, mirroring the PROIEL one; the
  published row is unchanged.
- **PapyGreek dev folds** (`papygreek-dev-tagging`, `papygreek-dev-parse`;
  `greek.evaluate_on_papygreek_dev(track=...)`): document-disjoint experiment
  data built only from the source documents that contributed nothing to the
  pinned test fold, leakage-refiltered against the training set. Improvement
  experiments validate here; the test fold is measured once per shipped change
  and never fitted to. These folds never produce a published number.
- **Cross-script Procrustes alignment, shipped with the null it measured**
  (`analysis.align_scripts`, `rank_known_pairs`, `recover_identity`; exploratory):
  aligning Linear A to Linear B distributional sign embeddings recovers **no**
  correspondence signal at this corpus scale — leave-one-out over the 53
  chart-shared sign pairs scores top-1 0.000 with top-5 at chance, while
  self-alignment recovers 90.1% (the misses are distributional twins), so the
  failure is absence of signal, not broken machinery. The module ships as the
  instrument that measured that negative result; a test pins the null so any
  change that suddenly "finds signal" fails loudly and demands scrutiny. Every
  output is exploratory-labelled and nothing here reads a sign.
- **A completion dropdown in the TUI command console**: typing opens a floating
  list of matching commands with a one-line description each (`↑`/`↓` pick,
  `Tab`/`Enter` complete, `Esc` closes); the inline ghost-text still previews the
  best match, history recall and the console's key-safety rules are unchanged,
  and no new dependency was added.
- **Two MCP tools** (fifteen → seventeen): `greek_explain` (each token's lemma
  evidence class in plain language) and `corpus_diagnose` (the corpus health
  report as structured data). **Six browser-demo cards** (explain, diagnose,
  apparatus summary, Linear B dossiers, seriation, allograph groups) and the
  0.34–0.39 features woven into all four notebooks.
- **Anti-drift machinery**, so surfaces stop lagging features: a surface-parity
  manifest (`scripts/surface-manifest.json`) where every capability declares
  covered-or-excluded per surface, enforced by a guard test in both directions;
  an EpiDoc extraction conformance battery run against every epigraphy builder
  (the reading-fusion class can never ship silently again); registry
  exhaustiveness tests (evidence classes, lexica, providers, corpus ids, export
  formats enumerated live against every consumer surface); a corpus-facts
  registry pinning document/token counts to their doc echoes, re-measured weekly;
  and `aegean.data.fetch_text`, the shared fetch-and-materialize helper carrying
  the capped decompress, atomic write, and re-pin freshness stamp (with
  `expect_gzip` so a declared-gzip asset refuses a corrupt body instead of
  materializing it). Contribution rules for both are in CONTRIBUTING.

### Fixed
- The machinery caught its first drift while being built: the CLI cheatsheet's
  export-format table had omitted the RDF formats since 0.36.0 (now listed and
  pinned), a stale SigLA version label, and two evidence-class enumerations that
  had fallen behind the registry.

## 0.39.0 (2026-07-11)

The correctness-and-fidelity release: nine data assets rebuilt against their
sources, the paradigm backend made honest on ambiguous forms, and a wide set of
fixes across the export, visualization, and data-management surfaces.

### Fixed
- **The paradigm backend no longer serves arbitrary picks as grounded lemmas.**
  With `use_paradigms()` active, a form matching more than one distinct paradigm
  lemma (φωτός is the genitive of both φώς and φῶς), or a capitalized surface
  (Πέτρος is not the common noun πέτρος), now falls through as an honest miss
  instead of a confident wrong answer, and the nominal table is consulted only
  where the guarded ending rules do not already resolve the form (so ἔχει stays
  the verb ἔχω, never the noun ἔχις). Paradigm hits report their own evidence
  class, `LemmaSource.PARADIGM` (previously folded into `seed`), and
  `greek explain` names the UniMorph table. Re-measured on the full NT: the
  backend's lift is now 66.98% → 71.21% (was 71.96%), trading 0.75 accuracy
  points to cut confidently-wrong grounded lemmas from 742 to 218 and
  wrong-where-the-baseline-was-right from 420 to 10.
- **`grc-paradigms` rebuilt (v2)** with a gender cross-check: noun genders are
  now validated against attested treebank data plus a curated feminine
  second-declension list (Smyth §230 N.), fixing the textbook feminines the
  UniMorph source mislabels (ἡ δοκός, ἡ κιβωτός, ἡ ψῆφος, ἡ γνάθος) and filling
  unambiguous -μα neuters: 4,338 gender cells corrected or filled across 284
  lemmas.
- **The Autenrieth index rebuilt (v2)**: lemma keys and headwords now derive from
  each entry's own `<orth>` Beta Code behind a well-formed-Greek gate, recovering
  22 core Homeric headwords the malformed Perseus key attributes had made
  unreachable (δῆμος, δηλέομαι, δημοβόρος, δήν, δηρός, ἐύξεστος, …) and giving
  δῆλος "clear" back its own entry beside the island Δῆλος; the vowel-quantity
  placeholder no longer corrupts 82 definition bodies; both Autenrieth homographs
  of δέω merge under one reachable entry; Greek inside citations converts. 9,660
  lemmas.
- **The SigLA corpus rebuilt (v3)**: the homophone signs AB76 RA₂, AB29 PU₂, and
  AB66 TA₂ are now decoded from SigLA's own transliteration pairs instead of
  collapsing onto plain RA/PU/TA (64 attestations; HT 1 reads QE-RA₂-U, agreeing
  with GORILA and the bundled corpus). Apparatus statuses unchanged; the loader's
  apparatus note now states SigLA's actual reading categories.
- **Five epigraphy corpora rebuilt** to fix apparatus-handling defects in the
  extraction: EDH (v3) no longer bakes `#`-joined parallel word-forms into token
  text (132 tokens across 81 inscriptions now carry one reading with the variants
  as alternates), and isicily / iip / iospe / igcyr (v3) no longer fuse both
  members of a TEI `<choice>` into one garbled token — the preferred member is
  kept (expansion over regularization over correction, the same policy the DDbDP
  extractor has always used), correcting 725 documents across the four corpora
  and tightening reading statuses the discarded member had wrongly inflated.
- **The PapyGreek fold rebuilt (v2)**: five gold lemma cells carrying PapyGreek's
  internal numeral-value annotation (`β|num:2|`) reduce to the plain letter-numeral
  reading; the registry lemma cell moves 86.11 → 86.13 (+5 tokens, every other
  metric byte-identical). The fold's decompressed cache now records which archive
  it came from, so a re-pinned fold re-extracts instead of silently serving the
  old gold, and the extraction is atomic.
- **`viz.parse_period` reads cross-era and abbreviated dates correctly**: each
  side of a range now parses its own era, so "27 BC - 14 AD" spans the epoch
  instead of collapsing to a BCE range, "5th cent. BCE" is a century rather than
  the year 5, and Roman-numeral century ranges ("II-III century C.E.") span both
  centuries — 904 shipped documents' chronologies corrected, with no previously
  parsed string lost.
- **`analysis.seriate` is now deterministic and input-order-invariant**: the
  ordering comes from the Fiedler eigenvector of the similarity Laplacian
  (a pure-Python Jacobi eigensolver) with a canonical direction, so any
  permutation of the same assemblages recovers the same sequence up to the
  documented reversal; the old power iteration could return a different, wrong
  ordering depending on input order.
- **GEXF export is readable by networkx again**: `analysis.graph.to_gexf` writes
  the 1.2draft namespace both networkx and Gephi accept (the 1.3 namespace made
  `networkx.read_gexf` reject every export).
- **Geo aggregation collapses whitespace variants of one site**:
  `geo.to_geodataframe(level="site")` and `geo.word_distribution` aggregate by
  the normalized gazetteer key and emit the canonical site label (line-split
  spellings previously produced duplicate rows at identical coordinates), and
  `viz.plot_findspots` resolves through the same index so its counts agree.
- **`analysis.hands.dossiers` requires a Linear B corpus**: running it against
  another script's corpus invented archival series from unrelated designations
  ("IG XV 1" is not a series); it now raises a clear error, and the hands/dossier
  docstrings state that hand counts are editorial attribution strings, not a
  census of scribes.
- **Versioned cache entries are now managed disk**: `aegean data list` counts
  `name@version` entries fetched via `--version`, `data remove NAME` reclaims
  them, and `data remove NAME --version v1` removes one pinned version
  surgically (previously they were invisible and unremovable).
- **RDF export hardening**: an unusable `base_uri` (a space or control character)
  raises a clear error instead of producing a JSON-LD document that silently
  drops every node; a Trismegistos subject is minted only from a note that is
  exactly a TM identifier (never from prose that mentions one); DDbDP subjects
  use the `http://papyri.info/ddbdp/…` scheme papyri.info's own linked data uses
  (the https form was a distinct RDF node co-referring with nothing); a corrupt
  cached DDbDP URI map degrades to Trismegistos subjects with a warning instead
  of raising.
- **Citations deduplicate comma-list references**: loading a work with a
  duplicated passage reference no longer repeats it in `cite()`.
- **Reviewer names containing commas survive the review merge**: merged
  provenance credits "Smith, John" as one reviewer, not two.
- **A corrupt or partial bundled calibration file** raises the calibrated-
  confidence error with reinstall guidance instead of leaking a JSON traceback,
  and the docs now state precisely which lemmas carry a calibrated confidence:
  the neural pipeline's calibrated lemma confidence covers its full composition
  including the internal training-form lookup (that inclusion is the calibration
  target); lemmas resolved by an offline lexicon backend carry none.
- **Benchmark prose corrections**: the PapyGreek section now discloses that
  scoring is on the regularized spelling layer and gives the full exclusion
  accounting (1,696 of 4,557 sentences kept, with the manifest published), and
  the PROIEL decomposition names its quantities correctly (36.5 is the total LAS
  gap; 19.0, the label-only component, is the UAS-to-LAS gap).

### Added
- `greek.LemmaSource.PARADIGM`, `ParadigmLexicon.lemma_options` (the distinct
  lemma set for a form), `aegean.data.versioned_bytes` /
  `aegean.data.versioned_entry_paths`, and `aegean data remove --version`.

## 0.38.0 (2026-07-11)

The research-workflow release: collaborate on corrections, pin exact data versions,
and the first documentary-Greek parsing evaluation.

### Added
- **The first documentary-Greek dependency evaluation**: `greek.evaluate_on_papygreek()`
  (CLI: `aegean greek eval papygreek`) scores the neural pipeline on a new fold of
  1,696 sentences / 24,105 tokens of papyrus letters and petitions, converted from
  the PapyGreek Treebanks (CC BY-SA 4.0) through the same AGDT scheme the model
  trains under. Measured: UPOS 91.05 / UFeats 88.57 / lemma 86.11 / UAS 85.71 /
  LAS 79.89 — scheme-matched out-of-domain parsing runs ~16 LAS points above the
  convention-capped PROIEL row. The fold is leakage-checked sentence-by-sentence
  against the training set: 354 overlapping sentences were found (Pedalion ships a
  documentary-papyri subset) and excluded.
- **The PROIEL convention decomposition**: `greek.proiel_convention_report()` (CLI:
  `greek eval ud --fold proiel --drift`) turns the qualitative "convention-capped"
  caveat into measured numbers — 24.2 of the 40.6 UFeats gap points are feature
  types the model's scheme cannot emit, and 19.0 of the 36.5 LAS gap points are
  correctly-attached words labeled by a different convention, 68.9% of them in five
  systematic relation pairs. A measurement decomposition only: the published rows
  are unchanged.
- **Multi-reviewer corrections**: `io.merge_review_tables` and
  `aegean review merge A.csv B.csv --corpus X` combine several reviewers' copies of
  a review export, applying agreements and surfacing per-field conflicts (never
  silently resolving them); the applied corpus stamps every contributing reviewer.
- **Versioned data pinning for reproducibility**: `aegean.load(id, version="v1")`
  and `aegean data fetch <name> --version v1` fetch the superseded historical pin
  of a dataset (the six 0.29-era epigraphy corpora keep their v1 assets hosted,
  with the original checksums recovered and enforced), so a paper can name and
  re-fetch the exact data snapshot it used.
- **Autenrieth's Homeric Dictionary** joins the lexicon registry
  (`use_lexicon("autenrieth")`): 9,663 lemma entries from the Perseus digitization
  of the 1891 public-domain text, homograph senses merged rather than dropped.
  Slater's Lexicon to Pindar stays deep-link-only: the 1969 De Gruyter edition
  remains in copyright (verified against the publisher's live catalogue).
- **Richer work citations**: `load_work` refs accept comma lists ("1.1,1.5"), and
  the exact canonical citation of what was selected ("Homer, Iliad 1.1-1.50") now
  travels in provenance, `corpus.cite()`, and a `cite it:` line on `greek work`.

## 0.37.0 (2026-07-11)

Deeper Aegean scholarship: apparatus everywhere, scribal hands, and an offline
paradigm backend for Greek.

### Added
- **The offline paradigm backend**: `greek.use_paradigms()` fetches a nominal
  paradigm table derived from UniMorph Ancient Greek (CC BY-SA, 25,643 forms) and
  slots it into the offline lemmatization and morphology cascade, covering the
  irregular and third-declension nominals the ending rules cannot (γυναικός → γυνή,
  πατράσι → πατήρ, ὕδατος → ὕδωρ, each verified against Smyth). Measured on the full
  Nestle 1904 NT: offline lemma accuracy 66.98% → 71.96% with the backend active
  (7,251 corrections, 420 regressions on genuine lexical ambiguities; evidence:
  `training/results/paradigms-lift-2026-07-11.json`).
- **SigLA editorial apparatus decoded**: the fetched 781-document SigLA Linear A
  corpus now carries `ReadingStatus` like every other corpus — 309 tokens across 205
  documents that previously loaded as securely read are now honestly UNCLEAR, with
  each SigLA marker's meaning verified against the project's own documentation and
  the composition notation deliberately left out of certainty judgments.
- **A uniform apparatus surface** (`core.apparatus`): `alt_readings()` lists every
  token carrying alternate readings in one shape across corpora, and
  `apparatus_summary()` profiles a corpus's editorial state; `corpus.diagnose()` now
  counts alternate-reading tokens in its status profile.
- **Scribal hands and dossiers for Linear B** (`analysis.hands`): documents grouped
  by the editors' hand attributions, per-hand profiles, and site-and-series dossiers
  (the standard Mycenological working unit) over the DAMOS metadata — 291 hands and
  212 dossiers in the full corpus. CLI: `aegean analyze hand`, `analyze dossiers`.
- **Cypriot analysis parity** (`scripts.cypriot.analysis`): a syllabary profile
  against the ICS grid (54 of 55 signs attested in IG XV 1; the gap is XA) and a
  Greek-bridge coverage report by editorial status. CLI: `analyze syllabary`,
  `analyze bridge`.
- **Seriation and chronology tools** (`analysis.seriation`, exploratory):
  Brainerd-Robinson similarity with a deterministic ordering for assemblage
  hypothesis-generation, and `chronology()` parsing date metadata into spans with
  the unparsed fraction always reported.
- **Allograph reporting** (`analysis.allographs`, exploratory): the variant-form
  groups the sign inventories actually encode (homophone numbers like RA/RA₂,
  catalogue suffixes), with the line drawn explicitly at palaeographic allography,
  which the data does not carry.

## 0.36.0 (2026-07-11)

Linked Open Data, a wider gazetteer, and new ways to see the corpora.

### Added
- **Linked Open Data export**: `aegean export <corpus> -f ttl` (Turtle) or `-f jsonld`
  (JSON-LD), `io.to_rdf` in Python. Subject URIs come from the authoritative
  identifiers in the data, never invented: DDbDP documents get their real papyri.info
  URIs (via a new fetched identifier map harvested from papyri.info's own source data;
  57,331 of 57,331 documents resolve), EDH documents their Trismegistos URIs, I.Sicily
  its project URIs; documents without an external identifier use a documented `urn:`
  fallback or your `--base-uri`. Every document carries Dublin Core terms, WGS84
  coordinates where a findspot is known, and the corpus license as a machine-readable
  triple, so NonCommercial obligations travel with the data.
- **The find-site gazetteer now covers the Greek epigraphy corpora**: 38 new
  find-places (94 sites total, 78 Pleiades-linked), each verified against its live
  Pleiades representative point before linking; `aegean geo` yields rows for
  isicily/igcyr/iospe/iip/edh, and find-place labels split across lines in the source
  now resolve to their gazetteer row. Coverage and the deliberately-unlinked cases
  (modern names, medieval places, region-level labels) are recorded with the data.
  Pleiades (CC BY) is now credited in NOTICE.
- **Sign co-occurrence graph export** (`analysis.graph`): GEXF and GraphML writers for
  pattern-hunting in Gephi or networkx, using the same counting conventions as the
  existing co-occurrence analysis; exploratory framing carried in the module.
- **Three new plot kinds**: `aegean plot findspots` (find-site map), `plot timeline`
  (documents over parsed date ranges, with the unparsed fraction stated on the
  figure), and `plot signnet` (the co-occurrence network). Each accepts
  `backend="plotly"` for an interactive version via the new `[viz-interactive]` extra;
  matplotlib remains the default.

## 0.35.0 (2026-07-11)

Calibrated confidence for the neural pipeline: a number you can trust, or no number at all.

### Added
- **Per-token calibrated confidence** on the neural pipeline's UPOS and lemma
  predictions: `greek.use_calibration()` loads the shipped calibration, then
  `greek.pipeline(text, with_confidence=True)` (CLI: `--confidence` on `greek pipeline`
  and `greek explain`; the TUI shows the column when active). The number is an estimate
  of the probability the prediction is correct, produced by temperature scaling — the
  raw softmax is deliberately never exposed, and asking for confidence without a
  calibration is an error, not a fallback. The calibration is fitted on the UD Perseus
  dev fold only and its quality is measured: expected calibration error 1.11% (UPOS)
  and 6.29% (lemma) on the test fold, protocol and caveats in the Benchmarks pages.
  Lemmas resolved by an offline lexicon backend carry no model confidence; their
  evidence class (`attested`/`seed`) speaks for them. Within the neural pipeline the
  calibrated lemma confidence covers the model's full composition, including its
  internal training-form lookup: that inclusion is what the calibration is fitted
  on. New public API: `use_calibration`,
  `disable_calibration`, `Calibration`, `fit_temperature`, `ece`,
  `temperature_softmax`, `top1_confidence`, `UncalibratedConfidenceError`; the fitting
  and measurement protocol ships as `training/calibrate_temperature.py` with its
  evidence file.

## 0.34.0 (2026-07-11)

Finding your way in, and seeing what the tools did: a documentation, diagnostics, and
explainability release.

### Added
- **A researcher-facing documentation site.** The project site
  (<https://ryanpavlicek.github.io/pyaegean/>) now opens with a landing page: a
  60-second quick start, a find-your-path router by kind of researcher, and the install
  matrix, with the API reference as a section beside it. The README gained the same
  quick start for researchers near the top.
- **Three persona walkthrough notebooks** under `notebooks/`: the epigraphist
  (inscriptions, apparatus, export, citation), the New Testament reader (gold
  annotations, glossing, the review loop end to end), and the Aegean researcher (all
  four scripts, accounting, the honesty framing). Every offline cell executes in CI;
  heavy cells sit behind the notebooks' one `RUN_HEAVY` switch.
- **`greek.explain_pipeline(text)`** (CLI: `aegean greek explain`) renders a
  plain-language account of what the pipeline did to each token — the lemma's evidence
  class, whether it needs review, and what that class means — derived from the same
  records `pipeline()` returns, never a re-run. Deliberately class-based: there are no
  confidence numbers.
- **`corpus.diagnose()`** (CLI: `aegean doctor corpus <id> [--deep]`) builds a corpus
  health report: reading-status profile, accounting reconciliation (a discrepancy is
  reported as a lead, never a verdict), numeral-pattern anomalies, provenance and
  citation completeness, review state, and (deep) sign-frequency outliers; renders to
  terminal, Markdown, or a DataFrame for sharing.
- **Library logging.** `aegean.set_verbosity("info")` (callable or context manager,
  env `PYAEGEAN_LOG`) turns on stdlib logging of the fetch/load/build journey. Off by
  default, never logs corpus text, and adds nothing to import time.
- **Progress everywhere long.** `progress=` callbacks (and TTY live lines on the CLI)
  now cover the whole-corpus SQLite materialise (`aegean.load("ddbdp")` end to end),
  `to_sqlite`/append, token-level CSV/Parquet export, corpus annotation, and dataset
  downloads (byte-level, resume-aware) with archive extraction. Defaults change
  nothing: every output is byte-identical with the callback off.
- **A public-API stability gate.** `scripts/check_api.py` diffs the package's public
  surface (2,200+ names, statically analyzed) against a committed baseline in CI;
  removing or changing a public signature without its deprecation cycle now fails the
  build. A new wiki **Data Model** page documents the object hierarchy, annotation
  conventions, persistence contracts, and extension invariants for advanced users.

### Fixed
- **The rule lemmatizer no longer fabricates lemmas for contracted `-οῦς` nouns.**
  Ἰησοῦ was confidently lemmatized to the non-word Ἰησός (and the κύριος paradigm to
  the mis-accented κυρίος); curated seeds now resolve Ἰησοῦς, νοῦς, χοῦς, and the
  κύριος family correctly, and the contract-noun genitive can no longer strip to a
  fabricated form (regular genitives like Χριστοῦ → Χριστός are untouched). Measured
  on the full Nestle 1904 NT: +1,135 tokens corrected, zero regressions; the offline
  NT lemma figure moves 66.16 → 66.98 (evidence re-measured through
  `scripts/check_benchmarks.py`).
- **Error messages tell you what, where, and what to do next.** An EpiDoc directory
  import now names the file (not just the directory) a parse error lives in, a missing
  path says `no such EpiDoc file:` like its siblings, and a source that yields zero
  documents is an error instead of a cheerful empty corpus. A failed download no
  longer claims a partial file was kept when nothing was downloaded, and says what is
  and is not in your local store. `aegean.load` gained the same case-folding and
  did-you-mean the other entry points had. Activating the neural pipeline without the
  `[neural]` extra says to install it before any download starts, and a corrupt cached
  model bundle explains how to re-fetch instead of leaking an onnxruntime traceback.
  Opening a file that is not a pyaegean corpus database, and querying with an unknown
  field, both name the problem and the fix at the library level, matching what the CLI
  already did.

## 0.33.0 (2026-07-10)

GPU execution and batched inference for the neural backends.

### Added
- **The neural pipeline uses a GPU automatically when one is available.** Both neural
  backends (the joint pipeline and the GreTa lemmatizer) select their ONNX Runtime
  execution providers through one shared resolver: CUDA preferred, then DirectML,
  always with the CPU as fallback; a plain CPU install behaves exactly as before.
  `PYAEGEAN_ORT_PROVIDERS` (comma-separated provider names) overrides the selection
  as given, and an unavailable name is a clean error listing what the install offers.
  New `greek.neural_backend_info()` reports the available and active providers.
- **Batched neural inference.** `greek.analyze_sentences(sentences, batch_size=N)`
  runs N sentences per model call; the evaluators accept the same `batch_size`
  (`evaluate_on_ud`, `evaluate_by_genre`, `evaluate_on_nt`, `heldout.score`; CLI:
  `aegean greek eval ud --batch-size 32`). Verified prediction-identical to
  sequential inference, CPU and GPU, on a fixed verification set (evidence:
  `training/results/gpu-verify-2026-07-10.json`): zero token-level differences,
  with CPU batching about 4x faster and a data-center GPU at `batch_size=32` about
  90x. Every published benchmark number remains measured on the CPU provider,
  sequentially; the recorded protocol is unchanged.

## 0.32.0 (2026-07-10)

A correctness and end-to-end reliability release: the full user journeys (import your own
text, annotate, review, export, re-read; fetch, analyze, export) are now tested as whole
lifecycles, and the defects that audit surfaced are fixed.

### Fixed
- **The review loop kept every machine value through the documented CLI journey.**
  `review apply` gained `--annotate` (and the backend flags), matching `review export`; the
  export's printed next-step command includes it. `from_review_table` now takes each
  `<field>__pred` from the table's own `pred_*` column (the value the reviewer actually saw),
  so the audit trail survives even against a freshly-loaded corpus.
- **Corrections can no longer land on the wrong word.** `from_review_table` verifies each
  row's exported token text against the token it matched and raises a clear error on a
  mismatch (a changed or wrong corpus), on duplicate rows with conflicting corrections, and
  on corrected rows that match no token. A malformed CSV surfaces as a clean error. A
  morphology correction lands on the same key that supplied the prediction (`morph` or UD
  `feats`), tokens without a position are no longer exported (their corrections could never
  round-trip), and cells that would execute as spreadsheet formulas are neutralized on export.
- **The neural lemmatizer no longer emits the `_` placeholder as a lemma**, and an
  edit-script identity result on an out-of-vocabulary form is now honestly
  `identity`/needs-review rather than a grounded `neural` lemma, restoring the pre-0.28
  calibration (a genuine identity lemma from a lookup, e.g. a nominative, stays resolved).
  `missing_forms` now sees unresolved forms under the neural pipeline. Measured on the full
  recorded protocol (evidence: `training/results/lemma-remeasure-2026-07-09.json`): NT lemma
  87.03 → 87.96 (+0.93, about 1,280 of 137,303 tokens), UD Perseus lemma 94.29 → 94.27
  (AGDT capitalizes proper-noun lemmas), UD PROIEL lemma 90.50 → 90.51; UPOS/UAS/LAS are
  untouched by the fix. The neural benchmark rows are re-pinned to the same run, which also
  trues up a few hundredths of pre-existing evaluation-path drift on the non-lemma cells.
- `evaluate_by_genre(bootstrap=True)` no longer aborts on a genre bucket with a single
  sentence; the bucket falls back to point scores and stays flagged thin.
- **Token-level CSV/Parquet/DataFrame exports carry the editorial reading status** (a
  `status` column), so a spreadsheet can tell a restored reading from a securely-read one.
- Merging corpora (`aegean.combine`, multi-corpus databases) keeps `edition_fidelity` when
  every input agrees on one value.
- The `local` AI provider: the missing `pyaegean[local]` extra now exists, the response
  cache keys on the endpoint URL (two local servers can host different models under one
  name), and the TUI reader's translate option recognizes a configured keyless local server
  and routes to the first configured provider rather than assuming Anthropic.
- An extract dataset fetched from an env-override mirror now records what was extracted, so
  a later pinned fetch re-validates it; `aegean doctor` reports a leftover superseded
  extraction (`<name>.old`) with the right fix.
- The text profiler bounds hostile combining-mark floods and no longer mistakes ordinary
  English, file paths, or source code for Beta Code (accent markers must follow vowels, and
  real Beta Code density is required).
- The TUI now marks unresolved/identity lemmas with their evidence class in the workbench
  pipeline tab and the reader's offline/neural analyses, matching the CLI.
- The browser demo's text inputs no longer collapse to a sliver on the cards that pair a
  dropdown with an input (the Greek bridge, sign inventory lookup, EpiDoc export, and cite
  cards): a dropdown now sizes to its content and the input takes the remaining row.

### Added
- **Progress reporting on the long evaluations.** `evaluate_on_ud`, `evaluate_by_genre`,
  `evaluate_on_proiel`, `evaluate_on_nt`, `heldout.score`, and `pipeline_conllu` accept a
  `progress(done, total)` callback, and `aegean greek eval` paints a live per-sentence
  progress line on the terminal (TTY only, so piped and scripted runs stay clean). The
  whole-NT evaluation runs about an hour on plain CPU; it no longer runs silently.
- **`aegean greek missing-forms CORPUS`**: the unresolved word forms of a corpus, ranked by
  frequency, as candidates for a sourced contribution (the CLI face of
  `greek.missing_forms`).
- `from_workbench_export(..., script_id=)` so a non-Linear-A corpus re-imports under its own
  script; the workbench and EpiDoc docs now state exactly what those formats do and do not
  preserve (annotations and, for workbench, reading status are not carried).
- **End-to-end journey tests** covering import → annotate → review → export → re-read across
  formats, and a real fetch → registered loader → analyze → export → re-read chain.

## 0.31.0 (2026-07-09)

Run the AI layer on a model on your own machine, with no API key or network.

### Added
- **Local model provider.** A new `local` AI provider talks to any OpenAI-compatible server, so
  the model runs on your own machine: **Ollama** (the default, `http://localhost:11434/v1`), **LM
  Studio**, **llama.cpp**'s server, **vLLM**, and **LocalAI**. Configure it with `PYAEGEAN_LOCAL_URL`,
  `PYAEGEAN_LOCAL_MODEL`, and an optional `PYAEGEAN_LOCAL_API_KEY`. It uses the `openai` extra (no new
  dependency), needs no key or network, and grounding, exploratory labeling, provenance, caching, and
  `translate(verify=True)` all work as they do for a hosted provider. Reachable from Python
  (`ai.get_client("local", model=…)`, `translate(..., client=…)`) and the CLI (`--provider local`).
  New wiki section: "Using a local model".

### Changed
- The getting-started notebook is now linked from the **Getting Started** and **Tutorial** wiki pages
  (as a standalone runnable tour, noted as an alternative that does not follow those pages), not only
  from the README.
- Documentation consistency pass across the recent releases: the `local` provider, the `aegean greek
  profile` command, and the six-provider list are reflected everywhere the AI layer, providers, and
  command maps are described.

## 0.30.0 (2026-07-09)

Guidance and process: help a user pick the right pipeline and workflow, describe what a text
actually is, surface coverage gaps for sourced contributions, and document how quality is checked.

### Added
- **Descriptive text profiler.** `greek.profile_text(text)` returns a `TextProfile` of observable
  features (writing system, polytonic vs bare vowels, a Beta Code look, majuscule share, editorial
  brackets, numeral density, counts). It describes what the characters are; it deliberately does not
  predict a genre or an "out of domain" label. CLI: `aegean greek profile TEXT` (`--json`).
- **Coverage helper.** `greek.missing_forms(corpus)` lists the word forms the offline lemmatizer does
  not resolve, grouped by form with a representative location and a count: the bridge from the
  evidence class (0.28.0) to a sourced contribution.
- **Guidance pages** (wiki): "Choosing a Pipeline" (material to backend), "Choosing a Workflow"
  (audience/goal to an end-to-end workflow), and "Validation and Review" (an honest record of how
  quality is checked, what has and has not had external review, and how to submit a finding).
- **Sourced-data contribution path.** The data-contribution issue form and CONTRIBUTING now ask for
  the source, form, lemma, morphology, a scope note, and a test, across missing/wrong lemma, missing
  morphology, and poetic/dialectal/Koine/epigraphic forms.

### Changed
- The `xdist_group` pytest marker is registered in `pyproject.toml`, so a plain `pytest` run without
  `pytest-xdist` no longer emits `PytestUnknownMarkWarning`.

## 0.29.0 (2026-07-09)

Critical-edition fidelity for the epigraphy and papyri corpora, and genre-aware evaluation.

### Added
- **Reading status on every epigraphic and papyrological token.** The six inscription and
  papyrus corpora (`isicily`, `iip`, `iospe`, `igcyr`, `edh`, `ddbdp`) now carry each editor's
  apparatus through to every token: `Token.status` is `CERTAIN`, `UNCLEAR`, `RESTORED`, or
  `LOST` (a word takes the most severe status touching its letters), and the corpus provenance
  records an `edition_fidelity` flag (`apparatus-preserved,normalized`, or
  `apparatus-preserved,epichoric` for IGCyr's archaic Cyrenaean spelling). Restored or damaged
  readings are no longer presented as if securely on the object. Status round-trips through JSON,
  SQLite, and EpiDoc export. New wiki page: "Using critical editions".
- **Genre-sliced UD evaluation.** `greek.evaluate_by_genre()` (CLI: `aegean greek eval ud
  --by-genre`) buckets a fold by its `sent_id` author into literary genres and scores each
  bucket with the official evaluator. The new "Genre and register" section of the benchmarks
  document records what the folds do and do not support: the leakage-clean Perseus test fold is
  prose-only, so a held-out epic/tragedy accuracy is future annotation work, not a current claim.

### Fixed
- **The epigraphy corpora flattened the editorial apparatus.** Restored (`<supplied>`), unclear
  (`<unclear>`), and lost readings were marked as certain text. They now carry their true reading
  status. The apparatus assets were rebuilt and re-hosted as `-v2` (same documents and reading
  text as `-v1`, now with the apparatus preserved); older pyaegean releases keep loading the
  `-v1` assets they pinned.
- **A re-pinned `extract` dataset was served stale from the cache.** `fetch()` re-validated a
  single-file dataset against its pinned sha256 but returned an unpacked archive directory
  without checking it, so a rebuilt archive was never picked up. Unpacked datasets now record the
  archive's sha256 and re-download when the pin changes. Existing DDbDP caches predate the stamp,
  so to pick up the reading-status `ddbdp` v2 run `aegean data remove ddbdp` (or
  `fetch("ddbdp-corpus", force=True)`); the five inscription corpora refresh automatically.
- I.Sicily and the other EpiDoc corpora no longer emit a stray `Text` section-heading token
  (three IGCyr documents were affected); the shared extractor now skips edition `<head>` labels.

### Changed
- **DDbDP refreshed from upstream:** 57,329 -> 57,331 documentary papyri (two papyri added and
  two re-edited at papyri.info since the previous build), rebuilt with reading status.

## 0.28.0 (2026-07-09)

Trust signals in the output: see where each analysis came from, what kinds of errors to
expect, and correct them with a human in the loop.

### Added
- **Evidence class on every lemma.** `greek.pipeline()` records now carry `lemma_source`
  (`aegean.greek.LemmaSource`): `attested` (treebank), `neural`, `rule`, `seed`, `identity`
  (a model returned the surface form unchanged), `unresolved` (baseline miss), or `punct`. A
  new `greek.lemmatize_sourced()` exposes it directly and `greek.needs_review()` flags the two
  classes worth checking. The class flows through `greek pipeline --json` and the CLI table.
  Note for code that *constructs* `TokenRecord` (an output type; construction is rare):
  the `lemma_known` init field was replaced by `lemma_source` in this release, so
  `TokenRecord(..., lemma_known=...)` must become `TokenRecord(..., lemma_source=...)`;
  *reading* `record.lemma_known` is unchanged (it is a derived property).
- **Error analysis for scholars.** A new `aegean.greek.erroranalysis` module (POS confusion
  matrix, per-POS accuracy, lemma confusions, seen-vs-unseen) generalizes the former
  PROIEL-only drift report to UD-Perseus, the NT, and the AGDT held-out split:
  `aegean greek eval {ud,proiel,nt} --drift`, and `greek.{proiel,ud,nt,heldout}_error_analysis`.
- **Human review loop.** `aegean review export` writes a corpus's annotations to a reviewable
  CSV (machine lemma / POS / morphology, the evidence class, a `needs_review` flag, blank
  correction columns); `aegean review apply` reads corrections back onto the corpus, keeping
  each machine value under `<field>__pred` and stamping the reviewer and a provenance note.
  New `aegean.io.to_review_table` / `from_review_table` and `greek.annotate_corpus`.
- **Teaching pages:** "How to read a pyaegean parse", "When the tool is wrong", and "Citing
  computational assistance" (wiki).

### Fixed
- Under the neural joint pipeline, `lemma_known` was hard-coded `True`, so an identity
  fall-through (the model returning the surface form) wrongly read as a known lemma. It is now
  decided by which branch of the lemma composition fired, so a real analysis whose lemma equals
  the surface form (a nominative singular) is still `known`, while a true fall-through is not.

## 0.27.2 (2026-07-08)

A data-store fix, and much more to read and try: a bigger browser demo, a full-coverage
notebook, and workflow-level documentation.

### Fixed
- `aegean data fetch` of a prebuilt lexicon index (`lsj-index`, `middle-liddell-index`,
  `cunliffe-index`, `abbott-smith-index`) now stores the artifact under its real on-disk
  name, the same end state the lexicon backends produce, so `data list`, `doctor`, and
  `data remove` all agree with the fetch (previously a plain fetch left a raw-named file
  that `list` reported as not downloaded and `remove` could not see). A raw-named copy
  left by an earlier fetch is adopted in place, without re-downloading, and `data remove`
  now cleans one up.

### Added
- **Browser demo**: 15 new cards (29 total), one per offline feature — accentuation,
  sandhi, prosody, honest lemmatization, a New Testament verse with its gold annotations,
  idiom glosses, Linear A statistics and compound queries, Aegean numerals, sign lookup
  across all five scripts, a Linear B tablet with its Greek bridge readings, a Cypro-Minoan
  document, find-site geography, citation + fingerprint, and EpiDoc export.
- **Notebook**: a "whole toolkit at a glance" appendix (38 new cells) covering the Python
  surface end to end, plus real, optionally-runnable cells for the heavy features (the
  DDbDP database, the joint neural pipeline, generative translation), gated on the
  notebook's one `RUN_HEAVY` switch with the requirements spelled out; automated runs
  print `[skipped]`.
- **Recipes**: eight end-to-end workflows (epigraphist, papyrologist, literary classicist,
  New Testament scholar, corpus linguist, Aegean-scripts researcher, AI-assisted
  translator, toolsmith/agent-builder), each cross-linked to the task recipes.
- **CLI guide**: a how-to-read-a-command primer, a common-tasks cookbook, worked
  multi-flag examples for the confusing paths, a real REPL session, and a
  what-went-wrong section with the actual error messages. **TUI guide**: key-by-key
  walkthroughs (first five minutes, fetching corpora, the works library, the command
  console) and a reader's guide to the apparatus colouring.

## 0.27.1 (2026-07-08)

A documentation accuracy pass across the whole project.

### Fixed
- `NOTICE` corrections: the UD Ancient Greek treebank licenses are now stated per treebank
  (Perseus CC BY-NC-SA 2.5, PROIEL CC BY-NC-SA 3.0), and the Middle Liddell, Cunliffe, and
  Abbott-Smith derived lexicon indexes now carry their own attribution entry (Perseus Digital
  Library, Scaife Viewer, and translatable-exegetical-tools digitizations).
- README, wiki, and CLI/MCP help text caught up with the corpus catalogue: the six epigraphic
  and papyrological corpora (I.Sicily, IIP, IOSPE, IGCyr/GVCyr, EDH, DDbDP) now appear in the
  feature summary, the fetchable-dataset tables (all 19 assets), the corpus-id lists, the shown
  error outputs, and the TUI/MCP surface descriptions.
- Scholarly and technical docstring corrections: the prosody module no longer claims
  muta-cum-liquida is always heavy-by-position; the lemmatizer cascade documents the neural
  joint pipeline as its first tier; the accounting docstring lists all total markers (KU-RA,
  PO-TO-KU-RO, TO-SO-DE); scribal hands are documented for the bundled Linear A corpus as well
  as DAMOS; stale one-book NT sample references now say John 1 + Philemon.
- `wiki/Evaluation.md` documented a `greek eval` invocation that consumed its own flag as a
  fold name, and pointed at `greek.ud_path`/`greek.load_conllu` at the wrong import level; both
  corrected. Fingerprint examples re-measured; the Bacchae line mis-citation in Meters fixed.
- `docs/large-corpora.md` now documents the shipped streaming path (`aegean.db.stream`) and
  DDbDP as the corpus it serves, instead of describing both as deferred.

## 0.27.0 (2026-07-08)

The Duke Databank of Documentary Papyri — 57k Greek papyri, full-text searchable.

### Added
- **`aegean.load("ddbdp")`** — the **Duke Databank of Documentary Papyri** via papyri.info
  (**CC BY 3.0**): **57,329 Greek documentary papyri, ~4.4M tokens**. By far the largest corpus
  pyaegean ships, so it is hosted and read as a **SQLite database with full-text search**, not JSON.
  The reading text is extracted resolving the papyrological apparatus (`<reg>` over `<orig>`,
  `<lem>` over `<rdg>`, `<add>` over `<del>`, abbreviation expansions kept whole), with each
  document's citation, date, place, and Trismegistos/HGV ids. Mirrored as a sha256-pinned release
  asset (fetched + unpacked on demand, never bundled).
- **`aegean.scripts.greek.ddbdp_db()`** and **`aegean db search ddbdp "…"`** — the memory-friendly
  access path: instant full-text search and flat-memory streaming (`aegean.db.stream(ddbdp_db())`)
  over all 57k papyri without materialising the whole corpus. `aegean.load("ddbdp")` still returns
  the entire corpus in memory for those who want it (heavy — several GB of RAM).
- `aegean db search` now accepts a DB-backed corpus id (`ddbdp`) directly, fetching the asset on
  first use, in addition to a built `.db` file path.

## 0.26.0 (2026-07-08)

The Greek subset of the Epigraphic Database Heidelberg.

### Added
- **`aegean.load("edh")`** — the **1,286 pure-Greek inscriptions** of the Epigraphic Database
  Heidelberg (Heidelberg Academy of Sciences and Humanities, **CC BY-SA 4.0**), extracted from the
  frozen (2021) EDH data dump. EDH is overwhelmingly Latin; this is its Ancient-Greek subset — the
  editions marked `xml:lang="grc"` — Imperial-period Koine (dedications, boundary and funerary
  texts, verse epitaphs), largely onomastic. Each document keeps its ancient place, date, modern
  find-place, and Trismegistos id (for cross-referencing). Because the EDH project has closed, this
  also preserves a corpus that will not be republished. Mirrored as a sha256-pinned release asset
  (fetched on demand, never bundled); attribution travels in the corpus provenance and `NOTICE`.
  Also fetchable as `aegean data fetch edh`.

### Fixed
- The TUI corpus overview now correctly reports the Greek-epigraphy corpora (I.Sicily, IIP, IOSPE,
  IGCyr, EDH) as **fetch-on-demand**, not bundled — previously they read as always-downloaded, so a
  screen could not prompt their fetch.

## 0.25.0 (2026-07-07)

The Greek inscriptions of Cyrenaica — archaic Doric and verse.

### Added
- **`aegean.load("igcyr")`** — the **997 Greek inscriptions** of Cyrenaica, from IGCyr²/GVCyr²
  (eds. C. Dobias-Lalou et al., Università di Bologna, **CC BY-NC-SA 4.0**), with a descriptive
  title, find-place, and date. This is a high-value dialect corpus: it includes the archaic
  epichoric **Doric** and the GVCyr metrical/**verse** subset, and its text preserves the epichoric
  letterforms (e.g. `ō`/`ē` for long o/e) — non-normalized Greek, valuable for dialect study.
  Mirrored as a sha256-pinned release asset (fetched on demand, never bundled); attribution travels
  in the corpus provenance and `NOTICE`. Also fetchable as `aegean data fetch igcyr`.

## 0.24.0 (2026-07-07)

More epigraphic Greek, and a preservation mirror.

### Added
- **Two more Greek-inscription corpora**, both fetched on demand and now **mirrored** in the
  pyaegean repo (a preservation hedge against the upstream sources going offline):
  - **`aegean.load("iip")`** — the **2,113 Greek inscriptions** of IIP (Inscriptions of
    Israel/Palestine, Brown University, **CC BY-NC 4.0**), with find-place and coordinates. Adds
    regional and late-antique Greek epigraphy (much of it in majuscule, as inscribed).
  - **`aegean.load("iospe")`** — the **1,194 Greek inscriptions** of IOSPE (Ancient Inscriptions of
    the Northern Black Sea, King's College London, data **CC BY**): Tyras, Olbia, Chersonesos, and
    Byzantine texts, with find-place and date.

  Both are sha256-pinned release assets, never bundled; attribution travels in the corpus
  provenance and `NOTICE`. Also fetchable as friendly stems (`aegean data fetch iip` / `iospe`).

### Changed
- The terminal-setup docs now recommend the best **free** classicist Greek fonts for polytonic and
  epigraphic Greek — **New Athena Unicode** (the scholarly standard) plus the OFL **Gentium Plus**,
  **Cardo**, and **GFS** families.

## 0.23.0 (2026-07-07)

Epigraphic Greek: the I.Sicily inscriptions.

### Added
- **The I.Sicily Greek-inscriptions corpus** (`aegean.load("isicily")` / `aegean info isicily` /
  `aegean data fetch isicily`). I.Sicily (ISicily/ISicily, **CC BY 4.0**) is an EpiDoc corpus of
  the inscriptions of ancient Sicily; pyaegean now hosts the **2,855 primary-Greek texts** — their
  Greek reading extracted from each inscription's primary edition (line breaks resolved,
  abbreviations expanded, restored/uncertain letters kept, lost gaps and symbols dropped) with the
  ancient find-place, date, and coordinates. This adds **epigraphic** Greek (real inscriptions on
  stone) alongside pyaegean's literary (Perseus) and New Testament Greek. Fetched on demand,
  sha256-pinned, never bundled; CC BY attribution to I.Sicily travels in the corpus provenance and
  `NOTICE`. Also fetchable as the friendly stem: `aegean data fetch isicily`.

## 0.22.0 (2026-07-07)

Manage downloaded Greek works, and a friendlier Linear B data path.

### Added
- **Delete downloaded Greek works.** `aegean greek works --remove <id>` removes one work,
  `--remove-author <name>` removes every downloaded work by an author, and `--remove-all`
  clears them all (the only way a fetched work leaves disk; re-fetch with `aegean greek work
  <id>`). In the TUI Works library, `x` removes the highlighted downloaded work. Library:
  `greek.remove_fetched_works(ids=…, author=…, remove_all=…)`.

### Changed
- **A friendly Linear B corpus path.** `aegean data fetch damos` now works directly (dataset
  stems resolve, so you no longer need the `-corpus` suffix — `nt`, `sigla` too). `data fetch
  linearb` no longer hits a bare "no pinned URL" wall: it points you at **DAMOS** (a ready,
  directly-fetchable corpus, ~5,900 tablets, CC BY-NC-SA 4.0), is honest that **LiBER** is
  browse-only (liber.cnr.it has no public download or API and is rights-restricted), and shows
  how to import your own licensed export. `data remove` accepts the same stems.

## 0.21.0 (2026-07-07)

Analyze a line while you read it, in the TUI.

### Added
- **In-reader line analysis.** With the corpus reader focused, `↑`/`↓` (and PgUp/PgDn,
  Home/End) move a highlighted **line cursor**, and `Enter` or `a` opens an **analysis
  popup** for that line. The analyses offered fit the line's script:
  - **Greek** (alphabetic Greek, the NT, fetched Greek works): the **offline parser/tagger**
    (instant), the **neural pipeline** (best-in-class tags + a dependency parse; needs the
    `[neural]` extra and downloads the model on first use), **IPA**, and **translation**.
  - **Linear B / Cypriot** (deciphered): the **Greek reading + gloss** and the **sign values**.
  - **Linear A / Cypro-Minoan** (undeciphered): the **sign glyphs** and, for Linear A, an
    **exploratory transliteration** — both plainly labelled as not a reading.

  **Translation is optional and BYOAI-gated**: it appears only when a provider API key is
  configured (e.g. `OPENAI_API_KEY`), and the popup says so otherwise rather than pretending
  to translate. The neural and translation runs happen on a background worker, so the UI never
  blocks. Esc closes the popup.

## 0.20.6 (2026-07-07)

### Changed
- **The TUI corpus reader now shows a focus highlight.** When you Tab to the reading pane it
  carries a "reading" border title and its border turns accent-coloured, so it is obvious the
  reader is active (and that the arrow keys will scroll it) without having to test-scroll. The
  corpus list's border likewise highlights when it holds focus.

## 0.20.5 (2026-07-07)

The TUI command console now shows the CLI hints the REPL shows.

### Fixed
- **Predictive completion now includes subcommands.** The ghost-text completion offered only
  top-level commands: `greek scan`, `data fetch`, `analyze clusters` and the rest never
  completed, because the sub-group check used `isinstance(cmd, click.Group)` and typer's
  `TyperGroup` is not a `click.Group`. It now duck-types the same way the REPL completer does,
  so typing `greek sc` suggests `greek scan`.

### Changed
- **The console prints the command map on entry**, exactly like `aegean repl`, so the available
  commands are visible up front instead of only surfacing as you type. The intro line advertises
  the directives: `Tab/→` completes, `↑/↓` recalls history, `:examples` prints starter lines,
  `:help` reprints the menu.

## 0.20.4 (2026-07-07)

Fixes for TUI layout collisions where widgets landed on the same row as the Header or Footer
and were painted over.

### Fixed
- **The command console prompt is now visible.** It was docked to the bottom on the same row
  the Footer occupies, so the Footer painted over it: the cursor, the typed text, and the ghost
  completion were all hidden, even though the input was working. The prompt now sits on its own
  row just above the Footer. (This completes the console fix begun in 0.20.3, which stopped a
  stray key from quitting the app but left the prompt hidden.)
- **The Works library action buttons are back on screen.** The table over-expanded and pushed
  the "Fetch selected", "Fetch all by author", and "Open" buttons off the bottom of the screen,
  below the Footer. The table now fills only the space above the buttons.
- **The Greek workbench input no longer overlaps the header.** It was docked to the top on the
  Header's row; it now flows just below the Header.

## 0.20.3 (2026-07-07)

A TUI command-console input fix.

### Fixed
- **The TUI command console now captures every keystroke.** If focus ever drifted off the
  prompt (a click on the output, or a terminal focus quirk), a bare letter fell through to a
  global shortcut instead of being typed — pressing `q` quit the whole app. The prompt now
  holds focus reliably (the output pane can no longer take it), and any stray key re-focuses
  the prompt rather than triggering a shortcut, so typing a command always works. `Esc` still
  leaves the console.

## 0.20.2 (2026-07-04)

More follow-up fixes to the TUI, and a documentation ordering improvement.

### Fixed
- **Downloaded Greek works are now permanent, selectable items in the TUI corpus browser.**
  Opening a fetched work (say the Iliad) previously loaded it transiently: it vanished the
  moment the selection changed. Every downloaded work now appears in the left list as its own
  entry (`author — title (Greek work)`), stays highlighted when open, and reloads when chosen —
  clearly distinct from the bundled "greek" sample-texts corpus.

### Changed
- In the TUI works library, **Enter** on a highlighted work opens it, the same as the `o` key.
- On the **Benchmarks** and **Methodology** wiki pages and in `docs/benchmarks.md`, the "what the
  metrics mean" section now comes before the score tables, so the terms are defined before the
  numbers that use them.

## 0.20.1 (2026-07-04)

Follow-up fixes to the 0.20.0 CLI/REPL/TUI work.

### Fixed
- **GitHub token discovery.** Fetching Greek works now finds a token in the `GH_TOKEN`
  environment variable and, when no token variable is set, falls back to the GitHub CLI's
  stored auth (`gh auth token`) — so a machine already authenticated with `gh auth login`
  hits the 5,000/hour rate limit automatically, without exporting anything. The rate-limit
  message names all the ways to authenticate.
- **The TUI document reader could not scroll.** A long document (a whole Iliad book) was
  clipped to the visible height with no way to see the rest. The reader is now a scroll
  container in the Tab cycle: Tab focuses it, then the arrow keys, PageUp/PageDown, and the
  mouse wheel move through the text.

### Changed
- **The TUI command console reads like a shell.** The boxed input is now a borderless
  `aegean>` prompt line with predictive command completion (Tab or → accepts the ghosted
  suggestion) and up/down history recall.
- **The TUI home screen is clearer.** The corpus list is framed as a menu, opens focused with
  the first entry highlighted (so ↑/↓/Enter work immediately), and the intro and key legend
  distinguish the tools the keys open (the Greek workbench, `g`) from browsing a corpus.

## 0.20.0 (2026-07-04)

A CLI/REPL/TUI usability and parity release: the terminal UI reaches feature parity with the CLI,
the Greek work library becomes first-class in the TUI, and a set of reported paper-cuts are fixed.

### Added
- **`aegean greek work all AUTHOR`** bulk-fetches every work by an author (case-insensitive),
  e.g. `aegean greek work all homer`, with `--dry-run`, `--limit`, a confirmation for large sets,
  idempotent resume, and clear guidance when the unauthenticated GitHub rate limit is reached.
- **`aegean greek works --downloaded`** lists the Greek works already in the local cache, and a
  single `aegean greek work <id>` now states whether it was downloaded or already cached, and where.
- **`aegean greek nt BOOK [PASSAGE]`** takes the chapter or range as a positional and renders the
  passage text: `aegean greek nt John 1`, `aegean greek nt Matt 1-3`. `aegean show` reads chapter
  ranges too (`show nt "Matt 1-3"`), and a dotted reference resolves (`show nt "Matt.1"`).
- **`aegean repl`** shows the command menu on startup, the same map bare `aegean` prints.
- **The terminal UI (`aegean tui`) reaches CLI parity and grows:** a **Works library** (`w`) to
  search the ~1,800-work catalogue and fetch a work or a whole author and open it; a **command
  console** (`:`) that runs any `aegean` command with full CLI/REPL parity; the corpus browser now
  opens fetched Greek works and files; a live-preview, persistent **theme picker** (`t`); a **help**
  overlay (`?`); **Esc** to exit an input or go back to the previous screen; and an Attic/Koine IPA
  selector in the Greek workbench.
- A richer offline Greek sample: the bundled New Testament sample is now two chapters, **John 1 and
  Philemon 1** (Nestle 1904, CC0), fully annotated.
- New wiki pages: **Benchmarks**, **Methodology**, **TUI**, **MCP server**, **New Testament**,
  **Evaluation**, and **Translation**, with a restructured sidebar. The benchmark and methodology
  material is now readable directly in the wiki rather than only in the repository.

## 0.19.16 (2026-07-04)

A scholarly-correctness pass ahead of a review by university professors of Ancient Greek: a
14-lens philology panel (metrical scansion, accentuation, morphology, reconstructed phonology,
dialect, Beta Code, the Greek shown in the docs, Linear B, Cypriot, the undeciphered-script
honesty framing, benchmark methodology, provenance, and framing), each finding independently
verified. The core philological surface came back clean; six localized defects are fixed.

### Fixed
- **Linear B lexicon — the reading `O-KA` = ἔχω "to hold" was a fabrication** and is removed.
  ἔχω is written *e-ke* (which the lexicon already carries correctly); *o-ka* is the distinct
  word of the Pylos "o-ka tablets", whose Greek reading is not securely established, so the
  bridge now returns an honest miss rather than a confident wrong equation.
- **Linear B lexicon — `A-PI-QO-TO`** kept its correct sense (a round, rimmed table) but was
  lemmatized as ἀμφίβροτος, the Homeric shield-epithet ("man-covering"), a mis-etymology. The
  lemma now records the honest analysis (ἀμφί- with the root of βαίνω, "go round"; no attested
  Classical form).
- **Lemmatizer — first-declension masculine `-ης` genitives** (προφήτου, Ἰωάνου, Ἡρῴδου) no
  longer fabricate a confident `-ος` non-word. The `-ου` ending cannot be told from the
  second-declension genitive, so for the common such nouns the strip is suppressed to an honest
  miss (72 confident-wrong lemmas removed on the full New Testament; all 4,275 genuine `-ος`
  genitives preserved; published accuracy unchanged).
- **Lemmatizer — a neuter carrying the acute an enclitic throws onto its ultima** (δῶρόν, as in
  δῶρόν ἐστιν) is now read as the neuter δῶρον, not the non-word `*δῶρός`; a grave-accented
  neuter (ἱερὸν) normalizes to its citation form.
- **Provenance — the UD Ancient Greek evaluation folds carry different licenses**:
  UD-Perseus is CC BY-NC-SA 2.5, UD-PROIEL is CC BY-NC-SA 3.0 (each per its own README at the
  pinned commit). The blanket "3.0" is corrected across the code and docs, and the version is
  now recorded per treebank.

## 0.19.15 (2026-07-04)

The Cypriot loader now decodes the rest of the IG XV 1 Leiden apparatus, completing the
apparatus handling begun in 0.19.9.

### Fixed
- **Illegible-sign marks are no longer read as syllabograms.** A Leiden dot on the line
  (`..`, one dot per illegible sign), a figure-dash filling a lost-sign slot in a lacuna, and
  an unread `?` previously appeared as literal "signs" inside a word (`i-te-o-..-..-..-ja`
  produced signs including `..`), and such a token could be marked `CERTAIN`. Each now marks a
  sign whose reading is not preserved: it is kept in the token text (to show the position) but
  dropped from the sign list, the token reads `UNCLEAR` (or `LOST` when the whole token is
  illegible marks), and a marker attached to a legible sign (a trailing period, an `?`) is
  stripped off the label. A retrograde arrow `↓` is recorded as a writing-direction marker,
  not a sign. The raw marked form is kept in `annotations["leiden"]` and the inscription
  `paritySha256` is unchanged (no text field changed — the fix is in the loader).

## 0.19.14 (2026-07-04)

An Ancient Greek scholarly-correctness pass, verifying the Greek against the standard
references (Smyth, LSJ, West, Ventris-Chadwick) and correcting ten confirmed errors. Metrical
scansion, reconstructed pronunciation, Beta Code, and the Greek examples shown in the
documentation were all checked and found correct.

### Fixed
- **Accent placement.** An oxytone noun/adjective now takes the circumflex in the genitive and
  dative when the ultima is long (θεός → gen. θεοῦ, dat. θεῷ; τιμή → τιμῆς, τιμῇ), per Smyth
  §163a; and the πόλις/πῆχυς type keeps its antepenult accent in the -εως/-εων genitive
  (πόλεως, not πολέως), per Smyth §275.
- **Syllable quantity.** A vowel before a double consonant ζ/ξ/ψ is now correctly heavy by
  position (ὄζος, τάξις; Smyth §144); the word-level prosody agrees with the line-level
  metrical scanner, which already applied the rule.
- **The offline lemmatizer no longer fabricates a non-word.** The augmented thematic aorist/
  imperfect in -ον (εἶπον, ἦλθον, ἔλαβον), the -όω contract verb 3sg in circumflexed -οῖ
  (δηλοῖ, σταυροῖ), the genitive/dative of a common second-declension neuter (ἔργου, δώρου),
  and the ψ/ξ sigmatic future (γράψει, διώξει) were each stripped to a confident but spurious
  -ος/-ω lemma; they now return an honest miss instead. Measured on the full Nestle 1904 New
  Testament, this removes 618 confidently-wrong lemmas without losing a single correct one.
- **Two Linear B lexicon readings corrected**: `po-ni-ki-ja` is φοινίκια "crimson" (not the
  ethnonym Φοίνικες), and `ki-ti-me-na` is the land-tenure participle κτιμένα (not the Homeric
  compound ἐϋκτίμενος), per Ventris-Chadwick.
- **Dictionary glossing** strips a leading grammatical/morphological note ("gen.", "Imp. pl.",
  "Epic also", "Root", "not used in pl.") so the actual English sense surfaces, instead of
  emitting the note as the meaning (φέρω → "carry", not "Imp. pl").

### Added
- **Propagation-parity safeguards** (`tests/test_propagation_parity.py`): for each bug class
  that has recurred as a fix applied to one site but not its siblings, a test now enumerates
  every sibling and asserts the invariant across all of them (the double-consonant quantity
  rule shares one source between prosody and meter; every script's phonetic bridge strips the
  Leiden underdot and folds case; every provider adapter wraps a call failure; every MCP corpus
  tool returns a structured error; every export is atomic; every cache/hash key is injective).
  Adding a sibling that lacks the fix now fails a test in the same commit. In passing this made
  the Anthropic and OpenAI adapters wrap a transport failure and the Linear A phonetic bridge
  strip the underdot, matching their siblings.

## 0.19.13 (2026-07-04)

A documentation-freshness pass: every documentation code block was re-run against the current
code and the shown outputs that had drifted were corrected. No library behaviour changed.

### Fixed
- **Corrected drifted example outputs in the wiki.** Several shown results were stale after
  earlier releases: the Linear A assigned-sound-value count (now 50, after ZE/ZO were read in
  0.19.8) on the Limitations page, the bundled `signs.json` byte size and the corpus JSON length
  on the Data-and-Provenance and Architecture pages, and the tie-order of the `dispersion` and
  `cooccur` example tables (both are deterministic; the docs showed the pre-0.19.6 order). The
  documented outputs now match the current code.
- Added regression guards that pin the documented `dispersion` and `cooccur` outputs and the
  Linear A sound-value count, so a future change that alters them fails a test and the
  documentation is updated in the same commit.

## 0.19.12 (2026-07-04)

A security and robustness pass over the untrusted-input surfaces: the parsers, importers, the
fetch/cache layer, and the work-fetch path handling of a hostile file or a crafted argument.
Six hardening fixes, each pinned by a regression test.

### Fixed
- **EpiDoc import is linear, not quadratic.** A deeply nested TEI document made the importer
  O(tokens x depth), so a small hostile-but-well-formed file could hang `aegean import --epidoc`
  for minutes on one CPU. The apparatus-membership and reading-status lookups are now
  precomputed in single passes, so parsing is linear (a large nesting that took seconds now
  takes a fraction of a second) with identical output.
- **Loading a prebuilt index caps its decompressed size.** A `.json.gz` lexicon/model index is
  decompressed with a size limit, so a swapped mirror (when a `PYAEGEAN_<NAME>_URL` override
  disables the checksum) cannot inflate a tiny file into gigabytes and exhaust memory.
- **`load_work` rejects a path-like work id.** A work id containing a path separator or `..` is
  refused, so a crafted id cannot escape the pinned Perseus repository and fetch a forged
  edition from an arbitrary source. (The MCP tool already did this; the guard now covers the
  CLI and the Python API too.)
- **A malformed corpus file fails cleanly at load.** `Corpus.from_json` / `from_dict` now
  validate that each line's token indices are in range and raise a clear error naming the
  document, instead of loading a corrupt object that crashes later with a bare `IndexError`.
- **The analysis cache is hardened.** Its file is created owner-only, and enabling a cache in a
  directory writable by other users warns that a cached value is unpickled on read (a shared
  cache is a code-execution trust boundary); the documentation states this for the
  `PYAEGEAN_ANALYSIS_CACHE` redirect.
- **EpiDoc import records only the file name in provenance.** The importer stamped the full
  absolute import path into the corpus provenance and every citation, leaking the user's
  directory layout into a shared export; it now uses the basename, like the other importers.

## 0.19.11 (2026-07-04)

A propagation audit: for each bug class already fixed at one site, every sibling site was
checked and the ones the fix had not reached were corrected. Eight fixes covering fourteen
sites, each pinned by a regression test.

### Fixed
- **Rebuilding a corpus database no longer risks the existing one.** `to_sqlite` (and
  `aegean db build` / `aegean export --format sqlite`) deleted the current `.db` before
  rebuilding, so a full disk or interruption mid-build left no recoverable file. It now builds
  into a temporary database and atomically replaces the target, so a failed rebuild leaves the
  prior database intact. The same temp-then-replace is applied to the JSON, CSV, Parquet, and
  EpiDoc exports, which likewise overwrote a prior file in place.
- **The Gemini provider wraps a network failure like the others.** A transport error (a
  dropped connection or timeout) is not a Gemini API-error subclass, so it leaked out of a call
  as a raw exception; it is now wrapped in `ProviderCallError`, matching the Anthropic and
  OpenAI adapters.
- **Every MCP corpus tool reports a fetch failure cleanly.** The shared corpus-loading helper
  did not catch a download failure, so a cold-cache `damos`/`sigla` fetch could leak a raw
  exception out of seven tools; it now returns the structured error the rest of the surface
  uses.
- **Cypriot transcription reads a damaged-but-legible sign correctly.** `word_to_phonetic`
  (and `analysis.compare.to_phonemes(..., "cypriot")`) now strips the Leiden underdot before
  the sign lookup, the fix Linear B already had.
- **Linear A transcription folds case.** `word_to_phonetic` now upper-cases before the lookup,
  so the standard lowercase transliteration reads the Q- and Z-series (`qa-de` → `kwade`)
  instead of falling through to raw text, matching Linear B and Cypriot.
- **The offline lemmatizer no longer fabricates a present from a sigmatic future.** The guard
  that blocks the `-ει/-εις → -ω` strip on a sigmatic future (`δώσει`) now also covers the
  other thematic endings (`δώσομεν`, `δώσετε`, `δώσουσιν`), which were stripped to a confident
  wrong `-ω` lemma; genuine present verbs still resolve.
- **A stored sign inventory can no longer be corrupted by a caller.** The `sign_inventory`
  accessors returned a shared cached inventory whose per-sign `attrs` were live dicts, so an
  edit leaked into every later reader and a subsequent load; each accessor now returns an
  independent copy, matching `Corpus.copy`.
- **Building a prebuilt lexicon index leaves no orphaned download.** `fetch_prebuilt` copied
  the fetched file to the built-index name and left the original behind, uncounted and
  unremovable; a single-file dataset is now moved into place, so no redundant copy lingers.

## 0.19.10 (2026-07-04)

A regression audit of the recent fix churn: the areas most changed across 0.19.1 through
0.19.9 were re-examined for defects those changes introduced, alongside the code no prior pass
had touched. Five regressions and two pre-existing bugs fixed, each pinned by a regression test.

### Fixed
- **`aegean data remove` can delete every downloaded dataset again.** 0.19.1 taught `data list`
  and `doctor` to recognize a dataset stored under a different filename (a prebuilt lexicon
  index, an `agdt-derived` member) but left `remove` probing only the default location, so those
  five datasets showed as downloaded yet refused removal, and their disk space could not be
  reclaimed. `remove` now uses the same on-disk-aware lookup, so the two commands agree.
- **Opening a corpus from the command palette works while the corpus browser is already open.**
  A 0.19.1 cleanup removed the message the browser used to reload on an in-place selection change,
  so selecting a different corpus from the palette while already on that screen silently kept the
  old one displayed. The browser now reconciles to the new selection in that case too.
- **`clean_gloss` keeps a real meaning that begins with a derivation abbreviation.** The 0.19.2
  guard that drops bare grammatical-derivation pointers ("adverb of", "comp. of") was too broad
  and also discarded genuine glosses like "composed of", "control of", "advantage of", leaving
  those words ungrounded. The guard now matches only when the abbreviation is a whole token.
- **The analysis cache no longer crashes a worker mid-call when it is reconfigured.** After
  0.19.7 made the cache usable from worker threads, calling `cache.enable`/`cache.disable` from
  one thread could raise a "closed database" error in a memoized call running on another. A
  concurrent close now degrades to a cache miss (the value is recomputed), honoring the
  cache's never-changes-a-result contract.
- **`persistent_accent` places the accent correctly on imparisyllabic third-declension nouns.**
  A noun that gains a syllable in the oblique cases (σῶμα → σώματος, ῥήτωρ → ῥήτορος) had its
  accent anchored from the end of the word, landing it on the penult; it now tracks the stem
  syllable from the start and recedes to the antepenult as required.
- **Workbench import attaches each document's surface forms by id.** `from_workbench_export`
  paired glyphs/transcription/images to documents positionally, but a repeated id (e.g. two
  tablet sides labeled the same) collapses to one document, which shifted every later document's
  extras onto the wrong id and dropped the last one. Extras are now keyed by id.
- The stale "48 signs carry a sound value" figure on the Limitations page is corrected to 50
  (the ZE/ZO reading in 0.19.8), matching the rest of the documentation.

## 0.19.9 (2026-07-03)

A correctness pass over the surfaces the prior audit sweeps had covered least: the AI provider
and cache layer, the MCP dictionary tool, SQLite search, and the Linear B and Cypriot script
bridges. Seven defects fixed, each pinned by a regression test that reproduces the failure and
checks the corrected output.

### Fixed
- **`db.search` no longer crashes on a token stored without a position.** A token saved with
  `position=None` (a supported, round-tripped state since 0.19.4) crashed the search with a
  `TypeError` when it matched, in both token and substring modes, because the position was
  coerced with `int()`. The position is now returned as-is (`None` stays `None`; the return
  type is `(doc_id, int | None, text)`).
- **A provider that returns an empty response no longer leaks a raw `IndexError`.** An
  OpenAI-compatible gateway (notably OpenRouter) can return HTTP 200 with an empty `choices`
  list when an upstream vendor errors or a moderation filter fires. The adapter read
  `choices[0]` outside the error-wrapping block, so this surfaced as a bare `IndexError`
  instead of the clean `ProviderCallError` the rest of the AI layer raises; it now raises
  `ProviderCallError` (carrying any `error` payload the gateway sent).
- **The AI response cache key is injective.** The key joined its fields with a NUL separator
  and no length prefix, so a NUL in the system prompt or prompt could shift a field boundary
  and collide two logically distinct requests, serving one the other's cached completion. It
  now length-prefixes each field, the same fix `Corpus.fingerprint` uses. Cache files written
  by earlier releases still load; their entries simply miss under the new key and recompute.
- **The MCP `greek_gloss` tool returns a structured error on a dictionary fetch failure.** A
  first, cold-cache use of a hosted dictionary while offline (or on a network / HTTP / checksum
  failure) leaked a raw exception out of the tool instead of the `{"error": ...}` payload the
  rest of the MCP surface returns; it is now caught and reported in the structured form.
- **Linear B `word_to_phonetic` reads a damaged-but-legible sign correctly.** A sign carrying
  the Leiden underdot (U+0323, "damaged but legible") fell through to its raw transliteration
  instead of its settled phonetic value (so `pọ-me` transcribed as `pọme`, not `pome`). The
  underdot is now normalized away before the sign lookup, matching the sibling lexicon bridge;
  this also corrects `analysis.compare.to_phonemes` for such words.
- **The Cypriot loader decodes more of the IG XV 1 Leiden apparatus.** Erasure brackets `⟦⟧`
  (deleted by the scribe, still legible), editorial-insertion angle brackets `<>`, and
  abbreviation-expansion parentheses `()` previously leaked into sign labels and left the token
  mislabeled `CERTAIN`. They are now stripped from the emitted token and its signs (the marked
  form is kept in `annotations["leiden"]`) and mapped to the right status: `⟦⟧` reads
  `UNCLEAR`, `<>` reads `RESTORED`, and `()` reads `CERTAIN` (a secure reading).
- **Linear B EpiDoc import keeps a fully-uncertain word.** An apparatus `<app>` with variant
  `<rdg>` readings but no editor-preferred `<lem>` dropped the word entirely. It now emits a
  token (reading the first variant, flagged `UNCLEAR`, with the remaining variants as
  alternate readings).

### Changed
- The published CPU-throughput figure in `docs/benchmarks.md` is now explicitly framed as
  hardware-dependent and illustrative, not a pinned benchmark like the accuracy rows, with the
  dependency-drift trigger (a model or `onnxruntime` floor change) that warrants a re-measure
  named in the claims registry.

## 0.19.8 (2026-07-03)

A cross-repo sign-table reconciliation: the Linear A z-series signs **ZE** and **ZO** now read as
signs in both the bundled inventory and the Linear A Research Workbench, closing the last standing
data discrepancy between the two projects.

### Fixed
- **ZE and ZO now read as Linear A signs.** Both are securely attested z-series syllabograms
  (ZE 46 times, ZO twice in the bundled corpus), but each occurs only as a standalone single-sign
  word, so the workbench's hyphenated-word sign aligner never walked them and both projects had
  carried them as unreadable Unicode-chart entries with no sound value. They are now read from
  their own attestations: ZE maps to U+1063C (dze, confidence 1, unanimous across its 46
  attestations); ZO maps to U+1060E (dzo, confidence 0, the chart identity, its 2 attestations
  too short to align). The aligned/read-sign count moves 95 to 97 (manifest `signCount` 95 to 97),
  and the count of signs carrying an assigned sound value moves 48 to 50. The inscription-level
  parity contract (`paritySha256`) is unchanged, as it hashes the shared text fields and not sign
  phonetics, so the corpus the two projects share does not drift. Mirrored in the Linear A
  Research Workbench 1.6.1, whose rebuilt served app (`aegean workbench`) now embeds the 97-sign
  table.

## 0.19.7 (2026-07-03)

A concurrency and thread-safety pass: the surfaces real concurrent use touches (worker
threads, overlapping MCP calls, parallel CLI processes, shared caches) were driven under
aligned concurrent workloads and every reproducible failure fixed, each pinned by a
regression test.

### Fixed
- **The analysis cache is thread-safe.** Enabling it (`cache.enable()` or
  `PYAEGEAN_ANALYSIS_CACHE`) made every memoized analysis call from any other thread crash
  with a SQLite thread-identity error — including cache hits and even `cache.disable()`.
  The connection is now shared safely behind a lock, so threaded code behaves identically
  with the cache on or off, as the cache's contract promises.
- **A paid AI response can no longer be lost to a cache-write collision.** Concurrent
  `set()` calls on a shared persistent `ResponseCache` collided on one temp file (crashing
  on Windows with the response already received, discarding it). Each persist now uses a
  unique temp name behind a lock, and a failing disk write degrades to memory-only instead
  of raising out of `complete()`.
- **SQLite reads can no longer be torn by a concurrent append.** `from_sqlite` and
  `stream()` read each document's row and tokens in separate statements, so an
  `append=True` writer committing in between could yield a document whose metadata and
  tokens came from different versions — silently. Reads now run inside transactions
  (whole-load for `from_sqlite`, per-document for `stream`), two simultaneous appenders
  take the write lock before their bookkeeping reads, and a `search()` that lands in the
  append's FTS-rebuild window falls back to the exact-match path instead of raising.
- **Concurrent fetches of one dataset are serialized.** Two `fetch()` calls for the same
  dataset (threads or processes) shared one partial-download file and one extraction
  staging directory, corrupting each other; a per-dataset lock now serializes them — the
  later caller waits, then returns the completed artifact. `aegean data remove` refuses
  cleanly while a fetch holds the lock (and reports a file-in-use error as one line, not a
  traceback).
- **A TUI download can actually be cancelled.** `fetch()` gained an abort hook, polled
  between transfer chunks, and the TUI's download worker is wired to it: quitting the app
  no longer blocks until the download completes (the partial file stays resumable), a
  second fetch press while one runs is refused instead of starting a duplicate transfer,
  and a superseded corpus search no longer writes its stale result over the newer query's
  status line.
- **`aegean workbench` stops cleanly on Ctrl+C** even when a client holds an in-flight
  request it has stopped reading (handler threads no longer block shutdown).

## 0.19.6 (2026-07-03)

A compatibility, dependency-floor, and performance pass: artifacts were cross-tested against
earlier released versions, every declared dependency minimum was install-tested at its exact
floor, and the quantified performance statements were re-measured. Each code fix is pinned by a
regression test.

### Fixed
- **Every declared dependency floor is now a verified floor.** Several extras declared minimums
  that failed outright in a freshly resolved environment: typer 0.12–0.15 crashes with today's
  click (the CLI floor is now `typer>=0.16`); tokenizers below 0.20 cannot load the shipped
  neural models' tokenizer files (`tokenizers>=0.20`, and the loader now names that fix instead
  of surfacing a bare parser error); mcp below 1.2 lacks the server API (`mcp>=1.2`, and
  `aegean-mcp` now says "upgrade mcp" rather than pointing at an extra that is already
  installed); pandas, pyarrow, shapely, anthropic, and openai floors predated the numpy 2 /
  httpx 0.28 era and could not even import as resolved today (raised to `pandas>=2.2.2`,
  `pyarrow>=16.1`, `shapely>=2.0.4`, `anthropic>=0.40`, `openai>=1.55.3`).
- **`pip install "pyaegean[tui]"` now installs a working `aegean tui`.** The extra omitted the
  CLI dependencies the documented two-line quickstart needs; it now carries them. Independently,
  the environment report the TUI's data screen renders moved to a CLI-free module
  (`aegean._doctor`), so a Python-API launch without the CLI installed degrades gracefully
  instead of crashing the screen.
- **Word queries no longer pay for co-occurrence they don't use.** `run_query` built the full
  word co-occurrence map on every call; on the New Testament corpus that was ~4 s and over a
  gigabyte of allocations per query. The map is now built only when a `word-cooccurs-with`
  filter is present, with identical results.
- **Corpus-wide dispersion is now a single pass.** `dispersions()` recomputed Gries' DP with a
  full corpus scan per vocabulary item; on the DAMOS corpus that was ~11 s. A postings-based
  formulation with identical values brings it to well under a second.
- **Schema versions are now checked on load.** Every corpus artifact records a schema version
  that no reader ever consulted; `from_json`/`from_sqlite`/`stream` now refuse a file written
  by a newer schema with the fix named ("upgrade pyaegean"), while missing or older versions
  load normally.

### Documentation
- **Corrected the neural pipeline's CPU throughput.** The published ~450 words/s was measured
  on the earlier full-precision model; the shipped quantized bundle measures roughly
  20–70 words/s (sentence-length dependent). The quantization section now states the real
  trade-off — the ~3× size reduction costs CPU throughput, with the fp32 asset available where
  speed matters — and the figures are pinned in the claims registry.
- The extras table carries the corrected floors, and the `tui` row notes the CLI dependencies
  ride along.

## 0.19.5 (2026-07-03)

### Fixed
- **Databases written by earlier releases load again.** 0.19.4's token-order fix added a column
  that the reader then required, so a `.db` file written by 0.19.3 or earlier failed with
  "no such column: token_order". Reading an old file now orders by its stored `position` (the
  best an old file carries), and appending into one migrates it in place (the column is added
  and backfilled), so existing corpus databases keep working unchanged.
- The `Corpus.copy` docstring states the measured cost honestly (one pass over the tokens, on
  the order of 100–200 ms for the largest corpora), replacing a stale "a few milliseconds" claim.

## 0.19.4 (2026-07-03)

An executable-documentation, robustness, and property-testing pass: every code example in the
README and wiki was executed and compared to its shown output, the exposed input surfaces
(importers, CLI, the local workbench server, search) were probed with adversarial input, and the
round-trip invariants (JSON, SQLite, EpiDoc, Beta Code, tokenize/syllabify) were property-tested.
15 code defects fixed, each pinned by a regression test; 33 documentation examples re-measured
against the current code.

### Fixed
- **The SQLite round-trip preserves token order.** A token whose `position` was `None` (for
  example one appended to a document) moved to the front of the document on reload, and
  out-of-order positions were silently re-sorted, corrupting the document against the stored
  line structure. Tokens now carry an explicit order column, so `from_sqlite` returns exactly
  the list `to_sqlite` was given (`position` stays pure data).
- **The corpus fingerprint is collision-proof.** The content hash serialized fields with
  separator bytes, so a control character embedded in the data could make two different corpora
  hash identically (a wrong-answer risk for the analysis cache). Every field is now
  length-prefixed, making the serialization injective.
- **Robust input handling.** `db.search` no longer raises on a query containing a NUL (the
  token itself already stored fine); a 300-digit numeral no longer crashes the accounting sum
  (it reads as infinite and reports non-balancing); `aegean import --epidoc` reports malformed
  XML as a clean one-line error instead of a traceback; the import CLI's default encoding now
  strips an Excel byte-order mark, matching `from_csv`; piping a table-printing command into a
  reader that exits early (such as `| head`) no longer dumps a traceback on Windows; the local
  workbench server returns a clean 404 for a request with invalid percent-encoding instead of
  dropping the connection.
- **Greek edge cases.** A word with a doubled leading apostrophe now tokenizes consistently
  between `tokenize` and `tokenize_words`; a medial sigma before an epigraphic letter outside
  the Beta Code alphabet (digamma) no longer folds to final sigma on the round trip; a
  combining accent that cannot precompose onto a macron- or breve-marked vowel now stays with
  its vowel in syllabification and scansion instead of splitting the word. The Beta Code and
  EpiDoc round-trip caveats (combining length marks; XML whitespace normalization) are now
  documented where the round-trip claims are made.
- `ResponseCache` expands a leading `~` in its path, so a home-relative cache file lands under
  the user's home directory.

### Documentation
- **Every shown example output in the wiki was re-run against the current code** and corrected
  where it had drifted: the cross-script comparison and nearest-neighbour figures (the
  labiovelar `qa → kwa` romanization), corpus fingerprints, the Linear A metrology, dossier,
  and balance tables, the IG XV 1 corpus example, geography coordinates and GeoDataFrame
  shapes, the fetchable-assets list (three lexicon indexes were missing), the FAQ extras table,
  the `usage`/`rarity`/`nearest`/keyness CLI outputs, the plot-scansion example (its input now
  actually scans), and the Tutorial's morphology walk-through, which now shows the output a
  reader actually gets when following the page in order.

## 0.19.3 (2026-07-03)

A methodology-and-provenance audit: a third adversarial pass focused on the parts the earlier
sweeps did not reach, the correctness of the measured numbers, the evaluation methodology, and
the limitations documentation, plus live testing of the bring-your-own-AI providers. Every code
fix is pinned by an output-verifying regression test.

### Fixed
- **A provider API error now surfaces as the library's clean error.** A failed AI call (a bad
  model id, an invalid key, a rate limit, a network drop) leaked the underlying SDK exception as
  a raw traceback out of `translate()` / `ask()`. All provider adapters (Anthropic, the
  OpenAI-compatible OpenAI/Grok/OpenRouter path, and Gemini) now wrap the SDK error in a single
  `ProviderCallError` (an `AIError`), preserving the original as its cause.
- **The corpus fingerprint covers `signs`, `glyphs`, and `alt`.** The content hash that keys the
  analysis cache hashed each token's text, kind, status, and annotations but not its decomposed
  `signs`, so two corpora differing only in their sign labels hashed identically and a cached
  sign-level `dispersions()` / `keyness()` could return the first corpus's result for the second.
  All three fields now vary the hash.
- **BibTeX citations are LaTeX-safe.** `Provenance.bibtex()` emitted field values (a title, a URL
  with `&`/`%`, a subset note) without escaping, so the entry broke at compile (`%` comments out
  the line, `&` is an alignment error). Field values are now escaped.
- Removed an unused constant in the neural pipeline (`joint._TAG_HEADS`).

### Documentation — measured numbers and methodology
- **Re-measured the pure-Python baseline table** in `docs/benchmarks.md`: five of its six UD/PROIEL
  cells had drifted since the offline tagger/lemmatizer changed and were never re-measured (PROIEL
  UPOS was off by ~3.8 points). Updated to the current stack (Perseus UPOS 86.73 / UAS 37.43;
  PROIEL UPOS 78.83 / lemma 85.63 / UAS 35.41).
- **Corrected the UD lemma-scoring description:** on the UD folds lemmas are scored by exact string
  match with no normalization (the UD gold is already NFC and homograph-free); the NFC +
  homograph-digit clean-up applies only to the native-corpus NT/PROIEL checks.
- **Fixed unreconstructible or mismatched benchmark statements:** the out-of-domain parsing lead
  over a Perseus-trained baseline is ~23 UAS (82.47 vs 59.00), not ~17; the bootstrap CIs use 999
  resamples (the reproducible default); and the bring-your-own quantization evidence is recorded in
  a new `training/results/v3-quantize-report.json` (measured sizes and the lossless comparison).
- **`training/README.md` now describes what actually ships:** the release asset is the quantized
  `grc-joint-v3` (weight-only int8 + fp16, ~173 MB), produced from the fp32 `grc-joint-v2`
  reproducibility checkpoint; the "int8 failed the gate" note refers to the rejected full-int8
  activation recipe.
- **New plain-language metric definitions** in `docs/benchmarks.md`: what UPOS, XPOS, UFeats, Lemma,
  UAS, and LAS each measure, so the tables read without prior NLP background.

### Documentation — corpus and packaging facts
- Corrected stale limitations: the Cypriot corpus is the bundled 178-inscription IG XV 1 (not "two
  illustrative inscriptions"); Linear B accounting `balance_check` folds case and fires over the
  lowercase DAMOS corpus (since 0.15.0).
- The extras table gains the `tui` extra and the `all` extra is corrected to
  `ai,epidoc,geo,data,cli,viz,mcp,tui`.
- The bundled-JSON provenance table adds the two files it omitted (`cypriot/ig_inscriptions.json`,
  `greek/idioms.json`) and corrects two byte sizes, so it again matches `data.versions()`.
- Clarified the SigLA figure: 1,376 word-division groups load as ~1,868 WORD tokens.

## 0.19.2 (2026-07-03)

A deep correctness pass: a fresh adversarial audit surfaced 28 confirmed defects across the
Greek, Aegean-script, data, and interface layers, each reproduced and then fixed with an
output-verifying regression test.

### Fixed
- **Loaded corpora no longer share mutable per-token state.** Editing a token's `annotations`
  (or a sign's `attrs`) on one loaded corpus leaked into every other copy and every later
  `load()` of the same bundled corpus, and silently changed a fresh load's fingerprint (the
  analysis-cache key). `Corpus.copy()` now gives each token and sign an independent dict, so an
  edit stays isolated and the copy still fingerprints identically to the original.
- **The offline lemmatizer stops fabricating verbs.** The thematic `-ει/-εις → -ω` rule invented
  non-existent `-ω` verbs for third-declension noun datives (`πόλει → *πόλω`), sigmatic futures
  (`δώσει`), aorist-passive participles (`ἀποκριθείς`), and `-εί` indeclinables (`ἐπεί`), and
  marked them as confidently recovered. It is now held back from those look-alike classes and the
  frequent third-declension datives are read to their correct noun lemma (`πόλει → πόλις`). Net
  effect on the full New Testament: accuracy up slightly and ~780 fewer fabricated lemmas, with
  every genuine present verb (`λέγει → λέγω`) still recovered.
- **Elegiac pentameter accepts a short final syllable** (brevis in longo): the closing anceps
  position no longer rejects a line ending in a naturally short open vowel.
- **Case-insensitive syllabic transcription.** `word_to_phonetic` for Linear B and Cypriot now
  folds case before lookup, so the standard lowercase (DAMOS / IG XV) transliteration reads the
  Q-, Z-, and X-series signs correctly instead of falling through to raw text.
- **Subscript sign labels resolve.** A sign the corpus prints with a Unicode subscript (`RA₂`)
  now resolves in the inventory whether it is stored as `RA₂` or `RA2`.
- **The Leiden underdot is a known reading.** The Cypriot and Linear B Greek-reading bridges now
  strip the combining underdot (damaged but legible) before lexicon lookup, so a legible damaged
  token resolves like its clean form.
- **Word-scope corpus queries work on alphabetic Greek.** `word-contains` / `word-prefix` /
  `word-suffix` and the other word predicates were gated on a hyphen and so matched nothing on
  Greek (and on single-sign Aegean) words; they now operate on every word token.
- **Full-text search finds punctuation tokens.** A token that the SQLite tokenizer reduces to
  empty (a standalone `·` or `—`) is now found in the default token-mode search.
- **CSV import tolerates an Excel byte-order mark.** `from_csv` defaults to a BOM-stripping
  encoding, so a spreadsheet-exported file no longer loses its id column or fails to find its
  text column.
- **EpiDoc export stays well-formed.** Token text carrying XML-invalid control characters is
  cleaned on export, so the document always re-parses.
- **Sandhi coverage.** A sentence-initial capitalized elision (`Ταῦτ' → Ταῦτα`) is now restored,
  and the unaccented enclitic copula forms (`ἐστιν`, `εἰσιν`, `φασιν`) are recognized as
  movable-nu, while the look-alike i-stem accusatives still pass through unclaimed.
- **Tokenizer consistency.** A leading prodelision apostrophe (`'στι` for `ἐστι`) is now
  classified as a word by both `tokenize` and `tokenize_words`, so `pipeline()` no longer drops
  it.
- **Morphology of the demonstratives.** The oblique forms of `οὗτος` / `ἐκεῖνος` (`τούτου`,
  `ταύτην`, `ἐκείνων`) now analyze as pronouns with case/number/gender instead of falling through
  to spurious noun readings; the smooth intensive `αὐτή` is unaffected.
- **Capital lunate sigma** (`Ϲ`) converts to Beta Code instead of leaking through untransliterated.
- **Cleaner glosses for translation grounding.** A dictionary line that is only a
  grammatical-derivation pointer (`adverb of …`, `comp. of …`, `a strengthd. form of …`) now
  yields no gloss rather than an `"adverb of"` fragment, while a real meaning that merely contains
  `of` / `from` is kept.
- **Data-store visibility reaches every surface.** The MCP `data_status` tool and the terminal
  UI's data screen now report a dataset fetched under a different filename as downloaded, matching
  `aegean data list` and `aegean doctor`.
- **MCP `query_corpus` no longer inverts on a string.** A `negate` value of `"false"` / `"no"` /
  `"0"` was read by a raw boolean conversion as true and silently returned the opposite result
  set; it is now coerced the same forgiving way as the boolean filter values.
- Smaller correctness fixes: the accounting balance no longer raises on a marker-set mismatch;
  `format_value` never renders a tiny negative as `-0`; the rarity heuristic counts the ordinary
  letter phi; a corpus doc-store size scan skips a file that vanishes mid-walk. Documentation:
  the quickstart command count (seven commands across eight steps) and the DAMOS/SigLA fetch
  sizes are stated consistently across the wiki.

## 0.19.1 (2026-07-02)

A full-program audit pass: three confirmed defects fixed, each pinned by a regression test.

### Fixed
- **Grand-total accounting reconciles correctly.** A `PO-TO-KU-RO` grand total that follows one or
  more `KU-RO` subtotals was summed against an empty running list, so it reported a computed sum of
  0 (on the bundled HT122b: stated 97, computed 0 instead of 65). It now sums the subtotals the way
  the reference implementation does (HT122b reconciles to 65, difference -32). The fix reaches
  `aegean balance`, the MCP tool, and the terminal UI, which now all route the accounting and
  pipeline tables through the shared `aegean._view` layer, so the three surfaces cannot disagree.
- **The AI response cache survives a corrupt file.** A truncated or garbage cache file (from a
  killed process or a full disk) is now treated as a cache miss rather than raising, and writes are
  atomic so no partial file is ever observable.
- **The data store reports what is actually downloaded.** Datasets fetched as an unpacked archive
  or a prebuilt index (the LSJ index, the AGDT models) were shown as "not downloaded" by
  `aegean data list` and `aegean doctor` even when present; the on-disk probe now checks each
  dataset's real footprint. The reproducibility manifest also marks a mirror-overridden URL's
  checksum as unenforced, since verification is skipped for a user's own mirror.
- **Smaller corrections.** Negative accounting quantities keep their sign; the Linear A
  sound-value count is corrected to 48 in the docs and inventory docstring; the terminal UI flags
  SigLA as undeciphered, runs its corpus search off the UI thread, and no longer carries a dead
  cross-screen message subsystem; `paired_bootstrap` validates `n_resamples`.

## 0.19.0 (2026-07-02)

### Added
- **`aegean tui` — a terminal UI.** An app-like research cockpit in the terminal (the opt-in
  `[tui]` extra, built on Textual): browse the corpora, inspect a document with its editorial
  apparatus and an inline accounting/structure analysis, a live Greek workbench that scans,
  syllabifies, glosses, and transcribes as you type, and the local data store with one-key
  dataset fetches. It is a focused view over the highest-value offline reads, not a second
  front-end for every command, and it never touches the network except when you ask it to fetch
  a dataset. Undeciphered scripts carry their caveat on screen, as everywhere else. The core stays
  zero-dependency: `import aegean` loads no part of Textual, and the UI is reached only through
  `aegean tui`. A shared view layer (`aegean._view`) computes the accounting and pipeline tables
  once, so the TUI and the CLI can never show different numbers.

## 0.18.0 (2026-07-02)

The guided release: the CLI learns to explain itself, check itself, and hold a session's context.

### Added
- **`aegean doctor`** — a one-command, fully-offline environment check: Python and package
  versions, which optional extras are installed (with the install line for the ones that aren't),
  the local data store (size, what's downloaded, leftover partial downloads named with their
  `aegean data remove` fix, and whether the store is writable), downloaded models, and the
  analysis cache. `--json` for the machine report; exit 1 when it finds a real problem. The first
  thing to run when something isn't working.
- **`aegean quickstart`** — the guided first five minutes, running eight real commands (all
  offline, all on bundled data): a corpus overview, a tablet, an accounting check, a sign search,
  the Greek pipeline, a hexameter scan, the data store, and where to go next. `--no-run` prints
  the tour without executing it.
- **A session corpus in the REPL.** `use lineara` sets a default corpus, so afterward `show HT13`,
  `balance ht13`, and `stats` need no corpus argument; `:examples` lists runnable one-liners across
  the toolkit, and command history persists between sessions where the platform supports it.
- **Shell completion, now documented.** `aegean --install-completion` (typer's built-in) was always
  there but unmentioned; the install and terminal-setup docs now cover it, along with a
  **"Set up your terminal"** guide (Windows Terminal over the legacy console, and the font needed
  for Linear A/B glyphs to render instead of showing as boxes).
- **A fifteenth MCP tool, `greek_work`** — load a Greek work by catalogue id (fetched to the store
  on first use), so an agent can reach the ~1,800-work corpus, not only the bundled registry.
- **`aegean data fetch --json`** emits `{name, path, bytes}`, completing the `--json` coverage the
  0.17.0 notes described (it had been added to `cite`, `combine`, and `import` but not `fetch`).

### Changed
- **`--top` and `--limit` are interchangeable** on every command that ranks or caps rows; the
  primary name each command showed still shows first, and a guard test keeps any future command
  from offering only one of the pair. A drift guard likewise keeps every MCP tool named in the
  documentation.

## 0.17.0 (2026-07-02)

The friendliness release: a systematic pass over every command's failure modes, dead ends, and
inconsistencies; all 74 commands now fail cleanly on bad input.

### Added
- **Did-you-mean, everywhere names are typed.** A misspelled corpus id suggests the close ones
  (`aegean load linera` → "did you mean 'lineara' or 'linearb'?"), and registered ids match
  case-insensitively as a fallback (`aegean info LINEARA` works). The same suggestions cover
  dataset names (`data fetch`/`remove`), query `--where` fields, NT book names, sign labels, and
  import `--script` values, in the CLI, the REPL, Python, and over MCP alike.
- **Six new MCP tools** (8 → 14), so an agent can do what the CLI can: `cite_corpus` (plain,
  BibTeX, or APA, with metadata filters citing the exact subset), `query_corpus` (the compound
  query engine), `data_status` (the local store: downloaded state and sizes), `greek_catalog`
  (search the ~1,800-work catalogue), `geo_sites` (coordinates, Pleiades ids, contested flags,
  per-site word attestations), and `greek_gloss` (the registry dictionaries). All fourteen tools
  now share one error convention: a structured `error` payload with suggestions, never a raised
  exception, and document ids are resolved as forgivingly as the CLI resolves them.
- **Hints at dead ends.** Empty search/query/load results, a fetched work, an imported file, and
  a built database each end with one dim line naming the next command; the bare `aegean` help
  points to a quickstart and the documentation.
- **Wider `--json` and `-o` coverage.** `cite`, `combine`, and `import` emit `--json`;
  `balance`, `greek pipeline`, `analyze structure`, `analyze hands`, `db search`, and
  `ai eval` save with `-o`; `stats`, `dispersion`, `balance`, `geo`, `structure`, and `hands`
  accept the shared metadata filters (`--site`/`--period`/`--scribe`/`--support`).
- **The web demo reads Cypriot inscriptions.** A new card loads a bundled *Inscriptiones
  Graecae* XV 1 inscription entirely in the browser: find-place, transliteration lines, the
  Greek reading where the text is Greek, and the source-edition link. The demo now covers all
  four Aegean scripts.

### Changed
- **Saving is uniform.** Every `-o` creates missing parent directories, prints one
  `wrote <path>` confirmation to stderr (stdout stays clean for data), and combines with
  `--json` instead of silently overriding it; corpus-writing commands dispatch by extension, so
  `-o corpus.db` writes real SQLite everywhere.
- **`aegean data store`** is the new name of `aegean data cache` (the old name remains as a
  deprecated alias): it is a permanent store, not an evicting cache, and the analysis cache
  (`aegean cache`) is now clearly a different thing.
- **`greek eval --fold`** replaces the fold-selector meaning of `--treebank` (deprecated alias
  kept; the backend-activation `--treebank` on tag/lemmatize/morph is unchanged).
- **`db search` opens databases read-only** (searching a missing or non-database path can no
  longer create an empty file as a side effect), and `--limit 0` means unlimited there, in
  `aegean.db.search`, and in the MCP `search_signs`.

### Fixed
- **The file-writing traceback class.** Thirteen `-o` paths (load, query, export in every
  format, geo, db build, plot, stats and its siblings, ai results) crashed with a raw traceback
  when the target directory didn't exist or wasn't writable; all now share one guard and fail in
  one line.
- **Validation before work, in one line.** Non-numeric `--where` values, unknown `export`/`geo`
  `--level`s (including geo's silently-ignored one), bad `greek eval --fold/--split`, malformed
  or out-of-range `workbench --port`, unknown `work`/`catalog --source`, invalid `inflect`
  feature values, and malformed NT refs all fail with a clean message instead of a traceback or
  a silent no-op; a `--ref` that selects nothing in a fetched work errors instead of returning
  the whole work mislabeled.
- **Missing optional extras surface their install command** (`export -f csv` without pandas,
  `geo` without geopandas) instead of a traceback; help text renders bracketed extras
  literally, so `aegean plot --help` no longer instructs `pip install 'pyaegean'` with the
  `[viz]` eaten by markup.
- **`greek rarity --corpus`** goes through the standard corpus resolver (`.db` files and clean
  errors) instead of a raw JSON load; the four neural-backend activation paths share the
  standard activation errors; `ai translate`'s grounding-quality warning prints as a visible
  stderr line instead of a swallowed Python warning; `greek nt-books` and group help maps name
  every command and end with CLI (not Python) follow-ups.

## 0.16.0 (2026-07-02)

### Added
- **`aegean data remove`** deletes downloaded dataset(s) from the local store (`remove NAME`, or
  `--all`), printing exactly what was removed and the space reclaimed; partial-download leftovers
  are cleaned with it. `aegean data list` gains a **downloaded** column showing what is actually on
  disk, with real sizes.

### Changed
- **The data store says what it is.** A fetched dataset is a complete, permanent local download:
  nothing is re-fetched, evicted, or expires until `data remove` deletes it or `fetch --force`
  replaces it. The CLI help, `data cache` output, module documentation, and wiki now state this
  guarantee plainly (the word "cache" had suggested downloads might not persist).
- **The Linear A sign table carries the corrected alignment data.** The workbench's 1.6.0 corpus
  rebuild fixed its sign aligner (the upstream damage marker no longer counts as a sign), growing
  the transliteration-aligned evidence from 127 to 236 inscriptions and the aligned signs from 84
  to 95 (recovering PU, PU₂, QI and twelve more, each verified against its Unicode chart name);
  AB-shared classification now follows the Unicode chart (66 AB-shared). The bundled table and
  manifest mirror it; the cross-project parity checksum is unchanged.
- **The bundled workbench app pin moves to 1.6.0**, carrying the workbench's stored-XSS fixes and
  the corrected sign table, so `aegean workbench` serves them.

### Fixed
- **CLI tables render square brackets literally.** Cell text was parsed as rich markup, so a value
  like `[neural]` in a dataset note silently vanished from `aegean data list`; cells are data, not
  markup, and now render as written.
- **`aegean show` (and `balance`, `analyze structure`) resolve document ids forgivingly.** A Greek
  work's book or section addresses without repeating the work id (`aegean show tlg0012.tlg001 1`,
  not `... tlg0012.tlg001:1`), case and spacing are forgiven (`ht13`, `py ta 641`), an ambiguous
  short id is never guessed (the candidates are listed instead), and the not-found error names the
  closest ids and the corpus size. `aegean greek work` now ends with the exact `show` command that
  reads the loaded text.
- **KU-RA counts as a stated total.** It is KU-RO's variant (two bundled tablets, ZA 20 and
  ARKH 2); the accounting layer now checks it, moving the measured checkable-total figures from
  35 tablets / 39 total lines to **37 / 41** (documented everywhere the old numbers appeared).
  Approximate readings (`≈ ¹⁄₆`) parse at the editor's value instead of dropping from line sums,
  which also reclassifies 29 fraction-bearing tokens that had been left unclassified.
- **The libation word list carries only attested forms.** The restoration fragment
  `A-DI-KI-TE-TE-DU` (zero corpus tokens) is replaced by the four attested a-di-ki-te family forms
  from Younger's readings of the PK Za vessels; three PK Za inscriptions now classify as libation
  (census: libation 15 → 18), and a liveness test keeps dead entries out.
- **Query: `word-contains-sign` matches sign labels as written.** `*301` (or `301`, any case) now
  finds `*301`-bearing words, and subscripted signs match only themselves (`RA₂` no longer answers
  for `RA`); a blank min/max-syllables value matches neutrally instead of raising.
- **Workbench exports re-import faithfully.** The importer reads the export schema's real field
  spellings (`period`, the nested images block), so dating and imagery survive the round trip.

## 0.15.1 (2026-07-01)

### Added
- **Resumable downloads.** A dropped or stalled connection no longer costs the whole download:
  `fetch()` keeps the partial file on network failures, retries up to twice within the call, and
  resumes with an HTTP `Range` request (guarded by `If-Range` and a recorded-length check, so a
  republished asset restarts cleanly from zero instead of splicing). A truncated response body is
  detected against the declared length rather than trusted. The sha256 verification of the
  completed file is unchanged and remains the final arbiter.

### Changed
- **The bundled workbench app pin moves to 1.5.5**, picking up the workbench's mirrored sign-table
  and phonetic corrections (the `*903` glyph fix and subscripted-sign reading that shipped here in
  0.15.0), so `aegean workbench` serves the same data conventions this library uses. The `*904`
  and `*905` sign entries are genuine, verified against Younger's readings: alias labels for
  GORILA `*319` and the fraction sign J.

## 0.15.0 (2026-07-01)

A correctness pass across the toolkit's convention boundaries: the places where a well-tested
code path meets a second data source with different conventions (upper vs lower transliteration,
suffixed morphology tags, Leiden apparatus, Unicode normalization, grave vs acute). Every fix
ships with a regression test pinning the corrected output.

### Fixed
- **NT gold UPOS: suffixed Robinson tags are reconciled correctly.** `PRT-N`, `CONJ-N`, `ADV-I`,
  `COND-K` and kin mapped to `X` because only bare tags were looked up, mistagging 3,566 tokens
  (2.6% of the corpus), among them every negative particle (οὐ, μή). Suffixes never change a
  closed-class tag's word class; the bare tag now wins (`PRT-*` → PART, `CONJ-*` → CCONJ,
  `ADV-*` → ADV, `COND-K` → SCONJ), leaving only the ARAM/HEB loanword tags as `X`. The
  out-of-domain NT benchmark row is re-measured against the corrected gold with the shipped
  model: lemma 87.03 / UPOS 86.75 (n = 137,303). The previously published 87.57 UPOS dated to
  the retired grc-joint-v1 model (0.8.1) and had gone stale when v2 shipped; the full
  decomposition (model generation, quantization, gold correction, normalization) is recorded in
  `docs/benchmarks.md`.
- **Offline lemmatizer: grave accents and the closed-class inventory.** Lookups now fold running-text
  graves to the citation acute (δὲ → δέ) and NFC-normalize, and the closed-class table covers the
  article's oblique forms, pronouns, and the high-frequency particles; `known=True` now always means
  a genuine table or rule validation, never a fabricated stem. Measured on the full NT under the
  recorded protocol (`greek.evaluate_on_nt` scoring): 45.2% → 66.0% lemma accuracy, 28,578 fixes
  against 12 regressions. This also corrects the 0.14.0 note's "14.5% → 15.4%": that figure was a
  byte-level comparison against pre-NFC gold, not the protocol score; the docs now carry the
  protocol-scored number.
- **Linear B accounting works on DAMOS.** The accounting markers matched uppercase only, so the
  lowercase DAMOS transliterations yielded zero `balance_check` totals across 5,932 tablets, and
  `to-so`/`o-pe-ro` leaked into `account_dossiers` as "account holders". Marker matching now folds
  case, `TO-SO-DE` joins the total markers, and DAMOS yields 130 tablets with stated totals
  (255 checks, 52 balancing exactly). Bundled Linear A results are unchanged (35 tablets, 39 totals;
  the README figure is corrected from "≈40" to the measured 35).
- **Cypriot inscriptions carry their editorial apparatus.** The IG loader emitted every token as
  CERTAIN and leaked Leiden markup into token text; underdotted (uncertain) readings now load as
  UNCLEAR and bracketed restorations as RESTORED, with clean text and the apparatus preserved in
  annotations (118 UNCLEAR + 56 RESTORED across the bundled corpus).
- **Linear A sign table: `*903` no longer wears the vowel I's glyph.** The entry duplicated
  U+1061A / 𐘚 (the Unicode block has no `*9xx` codepoints; glyph and codepoint are now empty), and
  `SignInventory` warns on duplicate glyph/codepoint entries instead of silently letting the last
  one shadow lookups. The tokenizer also recognizes standalone subscripted signs (PA₃, TA₂) and
  variant-letter ligatures (VIR+*313b) as logograms (27 bundled tokens regained from UNKNOWN) and
  `word_to_phonetic` reads subscripted signs as the distinct signs they are, never borrowing the
  plain series' value (the shared golden fixture value `raro` is corrected to `ra₂ro`; the
  workbench mirrors this in its next release).
- **Workbench image server: Windows path traversal closed.** The local facsimile server's guard
  only rejected forward-slash `..` segments; backslash and percent-encoded forms could escape the
  imagery directory. Requests are now decoded and separator-normalized, and the resolved path must
  remain inside the imagery root. The bundled workbench asset pin also moves from 1.5.1 to 1.5.4,
  picking up the workbench's own sanitizer hardening and gazetteer corrections.
- **`load_work` refuses to silently truncate.** A citation range crossing textparts (e.g.
  `1.1-2.50`) returned only the start part while the document id claimed the full range; it now
  raises a clear error naming the parts involved.
- **SQLite append keeps every corpus's provenance.** `to_sql(append=True)` dropped the appended
  corpus's provenance and license; the database now stores all of them, so `from_sql(...).cite()`
  cites everything that went in.
- **Empty geo results return empty GeoDataFrames.** `to_geodataframe` and `word_distribution` on a
  corpus with no mapped sites (or a word with no attestations) crashed with an opaque geometry
  error; both now return a schema-correct empty GeoDataFrame, matching the CLI's existing hint.
- **`db.search` case handling is measured and truthful.** Substring mode now matches Greek
  case-insensitively (SQLite `LIKE` folds ASCII only); the docstring states exactly what each mode
  folds (FTS5 token mode folds case but not accents).
- **AI layer provenance and caching.** Grounding passed as a generator was consumed twice, so the
  model saw it but the provenance recorded none of it: it is materialized once. The response-cache
  key now includes `max_tokens`, so a truncated completion is never served for a longer request.
  An unknown grounding mode raises with the valid modes instead of silently degrading to legacy
  lemma grounding. The verify-mode docs state the honest contract: the analysis cannot bias the
  draft, though a wrong analysis can still mislead the repair.
- **EpiDoc export never silently overwrites.** Two document ids sanitizing to the same filename
  produced one file; colliding names now get deterministic suffixes with a warning naming both ids.
- **NT loading and fetching hygiene.** `load_nt` NFC-normalizes text, lemma, and normalized forms at
  load (the source edition mixes oxia and tonos precomposition), and requesting a non-bundled book
  offline explains what is bundled and how to fetch the corpus instead of a misleading error.
  Downloads use a 30-second timeout instead of hanging on a stalled connection, and archive
  extraction validates symlink/hardlink targets before unpacking.
- **Greek tokenizer: ano teleia and the Greek question mark are punctuation.** The letter class
  spanned the whole Greek block, so U+0387 and U+037E glued into word tokens (3,330 such tokens
  when tokenizing the bundled NT's text; now zero). `pos_tag` shares the corrected letter class.
- **Diaeresis marks hiatus.** `syllabify` and `to_ipa` merged explicitly-marked non-diphthongs
  (προΐστημι is προ-ΐ-στη-μι, Smyth §8); a diaeresis vowel now never joins the preceding vowel,
  in precomposed and combining forms alike. Metrical scansion already handled this and is
  unchanged.
- **γάρ and οὖν are tagged CCONJ, not SCONJ.** Neither can subordinate a clause; the NT gold is
  unanimous (γάρ 1038/1038, οὖν 496/496) and AGDT has no conjunction reading for either.
- **The movable-nu rule only claims what it can validate.** It fires on `-ουσι(ν)` and a curated
  host lexicon (copula and athematic third persons, high-frequency dative plurals, accent-aware so
  ποσίν is listed while πόσιν is not); third-declension i-stem accusatives (γνῶσιν, φύσιν, πίστιν)
  no longer receive a fabricated bare alternative.
- **Docs carry the re-measured numbers.** The stale v1 PROIEL scores in the wiki are replaced with
  the shipped model's recorded figures, and "state of the art on the UD Ancient Greek benchmarks"
  is scoped to the measured claim (the UD Perseus test fold).

### Changed
- **`aegean.load()` returns an independent copy.** The cached loaders shared one mutable `Corpus`
  per process, so mutating `corpus.documents` corrupted every later `load()` of the same id. Each
  call now returns a structural copy (about 3 ms for the bundled Linear A corpus; frozen tokens are
  shared, containers are fresh), and the new `Corpus.copy()` is public.
- **`Corpus.fingerprint` covers what analyses consume.** It hashed only document ids and token
  text, so corpora differing in token kind, reading status, or annotations shared a fingerprint and
  the opt-in analysis cache could serve results computed for a different corpus. It now hashes
  kind, status, and annotations (and the data version); all fingerprints rotate once.

### Removed
- The empty `aegean.adapters` and `aegean.integrations` placeholder packages (0-byte, never
  documented, nothing imported them).

## 0.14.4 (2026-06-29)

### Fixed
- **Gazetteer coordinates corrected against Pleiades.** A full validation pass of the geo gazetteer
  against the Pleiades representative points found five find-site coordinates that had drifted from
  their place: Zominthos (~7.5 km), Kythera (~8.4 km), Pylos (~9.4 km), and the Cyprus and Margiana
  island centroids. All are now aligned to the Pleiades point.

### Added
- **Seven more find-sites aligned to Pleiades** (33 → 40 of 56): Ugarit (Ras Shamra), Sitia, the
  Skotino cave, Fourni and Troullos (Archanes), Poros (the harbour of Knossos), and Pyrgos, which
  had been mislocated by 39 km and is now corrected to Myrtos-Pyrgos.
- **`scripts/check_gazetteer.py`** — a repo-only guard (run weekly via `assets.yml`) that fails if a
  Pleiades-linked find-site drifts more than 6 km from its Pleiades point, so the gazetteer cannot
  silently rot.

## 0.14.3 (2026-06-29)

### Fixed
- **`geo --word` matches case-insensitively.** It was the only word-search path that did not fold
  case (`db.search`, the query engine, and `aegean search` already do), so `geo lineara --word
  ku-ro` found nothing while `KU-RO` worked. The CLI and `aegean.geo.word_distribution` now both
  fold case.
- **`aegean workbench` serves the facsimile imagery again.** The cached `lineara-images` asset
  unpacks into an `images/` subdirectory; the local server looked one level too high, so every
  facsimile returned 404 even after the asset was fetched.

### Added
- **`aegean workbench --fetch-images`** downloads the ~116 MB Linear A imagery in one step, and the
  command now hints how to fetch it when it is not cached.
- **`aegean geo` on a corpus without find-sites** prints a one-line explanation instead of an empty
  grid, and its `--help` notes which corpora produce rows (lineara, linearb, cypriot, cyprominoan,
  sigla, damos).

## 0.14.2 (2026-06-29)

### Added
- **Contested find-spot flag in the gazetteer.** `aegean.geo.SiteCoord` gains an optional
  `contested` reason string (with an `is_contested` convenience property), and the geo
  GeoDataFrames carry a matching `contested` column. The bundled Margiana (Turkmenistan) entry is
  flagged: it is kept for corpus fidelity (and cross-project parity), but no Linear A inscription is
  accepted from Central Asia, so it is never silently mapped as a genuine find-spot.

## 0.14.1 (2026-06-29)

### Fixed
- **`analysis.wilson_interval`** clamps an out-of-range count: `k > n` made p̂ > 1 and drove the
  variance (and its square root) negative; it now returns a valid in-[0,1] interval, and `n <= 0`
  returns the no-information interval `(0, 1)`.
- **`analysis.fit_heaps`** rejects a constant-x growth curve relative to the data scale instead of an
  exact-zero comparison, which float roundoff defeated into a fabricated power-law fit.

Both are unreachable from the library's own callers (`pmi_interval` keeps `joint ≤ total`; a real
vocabulary-growth curve has increasing token counts), but they match the degenerate-input contract the
rest of the statistics layer already upholds. Surfaced by a cross-repo audit of the Linear A Research
Workbench, whose ported helpers shared the same gaps.

## 0.14.0 (2026-06-28)

### Added
- **Generalizing rule-based lemmatizer (always-offline default).** With no backend loaded,
  `greek.lemmatize` now strips the regular second-declension and thematic-verb endings to recover the
  citation form (`νόμου → νόμος`) instead of only consulting a seed table. On the full Nestle 1904 New
  Testament it lifts the offline baseline from 14.5% to 15.4% (about 1,300 regular forms recovered against
  28 mis-strips), with conservative guards (contracted nominatives like `Ἰησοῦς`, neuter `-ον` nouns,
  indeclinables) preventing the regressions a naive stripper introduces. The opt-in treebank and neural
  backends remain far more accurate for serious work.
- **Whole-token and substring search modes.** `db.search(..., mode="token")` (the default) matches a
  whole token literally, so `KU-RO` matches only the token `KU-RO`, never `PO-TO-KU-RO`; `mode="substring"`
  (CLI `aegean db search --substring`) opts into the within-token search.

### Changed
- **`db.search` matches whole tokens by default.** The FTS index previously split hyphenated
  transliterations, so `KU-RO` matched the subsequence inside any longer token (`search("DA-RO")` returned
  7 hits, none of them the token `DA-RO`). Search now matches an exact whole token; pass `mode="substring"`
  for the previous within-token behaviour. The call signature is unchanged.

### Fixed
- **Accentuation:** word-final `-οις` / `-αις` (dative plural) count long, so dative plurals accent on the
  penult (`ἀνθρώποις`), not the antepenult.
- **Sandhi:** elided proclitics (`ἀπ'`, `ἐπ'`, `καθ'`, …) now resolve; the accent-keyed entries were
  unreachable under the accent-blind lookup.
- **Scansion:** `scan_hexameter` scans Iliad 1.3 to its canonical pattern via a curated long-by-nature
  lexicon, instead of returning a wrong greedy reading.
- **Beta Code:** `unicode_to_betacode` / `betacode_to_unicode` round-trip text containing literal
  `( ) / \ = + |` through a backtick escape.
- **Lenient OCR normalize:** maps Latin `v` to upsilon (the common misreading) and only repairs
  Greek-dominated tokens, leaving a mostly-Latin token untouched.
- **Collocation:** `fishers_exact` returns 1.0 on an impossible 2×2 table instead of raising.
- **Translation grounding:** the rare-word gloss gate no longer glosses every word on all-common text;
  `clean_gloss` no longer leaks etymology fragments; and the concise-gloss cascade no longer falls back to
  LSJ's archaic first sense when no concise dictionary is loaded.
- **Idioms:** nested sub-idioms are suppressed on the lemma path too (the longest idiom wins).
- **Clause skeleton:** copular clauses keep the copula and the predicate nominal/adjective, instead of
  labelling a preposition-phrase-internal noun the predicate.
- **EpiDoc:** a LOST token round-trips as LOST, distinct from RESTORED, instead of becoming RESTORED.

### Documentation
- Every public function now ships a correctness test (CONTRIBUTING and the release gate require it).
- `query(output='words')` counts are documented as document frequency, distinct from
  `Corpus.word_frequencies()` token frequency.

## 0.13.0 (2026-06-28)

### Added
- **Idiom / multiword-expression grounding.** `ai.idiom_glosses(text)` detects non-compositional Greek
  idioms (ἐφ' ἡμῖν "in our power", οὐκ ἔστιν ὅπως "there is no way that", οἷός τε "be able to", …) from
  a curated bundled lexicon and grounds their real meaning, the error class that per-token morphology
  grounding cannot reach. Detection is surface plus contiguous-lemma matching (so inflected idioms are
  caught); idioms are added to the morphology and full translation grounding by default.
- **Post-hoc verify translation** (`translate(..., verify=True)`; `aegean ai translate --verify`):
  translates the passage first, then checks the draft against the gold morphology, glosses, and idioms
  and repairs definite contradictions (wrong voice, subject/object, case, a wrong rare-word or idiom
  sense, omission/addition). Because the analysis only checks the draft, it can catch errors without
  ever biasing the translation. Costs a second model call; recommended for hard or high-stakes passages.

## 0.12.0 (2026-06-28)

### Changed
- **Grounded translation now defaults to morphology-first grounding.** `aegean.translate.translate`
  and `grounding_for` take a `mode` parameter (`"morphology"`, `"lemma"`, `"full"`, `"none"`),
  defaulting to **`"morphology"`**: the model is grounded in deterministic lemma, part-of-speech, voice,
  case-role, and clause-structure analysis from the pipeline, with rare-word flags, and no
  automatically-selected dictionary glosses. Deterministic morphology reliably helps a model with the
  grammar (voice, subject/object, case), whereas an auto-selected sense gloss can surface the wrong
  sense and mislead it. The previous lemma-plus-gloss behaviour is preserved as `mode="lemma"`. CLI:
  `aegean ai translate --mode`.

### Added
- **Concise, common-sense-first glosses for `mode="full"`.** When glosses are wanted, `mode="full"`
  adds them from a cascade of concise dictionaries (Middle Liddell, Cunliffe, Abbott-Smith, Dodson),
  rarity-gated to the words that need them and cleaned, instead of the first sense of LSJ (a historical
  lexicon whose opening sense is often the archaic one, e.g. καιρός "a row of thrums in the loom" before
  "the right time"). New helpers `ai.concise_gloss` and `ai.clean_gloss`. Most useful for rare or
  technical vocabulary and for weaker models. A new Recipe (Get the best AI translation) and a notebook
  section walk through choosing the mode.

## 0.11.0 (2026-06-28)

### Added
- **Accent placement** (`greek.place_accent`, `recessive_accent`, `persistent_accent`; `aegean greek
  accentuate`): predicts a word's accent from the Greek accentuation laws (the law of limitation,
  recessive vs persistent accent, the properispomenon rule). Dichrona (α/ι/υ, undetermined from
  spelling) are flagged honestly rather than guessed; a supplied lemma or vowel length resolves them.
- **Crasis / elision / movable-nu resolver** (`greek.resolve_sandhi`, `resolve_sentence`; `aegean greek
  sandhi`): expands surface contractions to their underlying word(s) (κἀγώ to καί + ἐγώ, τἀμά to
  τὰ + ἐμά) through a small, contribution-friendly curated lexicon. Conservative: unlisted or ambiguous
  forms are flagged uncertain, never over-expanded.
- **Wider closed-class coverage** in the zero-dependency rule POS/morphology: the indefinite and
  interrogative τις/τίς (distinguished by the written accent), the relative ὅς/ἥ/ὅ paradigm,
  determiners (ἄλλος/ἕκαστος/πᾶς), the low cardinals and ordinals, and more particles now tag and
  analyse correctly (`analyze("τις")` is no longer empty).
- **LSJ sense selection** (`ai.select_sense`) and a **grounding-regime detector** (`ai.grounding_regime`):
  offline, deterministic helpers that rank an LSJ entry's senses by fit to a context and estimate
  whether grounding a generation step will help, stay neutral, or hurt for a given text. Exploratory.
- **Evaluation receipts** (`greek.eval_receipt`): a content-addressed, tamper-evident record tying an
  evaluation result to its exact inputs (package version, data manifest, model id, protocol, scores),
  for reproducibility.
- **Paired significance testing** (`analysis.mcnemar`, `analysis.paired_bootstrap`): tests whether two
  systems differ significantly on a shared evaluation set, rather than only bounding one system's score.
- **Aegean structure tooling** (exploratory): Monte-Carlo null models with explicit, documented nulls
  (`analysis.monte_carlo_p`) so a structure statistic carries a p-value against a stated baseline;
  distributional sign embeddings (`analysis.sign_embeddings`); unsupervised morpheme segmentation
  (`analysis.segment`, `candidate_morphs`); and Brown sign-class induction (`analysis.induce_classes`),
  aimed at the least-served script, Cypro-Minoan.

## 0.10.0 (2026-06-25)

### Changed
- **Quantized neural pipeline** (`grc-joint`): the joint tagger/parser/lemmatizer now ships quantized
  at **~173 MB** (down from ~518 MB, about 3x smaller), with **no loss of accuracy** on the UD Ancient
  Greek Perseus benchmark (UPOS 97.0 / UFeats 96.0 / lemma 94.3 / UAS 90.2 / LAS 85.6, identical to the
  fp32 model within rounding). The recipe is weight-only int8 on the matrix weights plus fp16
  elsewhere, keeping activations in full precision; full int8 (quantized activations) collapses the
  encoder, so it is avoided. The `[neural]` extra now requires `onnxruntime>=1.23`; the fp32 model
  remains available at the `grc-joint-v2` release for reproducibility.

## 0.9.0 (2026-06-24)

### Added
- **Cypriot syllabic corpus** (`aegean.load("cypriot")`): 178 inscriptions of *Inscriptiones
  Graecae* XV 1, the Berlin-Brandenburg Academy digital edition (CC BY 4.0), bundled as a hosted
  snapshot with transliteration, editorial apparatus, find-place/date/material, and translations.
  The corpus grows from a 2-document illustrative sample to a real syllabic corpus.
- **Inflection synthesis** (`greek.inflect(lemma, **features)`, `greek.paradigm(lemma)`): the
  inverse of lemmatization, generating the attested inflected forms of a lemma from the AGDT.
  Activate with `greek.use_inflector()`. CLI: `aegean greek inflect`.
- **Terminology rarity** (`greek.terminology_rarity(text, corpus)`): a corpus-relative
  vocabulary-rarity score that flags rare or technical vocabulary, a translation-difficulty signal.
  CLI: `aegean greek rarity`.
- **Dialect and register tags** (`greek.usage(word)`): a word's dialect (Doric, Attic, Ionic, …)
  and register (poetic, medical, comic, …), mined from its LSJ entry. CLI: `aegean greek usage`.
- **Gated gloss grounding for translation** (`aegean.translate(text, glosses=True)`): adds gated,
  content-word LSJ glosses to the grounding (a polysemy gate, with an optional frequency gate), and
  warns when only the baseline lemmatizer is active. CLI: `aegean ai translate --glosses/--no-glosses`.
- **PROIEL convention-drift report** (`greek.proiel_drift()`): a part-of-speech confusion matrix
  and lemma-mismatch breakdown of the out-of-AGDT PROIEL evaluation, separating annotation-convention
  divergence from real error. CLI: `aegean greek eval proiel --drift`.

## 0.8.10 (2026-06-24)

### Added
- **EpiDoc inbound reader** (`aegean.io.from_epidoc` / `read_epidoc`, and `aegean import --epidoc`):
  load any EpiDoc TEI edition (a file or a folder of `.xml`) into a `Corpus` — the inverse of the
  EpiDoc writer. Recovers the id, find-place, token/line stream, editorial certainty
  (`<unclear>`/`<supplied>`), and `<app>` alternate readings, using only the stdlib XML parser
  (no extra dependency).

## 0.8.9 (2026-06-24)

### Added
- **OpenRouter AI provider** (`provider="openrouter"`, the `[openrouter]` extra): a fifth
  built-in provider reaching many models from one key through OpenRouter's OpenAI-compatible
  gateway. Set `OPENROUTER_API_KEY` for the key and `OPENROUTER_MODEL` for the `vendor/model`
  id (e.g. `anthropic/claude-3.5-sonnet`); works everywhere `--provider` is accepted.
- **Fuller CLI parity** with the Python API: `aegean greek nt` (load a New Testament book or
  passage with its gold annotations), `aegean ai summarize`, `aegean geo --word` (a word's
  per-site attestation map), `aegean greek eval ud --bootstrap` (percentile CIs), and a Linear A
  Workbench round-trip (`export -f workbench` / `import --workbench`).

## 0.8.8 (2026-06-24)

### Added
- **Pluggable lexicon registry** for Greek dictionaries. `greek.lexica()` lists the
  available dictionaries; `greek.use_lexicon(id)` activates a hosted one;
  `greek.gloss(word, dictionary=id)` and `greek.entry(word, dictionary=id)` resolve a word
  against a chosen (or any active) dictionary; `greek.lexicon_link(word)` builds a Logeion
  or Perseus deep-link for dictionaries that are not hosted. LSJ and Dodson are now backends
  in the registry; `use_lsj` / `use_dodson` / `gloss` / `lookup` keep working unchanged.
- **Three new dictionaries** behind the registry, each fetched to the cache on first use
  and built into a lemma→entry index (never bundled): the Intermediate Greek-English
  Lexicon (Middle Liddell, classical), Cunliffe's Lexicon of the Homeric Dialect (Homeric),
  and Abbott-Smith's Manual Greek Lexicon of the New Testament (Koine).
- CLI: `aegean greek lexica` lists the dictionaries, `aegean greek gloss --dict <id>` glosses
  from a chosen one, and `aegean greek lexicon-link <word>` builds a deep-link.

### Changed
- **`load_work` reference addressing** is stricter and clearer: malformed refs (empty
  components like `1..2`, a stray `-`) and descending verse ranges (`1.50-1.1`) raise with
  the reason, and the "selected no text" error lists the sections (or the line range) present
  where the ref failed.

## 0.8.7 (2026-06-23)

### Changed
- Neural pipeline model `grc-joint-v2`. UD Perseus test parsing improves to LAS 85.6 /
  UAS 90.2 (from 84.4 / 89.2), the best published result on every metric and stable across
  five training seeds. Two training changes: the AGDT→UD converter attaches
  non-coordination commas to the following token, and the relation head trains on predicted
  arcs rather than only gold arcs.

### Added
- Bootstrap confidence intervals for the UD evaluation: `greek.bootstrap_ud`, plus the
  generic `analysis.bootstrap_ci_seq` and `analysis.bootstrap_dict_seq`.
- Beta Code round-trip stage in the internal regression set (`greek.benchmark`).

### Fixed
- `docs/benchmarks.md`: corrected the Gorman treebank license to CC BY-SA 4.0, documented
  the train/dev/test split and lemma scoring, and added seed mean ± std and bootstrap CIs.

## 0.8.6 (2026-06-23)

### Changed
- Wording refinements across the README and wiki.

## 0.8.5 (2026-06-16)

### Fixed
- The `aegean` command starts under typer ≥ 0.26, which vendors its own Click. The
  interactive shell now reaches Click through typer instead of importing `click` directly.

## 0.8.4 (2026-06-16)

### Added
- Interactive shell (`aegean repl`): run subcommands without the `aegean` prefix, with
  Tab-completion and history. Adds `prompt_toolkit` to the `[cli]` extra.

## 0.8.3 (2026-06-15)

### Changed
- The in-browser demo covers every client-side feature: Greek word analysis, Koine
  glossing, the work catalogue, the syllabary→Greek bridge, Linear A accounting, the file
  importer, and cross-script comparison.
- Refreshed the README "About the author" section.

## 0.8.2 (2026-06-15)

### Added
- Universal corpus input (`aegean.read_corpus`, every `aegean` corpus command): accepts a
  registered id, a Greek work id, a `.json`/`.db` path, or `-` for JSON on stdin.
- Combine corpora (`aegean combine`; `aegean.combine`, `Corpus.merge`, `Corpus.subset`),
  with explicit duplicate-id handling (`--on-conflict`) and merged provenance.
- Save results to files (`-o/--output` on `stats`, `keyness`, `dispersion`, `search`, and
  the `analyze` commands): `.json`, `.csv`, or `.txt` by extension.
- Save AI outputs (`-o` on `ai` commands; `ExploratoryResult.to_dict/to_json/from_dict`),
  preserving the exploratory label and grounding.
- Append to a database (`aegean db add`, `to_sqlite(append=True)`, `Corpus.to_sql(append=True)`):
  upsert documents by id and refresh the FTS index.
- Save a queried subset (`aegean query ... -o`, `QueryResults.to_corpus`) with a `subset:`
  provenance note.
- Work and book discovery: `greek.popular_works()` / `aegean greek works` and
  `greek.nt_books()` / `aegean greek nt-books` (offline metadata).
- Full work catalogue (`greek.catalog()`, `aegean greek catalog`): an offline index of
  1,778 Greek works in Perseus canonical-greekLit + First1KGreek, searchable by author,
  title, or source. Metadata only; texts fetch on demand.
- Import your own text (`aegean import`; `aegean.io.from_text`, `from_text_file`,
  `from_text_dir`, `from_csv`): `.txt`, a folder, or CSV into a `Corpus`, with
  `--split whole|paragraph|line`.

### Fixed
- `Corpus` with duplicate document ids is now self-consistent: the constructor collapses
  duplicates to one document per id (keeping the last) and warns.
- `aegean analyze cooccur` returns a deterministic order (shared-document count, then word).
- Linear A sound-value count corrected in the docs: 47 of 344 inventory signs carry a sound
  value (was stated as 84).
- In-browser demo: `aegean.cache` imports sqlite3 lazily, so `import aegean` works under
  Pyodide. The footprint guard now asserts `import aegean` never imports sqlite3.

## 0.8.1 (2026-06-14)

### Added
- Greek New Testament corpus (`greek.load_nt`, `aegean.load("nt")`): Nestle 1904 with gold
  lemma, Robinson morphology, Strong's number, reconciled UPOS, and a Koine gloss per token
  (in `Token.annotations`). One book bundled; the full 27 fetch to cache.
- Koine glossing (`greek.use_dodson` / `gloss_nt` / `gloss_strongs` / `lookup_nt`): the
  Dodson lexicon (CC0), bundled.
- NT evaluation fold (`greek.evaluate_on_nt`, `aegean greek eval nt`).
- Per-token annotations (`Token.annotations`): optional `dict[str, str]`, round-trips
  losslessly and surfaces as `to_dataframe` columns.
- In-browser demo (`docs/demo/`, published at `/demo/`): the core toolkit client-side via
  Pyodide.
- MCP server (`aegean-mcp`, the `[mcp]` extra): exposes corpora, sign search, accounting,
  the Greek pipeline, scansion, and Koine glossing as MCP tools.
- Aeolic lyric scansion (`greek.scan_aeolic`): glyconic, pherecratean, sapphic, and alcaic
  line types. Adds three-vowel synizesis to the curated lexicon.
- `aegean workbench`: fetch the Linear A Research Workbench static build (sha256-pinned) and
  serve it locally.
- Scribal-hand analysis (`aegean.analysis.scribal_hands` / `hand_keyness`): profile DAMOS
  scribal hands and surface what is characteristic of each.
- SQLite persistence (`Corpus.to_sql` / `from_sql`, `aegean.db`): documents and tokens as
  rows with an optional FTS5 index, provenance preserved. `aegean.db.stream(path)` yields
  documents one at a time.

### Packaging
- License declared as the PEP 639 SPDX expression (`license = "Apache-2.0"`); wheel/sdist
  carry Metadata 2.4.
- Python 3.14 added to the CI matrix and classifiers.
- `MANIFEST.in` excludes `tests/`; README links absolutized for PyPI.
- Workbench round-trip (`aegean.io.to_workbench` / `from_workbench_export`).

## 0.8.0 (2026-06-10)

First beta of the 0.8 line: a complete Linear A sign repertoire, an editorial-status model
with a schema-valid EpiDoc round-trip, Pleiades-aligned find-sites and geographic analysis,
the full Greek NLP track including a neural pipeline, the DAMOS and SigLA corpora on demand,
and a hosted API reference.

### Added
- Neural Greek pipeline (`greek.use_neural_pipeline`, the `[neural]` extra): one
  jointly-trained, torch-free model for POS, UD FEATS, dependency trees, and lemmas. UD
  Ancient Greek (Perseus) test: 96.9 UPOS / 96.1 UFeats / 94.4 lemma / 89.2 UAS / 84.4 LAS.
  Inference is onnxruntime + numpy; the model fetches to cache.
- Standard-benchmark evaluation (`greek.evaluate_on_ud`) with the official CoNLL 2018
  evaluator, plus `greek.agdt_ud_overlap` for the leakage manifest.
- One-call analysis (`greek.pipeline`): tokenize → sentence-split → tag → lemmatize → parse.
- Full DAMOS Linear B corpus (`aegean.load("damos")`): ~5,900 tablets (CC BY-NC-SA),
  fetched to cache, carrying scribal hand, find-context, and object class.
- SigLA Linear A corpus (`aegean.load("sigla")`): 781 documents (CC BY-NC-SA).
- Full Unicode Linear A sign repertoire (344 signs).
- Editorial status on tokens (`ReadingStatus`) and variant readings (`Token.alt`), both
  surviving the JSON and EpiDoc round-trips. EpiDoc export is schema-valid and CI-validated.
- Real Greek works on demand (`greek.load_work`): a fetch-to-cache TEI reader for Perseus
  canonical-greekLit and First1KGreek, with citation addressing.
- Geographic analysis (`aegean.geo`, the `[geo]` extra): corpus → GeoDataFrame from a
  bundled, Pleiades-aligned gazetteer.
- Corpus statistics (`aegean.analysis.stats`): Gries' DP dispersion, Dunning log-likelihood
  keyness with log-ratio, and bootstrap confidence intervals (pure stdlib).
- Visualization (`aegean.viz`, the `[viz]` extra) and `aegean plot`.
- Cross-script phonetic comparison (`aegean.analysis.compare`).
- The `aegean` command line (the `[cli]` extra): the toolkit without writing Python, with
  `--json` everywhere and stdin piping.
- Grounded AI layer (`aegean.ai`): structured grounding with a provenance trace, JSON-mode
  extraction, and a groundedness eval harness.
- Iambic trimeter scansion (`greek.scan_trimeter`) with resolution, plus a curated synizesis
  lexicon.
- More Greek core: lenient normalization, a syllabification exception lexicon, and a PROIEL
  out-of-AGDT evaluator (`greek.evaluate_on_proiel`).
- Linear B sample (18 tablets) and Greek-bridge lexicon (150 entries); Cypriot lexicon (17).
- Opt-in analysis cache (`aegean.cache`) and streaming corpus views.
- Lossless JSON round-trip, compound `query()`, CSV/Parquet export, citation automation,
  and a data-versioning manifest (`data.versions()`).
- Wider public API and a hosted API reference.

### Changed
- Core has zero hard third-party dependencies; pandas is the `[data]` extra.
  `scripts/check_footprint.py` enforces import-clean/import-fast/code+JSON-only in CI.
- `greek.evaluate` renamed `greek.evaluate_parser` (the one breaking rename, before the API
  freeze).

### Fixed
- Infinite recursion with `use_tagger()` + `use_lemmatizer()` both active on an
  out-of-treebank form.
- The AI `summarize` capability now labels its result `kind="summarize"`.

## 0.7.0 (2026-06-10)

### Added
- EpiDoc (TEI) export (`aegean.io.to_epidoc`, `write_epidoc`): the inverse of the reader, so
  a written corpus reloads through `parse_epidoc`. Uses the stdlib XML writer.
- CSV / Parquet export (`aegean.io.to_csv`, `to_parquet`): CSV needs `[data]`, Parquet needs
  `[parquet]`.
- `aegean.io` exposed as a top-level subpackage.

## 0.6.0 (2026-06-10)

### Added
- Lossless JSON round-trip on `Corpus` (`to_json` / `from_json` / `from_dict`).
- `Corpus.query(filters, output=...)`: the compound-query engine as a first-class method,
  returning `QueryResults`.

## 0.5.0 (2026-06-10)

### Added
- Out-of-AGDT evaluation (`greek.evaluate_on_proiel`): scores the lemmatizer/tagger against
  PROIEL (Greek NT + Herodotus), a source none of pyaegean's models train on. Fetched for
  evaluation only (CC BY-NC-SA 3.0).
- Cypro-Minoan (`aegean.scripts.cyprominoan`): a 99-sign inventory from the Unicode Character
  Database, sign inventory and tokenization only (undeciphered; no transliteration or
  bridge).

## 0.4.0 (2026-06-10)

### Added
- Linear B script (`aegean.scripts.linearb`): a 211-sign inventory and phonetic map,
  `word_to_phonetic` transliteration, and `Corpus.load("linearb")`.
- Linear B → Greek bridge (`greek_reading`, `gloss`): a curated Mycenaean→Greek lexicon
  (`PO-ME → ποιμήν`).
- Linear B accounting: the engine recognises `to-so`/`to-sa` totals (markers are per-script).
- Bring-your-own Linear B corpus: a DAMOS-style EpiDoc reader (the `[epidoc]` extra) via
  `PYAEGEAN_LINEARB_CORPUS`. No Linear B corpus is bundled (DAMOS is CC BY-NC-SA).
- Cypriot syllabary (`aegean.scripts.cypriot`): a 55-sign inventory, transliteration, a
  curated Cypriot→Greek bridge (`PA-SI-LE-U-SE → βασιλεύς`), and a sample corpus.

### Changed
- Linear B and Cypriot sign data bundled from the Unicode Character Database (Unicode-3.0
  license; attribution in NOTICE).

## 0.3.0 (2026-06-10)

### Added
- Generalizing POS tagger (opt-in `greek.use_tagger()`): an averaged-perceptron sequence
  tagger (pure Python) trained on the AGDT, predicting POS for unseen forms. 84.4% overall /
  83.6% on unseen forms (90/10 AGDT split). Built on first use, cached.
- Generalizing lemmatizer (opt-in `greek.use_lemmatizer()`): a Chrupała edit-tree model with
  an averaged-perceptron reranker (pure Python). 84.5% overall / 40.3% on unseen forms.
- Neural lemmatizer backend (opt-in `[neural]`, `greek.use_neural_lemmatizer()`): a
  fine-tuned GreTa seq2seq exported to ONNX, 76.3% on unseen forms, ~92% overall as a hybrid
  with a bundled gold lookup. Torch-free numpy decode over int8 ONNX. Model (~232 MB,
  CC BY-SA) fetched to cache.
- Leakage-free held-out evaluation (`aegean.greek.heldout`): splits the AGDT by sentence and
  scores on the unseen subset.

### Changed
- `pos_tag`/`pos_tags` and `lemmatize` consult the trained backends (when active) for forms
  the lexicon and treebank lookup don't cover.
- Core has zero hard third-party dependencies: pandas moved to `[data]`, scipy dropped (the
  two collocation statistics are now pure stdlib). *Breaking only if you called
  `to_dataframe()` without `[data]`.*
- Footprint policy replaces the wheel-size guard.

## 0.2.0 (2026-06-08)

### Added
- LSJ glossing (opt-in `greek.use_lsj()`): fetches the Perseus LSJ lexicon (CC BY-SA 4.0,
  ~270 MB) and builds a derived index; `gloss(word)` / `lookup(word)`. Composes with the
  lemmatizer (`ἀνδρός` → `ἀνήρ`).
- Dependency parser (opt-in baseline, `greek.use_parser()`): an arc-eager
  averaged-perceptron parser (pure Python); `parse()` returns a `DepTree`, `evaluate()`
  reports held-out UAS/LAS (~0.67 / 0.57 projective). Arc-eager builds only projective trees.
- A revamped end-to-end tutorial notebook.

### Changed
- Documentation refreshed across the README and wiki for the 0.2.0 Greek NLP track.

## 0.1.0 (2026-06-08)

First public release (alpha). A specialist toolkit for Ancient Greek and the Aegean syllabic
scripts; analysis of the undeciphered Linear A material is always labeled exploratory.

### Added
- Core (`aegean.core`): a script-agnostic model (`Corpus`, `Document`, `Token`, `Sign`,
  `SignInventory`, `Numeral`, a `Script` plugin registry, and `Provenance`).
- Linear A (`aegean.scripts.lineara`): a bundled 1,721-inscription corpus, 84-sign
  inventory, sign→sound map, and transliteration.
- Analysis (`aegean.analysis`): accounting reconciliation, wildcard sign search, phonetic
  distance + alignment, morphology clustering, collocation statistics, a query engine, and
  tablet-structure classification.
- Greek NLP (`aegean.greek`): normalization, tokenization, syllabification, accent and
  prosody, dactylic scansion, reconstructed IPA, POS tagging, a rule-based morphological
  analyzer, a baseline lemmatizer, and an opt-in Perseus AGDT treebank backend.
- AI layer (`aegean.ai`, `aegean.translate`): a provider-agnostic LLM client (Anthropic,
  OpenAI, Grok, Gemini), response caching, corpus grounding, and hybrid translation. Every
  generative result is a provenanced, exploratory-labeled `ExploratoryResult`.
- Data (`aegean.data`): bundled JSON corpora plus a `fetch()` download-to-cache layer
  (sha256-verified) for large assets.

### Notes
- Requires Python ≥ 3.10. `numpy`/`pandas`/`scipy` and provider SDKs are imported lazily.
- Licensing: code Apache-2.0; Linear A corpus JSON via GORILA/mwenge; Linear A imagery not
  redistributed; Perseus AGDT is CC BY-SA 3.0 (fetched, not bundled). See `NOTICE`.
