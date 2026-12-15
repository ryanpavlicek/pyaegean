# Loss-aware NLP and corpus interoperability

pyaegean exchanges aligned Ancient Greek analyses and epigraphic corpora through
standard open formats using only the Python standard library: lossless CoNLL-U
(`aegean.io.from_conllu`, `aegean.io.to_conllu`, `aegean greek conllu`), EpiDoc
TEI XML (`aegean.io.epidoc`), tabular CSV (`aegean.io.tabular`), lossless JSON
and SQLite (`aegean.db`), multi-script workbench bundles (`aegean.io.workbench`),
and deterministic SHA-256 `.zip` research bundles (`aegean.bundle`).

## One canonical CoNLL-U document, two layers

The structural source of truth is the complete `UDDocument` row stream: comments,
all ten CoNLL-U columns, multiword-token ranges, empty nodes, enhanced
dependencies, ordered `MISC` entries, opaque lenient rows, and original line
endings. An `InteropDocument` carries additional metadata when present: exact
source alignment, typed editorial forms (`TokenFormState`), calibrated
confidence, analysis receipts, inference and output annotation-profile
identities, and corpus provenance.

Fields outside standard 10-column CoNLL-U are stored in a canonical
`aegean.interop/v1` JSON sidecar comment (`SIDECAR_COMMENT_PREFIX`). The v1
sidecar records profile identities through receipts without embedding custom
profile objects.

```mermaid
flowchart LR
    A["InteropDocument"] --> B["Standard 10-column CoNLL-U rows"]
    A --> C["Versioned JSON sidecar comment"]
    B --> D["InteropResult (text + InteropReport)"]
    C --> D
    D --> E["Validated reimport (from_conllu)"]
    E --> A
```

An `InteropReport` lists fields stored natively (`native_fields`), fields
retained in the sidecar (`sidecar_fields`), and fields genuinely omitted
(`lost_fields`). `lossless` is `True` only when `lost_fields` is empty. The
sidecar and native projection are bound by SHA-256 so stale, modified, or
hash-inconsistent pairings raise `InteropLossError` on strict import.

| Field | CoNLL-U representation |
| --- | --- |
| Words, lemma, POS, morphology, basic dependencies | native 10-column fields |
| Sentence boundaries and comments | native comments and row order |
| MWT ranges, empty nodes, enhanced `DEPS`, ordered `MISC` | native row stream |
| Typed editorial form state | reserved `AegeanFormState` MISC key + sidecar |
| Exact whitespace and source offsets | sidecar when supplied |
| Confidence, receipt, inference/output profile identity, provenance | sidecar when supplied |

Plain CoNLL-U without a sidecar remains a valid native-only import. Passing
`include_sidecar=False, allow_lossy=True` to `to_conllu()` requests an explicit
lossy export and reports every omitted field in `report.lost_fields`.

## CLI and research bundles

`aegean greek conllu inspect` and `aegean greek conllu export` validate and
export CoNLL-U treebanks without invoking model inference. Interchange transfers
existing analysis and preserves declared profile identities without invoking a
model, converting treebank conventions (such as Perseus vs. PROIEL), or turning
preserved gold MWTs and empty nodes into predictions.

For archival study snapshots combining corpora (or NonCommercial retrieval
pointers), citations, review CSVs, workbench workspace backups, and analysis
receipts in one verifiable `.zip` file, see `aegean.bundle` and the
[Interoperability guide](https://github.com/ryanpavlicek/pyaegean/wiki/Interoperability).
