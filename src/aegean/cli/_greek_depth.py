"""Philology and syntax depth commands for ``aegean greek``.

Exposes deterministic grammatical construction recognition, dependency and
clause-indentation diagramming, exploratory cross-sentence discourse tracking,
structural syntactic search, verb valency profiling and cross-register
comparison, and scholarly handout export (LaTeX, Markdown, DOCX, BibTeX).
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any, Literal, cast

import typer

from ._common import (
    JSON_OPT,
    RESULT_OPT,
    emit_result,
    fail,
    load_corpus,
    read_text,
    table,
    writing,
)

_NEURAL_OPT = typer.Option(
    False,
    "--neural",
    help="Activate the joint neural pipeline (~179 MB model, \\[neural] extra).",
)
_PARSER_OPT = typer.Option(
    False,
    "--parser",
    help="Activate the pure-Python arc-eager parser (trains on first use).",
)

_CONLLU_SUFFIXES: frozenset[str] = frozenset({".conllu", ".conll", ".conll-u"})
_SQLITE_SUFFIXES: frozenset[str] = frozenset({".db", ".sqlite", ".sqlite3"})
_SQLITE_MAGIC = b"SQLite format 3\x00"
_SENTENCE_END_PUNCT: frozenset[str] = frozenset({".", ";", "\u037e", "?", "!"})
_DIAGRAM_MODES: tuple[str, ...] = ("arcs", "clauses", "text", "html")
_DIAGRAM_THEMES: tuple[str, ...] = ("light", "dark", "print")


def _clean_ann(value: Any) -> str:
    """Return a trimmed annotation string, mapping None and '_' to ''."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text == "_" else text


def _parse_head(raw: Any) -> int | None:
    """Parse a non-negative integer dependency head from int or string annotations."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 0 else None
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or stripped == "_":
            return None
        try:
            parsed = int(stripped)
        except ValueError:
            return None
        return parsed if parsed >= 0 else None
    return None


def _parse_positive_int(raw: Any) -> int | None:
    """Parse a strictly positive integer token index when present."""
    val = _parse_head(raw)
    return val if val is not None and val > 0 else None


def _ends_sentence(text: str, kind: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if kind == "punct" and stripped in _SENTENCE_END_PUNCT:
        return True
    return stripped[-1] in _SENTENCE_END_PUNCT


def _split_chunk_on_punct(chunk: list[Any]) -> list[list[Any]]:
    heads = [_parse_head((tok.annotations or {}).get("head")) for tok in chunk]
    root_count = sum(1 for h in heads if h == 0)
    parsed_count = sum(1 for h in heads if h is not None)
    if parsed_count > 0 and root_count <= 1:
        return [chunk]
    out: list[list[Any]] = []
    current: list[Any] = []
    for tok in chunk:
        current.append(tok)
        kind_val = tok.kind.value if hasattr(tok.kind, "value") else str(tok.kind)
        if _ends_sentence(tok.text, kind_val):
            out.append(current)
            current = []
    if current:
        out.append(current)
    return out


def _tokens_to_dicts(chunk: list[Any]) -> list[dict[str, Any]]:
    dep_indices = [
        _parse_positive_int((tok.annotations or {}).get("dependency_index"))
        for tok in chunk
    ]
    use_dep_idx = (
        all(idx is not None for idx in dep_indices)
        and len(set(dep_indices)) == len(chunk)
    )
    rows: list[dict[str, Any]] = []
    for pos, tok in enumerate(chunk, start=1):
        ann = tok.annotations or {}
        dep_idx = dep_indices[pos - 1]
        tok_id = dep_idx if (use_dep_idx and dep_idx is not None) else pos
        lemma = _clean_ann(ann.get("lemma"))
        upos = _clean_ann(ann.get("upos") or ann.get("pos")).upper()
        xpos = _clean_ann(ann.get("xpos") or ann.get("postag"))
        feats = _clean_ann(ann.get("feats"))
        morph = _clean_ann(ann.get("morph"))
        if not upos and morph:
            from aegean.scripts.greek.nt import robinson_to_upos

            upos = robinson_to_upos(morph)
        if not upos and hasattr(tok.kind, "value") and tok.kind.value == "punct":
            upos = "PUNCT"
        head = _parse_head(ann.get("head"))
        deprel = _clean_ann(ann.get("deprel") or ann.get("relation"))
        gloss = _clean_ann(ann.get("gloss"))
        row: dict[str, Any] = {
            "id": tok_id,
            "form": tok.text,
            "text": tok.text,
            "lemma": lemma,
            "upos": upos,
            "xpos": xpos,
            "feats": feats,
            "head": head,
            "deprel": deprel,
            "relation": deprel,
        }
        if morph:
            row["morph"] = morph
        if gloss:
            row["gloss"] = gloss
        rows.append(row)
    return rows


def _extract_corpus_sentences(corpus: Any) -> list[list[dict[str, Any]]]:
    """Extract sentence token-dict lists from a loaded Corpus or Document."""
    docs = corpus.documents if hasattr(corpus, "documents") else [corpus]
    sentences: list[list[dict[str, Any]]] = []
    for doc in docs:
        toks = list(doc.tokens)
        if not toks:
            continue
        has_dep_sent_id = any(
            isinstance((t.annotations or {}).get("dependency_sentence_id"), str)
            and str((t.annotations or {}).get("dependency_sentence_id")).strip()
            for t in toks
        )
        if has_dep_sent_id:
            groups: list[tuple[bool, list[Any]]] = []
            cur_key: str | None = None
            cur_items: list[Any] = []
            for tok in toks:
                raw_sid = (tok.annotations or {}).get("dependency_sentence_id")
                sid = str(raw_sid).strip() if isinstance(raw_sid, str) and raw_sid.strip() else ""
                if not sid:
                    if cur_key is not None and cur_key != "":
                        groups.append((True, cur_items))
                        cur_items = []
                    cur_key = ""
                    cur_items.append(tok)
                else:
                    if cur_key is not None and sid != cur_key:
                        groups.append((cur_key != "", cur_items))
                        cur_items = []
                    cur_key = sid
                    cur_items.append(tok)
            if cur_items:
                groups.append((bool(cur_key), cur_items))
            for explicit, chunk in groups:
                if explicit:
                    sentences.append(_tokens_to_dicts(chunk))
                else:
                    for sub in _split_chunk_on_punct(chunk):
                        sentences.append(_tokens_to_dicts(sub))
            continue

        distinct_lines = {t.line_no for t in toks if t.line_no is not None}
        if len(distinct_lines) > 1:
            line_chunks: list[list[Any]] = []
            cur_line = toks[0].line_no
            buf: list[Any] = []
            for tok in toks:
                if tok.line_no != cur_line and buf:
                    line_chunks.append(buf)
                    buf = []
                    cur_line = tok.line_no
                buf.append(tok)
            if buf:
                line_chunks.append(buf)
            for chunk in line_chunks:
                for sub in _split_chunk_on_punct(chunk):
                    sentences.append(_tokens_to_dicts(sub))
            continue

        for sub in _split_chunk_on_punct(toks):
            sentences.append(_tokens_to_dicts(sub))
    return sentences


def _records_to_sentence_dicts(records: list[Any]) -> list[list[dict[str, Any]]]:
    by_sent: dict[int, list[dict[str, Any]]] = {}
    for rec in records:
        by_sent.setdefault(rec.sentence, []).append(
            {
                "id": rec.index,
                "form": rec.text,
                "text": rec.text,
                "lemma": rec.lemma,
                "upos": rec.upos,
                "xpos": rec.xpos or "",
                "feats": rec.feats or "",
                "head": rec.head,
                "deprel": rec.relation or "",
                "relation": rec.relation or "",
            }
        )
    return [by_sent[k] for k in sorted(by_sent)]


def _load_parsed_sentences(
    text: str | None,
    *,
    source: str | None = None,
    neural: bool = False,
    parser: bool = False,
    allow_unparsed: bool = False,
) -> list[Any]:
    """Load parsed Greek sentences from CoNLL-U, a corpus/DB source, or raw text."""
    from aegean import greek

    from . import _greek

    if text is not None and source is not None:
        raise fail("pass either TEXT or --source, not both")
    if text is None and source is None:
        raise fail("provide Greek TEXT (or '-' for stdin) or --source <file|corpus>")

    if source is not None:
        path = Path(source)
        if path.suffix.lower() in _CONLLU_SUFFIXES:
            if not path.exists():
                raise fail(f"CoNLL-U file not found: {source}")
            try:
                ud_sents = list(greek.load_conllu(path))
            except (OSError, UnicodeError, ValueError) as exc:
                raise fail(f"could not load CoNLL-U file {source!r}: {exc}") from None
            if not ud_sents:
                raise fail(f"no sentences found in {source!r}")
            return ud_sents
        corpus = load_corpus(source)
        sents = _extract_corpus_sentences(corpus)
        if not sents:
            raise fail(f"no tokens found in {source!r}")
        return sents

    assert text is not None
    raw = read_text(text)
    if not raw.strip():
        raise fail("input text is empty")
    _greek._activate(neural=neural, parser=parser)
    try:
        records = greek.pipeline(raw, parse=True)
    except greek.ParserNotLoadedError:
        if allow_unparsed:
            records = greek.pipeline(raw, parse=False)
        else:
            raise fail(
                "no parser active; pass --neural (recommended), --parser, "
                "or --source <file.conllu|.db>"
            ) from None
    except (greek.NeuralInputTooLongError, greek.NeuralWindowingError, ValueError) as exc:
        raise fail(str(exc)) from None
    sents = _records_to_sentence_dicts(records)
    if not sents:
        raise fail("input text produced no tokens")
    return sents


def _resolve_syntax_source(spec: str, *, offline: bool = False) -> Any:
    """Resolve a syntactic search or valency source to a Path (SQLite/CoNLL-U) or Corpus."""
    from aegean.greek.syntactic_search import _resolve_prebuilt_syntax_key, syntax_db_path

    path = Path(spec)
    suffix = path.suffix.lower()
    if suffix in _CONLLU_SUFFIXES:
        if not path.exists():
            raise fail(f"CoNLL-U file not found: {spec}")
        return path
    if suffix in _SQLITE_SUFFIXES:
        if not path.exists():
            raise fail(f"database not found: {spec}")
        return path
    if path.exists() and path.is_file():
        try:
            with path.open("rb") as fh:
                magic = fh.read(len(_SQLITE_MAGIC))
        except OSError as exc:
            raise fail(f"could not open source {spec!r}: {exc}") from None
        if magic == _SQLITE_MAGIC:
            return path
    prebuilt_key = _resolve_prebuilt_syntax_key(spec)
    if prebuilt_key is not None:
        try:
            return syntax_db_path(prebuilt_key, offline=offline)
        except (FileNotFoundError, OSError, ValueError) as exc:
            raise fail(str(exc)) from None
    if spec == "ddbdp":
        from ._db import _resolve_db

        return _resolve_db(path)
    return load_corpus(spec)


def _format_grammar_refs(smyth_ref: str, bdf_ref: str) -> str:
    parts = [p for p in (smyth_ref, bdf_ref) if p]
    return " / ".join(parts)


def _parse_labeled_source(spec: str, used_labels: set[str]) -> tuple[str, str]:
    """Split ``LABEL=PATH`` into ``(label, path)`` or derive a unique label from ``PATH``."""
    raw = spec.strip()
    if not raw:
        raise fail("empty --source value")
    if "=" in raw and not Path(raw).exists():
        label_part, _, target_part = raw.partition("=")
        label = label_part.strip()
        target = target_part.strip()
        if not label or not target:
            raise fail(f"invalid labeled source {spec!r}; expected LABEL=PATH")
    else:
        target = raw
        p = Path(target)
        label = p.stem if p.suffix else target
        if not label:
            label = target
    base = label
    suffix = 2
    while label in used_labels:
        label = f"{base}#{suffix}"
        suffix += 1
    used_labels.add(label)
    return label, target


def _write_text_atomic(output: Path, content: str) -> None:
    from aegean._atomic import atomic_path

    with writing(output):
        with atomic_path(output) as tmp:
            tmp.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {output}", file=sys.stderr)


# ── Commands ─────────────────────────────────────────────────────────────────


def constructions_cmd(
    text: str | None = typer.Argument(
        None,
        help="Greek text ('-' reads stdin). Omit when using --source or --list-kinds.",
    ),
    source: str | None = typer.Option(
        None,
        "--source",
        "-s",
        help="Parsed input: .conllu file, .db/.sqlite/.json corpus, or registered corpus ID.",
    ),
    kinds: list[str] | None = typer.Option(
        None,
        "--kind",
        help="Filter to specific construction kind(s) (repeatable or comma-separated; see --list-kinds).",
    ),
    list_kinds: bool = typer.Option(
        False,
        "--list-kinds",
        help="List all 23 recognized Ancient Greek construction kinds with Smyth and BDF references.",
    ),
    neural: bool = _NEURAL_OPT,
    parser: bool = _PARSER_OPT,
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Recognize canonical Ancient Greek grammatical constructions with Smyth and BDF citations."""
    from aegean.greek.constructions import CONSTRUCTION_CATALOG, recognize_constructions

    if list_kinds:
        catalog_rows = [
            {
                "kind": kind,
                "label": meta["label"],
                "category": meta["category"],
                "smyth_ref": meta["smyth_ref"],
                "bdf_ref": meta["bdf_ref"],
                "description": meta["description"],
            }
            for kind, meta in CONSTRUCTION_CATALOG.items()
        ]
        if emit_result(catalog_rows, json_output=json_out, output=output):
            return
        table(
            f"Greek Grammatical Constructions ({len(catalog_rows)})",
            ["Kind", "Label", "Category", "Smyth / BDF", "Description"],
            [
                [
                    row["kind"],
                    row["label"],
                    row["category"],
                    _format_grammar_refs(row["smyth_ref"], row["bdf_ref"]),
                    row["description"],
                ]
                for row in catalog_rows
            ],
        )
        return

    requested_kinds: list[str] | None = None
    if kinds:
        parsed_kinds: list[str] = []
        for entry in kinds:
            for item in entry.split(","):
                cleaned = item.strip()
                if cleaned:
                    if cleaned not in CONSTRUCTION_CATALOG:
                        raise fail(
                            f"unknown construction kind {cleaned!r}; pass --list-kinds to list valid kinds"
                        )
                    if cleaned not in parsed_kinds:
                        parsed_kinds.append(cleaned)
        requested_kinds = parsed_kinds or None

    sents = _load_parsed_sentences(text, source=source, neural=neural, parser=parser)
    all_rows: list[dict[str, Any]] = []
    for sent_idx, sent in enumerate(sents, start=1):
        try:
            matches = recognize_constructions(sent, kinds=requested_kinds)
        except (ValueError, TypeError) as exc:
            raise fail(str(exc)) from None
        for match in matches:
            row = match.to_dict()
            row["sentence"] = sent_idx
            all_rows.append(row)

    payload = {
        "sentence_count": len(sents),
        "count": len(all_rows),
        "constructions": all_rows,
    }
    if emit_result(payload, json_output=json_out, output=output):
        return
    if not all_rows:
        print(f"no grammatical constructions recognized in {len(sents)} sentence(s)")
        return
    table(
        f"Recognized Constructions ({len(all_rows)} in {len(sents)} sentence(s))",
        ["Kind", "Label", "Smyth / BDF", "Span", "Explanation"],
        [
            [
                row["kind"],
                row["label"],
                _format_grammar_refs(row["smyth_ref"], row["bdf_ref"]),
                row["span_text"],
                row["explanation"],
            ]
            for row in all_rows
        ],
    )


def diagram_cmd(
    text: str | None = typer.Argument(
        None,
        help="Greek text ('-' reads stdin). Omit when passing --source.",
    ),
    source: str | None = typer.Option(
        None,
        "--source",
        "-s",
        help="Parsed input: .conllu file, .db/.sqlite/.json corpus, or registered corpus ID.",
    ),
    sentence: int = typer.Option(
        1,
        "--sentence",
        help="1-based sentence index to diagram.",
    ),
    mode: str = typer.Option(
        "arcs",
        "--mode",
        help="Output diagram view: arcs (SVG), clauses (SVG), text (outline), or html.",
    ),
    theme: str = typer.Option(
        "light",
        "--theme",
        help="Visual palette for SVG/HTML output: light, dark, or print.",
    ),
    no_constructions: bool = typer.Option(
        False,
        "--no-constructions",
        help="Skip automatic grammatical construction recognition overlays.",
    ),
    neural: bool = _NEURAL_OPT,
    parser: bool = _PARSER_OPT,
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write rendered SVG/HTML/text atomically to FILE instead of stdout.",
    ),
) -> None:
    """Render SVG dependency arcs, clause-indentation diagrams, text outlines, or standalone HTML."""
    from aegean.greek.constructions import recognize_constructions
    from aegean.greek.diagrams import (
        render_clause_diagram_svg,
        render_clause_diagram_text,
        render_dependency_svg,
        render_sentence_html,
    )

    mode_norm = mode.strip().lower()
    if mode_norm not in _DIAGRAM_MODES:
        raise fail(f"invalid --mode {mode!r}; expected one of {', '.join(_DIAGRAM_MODES)}")
    theme_norm = theme.strip().lower()
    if theme_norm not in _DIAGRAM_THEMES:
        raise fail(f"invalid --theme {theme!r}; expected one of {', '.join(_DIAGRAM_THEMES)}")
    if sentence < 1:
        raise fail("--sentence must be >= 1")

    sents = _load_parsed_sentences(text, source=source, neural=neural, parser=parser)
    if sentence > len(sents):
        raise fail(f"--sentence {sentence} out of range (source has {len(sents)} sentence(s))")
    target = sents[sentence - 1]

    constructions = [] if no_constructions else recognize_constructions(target)
    theme_lit = cast(Literal["light", "dark", "print"], theme_norm)
    try:
        if mode_norm == "arcs":
            rendered = render_dependency_svg(target, constructions=constructions, theme=theme_lit)
        elif mode_norm == "clauses":
            rendered = render_clause_diagram_svg(target, constructions=constructions, theme=theme_lit)
        elif mode_norm == "text":
            rendered = render_clause_diagram_text(target, constructions=constructions)
        else:
            rendered = render_sentence_html(target, constructions=constructions, theme=theme_lit)
    except (ValueError, TypeError) as exc:
        raise fail(str(exc)) from None

    if output is not None:
        _write_text_atomic(output, rendered)
        return
    sys.stdout.write(rendered)
    if not rendered.endswith("\n"):
        sys.stdout.write("\n")


def discourse_cmd(
    text: str | None = typer.Argument(
        None,
        help="Greek passage ('-' reads stdin). Omit when passing --source.",
    ),
    source: str | None = typer.Option(
        None,
        "--source",
        "-s",
        help="Parsed input: .conllu file, .db/.sqlite/.json corpus, or registered corpus ID.",
    ),
    max_distance: int = typer.Option(
        5,
        "--max-distance",
        help="Maximum sentence lookback distance for pro-drop and anaphora linking.",
    ),
    neural: bool = _NEURAL_OPT,
    parser: bool = _PARSER_OPT,
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Run exploratory rule-based pro-drop, anaphora, and entity-chain tracking across sentences."""
    from aegean.greek.discourse import render_discourse_report, track_discourse

    if max_distance < 1:
        raise fail("--max-distance must be >= 1")

    sents = _load_parsed_sentences(
        text,
        source=source,
        neural=neural,
        parser=parser,
        allow_unparsed=True,
    )
    try:
        analysis = track_discourse(sents, max_sentence_distance=max_distance)
    except (ValueError, TypeError) as exc:
        raise fail(str(exc)) from None

    payload = analysis.to_dict()
    if emit_result(payload, json_output=json_out, output=output):
        return
    print(render_discourse_report(analysis))


def syntax_search_cmd(
    query: str | None = typer.Argument(
        None,
        help="Structural syntactic query or @named_pattern (optional with --list-patterns / --list-corpora).",
    ),
    source: str | None = typer.Option(
        None,
        "--source",
        "-s",
        help="Parsed source: .db/.sqlite, .conllu, .json corpus, prebuilt syntax corpus (nt-syntax, lxx-syntax, classical-core-syntax), or corpus ID.",
    ),
    limit: int = typer.Option(
        50,
        "--limit",
        "--top",
        min=0,
        help="Maximum matches to return; 0 = all.",
    ),
    offset: int = typer.Option(
        0,
        "--offset",
        min=0,
        help="Number of initial matches to skip.",
    ),
    period: str | None = typer.Option(
        None,
        "--period",
        help="Filter documents by metadata period.",
    ),
    site: str | None = typer.Option(
        None,
        "--site",
        help="Filter documents by metadata site.",
    ),
    doc_id: str | None = typer.Option(
        None,
        "--doc-id",
        help="Filter matches to one document ID.",
    ),
    no_index: bool = typer.Option(
        False,
        "--no-index",
        help="Bypass any materialized SQLite syntactic index and scan tokens directly.",
    ),
    offline: bool = typer.Option(
        False,
        "--offline",
        help="Require locally cached prebuilt syntax databases without contacting the network.",
    ),
    list_patterns: bool = typer.Option(
        False,
        "--list-patterns",
        help="List all 9 named scholarly syntactic patterns and exit.",
    ),
    list_corpora: bool = typer.Option(
        False,
        "--list-corpora",
        help="List canonical pre-parsed syntactic databases and their local cache status.",
    ),
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Search parsed Greek corpora for morpho-syntactic dependency tree patterns."""
    from aegean.greek.syntactic_search import (
        list_named_patterns,
        search_syntax,
        syntax_db_status,
    )

    if list_patterns:
        patterns = list_named_patterns()
        rows = [{"pattern": f"@{p['name']}", **p} for p in patterns]
        if emit_result(rows, json_output=json_out, output=output):
            return
        table(
            f"Named Syntactic Patterns ({len(rows)})",
            ["Pattern", "Reference", "Description", "Query"],
            [
                [r["pattern"], r["reference"], r["description"], r["query"]]
                for r in rows
            ],
        )
        return

    if list_corpora:
        status_map = syntax_db_status()
        rows_list = list(status_map.values())
        if emit_result(rows_list, json_output=json_out, output=output):
            return
        table(
            f"Pre-parsed Syntactic Databases ({len(rows_list)})",
            ["Corpus", "Dataset", "Schema", "Status", "Index"],
            [
                [
                    str(r["key"]),
                    str(r["dataset"]),
                    str(r["schema"]),
                    "installed" if r["installed"] else "not installed",
                    str(r["index_state"] or "-"),
                ]
                for r in rows_list
            ],
        )
        return

    if not query or not query.strip():
        raise fail("provide a syntax QUERY (or pass --list-patterns / --list-corpora)")
    if not source:
        raise fail("--source is required (pass a .db, .conllu, prebuilt name like nt-syntax, or corpus ID)")
    if limit < 0:
        raise fail("--limit must be >= 0")
    if offset < 0:
        raise fail("--offset must be >= 0")

    resolved = _resolve_syntax_source(source, offline=offline)
    try:
        matches = search_syntax(
            resolved,
            query,
            limit=limit,
            offset=offset,
            period=period,
            site=site,
            doc_id=doc_id,
            use_index=not no_index,
            offline=offline,
        )
    except (FileNotFoundError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
        raise fail(str(exc)) from None

    payload = {
        "query": query,
        "source": source,
        "count": len(matches),
        "matches": [m.to_dict() for m in matches],
    }
    if emit_result(payload, json_output=json_out, output=output):
        return
    if not matches:
        print(f"no matches for {query!r}")
        return

    table_rows: list[list[str]] = []
    for match in matches:
        by_idx = {int(t["index"]): str(t["form"]) for t in match.tokens if "index" in t and "form" in t}
        matched_tokens = ", ".join(by_idx.get(i, str(i)) for i in match.matched_indices)
        table_rows.append([match.doc_id, match.sentence_id, matched_tokens, match.snippet])
    table(
        f"Syntactic matches for {query!r} ({len(matches)})",
        ["Doc", "Sentence", "Matched Tokens", "Snippet"],
        table_rows,
    )


def valency_cmd(
    lemma: str = typer.Argument(
        ...,
        help="Greek verb lemma to profile (diacritic- and final-sigma-insensitive).",
    ),
    more_sources: list[str] | None = typer.Argument(
        None,
        help="Optional additional sources (PATH or LABEL=PATH) for cross-corpus comparison.",
    ),
    sources: list[str] | None = typer.Option(
        None,
        "--source",
        "-s",
        help="Parsed source as PATH, prebuilt name (nt-syntax, lxx-syntax, classical-core-syntax), or LABEL=SOURCE (repeat to compare).",
    ),
    compare: bool = typer.Option(
        False,
        "--compare",
        help="Compare valency distributions across 2+ sources (automatic when 2+ sources are given).",
    ),
    max_examples: int = typer.Option(
        3,
        "--max-examples",
        help="Maximum example snippets to retain per valency frame.",
    ),
    offline: bool = typer.Option(
        False,
        "--offline",
        help="Require locally cached prebuilt syntax databases without contacting the network.",
    ),
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Profile verb complementation frames in one corpus or compare registers across corpora."""
    from aegean.greek.syntactic_search import compare_valency, profile_valency

    if max_examples < 0:
        raise fail("--max-examples must be >= 0")

    all_specs = list(sources or []) + list(more_sources or [])
    if not all_specs:
        raise fail("--source is required (pass PATH or LABEL=PATH; repeat to compare corpora)")
    if compare and len(all_specs) < 2:
        raise fail("--compare requires at least 2 sources")

    used_labels: set[str] = set()
    labeled_specs = [_parse_labeled_source(spec, used_labels) for spec in all_specs]
    resolved_sources = {
        label: _resolve_syntax_source(target, offline=offline) for label, target in labeled_specs
    }

    if len(labeled_specs) >= 2:
        try:
            comp = compare_valency(lemma, resolved_sources, max_examples=max_examples)
        except (FileNotFoundError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
            raise fail(str(exc)) from None
        payload = comp.to_dict()
        if emit_result(payload, json_output=json_out, output=output):
            return
        labels = list(comp.profiles.keys())
        totals_summary = ", ".join(
            f"{lbl}: n={comp.profiles[lbl].total_occurrences}" for lbl in labels
        )
        if all(prof.total_occurrences == 0 for prof in comp.profiles.values()):
            print(f"no verbal occurrences of {lemma!r} found ({totals_summary})")
            return
        div_by_sig = {str(row["signature"]): row for row in comp.divergent_frames}
        ordered_sigs = list(div_by_sig.keys()) + [
            sig for sig in comp.frame_matrix if sig not in div_by_sig
        ]
        counts_by_label = {
            lbl: {frame.signature: frame.count for frame in prof.frames}
            for lbl, prof in comp.profiles.items()
        }
        rows: list[list[str]] = []
        for sig in ordered_sigs:
            shares = comp.frame_matrix.get(sig, {})
            div = div_by_sig.get(sig)
            row_cells = [sig]
            for lbl in labels:
                sh = shares.get(lbl, 0.0)
                cnt = counts_by_label[lbl].get(sig, 0)
                row_cells.append(f"{sh * 100:.1f}% ({cnt})")
            if div is not None:
                row_cells.append(f"{float(div['max_share_delta']) * 100:.1f}pp")
                row_cells.append(f"{float(div['g2']):.2f}")
                row_cells.append(f"{float(div['p_value']):.4f}")
            else:
                row_cells.extend(["0.0pp", "0.00", "1.0000"])
            rows.append(row_cells)
        table(
            f"Valency comparison: {comp.lemma} ({totals_summary})",
            ["Frame", *labels, "Delta", "G2", "p"],
            rows,
        )
        return

    only_label, _only_target = labeled_specs[0]
    try:
        prof = profile_valency(
            resolved_sources[only_label],
            lemma,
            max_examples=max_examples,
            label=only_label,
        )
    except (FileNotFoundError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
        raise fail(str(exc)) from None
    payload = prof.to_dict()
    if emit_result(payload, json_output=json_out, output=output):
        return
    if prof.total_occurrences == 0:
        print(f"no verbal occurrences of {lemma!r} found in {only_label}")
        return
    table(
        f"Valency profile: {prof.lemma} ({prof.label}, n={prof.total_occurrences})",
        ["Frame", "Count", "Share", "Example"],
        [
            [
                frame.signature,
                str(frame.count),
                f"{frame.share * 100:.1f}%",
                str(frame.examples[0]["snippet"]) if frame.examples else "",
            ]
            for frame in prof.frames
        ],
    )


def _build_handout_from_ud(ud_sents: list[Any], *, default_title: str) -> dict[str, Any]:
    return {
        "title": default_title,
        "sentences": [
            {
                "index": idx,
                "ref": sent.sent_id or f"S{idx + 1}",
                "label": sent.sent_id or f"Sentence {idx + 1}",
                "text": sent.text or " ".join(tok.form for tok in sent.tokens),
                "tokens": [
                    {
                        "id": tok.id,
                        "text": tok.form,
                        "form": tok.form,
                        "lemma": "" if tok.lemma == "_" else tok.lemma,
                        "upos": "" if tok.upos == "_" else tok.upos,
                        "xpos": "" if tok.xpos == "_" else tok.xpos,
                        "feats": "" if tok.feats == "_" else tok.feats,
                        "head": tok.head,
                        "deprel": "" if tok.deprel == "_" else tok.deprel,
                    }
                    for tok in sent.tokens
                ],
            }
            for idx, sent in enumerate(ud_sents)
        ],
    }


def _collect_handout_constructions(sents: list[Any]) -> list[dict[str, Any]]:
    from aegean.greek.constructions import recognize_constructions

    detected: list[dict[str, Any]] = []
    for idx, sent in enumerate(sents):
        for match in recognize_constructions(sent):
            item = match.to_dict()
            item["sentence_index"] = idx
            detected.append(item)
    return detected


def handout_cmd(
    source: str | None = typer.Argument(
        None,
        help="Source passage: .db/.json/.conllu file or corpus ID (omit when passing --text).",
    ),
    text: str | None = typer.Option(
        None,
        "--text",
        help="Inline Greek text ('-' reads stdin) instead of SOURCE.",
    ),
    fmt: str = typer.Option(
        "markdown",
        "--format",
        "-f",
        help="Output format: latex, markdown, docx, or bibtex.",
    ),
    template: str = typer.Option(
        "interlinear",
        "--template",
        "-t",
        help="Handout layout template: interlinear or commentary.",
    ),
    title: str = typer.Option(
        "",
        "--title",
        help="Override the exported handout title.",
    ),
    citation: str = typer.Option(
        "",
        "--citation",
        help="Override the passage bibliographic citation.",
    ),
    with_constructions: bool = typer.Option(
        False,
        "--with-constructions",
        help="Recognize grammatical constructions and attach them to the handout.",
    ),
    neural: bool = _NEURAL_OPT,
    parser: bool = _PARSER_OPT,
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Destination file path (required for --format docx).",
    ),
) -> None:
    """Export an annotated Greek passage to LaTeX, Markdown, DOCX, or BibTeX."""
    from aegean import greek
    from aegean.io.scholarly_export import (
        SCHOLARLY_FORMATS,
        SCHOLARLY_TEMPLATES,
        export_scholarly_handout,
    )

    from . import _greek

    fmt_norm = fmt.strip().lower()
    if fmt_norm not in SCHOLARLY_FORMATS:
        raise fail(
            f"unsupported --format {fmt!r}; expected one of {', '.join(SCHOLARLY_FORMATS)}"
        )
    tpl_norm = template.strip().lower()
    if tpl_norm not in SCHOLARLY_TEMPLATES:
        raise fail(
            f"unsupported --template {template!r}; expected one of {', '.join(SCHOLARLY_TEMPLATES)}"
        )
    if fmt_norm == "docx" and output is None:
        raise fail("docx format requires --output / -o <file.docx>")
    if source is not None and text is not None:
        raise fail("pass either SOURCE or --text, not both")
    if source is None and text is None:
        raise fail("provide a SOURCE (.db/.json/.conllu or corpus ID) or --text")

    passage_source: Any
    constructions: list[dict[str, Any]] = []

    if text is not None:
        raw = read_text(text)
        if not raw.strip():
            raise fail("input text is empty")
        _greek._activate(neural=neural, parser=parser)
        try:
            records = greek.pipeline(raw, parse=True)
        except greek.ParserNotLoadedError:
            records = greek.pipeline(raw, parse=False)
        except (greek.NeuralInputTooLongError, greek.NeuralWindowingError, ValueError) as exc:
            raise fail(str(exc)) from None
        sents = _records_to_sentence_dicts(records)
        if not sents:
            raise fail("input text produced no tokens")
        passage_source = {
            "title": title or "Greek Passage",
            "sentences": [
                {
                    "index": idx,
                    "ref": f"S{idx + 1}",
                    "label": f"Sentence {idx + 1}",
                    "text": " ".join(tok["form"] for tok in sent),
                    "tokens": sent,
                }
                for idx, sent in enumerate(sents)
            ],
        }
        if with_constructions:
            constructions = _collect_handout_constructions(sents)
    else:
        assert source is not None
        path = Path(source)
        if path.suffix.lower() in _CONLLU_SUFFIXES:
            if not path.exists():
                raise fail(f"CoNLL-U file not found: {source}")
            try:
                ud_sents = list(greek.load_conllu(path))
            except (OSError, UnicodeError, ValueError) as exc:
                raise fail(f"could not load CoNLL-U file {source!r}: {exc}") from None
            if not ud_sents:
                raise fail(f"no sentences found in {source!r}")
            passage_source = _build_handout_from_ud(ud_sents, default_title=title or path.stem)
            if with_constructions:
                constructions = _collect_handout_constructions(ud_sents)
        else:
            corpus = load_corpus(source)
            passage_source = corpus
            if with_constructions:
                constructions = _collect_handout_constructions(_extract_corpus_sentences(corpus))

    try:
        if output is not None:
            with writing(output):
                export_scholarly_handout(
                    passage_source,
                    fmt=fmt_norm,
                    template=tpl_norm,
                    output=output,
                    title=title,
                    citation=citation,
                    constructions=constructions,
                )
            print(f"wrote {output}", file=sys.stderr)
            return
        rendered = export_scholarly_handout(
            passage_source,
            fmt=fmt_norm,
            template=tpl_norm,
            output=None,
            title=title,
            citation=citation,
            constructions=constructions,
        )
    except (ValueError, TypeError, OSError) as exc:
        raise fail(str(exc)) from None

    assert isinstance(rendered, str)
    sys.stdout.write(rendered)
    if not rendered.endswith("\n"):
        sys.stdout.write("\n")


def embed_cmd(
    texts: list[str] = typer.Argument(
        ...,
        help="One or more Greek or English passages to embed ('-' reads one passage from stdin).",
    ),
    dim: int = typer.Option(
        768,
        "--dim",
        min=1,
        help="Matryoshka embedding dimension (128, 256, 384, or 768).",
    ),
    compare: bool = typer.Option(
        False,
        "--compare",
        help="Compute pairwise cosine similarities between the provided passages.",
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Require locally cached grc-embed weights without network."
    ),
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Compute dense Ancient Greek / cross-lingual embeddings or similarity via grc-embed-v1."""
    from aegean.greek.embed import embed_texts

    resolved_texts: list[str] = []
    for raw in texts:
        val = read_text(raw) if raw == "-" else raw
        if not val.strip():
            raise fail("input text must be non-empty")
        resolved_texts.append(val)

    try:
        vecs = embed_texts(resolved_texts, dim=dim, offline=offline)
    except Exception as exc:
        raise fail(str(exc)) from None

    n = len(resolved_texts)
    sim_matrix: list[list[float]] | None = None
    if compare or n == 2:
        mat = vecs @ vecs.T
        sim_matrix = [[round(float(mat[i, j]), 4) for j in range(n)] for i in range(n)]

    payload: dict[str, Any] = {
        "count": n,
        "dim": int(vecs.shape[1]),
        "texts": resolved_texts,
        "embeddings": [[round(float(v), 6) for v in row] for row in vecs],
    }
    if sim_matrix is not None:
        payload["similarity_matrix"] = sim_matrix

    if emit_result(payload, json_output=json_out, output=output):
        return

    if sim_matrix is not None and n >= 2:
        rows = [
            [f"[{i}] {resolved_texts[i][:45]}", f"[{j}] {resolved_texts[j][:45]}", f"{sim_matrix[i][j]:.4f}"]
            for i in range(n)
            for j in range(i + 1, n)
        ]
        table(f"grc-embed-v1 cosine similarity ({vecs.shape[1]}d)", ["text A", "text B", "cosine"], rows)
        return

    rows = [
        [
            str(i),
            resolved_texts[i][:60],
            f"{vecs.shape[1]}d",
            ", ".join(f"{float(x):.4f}" for x in vecs[i, :4]) + ", …",
        ]
        for i in range(n)
    ]
    table(f"grc-embed-v1 embeddings ({vecs.shape[1]}d)", ["#", "text", "dim", "head"], rows)


def parallels_cmd(
    passage: str = typer.Argument(
        ...,
        help="Greek or English passage ('-' reads stdin) to search for intertextual parallels.",
    ),
    target: list[str] = typer.Option(
        ["nt"],
        "--target",
        "-t",
        help="Target corpus/corpora to search (repeatable: nt, lxx, bible, apostolic-fathers, chrysostom, classical-greek, or local file).",
    ),
    top_k: int = typer.Option(
        10,
        "--top",
        "--limit",
        "-n",
        min=0,
        help="Maximum parallel passages to return (0 = all above --min-similarity).",
    ),
    dim: int = typer.Option(
        256, "--dim", min=1, help="Matryoshka vector index dimension (128, 256, 384, or 768)."
    ),
    min_similarity: float = typer.Option(
        0.25, "--min-similarity", help="Minimum cosine similarity threshold."
    ),
    book: str | None = typer.Option(
        None, "--book", "-b", help="Optional book or Patrologia volume scope filter."
    ),
    edition: str | None = typer.Option(
        None, "--edition", "-e", help="NT edition when targeting nt / nt-editions."
    ),
    include_self: bool = typer.Option(
        False, "--include-self", help="Include exact normalized self-matches."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Use local cache only without network downloads."
    ),
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Find intertextual parallel passages across Greek corpora with stem-overlap diffs."""
    from aegean.greek.embed import find_parallels

    raw = read_text(passage) if passage == "-" else passage
    if not raw.strip():
        raise fail("passage must be non-empty")
    if top_k < 0:
        raise fail("--top must be >= 0")

    targets_arg: str | list[str] = target[0] if len(target) == 1 else list(target)
    try:
        hits = find_parallels(
            raw,
            targets_arg,
            top_k=top_k,
            dim=dim,
            min_similarity=min_similarity,
            exclude_self=not include_self,
            book=book,
            edition=edition,
            offline=offline,
        )
    except Exception as exc:
        raise fail(str(exc)) from None

    payload: dict[str, Any] = {
        "passage": raw,
        "targets": list(target),
        "dim": dim,
        "count": len(hits),
        "parallels": [h.to_dict() for h in hits],
    }
    if emit_result(payload, json_output=json_out, output=output):
        return

    if not hits:
        print(f"No parallels >= {min_similarity:.2f} found in {', '.join(target)}.")
        return

    rows = [
        [
            f"{h.source}:{h.ref}",
            f"{h.similarity:.4f}",
            f"{h.lexical_overlap * 100:.0f}%",
            ", ".join(h.shared_stems[:5]) or "—",
            h.snippet,
        ]
        for h in hits
    ]
    table(
        f"Intertextual parallels ({len(hits)} hit(s), {dim}d)",
        ["ref", "sim", "overlap", "shared stems", "snippet"],
        rows,
    )


def index_semantic_cmd(
    target: str | None = typer.Argument(
        None,
        help="Corpus id or local file to build/inspect a compact semantic vector sidecar index for.",
    ),
    dim: int = typer.Option(
        256, "--dim", min=1, help="Matryoshka index dimension (default 256: 512 B/passage in float16)."
    ),
    batch_size: int = typer.Option(32, "--batch-size", help="ONNX encoding batch size."),
    max_length: int = typer.Option(256, "--max-length", help="Maximum subword length per passage."),
    edition: str | None = typer.Option(
        None, "--edition", "-e", help="NT edition when indexing nt-editions."
    ),
    force: bool = typer.Option(False, "--force", help="Rebuild even if a fresh sidecar exists."),
    status: bool = typer.Option(
        False, "--status", help="Inspect semantic sidecar status (all cached sidecars if TARGET is omitted)."
    ),
    clear: bool = typer.Option(
        False, "--clear", help="Delete all cached semantic sidecar files under PYAEGEAN_CACHE/embed/."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Require locally cached corpus and grc-embed model."
    ),
    json_out: bool = JSON_OPT,
) -> None:
    """Build, inspect, or clear compact float16 semantic vector sidecar indexes."""
    from aegean.greek.embed import (
        _read_index_meta,
        build_semantic_index,
        clear_semantic_cache,
        embed_backend_info,
        semantic_index_status,
    )

    if clear:
        reclaimed = clear_semantic_cache()
        payload: dict[str, Any] = {"cleared": True, "bytes_reclaimed": reclaimed}
        if emit_result(payload, json_output=json_out, output=None):
            return
        print(f"Cleared semantic vector cache ({reclaimed:,} bytes reclaimed).")
        return

    if not target:
        if status:
            from aegean.data import cache_dir

            backend = embed_backend_info()
            embed_dir = cache_dir() / "embed"
            index_rows: list[dict[str, Any]] = []
            if embed_dir.is_dir():
                for p in sorted(embed_dir.glob("*.sqlite")):
                    meta = _read_index_meta(p) or {}
                    try:
                        nbytes = p.stat().st_size
                    except OSError:
                        nbytes = 0
                    index_rows.append(
                        {
                            "file": p.name,
                            "path": str(p),
                            "target": str(meta.get("source_label") or meta.get("target") or p.stem),
                            "rows": int(meta.get("rows") or 0),
                            "dim": int(meta.get("dim") or 0),
                            "model_id": str(meta.get("model_id") or ""),
                            "bytes": nbytes,
                        }
                    )
            overview: dict[str, Any] = {
                "backend": backend,
                "cache_dir": str(embed_dir),
                "count": len(index_rows),
                "indexes": index_rows,
            }
            if emit_result(overview, json_output=json_out, output=None):
                return
            if not index_rows:
                state_str = "ready offline" if backend.get("ready_offline") else (backend.get("install_hint") or "not ready")
                print(f"No cached semantic vector indexes in {embed_dir} (grc-embed-v1: {state_str}).")
                return
            table(
                f"Cached semantic vector indexes ({len(index_rows)})",
                ["target", "rows", "dim", "size", "model"],
                [
                    [
                        r["target"],
                        f"{r['rows']:,}",
                        f"{r['dim']}d" if r["dim"] else "—",
                        f"{r['bytes'] / (1024 * 1024):.2f} MiB",
                        r["model_id"] or "—",
                    ]
                    for r in index_rows
                ],
            )
            return
        raise fail("provide a TARGET corpus/file, or pass --status / --clear")

    try:
        if status:
            st = semantic_index_status(target, dim=dim, edition=edition, offline=offline)
        else:
            st = build_semantic_index(
                target,
                dim=dim,
                batch_size=batch_size,
                max_length=max_length,
                edition=edition,
                offline=offline,
                force=force,
            )
    except Exception as exc:
        raise fail(str(exc)) from None

    if emit_result(st.to_dict(), json_output=json_out, output=None):
        return

    state = "ready" if st.ready else ("stale" if st.stale else "not built")
    rows = [
        [
            st.target,
            state,
            f"{st.rows:,}",
            f"{st.dim}d",
            f"{st.bytes / (1024 * 1024):.2f} MiB" if st.bytes else "in-memory",
            st.model_id or "—",
        ]
    ]
    table("Semantic vector index", ["target", "status", "rows", "dim", "size", "model"], rows)


def restore_cmd(
    text: str | None = typer.Argument(
        None,
        help=(
            "Leiden-bracketed Greek text with one exact-length lacuna such as "
            "'ἔδοξεν τῇ βουλῇ [.......] δήμῳ' or '[..7..]', or '-' for stdin."
        ),
    ),
    left: str | None = typer.Option(
        None, "--left", help="Explicit left Greek context (use together with --right and --length)."
    ),
    right: str | None = typer.Option(
        None, "--right", help="Explicit right Greek context (use together with --left and --length)."
    ),
    length: int | None = typer.Option(
        None, "--length", "-L", help="Exact lacuna length in NFC characters (1..20) when using --left/--right."
    ),
    domain: str = typer.Option(
        "unknown",
        "--domain",
        "-d",
        help="Domain hint: unknown, papyrus, epigraphy, or diplomatic_upper.",
    ),
    diplomatic: bool = typer.Option(
        False,
        "--diplomatic",
        help="Fold context to uppercase unaccented stone Greek and set --domain diplomatic_upper.",
    ),
    beam: int = typer.Option(5, "--beam", "-b", help="Beam search width (1..20)."),
    top_k: int = typer.Option(
        5,
        "--top",
        "--limit",
        "-k",
        min=0,
        help="Number of ranked hypotheses to return (1..20; 0 = all beam hypotheses).",
    ),
    status: bool = typer.Option(
        False, "--status", help="Inspect offline grc-restore-v1 installation status without loading weights."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Require locally cached grc-restore model without network fetches."
    ),
    output: Path | None = RESULT_OPT,
    json_out: bool = JSON_OPT,
) -> None:
    """Restore an Ancient Greek epigraphic or papyrological lacuna (EXPLORATORY)."""
    from aegean.greek.restore import (
        make_diplomatic_uppercase,
        parse_leiden_lacuna,
        restore_backend_info,
        restore_lacuna,
    )

    if status:
        info = restore_backend_info()
        if emit_result(info, json_output=json_out, output=output):
            return
        rows = [
            ["dataset", str(info["dataset"])],
            ["extras_installed", str(info["extras_installed"])],
            ["model_downloaded", str(info["model_downloaded"])],
            ["ready_offline", str(info["ready_offline"])],
            ["max_lacuna_length", str(info["max_lacuna_length"])],
            ["domains", ", ".join(info["domains"])],
            ["install_hint", str(info["install_hint"] or "ready")],
        ]
        table("grc-restore-v1 status (EXPLORATORY)", ["field", "value"], rows)
        return

    try:
        if left is not None or right is not None or length is not None:
            if text is not None:
                raise ValueError("pass either positional Leiden TEXT or --left/--right/--length, not both")
            if length is None:
                raise ValueError("--length / -L is required when using --left / --right")
            left_ctx = left or ""
            right_ctx = right or ""
            lac_len = int(length)
        else:
            if not text:
                raise ValueError(
                    "provide Leiden-bracketed Greek TEXT (e.g. 'ἔδοξεν τῇ βουλῇ [.......] δήμῳ'), "
                    "--left/--right/--length, or --status"
                )
            raw = read_text(text) if text == "-" else text
            left_ctx, right_ctx, lac_len = parse_leiden_lacuna(raw)

        eff_domain = domain
        if diplomatic:
            left_ctx = make_diplomatic_uppercase(left_ctx)
            right_ctx = make_diplomatic_uppercase(right_ctx)
            eff_domain = "diplomatic_upper"

        eff_top_k = max(1, min(int(beam), 20)) if int(top_k) == 0 else int(top_k)
        res = restore_lacuna(
            left_ctx,
            right_ctx,
            lac_len,
            domain=eff_domain,
            beam_size=beam,
            top_k=eff_top_k,
            offline=offline,
        )
    except Exception as exc:
        raise fail(str(exc)) from None

    payload = res.to_dict()
    if emit_result(payload, json_output=json_out, output=output):
        return

    print(f"NOTE: {res.exploratory_note}")
    rows = [
        [
            f"#{idx}",
            c.text,
            str(c.lacuna_length),
            f"{c.confidence * 100:.1f}%",
            f"{c.per_char_log_prob:.3f}",
            f"{res.left_context[-28:]}[{c.text}]{res.right_context[:28]}",
        ]
        for idx, c in enumerate(res.candidates, 1)
    ]
    table(
        f"Exploratory lacuna restorations (L={res.lacuna_length}, domain={res.domain}, beam={res.beam_size})",
        ["rank", "restoration", "len", "prob", "logp/ch", "leiden preview"],
        rows,
    )


def register(greek_app: typer.Typer) -> None:
    """Attach the philology and syntax depth commands to ``greek_app``."""
    greek_app.command("constructions")(constructions_cmd)
    greek_app.command("diagram")(diagram_cmd)
    greek_app.command("discourse")(discourse_cmd)
    greek_app.command("syntax-search")(syntax_search_cmd)
    greek_app.command("valency")(valency_cmd)
    greek_app.command("handout")(handout_cmd)
    greek_app.command("embed")(embed_cmd)
    greek_app.command("parallels")(parallels_cmd)
    greek_app.command("index-semantic")(index_semantic_cmd)
    greek_app.command("restore")(restore_cmd)
