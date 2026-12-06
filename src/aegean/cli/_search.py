"""Unified full-text search CLI command: ``aegean find QUERY [TARGET]``.

Searches any bundled or hosted corpus, the Greek New Testament (all 9 editions),
the 56-book Swete Septuagint (``lxx``), the 33-volume *Patrologia Graeca*
(``patrologia`` or ``PG073``), Perseus/First1KGreek works (``tlg0012.tlg001``),
or local ``.json``/``.json.gz``/``.db`` corpora using diacritic-insensitive
SQLite FTS5 sidecar indexes.
"""

from __future__ import annotations

from typing import Any

import typer

from ._common import JSON_OPT, console, emit_json, fail, table


def register(app: typer.Typer) -> None:
    app.command("find")(find_cmd)


def find_cmd(
    query: str = typer.Argument(
        ...,
        help="Search term or phrase (Greek diacritics folded by default unless --exact).",
    ),
    target: str = typer.Argument(
        "nt",
        help=(
            "Target to search: corpus id (nt, isicily, patrologia, apostolic-fathers, ...), "
            "'lxx', 'nt-editions', a PG volume (PG073), a book name (John, Gen), "
            "a TLG work id (tlg0012.tlg001), or a local .json/.json.gz/.db file."
        ),
    ),
    book: str | None = typer.Option(
        None, "--book", "-b", help="Restrict to one book or Patrologia Graeca volume."
    ),
    edition: str | None = typer.Option(
        None,
        "--edition",
        "-e",
        help="NT edition when searching nt / nt-editions (nestle1904, sblgnt, srgnt, bhp, tisch, wh, byz, antoniades, tr).",
    ),
    limit: int = typer.Option(
        25, "--limit", "--top", "-n", min=0, help="Maximum hits to show (0 = all)."
    ),
    mode: str = typer.Option(
        "lexical",
        "--mode",
        "-m",
        help="Search mode: lexical (FTS5, default), semantic (grc-embed-v1), or hybrid (RRF).",
    ),
    dim: int = typer.Option(
        256,
        "--dim",
        min=1,
        help="Matryoshka embedding dimension for semantic/hybrid search (128, 256, 384, or 768).",
    ),
    exact: bool = typer.Option(
        False, "--exact", help="Require exact diacritic and case match (lexical mode)."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Use local cache / bundled sample without network."
    ),
    json_out: bool = JSON_OPT,
) -> None:
    """Fast diacritic-insensitive full-text, dense semantic, or hybrid Greek search."""
    from aegean.greek.embed import MATRYOSHKA_DIMS
    from aegean.search import search_text

    mode_norm = mode.strip().lower()
    if mode_norm not in ("lexical", "semantic", "hybrid"):
        raise fail(f"unknown --mode {mode!r}; expected lexical, semantic, or hybrid")
    if dim not in MATRYOSHKA_DIMS:
        allowed = ", ".join(str(d) for d in MATRYOSHKA_DIMS)
        raise fail(f"invalid --dim {dim}; expected one of: {allowed}")

    try:
        hits = search_text(
            query,
            target,
            limit=limit,
            exact=exact,
            book=book,
            edition=edition,
            offline=offline,
            mode=mode_norm,  # type: ignore[arg-type]
            dim=dim,
        )
    except Exception as exc:
        msg = str(exc).replace("offline=True", "--offline")
        raise fail(msg) from None

    payload: dict[str, Any] = {
        "query": query,
        "target": target,
        "mode": mode_norm,
        "count": len(hits),
        "hits": [h.to_dict() for h in hits],
    }
    if json_out:
        emit_json(payload)
        return

    if not hits:
        console().print(f"No matches for {query!r} in {target!r} ({mode_norm}).")
        return

    if mode_norm == "lexical":
        rows = [[h.ref, h.snippet] for h in hits]
        table(
            f"find {query!r} in {target} ({len(hits)} hit(s))",
            ["ref", "snippet"],
            rows,
        )
    else:
        rows = [[h.ref, f"{h.score:.4f}", h.snippet] for h in hits]
        table(
            f"find ({mode_norm}) {query!r} in {target} ({len(hits)} hit(s))",
            ["ref", "score", "snippet"],
            rows,
        )
    if limit > 0 and len(hits) >= limit:
        console().print(
            f"[dim]Tip: pass --json for full text & metadata, or --limit {max(50, limit * 2)} for more hits.[/dim]"
        )
    else:
        console().print("[dim]Tip: pass --json for full text & metadata.[/dim]")
