# aegean.io

Import plain text (`from_text`, `from_text_file`, `from_text_dir`), CSV
(`from_csv`), or token-carrier EpiDoc (`from_epidoc`). Standard corpus exports
cover `EXPORT_FORMATS = ("json", "csv", "epidoc", "sqlite", "workbench")`,
with JSON and SQLite as the lossless archive formats. Loss-aware CoNLL-U
interoperability (`from_conllu`, `to_conllu`, `InteropDocument`,
`InteropResult`, `InteropReport`; CLI: `aegean greek conllu`) preserves
multiword ranges, empty nodes, enhanced dependencies, and an integrity-bound
JSON sidecar using only the Python standard library; deterministic `.zip`
research archives live in [`aegean.bundle`](bundle.md).

`to_review_table(corpus, path, selection="all")` exports annotations for review.
Choose `"flagged"` for rows selected by `needs_review_flag`, or `"unverified"`
for words with an unverified requested field (`fields=("lemma",)` by default). The default,
`"all"`, exports every word with a token position.

The unverified selection includes resolved predictions and source annotations
with no verification metadata. Only the string `true` (case-insensitive) excludes
a word; missing, empty, or unrecognized values do not establish verification.
Selection leaves the CSV's `needs_review` values unchanged and does not apply a
confidence threshold. Lemma verification says nothing about POS, morphology, or
dependencies. Use `fields=("pos", "morph")` for a grammar queue, or
`selection="sample", sample_size=40, seed=17` for a reproducible sample of
unflagged rows. Pass `layout="editable"` for a compact spreadsheet that puts
decision and correction columns first and stores immutable provenance in a
SHA-256-bound `.companion.json` sidecar (detected automatically on apply and
merge). When a corpus carries calibrated confidence annotations, pass
`priority="calibrated_risk"` (optionally with `budget=N`) to order the highest-risk
predictions first while keeping natural token order inside dependency sentences.
Head/relation review (`fields=("head", "deprel")`) includes the full sentence
context for each owned sentence and validates edits as a whole tree.
Explicit `accept` decisions verify
an unchanged value; `correct`, `defer`, and `reject` record the decision for that
field. Blank decisions retain the legacy correction-only behavior. See the
[review guide](../review.md) for field-level audit records and merge conflicts.

Review preserves immutable alignment whitespace through review
merges and binds new snapshots to available source, analysis-generation, and
model/configuration identity. CLI annotation exports save the exact analysis
for later merge/apply and quote its path. CoNLL-U metadata
keys match exactly, preserving extension comments during canonical serialization.

Plain-text imports default to `token_view="all"`: decoded source text,
punctuation, foreign text, numerals, and aligned offsets are retained. Use
`Document.words` for lexical tokens, or pass `token_view="words"`
(`aegean import --token-view words`) to retain word tokens only.
EpiDoc `<num value="…">` preserves the literal source attribute as
`annotations["epidoc:num_value"]`; this does not validate its numeric interpretation.

## Scholarly handout and commentary exports

Export annotated Greek passages (`Corpus`, `Document`, `HandoutPassage`, or a
browser passage mapping) with zero third-party dependencies (including native
stdlib OOXML `.docx` packaging):

- `export_latex(source, *, template="interlinear", ...)` emits a XeLaTeX/LuaLaTeX
  `.tex` handout (`str`) with optional morphology, grammatical constructions,
  scholar notes, and embedded BibTeX.
- `export_markdown(source, *, template="interlinear", ...)` emits a clean
  Markdown handout or commentary draft (`str`).
- `export_docx(source, *, template="interlinear", ...)` emits a Word `.docx`
  archive (`bytes`) with polytonic Greek Unicode support.
- `export_bibtex(source, *, ...)` emits BibTeX citations (`str`) for the passage
  source and (optionally) `pyaegean`.
- `export_scholarly_handout(source, *, fmt, template="interlinear", output=None, ...)`
  dispatches across `fmt` in `("latex", "markdown", "docx", "bibtex")` and
  optionally writes atomically to `output`.

Both `"interlinear"` (token-by-token reading table) and `"commentary"`
(verse/block prose commentary with construction notes) templates are supported
across LaTeX, Markdown, and DOCX. From the CLI, run
`aegean greek handout` (`--format`, `--template`, `--with-constructions`, `-o`).

::: aegean.io
