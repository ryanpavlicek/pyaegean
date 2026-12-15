# Interoperability & Interchange Formats

pyaegean moves corpora, annotations, and research snapshots across standard
linguistic and epigraphic interchange formats: lossless CoNLL-U, EpiDoc TEI
XML, tabular CSV, native JSON and SQLite, multi-script browser workbench
bundles, scholarly handouts, and deterministic SHA-256 research archives.

| Target / Format | Module | Direction | Round-trip contract |
| --- | --- | --- | --- |
| Lossless CoNLL-U | `aegean.io` / `aegean.greek` | Read & write | Full row stream + SHA-256-bound `aegean.interop/v1` sidecar; explicit `InteropReport` |
| EpiDoc TEI XML | `aegean.io.epidoc` | Read & write | Semantic TEI via stdlib XML (tokens, lines, apparatus, `<choice>`) |
| Tabular CSV | `aegean.io.tabular` | Read & write | Document-, token-, and word-level CSV tables (`from_csv`, `to_csv`) |
| Browser workbench bundles & backups | `aegean.io.workbench` | Read & write | Multi-script corpus bundles (`v2.1.0`) + lossless workspace backups |
| Portable research bundles (`.zip`) | `aegean.bundle` | Create, verify, hydrate | Deterministic SHA-256 archive (`aegean-research-bundle/1`), NC-safe |
| Scholarly handouts & commentary | `aegean.io.scholarly_export` | Write only | Zero-dependency XeLaTeX/LuaLaTeX, Markdown, OOXML `.docx`, and BibTeX (`aegean greek handout`) |
| Native lossless archive | `Corpus.to_json` / `aegean.db` | Read & write | Lossless internal persistence (see [Data Model](Data-Model)) |

---

## Lossless CoNLL-U interchange (`aegean.io`)

`aegean.io` provides `from_conllu`, `to_conllu`, `from_token_records`, and
`from_ud_document` for exchanging aligned Ancient Greek parses with external
UD treebanks and CoNLL-U pipelines using only the Python standard library.

### Canonical model and sidecar integrity

The structural source of truth is pyaegean's complete CoNLL-U document model
(`greek.UDDocument`): comments, all ten columns, multiword-token ranges, empty
nodes, enhanced dependencies, ordered MISC entries, opaque lenient rows, and
original line endings. `InteropDocument` also carries:

- exact source text and `SourceAlignment`;
- typed editorial forms (`TokenFormState`), calibrated confidence, and analysis
  receipts;
- inference annotation-profile identity and composed output-profile identity;
- corpus provenance.

When exporting to CoNLL-U with `include_sidecar=True` (the default), `to_conllu`
writes standard CoNLL-U text alongside a hash-bound `aegean.interop/v1` JSON
sidecar comment (`SIDECAR_COMMENT_PREFIX`) carrying any non-CoNLL-U metadata.
`InteropReport` separates `native_fields`, `sidecar_fields`, and `lost_fields`;
`report.lossless` is `True` only when `lost_fields` is empty. Strict reimport
verifies the native-projection digest against the sidecar so modified, stale, or
mismatched token order, text, offsets, or annotations raise `InteropLossError`.
This checks structural integrity against accidental drift or truncation.

```mermaid
flowchart LR
    A["CoNLL-U or aligned pyaegean records"] --> B["InteropDocument"]
    B --> C["Standard 10-column CoNLL-U rows"]
    B --> D["aegean.interop/v1 sidecar comment"]
    C --> E["InteropResult (text + InteropReport)"]
    D --> E
    E --> F["from_conllu validates rows + sidecar"]
    F --> B
```

### Field support in CoNLL-U

| Field | CoNLL-U representation |
| --- | --- |
| Token text, lemma, UPOS/XPOS, morphology | native 10-column fields |
| Basic dependency head and relation | native `HEAD` and `DEPREL` |
| Sentence order and boundaries | native comments and sentence order |
| Multiword-token ranges, empty nodes, enhanced `DEPS`, ordered `MISC` | native row stream |
| Typed editorial form state | native reserved `AegeanFormState` MISC key + sidecar |
| Exact whitespace and source offsets | sidecar when supplied |
| Calibrated confidence, abstention evidence, receipts, profiles, provenance | sidecar when supplied |

### Python and CLI workflow

```python
from pathlib import Path

from aegean import greek
from aegean.io import from_conllu, from_token_records, to_conllu

# Round-trip an existing CoNLL-U treebank
loaded = from_conllu(Path("treebank.conllu"))
doc = loaded.value                     # InteropDocument
exported = to_conllu(doc)              # InteropResult[str]
exported.report.lossless               # True
exported.report.sidecar_fields         # machine-readable disclosure

# Export aligned pyaegean pipeline records to CoNLL-U with explicit loss disclosure
text = "ἐν ἀρχῇ ἦν ὁ λόγος."
records = greek.pipeline(text, document_id="john-1.1")
interop_doc = from_token_records(records, source_text=text, document_id="john-1.1")
conllu_result = to_conllu(interop_doc)
plain_conllu = to_conllu(interop_doc, include_sidecar=False, allow_lossy=True)
plain_conllu.report.lost_fields        # fields omitted when sidecar is disabled
```

From the shell, `aegean greek conllu` inspects and exports CoNLL-U gold files
without running model inference:

```bash
aegean greek conllu inspect treebank.conllu --json
aegean greek conllu export treebank.conllu -o treebank-copy.conllu
```

### Scope boundaries for CoNLL-U interchange

- Sidecar-preserved MWTs and empty nodes carry transferred source annotations
  from the input file; `grc-joint-v4` does not predict them.
- Interchange preserves inference and output profile identities without
  converting annotation conventions (for example, Perseus vs PROIEL tagsets).
- Setting `include_sidecar=False, allow_lossy=True` drops sidecar-only metadata
  and reports `lossless=False` with every omitted field listed in
  `report.lost_fields`.

---

## EpiDoc TEI XML (`aegean.io.epidoc`)

`to_epidoc`, `write_epidoc`, `from_epidoc`, and `read_epidoc` convert between
`Corpus`/`Document` and EpiDoc TEI XML using only Python's standard library XML
parser (no extra dependencies):

```python
from aegean.io import to_epidoc, write_epidoc, from_epidoc, read_epidoc
import aegean

corpus = aegean.load("lineara")
xml_str = to_epidoc(corpus.get("HT13"))
write_epidoc(corpus.get("HT13"), "ht13.xml")

reloaded = from_epidoc("ht13.xml")         # Corpus from a file or directory
```

- **Token carriers:** `<w>` (word), `<num>` (numeral, preserving `@value` in
  `annotations["epidoc:num_value"]`), `<g>` (logogram), `<pc>` (punctuation),
  and `<seg type="...">` (separators, unknown tokens, or tokens carrying inline
  apparatus).
- **Editorial apparatus:** `<unclear>`, `<supplied>`, `<gap>`, and
  `<choice><reg>…</reg><orig>…</orig></choice>` populate both `ReadingStatus`
  and typed `TokenFormState`, and are emitted semantically by `to_epidoc()`.
- **Linear B DAMOS EpiDoc:** free-text DAMOS XML files without token carriers
  use `aegean.scripts.linearb.load_epidoc_corpus` / `parse_epidoc` (requires
  `pip install "pyaegean[epidoc]"` for `lxml`).

---

## Tabular CSV, JSON, and SQLite (`aegean.io.tabular`, `aegean.db`)

For spreadsheet work, data-science pipelines, and archival storage, pyaegean
supports tabular CSV (via the `[data]` extra `pandas`), lossless JSON, and
SQLite (`EXPORT_FORMATS == ("json", "csv", "epidoc", "sqlite", "workbench")`):

```python
import aegean
from aegean import db
from aegean.io import to_csv, from_csv

corpus = aegean.load("lineara")
to_csv(corpus, "lineara-docs.csv", level="document")   # requires [data] (pandas); or level="token" / "word"
corpus.to_json("lineara.json")                         # lossless JSON archive (stdlib)
db.to_sqlite(corpus, "lineara.db")                     # lossless SQLite + FTS5 index (stdlib)
```

```bash
aegean export lineara -f csv --level token -o lineara-tokens.csv
aegean export lineara -f json -o lineara.json
aegean export lineara -f sqlite -o lineara.db
```

With the optional `[data]` extra (`pandas`), `corpus.to_dataframe(level=...)`
builds an in-memory DataFrame directly without intermediate files; `from_csv`,
JSON, and SQLite require only the Python standard library. Use JSON or SQLite
when every corpus field, source alignment, and editorial form state must
survive round-tripping.

---

## Browser workbench bundles and workspace backups (`aegean.io.workbench`)

pyaegean exchanges corpora and researcher workspace state with the multi-script
browser workbench (`v2.1.0`, bundled with self-hosted Noto Sans Aegean fonts for
Linear A, Linear B, Cypriot Syllabic, and Cypro-Minoan, plus Linear B
`to-so`/`o-pe-ro` accounting).

### Multi-script corpus bundles

`to_workbench_bundle(corpus, path=None)` writes a schema-v1 multi-script JSON
envelope containing `_meta.script`, `inscriptions`, `signs` (from the script's
`SignInventory`), and `phoneticMap`:

```python
import aegean
from aegean.io import to_workbench_bundle, from_workbench_export

damos = aegean.load("damos")
bundle = to_workbench_bundle(damos, "damos-workbench.json")

# Load any workbench schema-v1 export or plain inscription array back into a Corpus
reloaded = from_workbench_export("damos-workbench.json")
```

`to_workbench(corpus, path=None)` emits the legacy plain array of inscription
records. On the CLI, `aegean workbench --corpus <id-or-path>` calls
`to_workbench_bundle` automatically and serves the corpus directly to the local
browser UI.

The workbench format stores token text and inline Linear A apparatus (erased
marks and brackets are re-classified on `from_workbench_export`) and omits
out-of-band `Token.annotations` and review stamps. Use `Corpus.to_json` or
`aegean.db.to_sqlite` for lossless token annotation storage.

### Workspace state backups (`WorkbenchBackup`)

`load_workbench_backup` and `save_workbench_backup` read and atomically write
`linear-a-workbench-backup` v1 JSON files (`annotations`, `collections`,
`findings`, `notes`, `hypotheses`, `saved_queries`, `tablet_categories`,
`custom_languages`, `pins`), preserving any additional workbench keys in
`backup.extra` for lossless round-trips:

```python
from aegean.io import load_workbench_backup, save_workbench_backup
import aegean

backup = load_workbench_backup("workspace.json")
print(len(backup.annotations), len(backup.findings), len(backup.notes))

# Convert a saved workbench query directly into FilterRow predicates for Corpus.query()
la = aegean.load("lineara")
if backup.saved_queries:
    rows = backup.to_filter_rows(0)
    matches = la.query(rows, output="inscriptions")

save_workbench_backup(backup, "workspace-updated.json")
```

Mount the same file live in the browser UI with
`aegean workbench --corpus lineara --state workspace.json`; edits made in the
browser sync back atomically over loopback (`/api/local/backup`).

---

## Reproducible research bundles (`aegean.bundle`)

`aegean.bundle` packages a complete study snapshot into a single deterministic,
SHA-256-verified `.zip` archive (`aegean-research-bundle/1`) containing an
optional corpus (or license-clean retrieval pointer), `CITATIONS.bib` /
`CITATIONS.txt` / `citations.json`, review CSVs (automatically paired with
`.companion.json` snapshots), analysis/evaluation receipts, optional
`workbench-state.json`, and study metadata.

### License-clean corpus handling

`create_bundle` checks the corpus license with `is_redistributable_license()`:

- `embed_corpus="auto"` (default): embeds open-licensed corpora as
  `corpus.json.gz`; for NonCommercial (`CC BY-NC*`) or restricted corpora, omits
  the corpus bytes and records a `CorpusReference` retrieval pointer (`dataset`,
  `version`, `script_id`, `sha256`, `url`, `license`, `filter_spec`) so the
  archive remains redistributable.
- `embed_corpus="never"`: always emits a `CorpusReference` pointer without
  embedding corpus text.
- `embed_corpus="always"`: embeds the corpus even under NC/restricted terms and
  stamps `manifest.redistributable = False` with an explicit license note.

### Python API

```python
import aegean
from aegean.bundle import create_bundle, inspect_bundle, verify_bundle, hydrate_bundle

la = aegean.load("lineara").filter(site="Haghia Triada")

manifest = create_bundle(
    "ht-study.zip",
    corpus=la,
    dataset="lineara",
    filter_spec={"site": "Haghia Triada"},
    title="Haghia Triada Linear A study",
    workbench_state="workspace.json",
    review_paths=["review.csv"],
    receipts=["receipt.json"],
    embed_corpus="auto",
)

# Inspect manifest without unpacking
info = inspect_bundle("ht-study.zip")
print(info.format, info.redistributable, len(info.members))

# Verify archive safety (no symlinks / path traversal / extra members) and all SHA-256 digests
report = verify_bundle("ht-study.zip")
assert report.ok, report.errors

# Reconstruct live Corpus, WorkbenchBackup, review file paths, receipts, and citations
hydrated = hydrate_bundle("ht-study.zip", dest="unpacked-study", allow_fetch=False)
print(len(hydrated.corpus), hydrated.workbench_state is not None, hydrated.review_files)
```

For bundles carrying a `CorpusReference` pointer to an uncached remote dataset
(such as `damos` or `sigla`), `hydrate_bundle(..., allow_fetch=True)` fetches
the pinned dataset directly from its upstream source under its upstream license
and reapplies `filter_spec`. `extract_bundle(path, dest)` performs verified
safe extraction to disk without constructing Python objects.

### CLI commands

```bash
aegean bundle create study.zip --corpus lineara --site "Haghia Triada" \
    --state workspace.json --review review.csv --receipt receipt.json \
    --title "Haghia Triada study"

aegean bundle inspect study.zip
aegean bundle verify study.zip
aegean bundle extract study.zip ./unpacked
aegean bundle hydrate study.zip ./hydrated --fetch
```

---

## Scholarly handouts and commentary export (`aegean.io.scholarly_export`)

`aegean.io.scholarly_export` exports annotated Greek passages to publication
and teaching formats with zero third-party dependencies:

- **XeLaTeX / LuaLaTeX (`export_latex`)**: polytonic Greek text, morphological
  interlinear or commentary blocks, Smyth/BDF construction notes, and escaped
  macros ready to compile.
- **Markdown (`export_markdown`)**: clean GFM tables and apparatus blocks for
  notebooks, course pages, and static sites.
- **OOXML `.docx` (`export_docx`)**: stdlib-generated Word document written
  atomically to disk with interlinear or commentary layout.
- **BibTeX (`export_bibtex`)**: escaped bibliography entries derived from the
  passage's provenance and edition metadata.

```python
from aegean.io import export_scholarly_handout

export_scholarly_handout(
    passage,
    fmt="latex",
    template="commentary",
    output="handout.tex",
)
```

```bash
aegean greek handout parsed.conllu -f latex -t commentary --with-constructions -o handout.tex
aegean greek handout --text "ἐν ἀρχῇ ἦν ὁ λόγος." -f docx -o john1.docx
```

See [CLI: Greek NLP & Review](CLI-Greek) for full `aegean greek handout` options.

---

See [Greek NLP](Greek-NLP#lossless-conll-u-structure-and-the-model-projection)
for the underlying CoNLL-U structural model, [Data Model](Data-Model) for source
alignment and typed forms, [Benchmarks](Benchmarks) for measured accuracy
tables, and [Data & Provenance](Data-and-Provenance) for receipts and licensing.
