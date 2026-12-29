# pyaegean

**A specialist Python toolkit for Ancient Greek and the Aegean syllabic scripts**: alphabetic
Greek (Archaic through Byzantine) and Linear A, Linear B, the Cypriot syllabary, and Cypro-Minoan,
in one small, dependency-light library.

[Source on GitHub](https://github.com/ryanpavlicek/pyaegean){ .md-button .md-button--primary }
[API reference](api/index.md){ .md-button }
[User guide (wiki)](https://github.com/ryanpavlicek/pyaegean/wiki){ .md-button }
[Try it in your browser](https://pyaegean.xyz/demo/){ .md-button }
[Benchmarks](benchmarks.md){ .md-button }
[PyPI](https://pypi.org/project/pyaegean/){ .md-button }

**Latest PyPI release: v0.87.0 (beta).** See the
[scholarly workflow](scholarly-workflow.md) for source preservation, optional review,
counting choices, and translation evidence.

The core installs with zero third-party dependencies and runs offline. The opt-in neural
pipeline (`grc-joint-v4`) scores **97.4 UPOS / 96.5 UFeats / 95.0 lemma / 90.9 UAS / 86.5 LAS** end-to-end on
the UD Ancient Greek (Perseus) test fold, the opt-in dense semantic encoder (`grc-embed-v1`)
scores **0.796 MRR@10** versus **0.209** lexical on 6,531 work-disjoint locked test pairs,
the opt-in exploratory epigraphic/papyrological lacuna restorer (`grc-restore-v1`,
`exploratory=True`) scores **55.0% CER / 47.9% Top-5** versus **71.0% CER / 29.1% Top-5**
lexical on 5,725 document-disjoint locked test spans, and the optional local Ancient Greek
translator (`pyaegean-grc-gemma4-12b` `v3`, Apache-2.0 GGUF, `exploratory=True`) scores
**47.7 chrF++ / 20.7 BLEU** (**+5.4 / +6.8** over stock Gemma 4 12B) and **93.4%** probe
fidelity (**96.7%** on `Q8_0`) across 360 unseen passages in 9 registers ([protocol and tables](benchmarks.md)).
Structural and generative outputs on undeciphered scripts (Linear A, Cypro-Minoan) carry an
`exploratory` flag.

## Quick start (60 seconds)

```bash
pip install pyaegean
```

Analyze an Ancient Greek sentence in one call:

```python
from aegean import greek

[(r.text, r.upos, r.lemma) for r in greek.pipeline("ἐν ἀρχῇ ἦν ὁ λόγος.")]
# [('ἐν', 'ADP', 'ἐν'), ('ἀρχῇ', 'NOUN', 'ἀρχή'), ('ἦν', 'VERB', 'εἰμί'),
#  ('ὁ', 'DET', 'ὁ'), ('λόγος', 'NOUN', 'λόγος'), ('.', 'PUNCT', '.')]
```

This default is a fast rule-based baseline for a first pass. Its lookup tables
and ending rules can mistag words even when `review_recommended` is False
(that flag only catches unresolved fallback lemmas). For higher accuracy and
calibrated risk-ranked review queues, activate the opt-in neural pipeline with
`greek.use_calibration_registry()` (and optionally
`greek.use_oov_lemma_reranker(config="weighted")`).

Scan Homeric hexameter and inspect syllabification and reconstructed pronunciation offline:

```python
sc = greek.scan_line("ἄνδρα μοι ἔννεπε, Μοῦσα, πολύτροπον, ὃς μάλα πολλὰ")
sc.pattern
# '—⏑⏑|—⏑⏑|—⏑⏑|—⏑⏑|—⏑⏑|—×'

greek.syllabify("ἄνθρωπος"), greek.to_ipa("ἄνθρωπος", "attic")
# (['ἄν', 'θρω', 'πος'], 'antʰrɔːpos')
```

Read an inscription's editorial apparatus: the bundled Cypriot-syllabary corpus
(*Inscriptiones Graecae* XV 1) carries a reading status on every word:

```python
import aegean

doc = aegean.load("cypriot").get("IG XV 1, 120")
[(t.text, t.status.name) for t in doc.tokens]
# [('a-ke-se-to-ro', 'CERTAIN'), ('to', 'CERTAIN'), ('pa-po', 'CERTAIN'),
#  ('pa-si-le-wo-se', 'RESTORED'), ('ti-mo-ke-re-to-se', 'RESTORED'), ('e-mi', 'RESTORED')]
```

Everything above runs offline with zero heavy dependencies. Prefer not to install anything?
The [5-minute offline quickstart](https://github.com/ryanpavlicek/pyaegean/blob/main/notebooks/quickstart-offline.ipynb)
and [getting-started notebook](https://colab.research.google.com/github/ryanpavlicek/pyaegean/blob/main/notebooks/getting-started.ipynb)
run in Colab, and the 12-card [in-browser showcase](https://pyaegean.xyz/demo/) runs
the core pipeline client-side via Pyodide.

Key capabilities across the toolkit:

- **Corpora, lexica, and critical editions:** 8 categorized open-licensed Ancient, Classical,
  Patristic, and Byzantine Greek collections (3,844 works across 1,414 authors, 64.35M tokens,
  8th c. BCE–1453 CE, including the complete open Greek corpus of John Chrysostom), on-demand
  reading editions, named human English translations, and separately labeled AI drafts via the
  [Ancient Greek Library](ancient-greek-library.md) provider ([`aegean.agl`](api/agl.md) /
  `aegean.open("agl:...")`), 56-book Septuagint (LXX) parity (Ecclesiastes, inline references,
  Masoretic Psalm numbering, and automatic offline interlinear), 9 collated Greek NT editions,
  13 early manuscripts, 112 patristic commentaries, 7 Greek inscription corpora, 57,331 DDbDP
  documentary papyri, and 9 Ancient Greek lexica (LSJ, Middle Liddell, Cunliffe, Autenrieth,
  Abbott-Smith, Thayer, Bétant, Mather, and bundled Dodson).
- **Neural Greek NLP and philology depth:** the multi-schema `grc-joint-v4` GreBerta-512
  18-head model (`agdt_perseus`, `koine_proiel`, `documentary`, `gorman`, `pedalion`) with
  preverb-aware lemmatization, Schema-2 calibration, and OOV reranking; real-time predictive
  Latin-to-Greek transliteration (`aegean.greek.transliterate`); morpho-syntactic corpus search
  (including 6 opt-in pre-parsed SQLite syntax databases totaling 5.10M tokens) and
  cross-register verb valency profiling; 23 deterministic Smyth/BDF grammatical constructions
  and frame-based LSJ/Abbott-Smith sense narrowing; zero-dependency SVG dependency and
  clause-indentation diagrams; exploratory cross-sentence pro-drop and anaphora discourse
  tracking; and zero-dependency LaTeX, Markdown, OOXML DOCX, and BibTeX scholarly handout
  exports.
- **Interactive workspaces, setup, review, and interoperability:** the local zero-dependency
  Greek visual corpus browser and scholarly workspace ([`aegean.browser`](api/browser.md) /
  `aegean browse`, backed by native ES modules) with universal predictive autocomplete across
  all 13 search and filter inputs, English/Greek title lookup, bounded-memory batched neural
  reading, inline annotation proofing, and a collapsible 6-tab Library Explorer, alongside
  Linear A Workbench 3.4.0 (`aegean workbench`) and `aegean.research` / `python -m aegean.research`
  for grouped sign predictions, accounting tests, and known-script controls ([Linear A research](linear-a-research.md));
  one-stop 8-stage library setup (`aegean setup`) and consolidated `aegean library` management;
  portable SHA-256-verified `.zip` research bundles (`aegean.bundle`); named sentence policies
  (`prose`, `verse`, `inscription`, `papyrus`); compact editable review spreadsheets with
  calibrated-risk prioritization; resumable SQLite annotation jobs (`aegean db annotate`);
  lossless [CoNLL-U interoperability](interoperability.md); local Ancient Greek GGUF
  translation via `pyaegean-grc-gemma4-12b` `v3` (`translate_local`, `translate_local_stream`,
  with automatic long-passage chunking, token streaming, Study Notes, and offline translation
  memory via `grc-embed-v1` and cached translations); contextual dictionary grounding for cloud
  AI translation; and the multi-register `evaluate_translation_fidelity` harness.
- **Dense semantic retrieval and intertextual discovery:** the opt-in `grc-embed-v1`
  GreBerta-512 Matryoshka bi-encoder (`greek.use_embedder()`), hybrid Reciprocal Rank Fusion
  search (`mode="semantic"|"hybrid"`), `greek.find_parallels()` with shared-stem highlighting,
  and the Intertextual Parallels drawer in `aegean browse`.
- **Exploratory epigraphic and papyrological lacuna restoration:** the opt-in `grc-restore-v1`
  two-graph ONNX encoder + countdown decoder (`greek.use_restorer()`, `greek.restore_leiden()`,
  `aegean greek restore`, and the Restore Lacuna drawer in `aegean browse`) proposing ranked,
  exact-length (1 to 20 NFC character) restorations tagged `exploratory=True`.

The [Greek NLP guide](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-NLP#one-call-pipeline)
shows runnable examples.

## Find your path

**I'm a classicist analyzing texts.**
Start with [Getting Started](https://github.com/ryanpavlicek/pyaegean/wiki/Getting-Started)
(it assumes no prior programming), then
[Choosing a Workflow](https://github.com/ryanpavlicek/pyaegean/wiki/Choosing-a-Workflow) to
match your task to a working pattern, and
[Recipes](https://github.com/ryanpavlicek/pyaegean/wiki/Recipes) for end-to-end scholarly
workflows, each ending in a citation.
[Greek NLP](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-NLP) is the full reference
for the pipeline (scansion, accentuation, IPA, tagging, lemmatization, parsing), and
[Greek Works & Books](https://github.com/ryanpavlicek/pyaegean/wiki/Greek-Works-and-Books) covers
both Perseus/First1KGreek works and the 3,844 works in the 8 categorized Greek library collections.

**I work with inscriptions or papyri.**
[Using Critical Editions](https://github.com/ryanpavlicek/pyaegean/wiki/Using-Critical-Editions)
covers the eight fetchable epigraphic and papyrological corpora (I.Sicily, IIP, IOSPE,
IGCyr/GVCyr, Aphrodisias IAph2007, Cretan Institutional Inscriptions, the EDH Greek subset,
and the DDbDP documentary papyri), per-token reading statuses, and each corpus's
edition-fidelity flag.

**I study Biblical, Second Temple & Patristic Greek.**
[Biblical & Koine Greek](https://github.com/ryanpavlicek/pyaegean/wiki/New-Testament) and the
[`aegean.greek.bible`](api/greek_bible.md) reference cover the `aegean bible` CLI and
`aegean browse` reader, **9 collated Greek NT editions** (`nestle1904`, `sblgnt`, `srgnt`,
`bhp`, `tisch`, `wh`, `byz`, `antoniades`, `tr`), **13 early 2nd–5th c. CE manuscript
witnesses** with *nomina sacra* expansion, 11,142-entry Extended Strong's with root tracing,
the **complete 56-book Septuagint (LXX)** (`lxx-corpus-v2`, with Ecclesiastes, Masoretic
Psalm numbering, and automatic offline interlinear), and **112 Greek patristic commentaries**
across 11 Church Fathers/traditions (First1KGreek, 26 John Chrysostom homily series, and
*Patrologia Graeca*). Install themed packs at once with `aegean bible install`,
`aegean library install church-fathers` (882 patristic works including all 155 John Chrysostom
works), or `aegean library install patristic` (see [`aegean.library`](api/library.md)).

**I study the Aegean scripts.**
[Linear A](https://github.com/ryanpavlicek/pyaegean/wiki/Linear-A) is the per-script
handbook (Linear B, Cypriot, and Cypro-Minoan have siblings),
[Linear A research](linear-a-research.md) documents Workbench 3.4.0 and `aegean.research`
offline controls, and
[Limitations](https://github.com/ryanpavlicek/pyaegean/wiki/Limitations) states plainly what
the undeciphered material can and cannot support.

**I'm an NLP researcher and want the benchmark protocol.**
[Benchmarks](benchmarks.md) on this site is the canonical evaluation protocol and every
published number; the wiki
[Benchmarks](https://github.com/ryanpavlicek/pyaegean/wiki/Benchmarks) page adds the cited
cross-tool comparison tables, and
[Choosing a Pipeline](https://github.com/ryanpavlicek/pyaegean/wiki/Choosing-a-Pipeline)
maps material to the right backend. [Methodology](methodology.md) explains the evidence
registers, provenance, leakage controls, Aegean-script methods, and grounded-AI boundary.

**I want to reproduce the public evidence or help maintain the project.**
[Independent review](review.md) starts with one offline command, explains exactly what
its receipt does and does not establish, and links the model card, data card,
limitations, discrepancy form, and bounded maintainer tasks.

## Install

For persistent corpora and reviewed annotations, see the
[SQLite reference](api/db.md) and [review workflow](scholarly-workflow.md).

The core is zero-dependency; everything heavier is an opt-in extra:

| Install | What it adds |
|---|---|
| `pip install pyaegean` | Core + Linear A + Greek + stdlib local-server HTTP client (`[local]`) + local browser (`aegean.browser`) |
| `pip install "pyaegean[cli]"` | The `aegean` command line and interactive shell |
| `pip install "pyaegean[neural]"` | The neural Greek pipeline (`grc-joint-v4`), semantic encoder (`grc-embed-v1`), and exploratory lacuna restorer (`grc-restore-v1`) via onnxruntime (no PyTorch) |
| `pip install "pyaegean[ai]"` | Anthropic, OpenAI, Grok, Gemini, and OpenRouter SDKs (or install a single provider extra such as `[anthropic]`, `[openai]`, `[grok]`, `[gemini]`, `[openrouter]`) |
| `pip install "pyaegean[local-mt]"` | Optional in-process `llama-cpp-python` GGUF runner for `pyaegean-grc-gemma4-12b` (separate from `[all]`) |
| `pip install "pyaegean[research]"` | Optional Google OR-Tools integer constraint solver (`ortools>=9.12,<10`) for `aegean.research` / `python -m aegean.research` (separate from `[all]`) |
| `pip install "pyaegean[data]"` | `pandas` DataFrame interoperability (`to_dataframe`) |
| `pip install "pyaegean[epidoc]"` | `lxml`-accelerated EpiDoc TEI parsing |
| `pip install "pyaegean[mcp]"` | The `aegean-mcp` Model Context Protocol server (30 tools) |
| `pip install "pyaegean[all]"` | Full runtime stack (`[ai,epidoc,data,cli,mcp,neural]`); excludes `[local-mt]` and `[research]` |

Large assets (corpora, models, lexica) are never bundled: they fetch to a local cache,
sha256-pinned, only when you opt in.

## On this site

- **[API reference](api/index.md)**: the supported facade modules, with their public
  classes and functions generated from the source.
- **[Benchmarks](benchmarks.md)**: the measured accuracy numbers and the evaluation
  protocol behind them.
- **[Independent review](review.md)**: the one-command evidence receipt, its limits,
  and the path from reproduction to a precise discrepancy report.
- The **[project wiki](https://github.com/ryanpavlicek/pyaegean/wiki)** holds the guides,
  tutorials, and per-script handbooks linked above.
