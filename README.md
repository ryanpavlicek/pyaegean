# pyaegean

**A Python toolkit for Ancient Greek and the Aegean syllabic scripts**: alphabetic
Greek alongside Linear A, Linear B, the Cypriot syllabary, and Cypro-Minoan, in one
small, zero-dependency-core library.

[![PyPI](https://img.shields.io/pypi/v/pyaegean.svg)](https://pypi.org/project/pyaegean/)
[![Python](https://img.shields.io/pypi/pyversions/pyaegean.svg)](https://pypi.org/project/pyaegean/)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache_2.0-blue.svg)](https://github.com/ryanpavlicek/pyaegean/blob/main/LICENSE)
[![CI](https://github.com/ryanpavlicek/pyaegean/actions/workflows/ci.yml/badge.svg)](https://github.com/ryanpavlicek/pyaegean/actions/workflows/ci.yml)

> **Latest PyPI release: v0.87.0 (beta).** The API may still shift before 1.0.
> The bundled Linear A corpus is a normalized transcription without full epigraphic
> apparatus; for edition-grade readings consult GORILA or SigLA.

---

## What pyaegean does

pyaegean gives classicists, linguists, philologists, and students one clean, citable
workspace for **Ancient Greek** (from Homer through Classical, Biblical/Koine,
Patristic, documentary papyri/inscriptions, and Byzantine Greek) and all four
**Aegean Bronze Age and Iron Age syllabaries**: Linear B and Cypriot (deciphered
Greek scripts), plus Linear A and Cypro-Minoan (still undeciphered).

- **Best published accuracy in the world on UD Ancient Greek (Perseus):** the
  opt-in `grc-joint-v4` neural pipeline (`[neural]`, ~179 MB ONNX, no PyTorch)
  leads every category on the standard UD Ancient Greek (Perseus) test fold:
  **97.4 UPOS, 94.4 XPOS, 96.5 UFeats, 95.0 lemma (95.4 with OOV reranking),
  90.9 UAS, and 86.5 LAS**
  ([benchmarks and protocol](https://github.com/ryanpavlicek/pyaegean/blob/main/docs/benchmarks.md)).
- **Lightweight core:** `pip install pyaegean` pulls in zero heavy third-party
  packages and runs offline with five bundled corpora.
- **Large open library on demand:** 61 SHA-256-pinned hosted datasets (over
  64 million tokens of open-licensed Greek literature, Biblical editions, parallel
  English translations, papyri, inscriptions, 6 pre-parsed syntactic databases
  covering 5.10M tokens, lexica, and neural models) fetch to a permanent local
  cache only when you ask for them.
- **Clear provenance:** source-edition text stays separate from probabilistic or
  AI-generated outputs, which always carry an `exploratory` flag and their model
  or provider metadata.

## Quick start

```bash
pip install pyaegean
```

```python
from aegean import greek
from aegean.scripts.linearb.lexicon import greek_reading

# Tokenize, POS-tag, and lemmatize Ancient Greek offline
[(r.text, r.upos, r.lemma) for r in greek.pipeline("ἐν ἀρχῇ ἦν ὁ λόγος.")]
# [('ἐν', 'ADP', 'ἐν'), ('ἀρχῇ', 'NOUN', 'ἀρχή'), ('ἦν', 'VERB', 'εἰμί'), ...]

# Scan Homeric hexameter into quantities, feet, and caesura
sc = greek.scan_line("ἄνδρα μοι ἔννεπε, Μοῦσα, πολύτροπον, ὃς μάλα πολλὰ")
sc.pattern
# '—⏑⏑|—⏑⏑|—⏑⏑|—⏑⏑|—⏑⏑|—×'

# Syllabify, classify accents, and reconstruct Attic or Koine IPA
greek.syllabify("ἄνθρωπος"), greek.to_ipa("ἄνθρωπος", "attic")
# (['ἄν', 'θρω', 'πος'], 'antʰrɔːpos')

# Bridge deciphered Aegean syllabaries to Greek (Linear B and Cypriot)
greek_reading("po-me")
# ('ποιμήν', 'shepherd')
```

The `greek.pipeline()` call above runs the fast rule-based baseline, which is
approximate and can mistag common words. For accurate tagging and parsing, install
`[neural]` and enable `grc-joint-v4`. Corpora loaded from the library keep the
annotations from their source editions.

**Prefer to try it without writing local Python first?**

- **Web demo (no install):** run the 12-card Pyodide showcase in your browser at **[pyaegean.xyz/demo](https://pyaegean.xyz/demo/)**.
- **Notebooks:** [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/ryanpavlicek/pyaegean/blob/main/notebooks/getting-started.ipynb) or try the 5-minute offline quickstart in [`notebooks/quickstart-offline.ipynb`](https://github.com/ryanpavlicek/pyaegean/blob/main/notebooks/quickstart-offline.ipynb).
- **Local visual workspaces:** run `aegean browse "Iliad 1.1-5"` or `aegean browse "John 1:1-18"` (or `aegean.browser.serve("John 1:1-18")` with zero extras) to open the local Greek reader, lexicon inspector, syntax diagrams, and Library Explorer in your browser, or `aegean workbench` to launch the Linear A Research Workbench.
- **Linear A research:** open the Evidence Lab in Workbench 3.4.0, or run `python -m aegean.research --out study.json --database study.sqlite` for grouped sign predictions, accounting tests, and known-script controls. See the [research guide](docs/linear-a-research.md) for the optional solver and review imports.
- **Guided walkthroughs:** follow **[Getting Started](https://github.com/ryanpavlicek/pyaegean/wiki/Getting-Started)** (no programming background assumed), **[Tutorial](https://github.com/ryanpavlicek/pyaegean/wiki/Tutorial)**, or the **[CLI Cheatsheet](https://github.com/ryanpavlicek/pyaegean/wiki/CLI-Cheatsheet)**.

### Optional extras

| Install command | Adds |
|---|---|
| `pip install pyaegean` | Core library, 5 bundled corpora, stdlib local-server HTTP client (`[local]`), and local browser (`aegean.browser`) |
| `pip install "pyaegean[cli]"` | `aegean` command line, interactive shell, and `aegean quickstart` |
| `pip install "pyaegean[neural]"` | Local CPU/GPU ONNX models (`grc-joint-v4`, `grc-embed-v1`, `grc-restore-v1`, no PyTorch) |
| `pip install "pyaegean[ai]"` | Cloud AI SDKs (Anthropic, OpenAI, Grok, Gemini, OpenRouter); single-provider extras (`[anthropic]`, `[openai]`, `[grok]`, `[gemini]`, `[openrouter]`) are also available |
| `pip install "pyaegean[local-mt]"` | Optional in-process `llama-cpp-python` runner for `pyaegean-grc-gemma4-12b` GGUF files (separate from `[all]`) |
| `pip install "pyaegean[research]"` | Optional Google OR-Tools integer constraint solver (`ortools>=9.12,<10`) for `aegean.research` / `python -m aegean.research` (separate from `[all]`) |
| `pip install "pyaegean[data]"` | `pandas` DataFrame export (`to_dataframe`) |
| `pip install "pyaegean[epidoc]"` | `lxml`-accelerated EpiDoc TEI XML parsing |
| `pip install "pyaegean[mcp]"` | `aegean-mcp` Model Context Protocol server (30 tools) |
| `pip install "pyaegean[all]"` | Full runtime stack (`[ai,epidoc,data,cli,mcp,neural]`; excludes `[local-mt]` and `[research]`) |

## What's included

### Ancient Greek, Biblical, and Epigraphic library
- [**Ancient Greek Library**](docs/ancient-greek-library.md) provides on-demand Greek reading editions, named English translations and separately labeled AI drafts. Try `aegean.open("agl:grws.rhetorius_planets")` or `aegean.agl.search("Rhetorius")`. Pin the catalog for offline research.
- **Literary library:** offline catalog of 1,778 Perseus/First1KGreek works (`greek.catalog`), plus 8 open-licensed Greek collections spanning the 8th c. BCE to 1453 CE (3,844 works, 64.35M tokens, from Homer and Plato to John Chrysostom, Church Fathers, and Byzantine historians), searchable by English title, Greek title, or TLG ID (`"Iliad 1.1-5"`, `"Republic"`, `"tlg0012.tlg001"`).
- **Biblical & Patristic suite (`aegean.greek.bible` / `aegean bible`):** 9 Greek New Testament editions with word-level collation, 13 early 2nd–5th c. CE manuscripts, Extended Strong's (11,142 entries + root trees), the complete 56-book Septuagint (LXX), and 112 Greek patristic commentary series.
- **Inscriptions, papyri, lexica & translations:** on-demand epigraphic archives (I.Sicily, IIP, IOSPE, IGCyr/GVCyr, Aphrodisias, Crete, EDH), DDbDP documentary papyri (SQLite FTS), *Patrologia Graeca*, Apostolic Fathers, Pseudepigrapha, Byzantine vernacular texts, Homer Multitext *Iliad* & *Scholia*, 9 lexica (LSJ, Middle Liddell, Cunliffe, Autenrieth, Abbott-Smith, Thayer, Bétant, Mather, Dodson), and open-licensed parallel English translations for the Greek NT (WEB), Septuagint (Updated Brenton), and 584 Perseus Classical Greek works (`aegean library install translations`).
- **Unified Library Manager & one-stop setup (`aegean library` / `aegean setup`):** inspect, search, install 12 curated packs or individual works, check dataset versions and cache storage (`aegean library store`, `aegean library versions`), or fetch everything in a predetermined staged sequence (`aegean setup`, `aegean library install --all`, or the browser One-Stop Staged Setup panel) with optional NonCommercial filtering. See [Corpus Catalog](https://github.com/ryanpavlicek/pyaegean/wiki/Catalog) and [Data & Provenance](https://github.com/ryanpavlicek/pyaegean/wiki/Data-and-Provenance).

### Greek NLP and philology workbench
- **Text, phonology & metre:** Beta Code ↔ Unicode, real-time predictive Latin-to-Greek transliteration (`logos → λόγος`, `anthr → ἄνθρωπος`) across search, lexica, syntax queries, CLI, and all 13 browser search/filter inputs, source-preserving tokenization and sentence policies, syllabification, accentuation, reconstructed Attic/Koine IPA, and quantitative metrical scansion (including hexameter with ambiguity reporting).
- **Syntax, constructions & diagrams:** morpho-syntactic corpus search (including 6 opt-in pre-parsed SQLite syntax databases covering NT, LXX, Classical Greek, Apostolic Fathers/Pseudepigrapha, Early Patristic, and Hellenistic/Imperial Greek, totaling 5.10M tokens), cross-register verb valency profiling, 23 Smyth/BDF grammatical constructions, frame-based LSJ/Abbott-Smith sense narrowing, pure-Python interactive SVG dependency and clause-indentation diagrams, and exploratory cross-sentence pro-drop/anaphora tracking.
- **Bring your own text, proof & export:** import plain text, folders, CSV, or EpiDoc (`aegean import`), review annotations in spreadsheets or `aegean browse` (with parallel English translations, category-aware automatic lexicon loading, and bounded-memory batched neural reading), save edits to SQLite or verified `.zip` research bundles (`aegean.bundle`), and export to JSON, SQLite, EpiDoc, lossless CoNLL-U, CSV, workbench JSON bundles, or zero-dependency **LaTeX, Markdown, Word (`.docx`), and BibTeX** handouts. See [Greek NLP](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-NLP) and [Greek Visual Browser](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-Browser).

### Aegean syllabic scripts
- **Linear A** ships with a bundled **1,721-inscription** Linear A corpus and 342-sign Unicode inventory (50 signs carry conventional sound values; the script remains undeciphered), plus on-demand SigLA support.
- **Linear B** and **Cypro-Minoan** include Unicode sign inventories and small illustrative samples, with the full ~5,900-tablet DAMOS Linear B corpus available on demand.
- **Cypriot syllabary** bundles a **178-inscription corpus** (*Inscriptiones Graecae* XV 1, CC BY 4.0) plus two illustrative samples, for **180 bundled documents** total.
- Deciphered scripts transliterate and bridge into Greek (`po-me → ποιμήν`, `pa-si-le-u-se → βασιλεύς`), alongside `KU-RO` / `to-so` accounting checks, wildcard sign search (`KU-*-RO`), phonetic alignment, morphological word-family clusters, and collocation statistics. See [Linear A](https://github.com/ryanpavlicek/pyaegean/wiki/Linear-A), [Linear B](https://github.com/ryanpavlicek/pyaegean/wiki/Linear-B), [Cypriot](https://github.com/ryanpavlicek/pyaegean/wiki/Cypriot), [Cypro-Minoan](https://github.com/ryanpavlicek/pyaegean/wiki/Cypro-Minoan), and [Analysis](https://github.com/ryanpavlicek/pyaegean/wiki/Analysis).

### Optional neural models (torch-free ONNX)
All three models install via `pip install "pyaegean[neural]"`, download on demand into your local cache, and run on CPU (or GPU via ONNX Runtime) without PyTorch:

| Model | Purpose | Measured locked-test benchmark |
|---|---|---|
| **`grc-joint-v4`** (~179 MB) | Joint POS tagging, full morphology, dependency parsing, and preverb-aware lemmatization across five schemas (`agdt_perseus`, `koine_proiel`, `documentary`, `gorman`, `pedalion`), with opt-in OOV lemma reranking and calibrated confidence (`greek.use_neural_pipeline()`, `greek.use_calibration_registry()`) | UD Ancient Greek (Perseus): **97.4 UPOS / 96.5 UFeats / 95.0 lemma** (95.4 +OOV), **90.9 UAS**, **86.5 LAS**; also measured on PROIEL Koine, NT, documentary papyri, verse, and Byzantine epigrams |
| **`grc-embed-v1`** (~115 MB) | Dense semantic search, hybrid keyword + meaning (RRF) search, and intertextual parallel discovery across Greek and English (`greek.use_embedder()`, `greek.find_parallels()`, 768d / 256d Matryoshka embeddings) | 6,531 work-disjoint pairs: **0.796 MRR@10**, **87.2% R@5**, **98.2%** hard-negative win (vs. **0.209** lexical baseline) |
| **`grc-restore-v1`** (~134 MB) | Exploratory exact-length (1 to 20 NFC characters) lacuna restoration for Greek inscriptions and papyri, including diplomatic uppercase (`greek.use_restorer()`, `aegean greek restore`; every output marked `exploratory=True`) | 5,725 document-disjoint spans: **55.0% CER**, **47.9% Top-5** (vs. **71.0%** lexical CER) |

### Optional local Ancient Greek translation model (GGUF)
`pyaegean-grc-gemma4-12b` `v3` (`ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`, Apache-2.0) is an exploratory local Ancient Greek-to-English translator fine-tuned from `google/gemma-4-12B-it` with 8,192 added polytonic Greek BPE tokens and parse-grounded `grc-joint-v4` prompting with six offline lexica across nine domains (documentary papyri and inscriptions, epic verse, drama, history, philosophy and oratory, technical and medical prose, patristics, Septuagint, and New Testament). It ships in four SHA-256-verified `v3` GGUF sizes (`Q4_K_M` 6.90 GiB, `Q5_K_M` 7.98 GiB default, `Q6_K` 9.14 GiB, `Q8_0` 11.83 GiB), supports Clear Modern (`style="modern"`) and Traditional / Literary (`style="traditional"`) styles plus plain-English Study Notes, connects over pure stdlib HTTP to Ollama, LM Studio, or `llama-server` (or runs in-process via optional `pyaegean[local-mt]`), and integrates into `aegean.translate.translate_local()`, `aegean.translate.translate_local_stream()`, `aegean ai translate-local`, `aegean ai local-setup`, and the `aegean browse` Local AI Draft drawer (every output carries `exploratory=True`). Long passages split automatically along sentence boundaries (`chunk_chars=900`), token streaming delivers incremental drafts, and opt-in offline translation memory (`translation_memory=True`) retrieves cached parallel passages via `grc-embed-v1` and cached English translation bundles. On a balanced 360-passage locked test slice across 9 registers and 60 unseen works, `v3 Q5_K_M` scores **47.7 chrF++** (**+5.4** over stock Gemma 4 12B), **20.7 BLEU** (**+6.8** over stock), and **93.4%** philological probe fidelity (**96.7%** on `Q8_0`), with zero empty outputs across all three evaluated quantization tiers.

Full evaluation tables, cross-tool comparisons, protocols, and caveats live in [docs/benchmarks.md](https://github.com/ryanpavlicek/pyaegean/blob/main/docs/benchmarks.md) and [Choosing a Pipeline](https://github.com/ryanpavlicek/pyaegean/wiki/Choosing-a-Pipeline).

## Where to start

Pick the path that fits your work:

- **New to Python or pyaegean:** [Getting Started](https://github.com/ryanpavlicek/pyaegean/wiki/Getting-Started) walks through setup and first examples step by step, followed by [Tutorial](https://github.com/ryanpavlicek/pyaegean/wiki/Tutorial) and [Recipes](https://github.com/ryanpavlicek/pyaegean/wiki/Recipes).
- **Classicist or Biblical scholar:** [Choosing a Workflow](https://github.com/ryanpavlicek/pyaegean/wiki/Choosing-a-Workflow), [Greek NLP](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-NLP), [Biblical & Koine Greek](https://github.com/ryanpavlicek/pyaegean/wiki/New-Testament), and [Greek Visual Browser](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-Browser).
- **Epigrapher or papyrologist:** [Using Critical Editions](https://github.com/ryanpavlicek/pyaegean/wiki/Using-Critical-Editions) covers the downloadable inscription and papyrus corpora, per-token reading statuses, and edition fidelity.
- **Aegean-script researcher:** [Linear A](https://github.com/ryanpavlicek/pyaegean/wiki/Linear-A), [Linear B](https://github.com/ryanpavlicek/pyaegean/wiki/Linear-B), [Cypriot](https://github.com/ryanpavlicek/pyaegean/wiki/Cypriot), [Cypro-Minoan](https://github.com/ryanpavlicek/pyaegean/wiki/Cypro-Minoan), and [Limitations](https://github.com/ryanpavlicek/pyaegean/wiki/Limitations).
- **NLP researcher or developer:** [Benchmarks](https://github.com/ryanpavlicek/pyaegean/wiki/Benchmarks), [Interoperability](https://github.com/ryanpavlicek/pyaegean/wiki/Interoperability), [CLI Cheatsheet](https://github.com/ryanpavlicek/pyaegean/wiki/CLI-Cheatsheet), [AI Layer](https://github.com/ryanpavlicek/pyaegean/wiki/AI-Layer), and the [API reference](https://pyaegean.xyz/api/).

Browse the full **[project wiki](https://github.com/ryanpavlicek/pyaegean/wiki)** or the **[documentation site](https://pyaegean.xyz/)**.

## Independent review

From a clean checkout, `python scripts/reproduce_review.py` verifies the
SHA-256 digests of the public evidence files and reproduces a small offline
fixture with no network calls or model downloads. To reproduce the neural
benchmarks, follow the protocol in
[docs/benchmarks.md](https://github.com/ryanpavlicek/pyaegean/blob/main/docs/benchmarks.md).
The [review kit](review/README.md) collects the model card, data card, receipt
map, limitations, and discrepancy form.

## Roadmap

The [changelog](https://github.com/ryanpavlicek/pyaegean/blob/main/CHANGELOG.md) records released
changes and completed work. Only open tracks remain below.

- [ ] **More Aegean syllabic data:** broader open Linear B and Cypro-Minoan corpora as
  open-licensed editions become available, alongside deeper cross-script structural analysis
  and explicit null baselines.
- [ ] **1.0 API stability:** finalize public schemas, deprecation guarantees, and documentation
  ahead of `1.0.0`.

## About the author

Ryan Pavlicek

I'm a software engineer who enjoys building useful tools for exploring interesting problems.

Contact: open an issue on GitHub or email `ryan [dot] pavlicek [dot] github [at] gmail [dot] com` (replace `[at]` with `@` and `[dot]` with `.`).

## Citation

If pyaegean helped with published work, please cite both layers:

1. **The underlying scholarship** behind any corpus or model you used (such as
   [GORILA](https://cefael.efa.gr/result.php?serie_title_operator=con&volume_number_operator=%3D&issue_year_operator=%3D&section_title=Recueil+des+inscriptions+en+lin%C3%A9aire+A&section_title_operator=con&author_lastname_operator=con&publisher_name_operator=con&site_id=1&actionID=advanced&operator=AND),
   Perseus / Open Greek and Latin, LSJ, Unicode UCD, or GreBerta). Every corpus
   emits its own citation via `corpus.cite()`, and full attributions live in
   [`NOTICE`](https://github.com/ryanpavlicek/pyaegean/blob/main/NOTICE).
2. **pyaegean itself** (pinning the version you ran) via GitHub's **"Cite this
   repository"** button ([`CITATION.cff`](https://github.com/ryanpavlicek/pyaegean/blob/main/CITATION.cff)):

```bibtex
@software{pavlicek_pyaegean,
  author  = {Pavlicek, Ryan},
  title   = {{pyaegean: a Python toolkit for Ancient Greek and the Aegean syllabic scripts}},
  year    = {2026},
  version = {0.87.0},
  url     = {https://github.com/ryanpavlicek/pyaegean}
}
```

## License

Code and the bundled Linear A corpus JSON are **Apache-2.0**. Bundled and on-demand
corpora, lexica, and models retain their upstream open licenses (including CC0,
CC BY, CC BY-SA, and NonCommercial terms on specific optional datasets such as DAMOS,
SigLA, IIP, IGCyr/GVCyr, Crete, and Homer Multitext); NonCommercial datasets are
fetched on demand and never bundled inside the wheel. See
[`NOTICE`](https://github.com/ryanpavlicek/pyaegean/blob/main/NOTICE) and
[Data & Provenance](https://github.com/ryanpavlicek/pyaegean/wiki/Data-and-Provenance)
for the complete per-dataset license table.
