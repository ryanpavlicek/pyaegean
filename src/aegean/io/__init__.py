"""I/O adapters for moving the corpus model to and from interchange formats.

Import your own material with ``from_text`` / ``from_text_file`` / ``from_text_dir`` /
``from_csv`` (plain text, a folder of texts, or a CSV → a `Corpus`), or ``from_epidoc``
(pyaegean output or token-carrier EpiDoc TEI → a `Corpus`). Export as tabular
CSV, semantic EpiDoc, SQLite, review CSV, scholarly handouts (LaTeX/DOCX/Markdown/BibTeX),
or the intentionally lossy Workbench surface format. The Linear B-specific EpiDoc reader
(DAMOS-style files, text-derived Aegean token kinds) lives in `aegean.scripts.linearb`
and ``Corpus.load("linearb")``. For pyaegean's own lossless archive format, use
``Corpus.to_json`` / ``Corpus.from_json``; use JSON or SQLite when every corpus field
must survive. Loss-aware CoNLL-U interoperability uses ``InteropDocument`` plus an
integrity-bound JSON sidecar so unsupported target fields are disclosed rather than
silently discarded.
"""

from __future__ import annotations

from .epidoc import from_epidoc, read_epidoc, to_epidoc, write_epidoc
from .interop import (
    SIDECAR_COMMENT_PREFIX,
    InteropDependencyError,
    InteropDocument,
    InteropError,
    InteropLossError,
    InteropReport,
    InteropResult,
    InteropSchemaError,
    InteropSentenceMetadata,
    InteropTokenMetadata,
    decode_sidecar,
    encode_sidecar,
    from_conllu,
    from_token_records,
    from_ud_document,
    to_conllu,
)
from .review import (
    REVIEW_COLUMNS,
    MergedReview,
    ReviewConflict,
    ReviewerValue,
    apply_merged,
    from_review_table,
    merge_review_tables,
    needs_review_flag,
    to_review_table,
)
from .scholarly_export import (
    SCHOLARLY_FORMATS,
    SCHOLARLY_TEMPLATES,
    HandoutBlock,
    HandoutConstruction,
    HandoutPassage,
    HandoutProvenance,
    HandoutToken,
    export_bibtex,
    export_docx,
    export_latex,
    export_markdown,
    export_scholarly_handout,
    normalize_passage,
)
from .tabular import to_csv
from .text import from_csv, from_text, from_text_dir, from_text_file
from .workbench import (
    BACKUP_KIND,
    BACKUP_VERSION,
    WorkbenchBackup,
    from_workbench_export,
    load_workbench_backup,
    save_workbench_backup,
    to_workbench,
    to_workbench_bundle,
)

# The corpus export formats `aegean export` accepts, in the order they are advertised.
# The single source of truth: cli._corpus.export() validates against it and derives its
# --format help from it, and tests/test_propagation_parity anchors to it — so a new
# writer cannot reach the CLI (or drift out of the help / wiki table) unnoticed.
EXPORT_FORMATS: tuple[str, ...] = (
    "json", "csv", "epidoc", "sqlite", "workbench",
)

__all__ = [
    "BACKUP_KIND",
    "BACKUP_VERSION",
    "EXPORT_FORMATS",
    "SCHOLARLY_FORMATS",
    "SCHOLARLY_TEMPLATES",
    "SIDECAR_COMMENT_PREFIX",
    "REVIEW_COLUMNS",
    "HandoutBlock",
    "HandoutConstruction",
    "HandoutPassage",
    "HandoutProvenance",
    "HandoutToken",
    "InteropDependencyError",
    "InteropDocument",
    "InteropError",
    "InteropLossError",
    "InteropReport",
    "InteropResult",
    "InteropSchemaError",
    "InteropSentenceMetadata",
    "InteropTokenMetadata",
    "MergedReview",
    "ReviewConflict",
    "ReviewerValue",
    "WorkbenchBackup",
    "apply_merged",
    "decode_sidecar",
    "encode_sidecar",
    "export_bibtex",
    "export_docx",
    "export_latex",
    "export_markdown",
    "export_scholarly_handout",
    "from_conllu",
    "from_csv",
    "from_epidoc",
    "from_review_table",
    "from_text",
    "from_text_dir",
    "from_text_file",
    "from_workbench_export",
    "from_token_records",
    "from_ud_document",
    "load_workbench_backup",
    "merge_review_tables",
    "needs_review_flag",
    "normalize_passage",
    "read_epidoc",
    "save_workbench_backup",
    "to_conllu",
    "to_csv",
    "to_epidoc",
    "to_review_table",
    "to_workbench",
    "to_workbench_bundle",
    "write_epidoc",
]
