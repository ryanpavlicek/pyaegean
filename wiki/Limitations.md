# Limitations

pyaegean records prediction provenance and review flags, but an unflagged
prediction can still be wrong. This page documents what the toolkit cannot do,
what remains open on the [roadmap](Home#roadmap), and which constraints are
deliberate trade-offs.

Report missing or outdated entries via [For Specialists](For-Specialists).
Limits fall into three distinct categories, followed by accuracy boundaries and
architectural trade-offs:

1. **Limits of the evidence:** undeciphered scripts, fragmentary tablets, and
   divergent treebank conventions.
2. **Limits of licensing:** datasets that cannot be bundled in an Apache-2.0
   wheel and must be fetched on demand under upstream licenses.
3. **Engineering scope:** capabilities still incomplete or scoped to opt-in
   tiers.

Related pages: [Greek NLP](Greek-NLP) · [Meters](Meters) · [Linear A](Linear-A) ·
[Analysis](Analysis) · [CLI](CLI) · [Data & Provenance](Data-and-Provenance).

---

## Summary of limits

| Area | Limit | Section |
| --- | --- | --- |
| Linear A / Cypro-Minoan | Undeciphered; analytical and AI outputs are exploratory hypotheses, never translations | [Evidence](#limits-of-the-evidence-not-fixable-by-code) |
| Linear A accounting | Only 37 of 1,721 bundled tablets carry a checkable total | [Evidence](#limits-of-the-evidence-not-fixable-by-code) |
| Full Linear B corpus | NonCommercial (CC BY-NC-SA 4.0); fetched on demand (`load("damos")`), not bundled | [Licensing](#limits-of-licensing-fixable-only-by-permission) |
| SigLA / UD / PROIEL | NonCommercial; fetched for research or evaluation only | [Licensing](#limits-of-licensing-fixable-only-by-permission) |
| Offline rule morphology | Misses irregular, third-declension, and contract paradigms | [Engineering](#engineering-status-and-remaining-limits) |
| Neural model downloads | `grc-joint-v4` (~179 MB), `grc-embed-v1` (~115 MB), and `grc-restore-v1` (~134 MB) quantized downloads (`[neural]` extra) | [Engineering](#engineering-status-and-remaining-limits) |
| Out-of-domain Greek NLP | Accuracy drops on held-out genres and treebanks | [Accuracy](#measured-accuracy-boundaries) |
| Zero-dependency baselines | Fast offline floors; accuracy claims rest on the neural pipeline | [Accuracy](#measured-accuracy-boundaries) |
| AI layer | Exploratory hypotheses only, never attested readings | [Trade-offs](#documented-trade-offs-not-on-the-roadmap) |

---

## Limits of the evidence (not fixable by code)

These constraints come from the ancient material and external annotation
schemes.

- **Linear A and Cypro-Minoan are undeciphered.** Linear A phonetic
  transcription applies Linear B sound values strictly as a working convention:
  **50 of the 342** bundled signs carry an empirical sound value (from the 81
  signs shared with Linear B), each tagged with a `confidence`. Cypro-Minoan has
  **99 catalogued signs** and **0** settled sound values, so pyaegean provides
  no transliteration or lexicon for it. All analytical and AI outputs over these
  scripts are marked exploratory.

  ```python
  import aegean

  inv = aegean.get_script("lineara").sign_inventory
  read = [s for s in inv if s.phonetic]
  print(len(list(inv)), len(read))     # 342 50
  ```

  ```bash
  aegean sign lineara KU --json
  # {"label": "KU", "glyph": "𐙂", "phonetic": "ku", ...}
  aegean sign cyprominoan CM001 --json
  # {"label": "CM001", "glyph": "𒾐", "phonetic": "", ...}
  ```

- **Linear A tablets are fragmentary.** Only **37 of 1,721** bundled
  inscriptions contain a checkable accounting total (`KU-RO`/`KU-RA`/`TO-SO`),
  and only **7** are both intact and numerically balancing
  (`accounting.checkable_accounts(corpus)`). Most tablets are too damaged to
  check totals.

  ```python
  import aegean
  from aegean.analysis import accounting

  la = aegean.load("lineara")
  with_total = [d for d in la if accounting.balance_check(d)]
  print(len(with_total))                        # 37
  print(len(accounting.checkable_accounts(la))) # 7  (intact and balancing)
  ```

- **Damage is preserved on tokens.** Where upstream editions mark erased or
  bracketed signs, pyaegean retains them via `ReadingStatus`: **552** tokens in
  the bundled Linear A corpus load as `LOST` (326 documents) and **120** as
  `UNCLEAR` (91 documents), touching **366 documents** in total.

  ```python
  import aegean
  from aegean import ReadingStatus

  la = aegean.load("lineara")
  lost = sum(t.status is ReadingStatus.LOST for d in la for t in d.tokens)
  unclear = sum(t.status is ReadingStatus.UNCLEAR for d in la for t in d.tokens)
  print(lost, unclear)                          # 552 120
  ```

- **Linear A metrology and section boundaries remain contested.**
  `balance_check` identifies line-item sections heuristically and applies a
  default 10% tolerance because Aegean fractional values are not fully settled.
  A flagged discrepancy warrants manual inspection rather than a firm verdict.

- **Treebank conventions diverge.** On out-of-domain UD PROIEL, UFeats and LAS
  scores reflect annotation differences alongside model errors: PROIEL annotates
  morphological features absent from Perseus, and Perseus's 9-character XPOS
  tagset does not exist in PROIEL. See [Benchmarks](Benchmarks) for the
  convention decomposition.

- **Held-out verse evidence is small.** The shipped verse test contains 36
  sentences and 735 tokens from Euripides' *Bacchae* 1–169, producing wide
  confidence intervals specific to that passage. UD-Perseus dev and test folds
  contain prose only. A subsequent source audit identified a 20-token passage
  from Euripides' *Suppliants* and two full plays undergoing editorial review
  (Sophocles' *Philoctetes* and Euripides' *Iphigenia in Tauris*), while 14
  other native treebanks overlap works seen in training. A broader verse
  benchmark requires adjudicated held-out plays or a training split that
  withholds whole dramas. Held-out epic gold remains open. See
  [Benchmarks](Benchmarks) and
  [source audit records](https://github.com/ryanpavlicek/pyaegean/tree/main/training/sources/greek-development-v1).

Summary of the four Aegean syllabic scripts:

| Script | `aegean.load(...)` id | Signs | Signs with a sound value | Lexicon | Status |
| --- | --- | --- | --- | --- | --- |
| Linear A | `lineara` | 342 | 50 (working convention) | — | Undeciphered |
| Linear B | `linearb` | 211 | 74 syllabograms (full grid) | 149 entries | Deciphered |
| Cypriot syllabary | `cypriot` | 55 | 55 (full grid) | 52 entries | Deciphered |
| Cypro-Minoan | `cyprominoan` | 99 | 0 | — | Undeciphered |

---

## Limits of licensing (fixable only by permission)

pyaegean's Python wheel is Apache-2.0. NonCommercial, ShareAlike, and
all-rights-reserved corpora are never bundled in the wheel; they are fetched on
demand into the local cache with SHA-256 verification, and upstream license
obligations pass through to the user.

- **Full Linear B corpus (DAMOS).** DAMOS (University of Oslo) is licensed
  **CC BY-NC-SA 4.0**. `aegean.load("damos")` fetches 5,932 tablets (Knossos,
  Pylos, Thebes, and other sites, with scribal hands, find contexts, and
  chronology) to the cache on demand. The bundled offline `linearb` dataset
  remains an 18-tablet sample.

  ```python
  import aegean

  lb = aegean.load("linearb")          # bundled 18-tablet sample, offline
  print(len(lb))                       # 18
  damos = aegean.load("damos")         # fetched on first use, 5,932 tablets
  ```

- **SigLA (Linear A palaeography).** Salgarella & Castellan's SigLA v4 dataset
  (**CC BY-NC-SA 4.0**) fetches via `aegean.load("sigla")` (802 documents,
  1,895 words grouped into `WORD` tokens, commodity ideograms as `LOGOGRAM`
  tokens, typology, dimensions, and periods). As a palaeographic sign database,
  SigLA omits cardinal-numeral accounting quantities (use bundled GORILA for
  accounting), and its word division and complex-sign notation differ from
  GORILA. Sign drawings remain hosted at `sigla.phis.me` and are not
  redistributed.

- **Evaluation treebanks (UD and PROIEL).** Both are **CC BY-NC-SA** and are
  fetched strictly for evaluation, never for model training. Models train only
  on open-licensed (Public Domain, CC0, CC BY, and CC BY-SA) treebanks, Greek
  corpora, and lexica, never on CC BY-NC-SA evaluation sets.

- **Linear A facsimile imagery.** Facsimile plates are © École Française
  d'Athènes and other rightsholders. They are referenced and available through
  an opt-in academic mirror (~116 MB), never bundled.

- **Un-hosted classical Greek lexica.** Hesychius, Photius' *Lexicon*, the
  *Etymologicum Magnum*, and Sophocles' *Greek Lexicon of the Roman and
  Byzantine Periods* have public-domain print editions, but existing clean
  digital texts derive from copyrighted modern critical editions (such as
  Latte's Hesychius) or the licensed TLG CD-ROM and cannot be re-hosted. Clean
  open digitization requires polytonic Greek HTR/OCR directly from public-domain
  scans, with Sophocles' single-column edition the clearest first candidate.
  Until such texts exist, these works remain deep-links alongside the Suda On
  Line; see [Greek NLP](Greek-NLP#more-dictionaries-the-lexicon-registry).

Fetched assets and why they stay outside the wheel:

| `load` id / asset | Contents | License | Reason not bundled |
| --- | --- | --- | --- |
| `damos` | Full Linear B (5,932 tablets) | CC BY-NC-SA 4.0 | NonCommercial |
| `sigla` | SigLA Linear A palaeography (802 docs) | CC BY-NC-SA 4.0 | NonCommercial |
| `isicily` / `iospe` / `edh` / `aphrodisias` | Greek inscriptions (2,855 / 1,194 / 1,286 / 1,471 docs) | CC BY 4.0 / CC BY 4.0 / CC BY-SA 4.0 / CC BY 2.5 | Size |
| `iip` / `igcyr` / `crete` | Greek inscriptions (2,113 / 997 / 600 docs) | CC BY-NC 4.0 / CC BY-NC-SA 4.0 / CC BY-NC-SA 4.0 | NonCommercial |
| `homer-scholia` | Homer Multitext Venetus A *Iliad* and *Scholia* (54 docs) | CC BY-NC 4.0 | NonCommercial |
| `ddbdp` | Documentary papyri (57,331 docs, SQLite + FTS) | CC BY 3.0 | Size (~219 MB download) |
| `nt` | Greek NT (Nestle 1904, 137,779 tokens) | CC0 / Public Domain | Size (John 1 and Philemon bundled offline) |
| `lxx` | Septuagint (56 books, 592,436 tokens) | CC BY-SA 4.0 | Size (Genesis 1 and LXX Psalm 22 sample bundled offline) |
| `patrologia` | *Patrologia Graeca* (33 CGPG volumes, 6.79M words, OCR) | CC BY 4.0 | Size (~23.5 MB download) |
| 8 Greek library collections (`chrysostom`, `classical-greek`, …) | 3,844 open Greek works across 1,414 authors (64.35M tokens) | PD / CC BY 4.0 / CC BY-SA 4.0 | Size (bundled offline index only) |
| Pre-parsed syntactic databases (`nt-syntax-db`, `lxx-syntax-db`, `classical-core-syntax-db`, `apostolic-fathers-syntax-db`, `patristic-core-syntax-db`, `hellenistic-imperial-syntax-db`) | 5.10M pre-parsed tokens across NT, LXX, Classical, Apostolic Fathers, Patristic, and Hellenistic/Imperial canons | CC0 / CC BY-SA 4.0 | Size (~27–224 MB downloads) |
| 8 hosted Greek lexica (`lsj-index`, `middle-liddell-index`, `cunliffe-index`, `autenrieth-index`, `abbott-smith-index`, `thayer-index`, `betant-index`, `mather-index`) | Full dictionary indices (Dodson bundled offline) | PD / CC BY-SA 4.0 | Size |
| UD / PROIEL folds | Evaluation treebanks | CC BY-NC-SA | NonCommercial; evaluation only |
| Neural model (`grc-joint-v4`) | Joint multi-schema tagger, parser, lemmatizer | CC BY-SA 4.0 | Size (~179 MB); `[neural]` extra |
| Dense semantic encoder (`grc-embed` / `grc-embed-v1`) | Cross-lingual and intertextual Greek embedding model | CC BY-SA 4.0 | Size (~115 MB); `[neural]` extra |
| Exploratory lacuna restorer (`grc-restore` / `grc-restore-v1`) | Exact-length epigraphic & papyrological lacuna restorer | CC BY-SA 4.0 | Size (~134 MB); `[neural]` extra; all outputs `exploratory=True` |
| Local Ancient Greek translator (`pyaegean-grc-gemma4-12b`) | Parse-grounded Ancient Greek-to-English GGUF translator (`Q4_K_M` to `Q8_0`) | Apache-2.0 | Size (6.90 to 11.83 GiB GGUF via Hugging Face); requires Ollama / LM Studio / `llama-server` or `[local-mt]`; all outputs `exploratory=True` |
| Facsimile mirror | Linear A photos and drawings | © rightsholders | Redistribution restricted |

Local bring-your-own editions are also supported: point
`PYAEGEAN_LINEARB_CORPUS` at a local edition (for example LiBER, which is
all-rights-reserved). See [Data & Provenance](Data-and-Provenance) for cache
layout and verification commands.

---

## Engineering status and remaining limits

Open work is tracked on the [roadmap](Home#roadmap).

| Current scope / limit | Status |
| --- | --- |
| Bundled Linear A is a normalized transcription whose full Leiden apparatus was dropped upstream. Surviving erased marks load as `LOST` and bracketed readings as `UNCLEAR`; SigLA (`aegean.load("sigla")`) adds 802 palaeographic documents with typology, dimensions, periods, word division, and ideograms. | SigLA integration complete. Remaining limit: SigLA omits cardinal-numeral values; use bundled GORILA for accounting. |
| Bundled Linear B has 18 sample tablets and 149 source-attested Greek bridge entries (curated core plus Wiktionary equations). Many Mycenaean forms lack a clear alphabetic Greek descendant. | Full 5,932-tablet corpus available via `aegean.load("damos")`; bridge entries expand via verified contributions. |
| Bundled Cypriot lexicon has 52 source-cited entries (Idalion, Kurion, and Marion; Eteocypriot Amathus stays at 0/193 false positives). | Expands via verified contributions from published ICS/IG XV 1 readings. |
| Scansion covers dactylic hexameter, elegiac pentameter, iambic trimeter (with resolution), and aeolic lyric (glyconic, pherecratean, sapphic, alcaic). Synizesis fires only on words in a curated lexicon; unlisted lines decline instead of guessing. | Remaining limit: non-aeolic lyric (dactylo-epitrite, free astrophic). See [Meters](Meters). |
| Offline rule morphology misses irregular, third-declension, and contract paradigms and does not restore accents on reconstructed lemmas. | Covered by treebank and neural tiers; opt-in UniMorph paradigms (`greek.use_paradigms()`, CC BY-SA) cover irregular and third-declension nominals (NT lemma 66.98% → 71.21%, leaving ambiguous and capitalized forms unguessed); offline verbs remain rule-based. |
| 128 of 144 gazetteer find-sites carry Pleiades IDs; the remaining 16 are mostly minor findspots, peak sanctuaries, or modern place-names absent from Pleiades. | Coordinates checked weekly by `scripts/check_gazetteer.py`; unaligned sites listed in `docs/pleiades-candidates.md`. |
| Syllabification exceptions list dictionary headwords; inflected compounds fall back to phonotactic rules. | One-line, test-enforced additions via [CONTRIBUTING](https://github.com/ryanpavlicek/pyaegean/blob/main/CONTRIBUTING.md). |
| Dense semantic search and intertextual parallels (`grc-embed-v1`) require `[neural]`, a ~115 MB download, and `float16` vector sidecars under `PYAEGEAN_CACHE/embed/`. Pure dense retrieval trails diacritic-folded lexical search on verbatim Greek quotations and rare n-grams. | Use `mode="hybrid"` (Reciprocal Rank Fusion with FTS5) for Greek-to-Greek search; see [Benchmarks](Benchmarks#dense-semantic-and-intertextual-retrieval-grc-embed-v1). |
| Syntactic search, grammatical construction recognition (`recognize_constructions`), SVG diagrams, and valency-frame sense narrowing (`narrow_lexicon_senses`) operate over parsed tokens rather than raw unparsed text. | Six pre-parsed SQLite syntax databases (`nt-syntax-db`, `lxx-syntax-db`, `classical-core-syntax-db`, `apostolic-fathers-syntax-db`, `patristic-core-syntax-db`, `hellenistic-imperial-syntax-db`; 5.10M tokens) are available on demand via `aegean library install syntax`; for other texts activate `use_neural_pipeline()` or load a parsed CoNLL-U / SQLite corpus. `narrow_lexicon_senses()` is a reading aid rather than automated word-sense disambiguation and leaves full entries intact. |
| Cross-sentence pro-drop subject recovery and pronoun anaphora tracking (`greek.track_discourse`) are heuristic analyses over parsed text. | Always tagged `exploratory=True`; treat links and entity chains as hypotheses rather than verified philological ground truth. |
| Epigraphic and papyrological lacuna restoration (`grc-restore-v1`) requires `[neural]`, a ~134 MB download, and an exact target character length (1 to 20 NFC characters); damaged contexts with ambiguous or unknown span lengths require trying multiple lengths. | Always tagged `exploratory=True`; every proposal is a ranked philological hypothesis requiring specialist verification against parallels, letter traces, and stoichedon spacing. See [Benchmarks](Benchmarks#exploratory-epigraphic-and-papyrological-lacuna-restoration-grc-restore-v1). |
| Local Ancient Greek translation (`pyaegean-grc-gemma4-12b`) requires a 6.90 to 11.83 GiB GGUF download (`aegean ai local-setup --download`) and a local runner (Ollama, LM Studio, `llama-server`, or optional `pyaegean[local-mt]`). Quality varies across registers and degrades on damaged, elliptical, or specialized technical passages. | Always tagged `exploratory=True`; drafts aid reading and comparison alongside primary editions and lexica. See [Benchmarks](Benchmarks#exploratory-local-ancient-greek-translation-pyaegean-grc-gemma4-12b). |

Offline catalog helpers list curated literary works, categorized collections,
and biblical books without network access:

```python
from aegean import greek
from aegean.greek import bible

print(len(greek.popular_works()))   # 25  (Homer, tragedians, Plato, …)
print(len(greek.collections()))     # 8   (3,844 categorized Greek works)
print(len(bible.nt_books()))        # 27
print(len(bible.lxx_books()))       # 56
```

```bash
aegean greek works        # curated literary catalog with CTS IDs
aegean greek collections  # 8 categorized Greek library collections (3,844 works)
aegean bible books nt     # the 27 NT books bible.load_nt accepts
aegean bible books lxx    # the 56 Septuagint books bible.load_lxx accepts
```

---

## Measured accuracy boundaries

### Zero-dependency baselines

Pure-Python defaults run offline with zero third-party packages and provide
baseline floors. Enable `greek.use_neural_pipeline()` (`[neural]` extra) for
higher accuracy.

| Zero-dependency baseline | Approximate performance | Typical use |
| --- | --- | --- |
| Rule POS tagger | High precision on closed classes only | Fast offline pass |
| Rule-based lemmatizer | ~67% on the full NT (closed-class table with grave-accent folding plus regular 2nd-declension and verb rules; opt-in `use_paradigms()` lifts this to 71.21%) | Zero-dependency default |
| Edit-tree lemmatizer | ~40% on unseen forms | Offline fallback |
| Arc-eager parser | ~0.63 UAS (projective) | Offline structural sketch |

### Out-of-domain drop

Like any statistical parser, the neural pipeline scores highest on Classical
literary prose near its training distribution and drops on held-out domains
such as UD PROIEL (which never enters training). Both folds are always reported
together:

| Metric | UD Perseus (in family) | UD PROIEL (`schema="koine_proiel"`, OOD) | UD PROIEL (default `agdt_perseus`, OOD) |
| --- | --- | --- | --- |
| Lemma | 95.02 | 91.15 | 91.21 |
| UPOS | 97.36 | 87.94 | 87.36 |
| UFeats | 96.55 | 88.10 | 59.40 (convention-capped) |
| UAS | 90.89 | 82.66 | 82.66 |
| LAS | 86.47 | 74.37 | 63.64 (scheme-capped) |

Under `agdt_perseus`, PROIEL UFeats and LAS reflect scheme differences between
the Perseus and PROIEL UD conversions in addition to domain shift; passing
`schema="koine_proiel"` on the same `grc-joint-v4` checkpoint closes most of
that convention gap with zero PROIEL training data. Full tables, bootstrap CIs,
and documentary/verse/Byzantine rows appear on [Benchmarks](Benchmarks). Tier
activation is documented on [Greek NLP](Greek-NLP).

*(Note: the earlier `grc-joint-v3` converter artifact that mapped bare leaf
apposition `APOS` to `cc` is resolved in `grc-joint-v4`, which trains directly
on the corrected `APOS` → `appos` conversion.)*

---

## Documented trade-offs (not on the roadmap)

These choices are intentional architectural boundaries:

- **Zero-dependency core.** `import aegean` requires only the Python standard
  library. Heavy packages install behind opt-in extras, and large models or
  corpora fetch to cache rather than shipping in the wheel:

  | Extra | Dependencies | Enables |
  | --- | --- | --- |
  | `cli` | `typer`, `rich`, `prompt_toolkit` | `aegean` CLI and REPL |
  | `neural` | `onnxruntime`, `tokenizers`, `numpy` | Joint neural Greek pipeline (`grc-joint-v4`), dense semantic encoder (`grc-embed-v1`), exploratory lacuna restorer (`grc-restore-v1`), and neural lemmatizer (torch-free) |
  | `data` | `pandas` | DataFrame interop |
  | `parquet` | `pyarrow` | Parquet export |
  | `epidoc` | `lxml` | DAMOS-style Linear B EpiDoc import and schema validation (generic token-carrier EpiDoc I/O is stdlib-only) |
  | `geo` | `geopandas`, `shapely` | GeoJSON and GeoDataFrames |
  | `viz` | `matplotlib` | `aegean plot` / `aegean.viz` figures |
  | `viz-interactive` | `plotly` | Interactive findspot, timeline, and sign-network plots |
  | `mcp` | `mcp` | Model Context Protocol server |
  | `tui` | `textual` | `aegean tui` terminal interface |
  | `anthropic` / `openai` / `gemini` / `grok` / `openrouter` | Provider SDK | Single hosted AI provider |
  | `local` | *(none; stdlib HTTP)* | Local OpenAI-compatible server (Ollama, LM Studio, `llama-server`, vLLM) |
  | `local-mt` | `llama-cpp-python` | Optional in-process GGUF backend for `aegean.translate.translate_local()` |
  | `ai` | All hosted provider SDKs | All hosted AI providers |
  | `spacy` / `stanza` / `cltk` / `interop` | Target framework(s) | Loss-aware document adapters (Stanza pulls PyTorch; CLTK requires Python 3.13+) |
  | `all` | `ai,epidoc,geo,data,cli,viz,mcp,tui,neural` | Combined runtime stack (excludes `parquet`, `viz-interactive`, `local-mt`, and framework adapters) |

- **Lossy vs. lossless serialization.** `to_dict()` emits a compact summary for
  quick inspection. Use `Corpus.to_json()` and `Corpus.from_json()` whenever
  full round-tripping of statuses, typed form state, and annotations matters.

- **Mapping-grade gazetteer.** Coordinates are ~1 km site centroids for
  distribution maps, not archaeological survey points. One entry, Margiana
  (Turkmenistan), is preserved because it appears in upstream metadata, flagged
  with `SiteCoord.contested`, and excluded from uncontested distribution maps.

- **Exploratory AI policy.** Every generative output carries an exploratory
  label and provenance trace. Grounding may contain source annotations,
  provisional predictions, human review decisions, or nothing on low-level
  calls; outputs are never elevated to attested readings regardless of model
  confidence. Hosted providers require API keys; `local` runs against a local
  server (Ollama, LM Studio, llama.cpp, vLLM) without network egress.

- **In-memory corpora and streaming boundaries.** Most corpora fit comfortably
  in memory (DAMOS is 5,932 documents). The exception is DDbDP (57,331 papyri),
  which ships as SQLite: query it with `aegean db search ddbdp` or stream it
  document-by-document with `aegean.db.stream(ddbdp_db())` instead of calling
  `aegean.load("ddbdp")`. For large workflows, `Corpus.iter_documents` /
  `iter_tokens` / `iter_words` stream tokens, `greek.iter_analyze_sentences`
  streams pre-tokenized sentences through the neural pipeline, and
  `aegean.db.annotate_sqlite_job` (`aegean db annotate`) writes durable,
  resumable document-by-document SQLite annotations (design note:
  [docs/large-corpora.md](https://github.com/ryanpavlicek/pyaegean/blob/main/docs/large-corpora.md)).
  Raw-text pipelines, in-memory corpus annotation, and CoNLL-U serialization
  collect full results in memory. `SentenceAnalysis.receipt` (schema 4) records
  model identity, runtime variant, opt-in post-processing (documentary
  reconciliation/rescue or weighted OOV lemma reranker), and calibration hashes.

- **Browser and no-Python options.** Core functionality runs client-side in
  Pyodide at [the web demo](https://pyaegean.xyz/demo/). Locally,
  [`aegean browse`](Greek-Browser) (`aegean.browser`) serves a zero-dependency
  scholarly workspace for Greek texts (interlinear glosses, parallel editions,
  SVG syntax diagrams, Smyth/BDF constructions, semantic/hybrid search,
  intertextual parallels, exploratory lacuna restoration, universal predictive
  autocomplete, inline proofing, lexica, commentaries, Library Explorer, and
  One-Stop Staged Setup), and the [CLI](CLI) (including `aegean setup`) and
  [TUI](TUI) cover terminal workflows without writing Python. (An optional
  companion viewer for the Aegean syllabic scripts is also available via
  `aegean workbench`.)

---

Found an undocumented or outdated limit? Report it via
[For Specialists](For-Specialists).
