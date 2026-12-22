"""``aegean bible …``: the Biblical & Koine Greek specialist CLI suite.

Covers multi-edition Greek New Testament reading and variant comparison, early
2nd–5th c. CE manuscript witnesses (*nomina sacra* and diplomatic MES),
Strong's / Extended Strong's lexicon and root trees, word studies, concordance
search, Septuagint (LXX) reading and Psalm-number conversion, and Greek
patristic commentaries (NT *Catenae*, Origen, John Chrysostom, and *Patrologia Graeca*).

All commands work in the shell, in ``aegean repl``, and in the TUI ``:``
console, and every command supports ``--json`` for machine-readable output.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import typer
from rich.markup import escape as _escape

from ._common import console, emit_json, fail, write_corpus
from ._complete import (
    shell_complete_bible_book,
    shell_complete_bible_collection,
    shell_complete_bible_install,
    shell_complete_edition,
    shell_complete_nt_book,
    shell_complete_witness,
)

_TLG_WORK_RE = re.compile(r"^(?:tlg\d+\.tlg\d+|pg\d+(?:_\d+)?|ogc\d{4,})$", re.IGNORECASE)


_SINGLE_PASSAGE_RE = re.compile(
    r"^(.+?)\s+(\d+(?:[.:]\d+[a-z]?(?:-\d+(?:[.:]\d+[a-z]?)?)?|-\d+))$",
    re.IGNORECASE,
)


def _normalize_ref(ref: str | None) -> str | None:
    if ref is None:
        return None
    cleaned = ref.strip().replace(":", ".")
    return cleaned or None


def _split_book_and_passage(book_spec: str) -> tuple[str, str | None]:
    """Split a combined passage like ``'John 1:1-5'`` or ``'1 Cor 13:1-7'`` into ``(book, ref)``
    only when the leading part resolves as an NT or LXX book and the whole string does not."""
    import aegean.greek.bible as bib
    from aegean.scripts.greek.nt import _resolve_book as _resolve_nt

    raw = book_spec.strip()
    m = _SINGLE_PASSAGE_RE.match(raw)
    if m is None:
        return book_spec, None
    # First check if the entire string is already a valid book name (e.g. "1 John").
    for resolver in (_resolve_nt, bib.resolve_lxx_book):
        try:
            resolver(raw)
            return book_spec, None
        except ValueError:
            pass
    cand_book, cand_ref = m.group(1).strip(), m.group(2).strip()
    for resolver in (_resolve_nt, bib.resolve_lxx_book):
        try:
            resolver(cand_book)
            return cand_book, cand_ref
        except ValueError:
            pass
    return book_spec, None


def _cli_nt_error(exc: Exception) -> str:
    msg = (
        str(exc)
        .replace("greek.nt_books() lists all 27", "`aegean bible books nt` lists all 27")
        .replace(
            "aegean.greek.bible.lxx_books() lists all 56",
            "`aegean bible books lxx` lists all 56",
        )
        .replace("lxx_books() lists all 56", "`aegean bible books lxx` lists all 56")
    )
    if "not cached" in msg or "allow_fetch=True" in msg or "library install" in msg or "data fetch" in msg:
        msg += (
            "\nInstall missing Biblical texts with `aegean bible install` "
            "(or `aegean library install biblical`)."
        )
    return msg

bible_app = typer.Typer(
    help=(
        "Biblical & Koine Greek specialist tools: Greek NT editions, early manuscripts, "
        "Strong's lexicon, word studies, concordance, Septuagint (LXX), and patristic commentaries."
    ),
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _format_root_lines(node: dict[str, Any], prefix: str = "") -> list[str]:
    sid = node.get("strongs", "")
    lemma = node.get("lemma", "")
    gloss = node.get("gloss", "")
    label = f"{sid} {lemma}".strip()
    if gloss:
        label += f" — {gloss}"
    lines = [f"{prefix}{label}"]
    children = node.get("roots") or []
    for i, child in enumerate(children):
        last = i == len(children) - 1
        branch = "└─ " if last else "├─ "
        ext = "   " if last else "│  "
        sub = _format_root_lines(child, prefix=prefix + ext)
        if sub:
            lines.append(f"{prefix}{branch}{sub[0][len(prefix + ext):]}")
            lines.extend(sub[1:])
    return lines


@bible_app.command("read")
def read_cmd(
    book: str = typer.Argument(
        ...,
        help="NT or Septuagint (LXX) book name (e.g. John, Rom, Gen, Ps, or 'John 1:1-5'); LXX books auto-detect.",
        autocompletion=shell_complete_bible_book,
    ),
    passage: str | None = typer.Argument(None, help="Chapter or verse range (e.g. 1, 1.1-18, 3:16)."),
    ref: str | None = typer.Option(
        None,
        "--ref",
        help="Alias for the positional passage range (e.g. 1.1-18 or 3:16).",
    ),
    edition: str = typer.Option(
        "nestle1904",
        "--edition",
        "-e",
        help="Greek NT edition: nestle1904, sblgnt, srgnt, bhp, tisch, wh, byz, antoniades, or tr.",
        autocompletion=shell_complete_edition,
    ),
    lxx: bool = typer.Option(False, "--lxx", help="Force reading from the Septuagint (LXX)."),
    mt: bool = typer.Option(
        False,
        "--mt",
        help="Use Masoretic/English Psalm numbering for Septuagint Psalms (e.g. `Ps 23 --mt` -> LXX Ps 22).",
    ),
    interlinear: bool = typer.Option(
        False,
        "--interlinear",
        "-i",
        help="Print word-by-word interlinear table (surface, lemma, morph/POS, Strong's, gloss).",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Save the loaded corpus to a .json or .db/.sqlite file (by extension).",
    ),
    offline: bool = typer.Option(False, "--offline", help="Never fetch over the network (use local cache/bundled sample)."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Read a Greek New Testament or Septuagint (LXX) passage."""
    import aegean.greek.bible as bib

    if passage is not None and ref is not None:
        raise fail("give the passage as a positional OR --ref, not both")
    if passage is None and ref is None:
        book, inline_ref = _split_book_and_passage(book)
        selection = _normalize_ref(inline_ref)
    else:
        selection = _normalize_ref(passage or ref)

    use_lxx = lxx or mt
    if not use_lxx:
        try:
            from aegean.scripts.greek.nt import _resolve_book as _resolve_nt

            _resolve_nt(book)
        except ValueError:
            try:
                bib.resolve_lxx_book(book)
                use_lxx = True
            except ValueError:
                pass

    try:
        corp = (
            bib.load_lxx(
                book,
                ref=selection,
                numbering="mt" if mt else "lxx",
                interlinear=interlinear,
                offline=offline,
            )
            if use_lxx
            else bib.load_nt(book, ref=selection, edition=edition, offline=offline)
        )
    except Exception as exc:
        raise fail(_cli_nt_error(exc)) from None

    if output is not None:
        write_corpus(corp, output)
        print(f"wrote {len(corp)} documents to {output}", file=sys.stderr)
        if json_out:
            emit_json({"written": len(corp), "path": str(output)})
        return

    if json_out:
        verses: list[dict[str, Any]] = []
        for doc in corp:
            by_ref: dict[str, list[dict[str, Any]]] = {}
            for tok in doc.tokens:
                line_fallback = tok.line_no if tok.line_no is not None else ""
                vkey = str(tok.annotations.get("ref") or line_fallback)
                by_ref.setdefault(vkey, []).append(
                    {"text": tok.text, **{k: v for k, v in tok.annotations.items()}}
                )
            for vkey, toks in by_ref.items():
                vlabel = vkey.rpartition(".")[2] if "." in vkey else vkey
                vnum: int | str = int(vlabel) if vlabel.isdigit() else vlabel
                verses.append(
                    {
                        "document": doc.id,
                        "verse": vnum,
                        "ref": vkey,
                        "text": " ".join(t["text"] for t in toks),
                        "tokens": toks,
                    }
                )
        emit_json(
            {
                "book": book,
                "ref": selection,
                "source": "lxx" if use_lxx else edition,
                "numbering": "mt" if mt else "lxx" if use_lxx else None,
                "citation": getattr(corp.provenance, "citation", ""),
                "verses": verses,
            }
        )
        return

    c = console()
    from rich.table import Table

    title = getattr(corp.provenance, "citation", "") or f"{book} {selection or ''}".strip()
    c.print(f"[bold cyan]{_escape(title)}[/bold cyan]")
    if use_lxx and interlinear:
        c.print("[dim]Interlinear annotations: automatic offline lemmatizer + Dodson/Strong's lexicon (auto-lexicon).[/dim]")
    for doc in corp:
        doc_label = doc.meta.name or doc.id
        if interlinear:
            table = Table(title=_escape(doc_label), show_lines=False)
            table.add_column("Ref", style="dim")
            table.add_column("Surface", style="bold")
            table.add_column("Lemma", style="green")
            table.add_column("Morph", style="magenta")
            table.add_column("Strong's", style="cyan")
            table.add_column("Gloss")
            for tok in doc.tokens:
                ann = tok.annotations
                line_fallback = tok.line_no if tok.line_no is not None else ""
                table.add_row(
                    _escape(str(ann.get("mt_ref") or ann.get("ref") or line_fallback)),
                    _escape(tok.text),
                    _escape(str(ann.get("lemma", ""))),
                    _escape(str(ann.get("morph", ""))),
                    _escape(str(ann.get("strongs", ""))),
                    _escape(str(ann.get("gloss", ""))),
                )
            c.print(table)
        else:
            c.print(f"\n[bold]{_escape(doc_label)}[/bold]")
            by_ref_txt: dict[str, list[str]] = {}
            for tok in doc.tokens:
                line_fallback = tok.line_no if tok.line_no is not None else ""
                vkey = str(tok.annotations.get("ref") or line_fallback)
                vlabel = vkey.rpartition(".")[2] if "." in vkey else vkey
                by_ref_txt.setdefault(vlabel, []).append(tok.text)
            for vlabel, words in by_ref_txt.items():
                prefix = f"[dim]{_escape(vlabel)}[/dim] " if vlabel else ""
                c.print(f"  {prefix}{_escape(' '.join(words))}")


@bible_app.command("compare")
def compare_cmd(
    book: str = typer.Argument(
        ...,
        help="NT book name (e.g. John, Matt, Rom).",
        autocompletion=shell_complete_nt_book,
    ),
    ref: str = typer.Argument(..., help="Verse or range (e.g. 1.18, 1:1-5)."),
    editions: str | None = typer.Option(
        None,
        "--editions",
        "-e",
        help="Comma-separated editions (default: nestle1904,sblgnt,srgnt,byz,tr).",
        autocompletion=shell_complete_edition,
    ),
    offline: bool = typer.Option(False, "--offline", help="Do not fetch missing assets over the network."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Compare a Greek NT passage across editions with word-level variant diffs."""
    import aegean.greek.bible as bib

    ed_list = [e.strip() for e in editions.split(",") if e.strip()] if editions else None
    norm_ref = _normalize_ref(ref) or ref
    try:
        cmp = bib.compare_editions(book, norm_ref, editions=ed_list, offline=offline)
    except Exception as exc:
        raise fail(_cli_nt_error(exc)) from None

    if json_out:
        emit_json(cmp.to_dict())
        return

    c = console()
    c.print(
        f"[bold cyan]{_escape(cmp.book)} {_escape(cmp.ref)}[/bold cyan] — "
        f"{len(cmp.verses)} verse(s), {cmp.variant_verse_count} with textual variants"
    )
    for v in cmp.verses:
        status = "[green]identical[/green]" if v.identical else f"[yellow]{len(v.variants)} variant(s)[/yellow]"
        c.print(f"\n[bold]{_escape(v.ref)}[/bold]  ({status})")
        for ed, txt in v.texts.items():
            c.print(f"  [cyan]{_escape(f'{ed:10s}')}[/cyan]  {_escape(txt)}")
        for diff in v.variants:
            lhs = " ".join(diff.base_words) or "∅"
            rhs = " ".join(diff.edition_words) or "∅"
            c.print(
                f"    [yellow]Δ {_escape(diff.edition)}[/yellow] ({_escape(diff.kind)}): "
                f"{_escape(lhs)} → {_escape(rhs)}"
            )


@bible_app.command("witnesses")
def witnesses_cmd(
    book: str = typer.Argument(
        ...,
        help="NT book name (e.g. John, Rom, 1Pet).",
        autocompletion=shell_complete_nt_book,
    ),
    ref: str = typer.Argument(..., help="Verse or range (e.g. 1.18, 18:37-38)."),
    sigla: str | None = typer.Option(
        None,
        "--sigla",
        "-s",
        help="Comma-separated sigla/names (e.g. P66,P75,01,03,A,D).",
        autocompletion=shell_complete_witness,
    ),
    hand: str = typer.Option("original", "--hand", help="Scribal hand: original or corrected."),
    diplomatic: bool = typer.Option(False, "--diplomatic", "-d", help="Show raw CNTR MES diplomatic transcription."),
    no_expand: bool = typer.Option(False, "--no-expand", help="Keep nomina sacra abbreviated (=θσ, =ιυ)."),
    offline: bool = typer.Option(False, "--offline", help="Do not fetch missing assets over the network."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Compare extant 2nd–5th century CE Greek NT manuscripts for a passage."""
    import aegean.greek.bible as bib

    sig_list = [s.strip() for s in sigla.split(",") if s.strip()] if sigla else None
    norm_ref = _normalize_ref(ref) or ref
    try:
        rows = bib.compare_witnesses(
            book,
            norm_ref,
            sigla=sig_list,
            hand=hand,
            expand_nomina_sacra=not no_expand,
            offline=offline,
        )
    except Exception as exc:
        raise fail(_cli_nt_error(exc)) from None

    if json_out:
        emit_json([r.to_dict() for r in rows])
        return

    c = console()
    for vc in rows:
        c.print(
            f"\n[bold cyan]{_escape(vc.ref)}[/bold cyan] "
            f"({len(vc.witnesses)} extant early witness(es), hand={_escape(hand)})"
        )
        for w in vc.witnesses:
            text = w.reading.diplomatic if diplomatic else w.reading.readable
            c.print(
                f"  [bold]{_escape(f'{w.siglum:4s}')}[/bold] "
                f"[dim]({_escape(w.alias)}, {_escape(w.century)})[/dim]  {_escape(text)}"
            )
            if w.reading.nomina_sacra and not diplomatic:
                ns = ", ".join(f"{a}→{e}" for a, e in w.reading.nomina_sacra)
                c.print(f"       [dim]nomina sacra: {_escape(ns)}[/dim]")
            if w.reading.corrections:
                corrs = ", ".join(f"{o or '∅'} → {n or '∅'}" for o, n in w.reading.corrections)
                c.print(f"       [dim]corrections: {_escape(corrs)}[/dim]")


@bible_app.command("strongs")
def strongs_cmd(
    query: str = typer.Argument(..., help="Strong's ID (G3056, 3056), Greek lemma (λόγος), or English gloss."),
    roots: bool = typer.Option(False, "--roots", "-r", help="Show recursive etymological root tree."),
    search: bool = typer.Option(False, "--search", "-s", help="Search entries by Greek/transliteration/English gloss."),
    fetch: bool = typer.Option(False, "--fetch", help="Fetch the full 11,142-entry Extended Strong's asset if not cached."),
    offline: bool = typer.Option(False, "--offline", help="Never fetch over the network (default unless --fetch is set)."),
    limit: int = typer.Option(15, "--limit", "--top", "-n", min=0, help="Maximum hits when searching (0 = all)."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Look up or search Strong's & Extended Strong's Greek Lexicon entries."""
    import aegean.greek.bible as bib

    allow_fetch = fetch and not offline
    try:
        if search:
            hits = bib.search_strongs(query, limit=limit, allow_fetch=allow_fetch)
            if json_out:
                emit_json([h.to_dict() for h in hits])
                return
            c = console()
            from rich.table import Table

            table = Table(title=f"Strong's search: {_escape(repr(query))} ({len(hits)} hit(s))")
            table.add_column("Strong's", style="cyan")
            table.add_column("Lemma", style="bold")
            table.add_column("Translit", style="dim")
            table.add_column("Gloss")
            for h in hits:
                table.add_row(
                    _escape(h.strongs),
                    _escape(h.lemma),
                    _escape(h.translit),
                    _escape(h.gloss),
                )
            c.print(table)
            return

        entry = bib.strongs_entry(query, allow_fetch=allow_fetch)
        if entry is None:
            raise fail(f"no Strong's Greek entry matched {query!r}")
        tree = bib.strongs_roots(entry.strongs, allow_fetch=False) if roots else None
    except typer.Exit:
        raise
    except Exception as exc:
        raise fail(str(exc)) from None

    if json_out:
        out = entry.to_dict()
        if tree is not None:
            out["root_tree"] = tree
        emit_json(out)
        return

    c = console()
    c.print(
        f"[bold cyan]{_escape(entry.strongs)}[/bold cyan]  "
        f"[bold]{_escape(entry.lemma)}[/bold]  "
        f"[dim]{_escape(entry.translit)}  {_escape(entry.morph)}[/dim]"
    )
    c.print(f"  [green]Gloss:[/green] {_escape(entry.gloss)}")
    if entry.definition and entry.definition != entry.gloss:
        c.print(f"  [bold]Definition:[/bold] {_escape(entry.definition[:600])}")
    if entry.derivation:
        c.print(f"  [bold]Derivation:[/bold] {_escape(entry.derivation)}")
    if entry.hebrew:
        c.print(f"  [bold]Hebrew eq.:[/bold] {_escape(', '.join(entry.hebrew))}")
    if entry.kjv_def:
        c.print(f"  [dim]KJV usage: {_escape(entry.kjv_def)}[/dim]")
    c.print(f"  [dim]Source: {_escape(entry.source)}[/dim]")
    if tree is not None:
        c.print("\n[bold]Root family tree:[/bold]")
        for line in _format_root_lines(tree):
            c.print(f"  {_escape(line)}")


@bible_app.command("word-study")
def word_study_cmd(
    query: str = typer.Argument(..., help="Strong's ID (G3056, 26) or Greek lemma (λόγος, ἀγάπη)."),
    book: str | None = typer.Option(None, "--book", "-b", help="Restrict concordance to one NT or LXX book."),
    limit: int = typer.Option(15, "--limit", "--top", "-n", min=0, help="Maximum concordance verses to display (0 = all)."),
    offline: bool = typer.Option(False, "--offline", help="Use local cache / bundled sample without network."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Run a unified Koine Greek word study (lexicon, roots, NT + LXX distribution, morphology, concordance)."""
    import aegean.greek.bible as bib

    try:
        ws = bib.word_study(query, book=book, limit=limit, offline=offline)
    except Exception as exc:
        raise fail(_cli_nt_error(exc)) from None

    if json_out:
        emit_json(ws.to_dict())
        return

    c = console()
    c.print(
        f"[bold cyan]Word Study: {_escape(ws.lemma)}[/bold cyan]  "
        f"[dim]({_escape(ws.strongs or 'no Strongs')} · {_escape(ws.scope)})[/dim]"
    )
    if ws.entry is not None:
        c.print(f"  [green]Gloss:[/green] {_escape(ws.entry.gloss)}")
        if ws.entry.derivation:
            c.print(f"  [bold]Derivation:[/bold] {_escape(ws.entry.derivation)}")
    if ws.roots and ws.roots.get("roots"):
        c.print("  [bold]Roots:[/bold]")
        for line in _format_root_lines(ws.roots):
            c.print(f"    {_escape(line)}")
    if ws.lexicon_entries:
        for lname, gloss in ws.lexicon_entries.items():
            c.print(f"  [magenta]{_escape(lname)}:[/magenta] {_escape(gloss)}")
    if ws.scope != "Septuagint only":
        c.print(f"\n  [bold]NT Occurrences:[/bold] {ws.total_occurrences}")
    if ws.by_book:
        top_books = ", ".join(f"{k} ({v})" for k, v in list(ws.by_book.items())[:10])
        c.print(f"  [bold]By book:[/bold] {_escape(top_books)}")
    if ws.by_morph:
        top_morph = ", ".join(f"{k} ({v})" for k, v in list(ws.by_morph.items())[:8])
        c.print(f"  [bold]Morphology:[/bold] {_escape(top_morph)}")
    if ws.occurrences:
        c.print(f"\n  [bold]Sample NT concordance ({len(ws.occurrences)} of {ws.total_occurrences}):[/bold]")
        for hit in ws.occurrences:
            c.print(
                f"    [cyan]{_escape(f'{hit.ref:12s}')}[/cyan] "
                f"{_escape(f'[{hit.morph}]')} {_escape(hit.verse_text)}"
            )
    if ws.lxx_total > 0:
        c.print(f"\n  [bold]LXX Occurrences:[/bold] {ws.lxx_total}  [dim]({_escape(ws.lxx_scope)})[/dim]")
        if ws.lxx_by_book:
            top_lxx = ", ".join(f"{k} ({v})" for k, v in list(ws.lxx_by_book.items())[:10])
            c.print(f"  [bold]LXX by book:[/bold] {_escape(top_lxx)}")
        shown_lxx = ws.lxx_occurrences if limit == 0 else ws.lxx_occurrences[:limit]
        for lhit in shown_lxx:
            c.print(
                f"    [cyan]{_escape(f'{lhit.ref:12s}')}[/cyan] {_escape(lhit.verse_text[:110])}"
            )


@bible_app.command("search")
def search_cmd(
    query: str = typer.Argument(..., help="Search query (lemma, surface text, Strong's ID, Robinson morph, or gloss)."),
    by: str = typer.Option("lemma", "--by", help="Match field: lemma, text, strongs, morph, or gloss."),
    book: str | None = typer.Option(None, "--book", "-b", help="Restrict to one NT or LXX book."),
    section: str | None = typer.Option(None, "--section", help="Restrict LXX search to one section (Pentateuch, Wisdom, ...)."),
    edition: str = typer.Option("nestle1904", "--edition", "-e", help="NT edition."),
    corpus: str = typer.Option(
        "auto",
        "--corpus",
        help="Search scope: 'auto' (NT unless LXX book), 'nt', 'lxx', or 'both'.",
    ),
    lxx: bool = typer.Option(False, "--lxx", help="Search the Septuagint (LXX) instead of the New Testament."),
    limit: int = typer.Option(25, "--limit", "--top", "-n", min=0, help="Maximum hits to return (0 = all)."),
    offline: bool = typer.Option(False, "--offline", help="Use local cache / bundled sample without network."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Search the Greek New Testament and/or Septuagint (LXX) concordance."""
    import aegean.greek.bible as bib

    scope = "lxx" if lxx else corpus.strip().lower()
    if section is not None:
        lxx_query = query.strip()
        mode = by.strip().lower()
        if mode in ("lemma", "text") and lxx_query:
            from aegean.greek.transliterate import resolve_greek_query

            resolved_q, changed = resolve_greek_query(lxx_query)
            if changed:
                lxx_query = resolved_q
        elif mode == "strongs" and lxx_query:
            entry = bib.strongs_entry(lxx_query, allow_fetch=not offline)
            if entry is None:
                if json_out:
                    emit_json([])
                    return
                console().print(f"No matches for {query!r}.")
                return
            lxx_query = entry.lemma
        try:
            lxx_hits = bib.search_lxx(
                lxx_query, book=book, section=section, limit=limit, offline=offline
            )
        except Exception as exc:
            raise fail(_cli_nt_error(exc)) from None
        if json_out:
            emit_json([h.to_dict() for h in lxx_hits])
            return
        c = console()
        from rich.table import Table

        table = Table(
            title=f"Septuagint (LXX) Concordance: {_escape(repr(query))} ({len(lxx_hits)} hit(s))"
        )
        table.add_column("Ref", style="cyan")
        table.add_column("Matched", style="bold green")
        table.add_column("Verse")
        for lh in lxx_hits:
            table.add_row(
                _escape(lh.ref),
                _escape(", ".join(lh.matched_words[:3])),
                _escape(lh.verse_text[:110]),
            )
        c.print(table)
        return

    try:
        hits = bib.search_bible(
            query,
            by=by,
            book=book,
            edition=edition,
            corpus=scope,
            limit=limit,
            offline=offline,
        )
    except Exception as exc:
        raise fail(_cli_nt_error(exc)) from None

    if json_out:
        emit_json([h.to_dict() for h in hits])
        return

    c = console()
    from rich.table import Table

    if scope == "both":
        label = "Greek NT + LXX Concordance"
    elif scope == "lxx":
        label = "Septuagint (LXX) Concordance"
    else:
        label = "Greek NT Concordance"
    table = Table(
        title=f"{label}: {_escape(by)}={_escape(repr(query))} ({len(hits)} hit(s))"
    )
    table.add_column("Ref", style="cyan")
    table.add_column("Form", style="bold")
    table.add_column("Lemma", style="green")
    table.add_column("Morph", style="magenta")
    table.add_column("Verse")
    for h in hits:
        table.add_row(
            _escape(h.ref),
            _escape(h.surface),
            _escape(h.lemma),
            _escape(h.morph),
            _escape(h.verse_text[:100]),
        )
    c.print(table)


@bible_app.command("commentary")
def commentary_cmd(
    args: list[str] | None = typer.Argument(
        None,
        metavar="[BOOK | WORK_ID | read TARGET | search TARGET TERM]",
        help=(
            "List commentaries (`Matt`), read one directly (`ogc002060`, `tlg4102.tlg001`, "
            "`PG073`, `read Matt`), or search one (`search Matt λόγος`)."
        ),
    ),
    kind: str | None = typer.Option(
        None,
        "--kind",
        "-k",
        help="Filter by 'catena', 'origen', 'chrysostom', 'patristic', or 'patrologia'.",
    ),
    read: bool = typer.Option(False, "--read", help="Fetch and print sections of the commentary text."),
    search: str | None = typer.Option(None, "--search", "-s", help="Search commentary text for a Greek term (e.g. λόγος)."),
    work_id: str | None = typer.Option(None, "--work-id", help="Explicit work ID (e.g. ogc002060, tlg4102.tlg005, PG073)."),
    ref: str | None = typer.Option(None, "--ref", help="Optional section reference when reading."),
    limit: int = typer.Option(5, "--limit", "--top", "-n", min=0, help="Maximum excerpts/sections when reading or searching (0 = all)."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List, read, or search Greek patristic biblical commentaries (Catenae, Origen, John Chrysostom, Patrologia Graeca).

    Examples:
      aegean bible commentary                      # list all 112 volumes
      aegean bible commentary Matt                 # list commentaries on Matthew
      aegean bible commentary --kind chrysostom    # list all 26 Chrysostom commentary series
      aegean bible commentary read Matt            # read the Matthew catena
      aegean bible commentary ogc002060            # read Chrysostom's Homilies on Matthew
      aegean bible commentary search John λόγος    # search John commentary for λόγος
    """
    import aegean.greek.bible as bib

    pos = list(args or [])
    book: str | None = None
    do_read = read
    search_term = search
    wid = work_id

    if pos:
        head = pos[0].strip().lower()
        if head == "read":
            do_read = True
            rest = pos[1:]
            if not rest and wid is None:
                raise fail(
                    "specify a book or work ID to read, e.g. "
                    "`aegean bible commentary read Matt` or `aegean bible commentary read ogc002060`"
                )
            for tok in rest:
                if _TLG_WORK_RE.match(tok):
                    wid = tok.lower()
                elif book is None:
                    book = tok
                else:
                    raise fail(f"unexpected extra argument {tok!r} for `bible commentary read`")
        elif head == "search":
            rest = pos[1:]
            if len(rest) < 2 and not (len(rest) == 1 and (wid or search_term)):
                raise fail(
                    "usage: `aegean bible commentary search <book|work_id> <greek-term>` "
                    "(e.g. `aegean bible commentary search John λόγος`)"
                )
            if len(rest) >= 2:
                target = rest[0]
                if _TLG_WORK_RE.match(target):
                    wid = target.lower()
                else:
                    book = target
                search_term = " ".join(rest[1:])
            elif len(rest) == 1:
                if search_term is None:
                    search_term = rest[0]
                elif _TLG_WORK_RE.match(rest[0]):
                    wid = rest[0].lower()
                else:
                    book = rest[0]
        elif head == "list":
            if len(pos) > 2:
                raise fail("usage: `aegean bible commentary list [BOOK]`")
            if len(pos) == 2:
                book = pos[1]
        else:
            for tok in pos:
                if _TLG_WORK_RE.match(tok):
                    wid = tok.lower()
                    do_read = True
                elif book is None:
                    book = tok
                elif search_term is None and not do_read:
                    search_term = tok
                else:
                    raise fail(f"unexpected argument {tok!r}; try `aegean bible commentary --help`")

    try:
        if do_read or search_term:
            if book is None and wid is None:
                raise fail("--read / --search requires a BOOK name or work ID")
            excerpts = bib.commentary_excerpt(
                book or "John",
                work_id=wid,
                kind=kind,
                ref=ref,
                query=search_term,
                limit=limit,
            )
            if json_out:
                emit_json([e.to_dict() for e in excerpts])
                return
            c = console()
            if not excerpts:
                c.print("[dim]No matching commentary sections found.[/dim]")
                return
            first = excerpts[0]
            c.print(
                f"[bold cyan]{_escape(first.author)} — {_escape(first.title)}[/bold cyan]  "
                f"[dim]({_escape(first.work_id)})[/dim]"
            )
            for ex in excerpts:
                tag = (
                    f"  [green](matched: {_escape(', '.join(ex.matched_words))})[/green]"
                    if ex.matched_words
                    else ""
                )
                c.print(f"\n[bold]§ {_escape(ex.section_id)}[/bold]{tag}\n  {_escape(ex.text)}")
            return

        rows = bib.patristic_commentaries(book, kind=kind)
    except typer.Exit:
        raise
    except Exception as exc:
        raise fail(str(exc)) from None

    if json_out:
        emit_json(rows)
        return

    c = console()
    from rich.table import Table

    table = Table(title=f"Greek Patristic Commentaries ({len(rows)} volume(s))")
    table.add_column("Book", style="cyan")
    table.add_column("Work ID", style="dim")
    table.add_column("Author", style="green")
    table.add_column("Title")
    for r in rows:
        table.add_row(
            _escape(r["book"]),
            _escape(r["work_id"]),
            _escape(r["author"]),
            _escape(r["title"]),
        )
    c.print(table)
    if rows:
        sample = rows[0]["work_id"]
        c.print(
            f"[dim]Read:  aegean bible commentary read {_escape(rows[0]['book'])}   "
            f"or   aegean bible commentary {_escape(sample)}[/dim]"
        )


@bible_app.command("books")
def books_cmd(
    collection: str = typer.Argument(
        "nt",
        help="What to list: 'nt' (27 books), 'lxx' (56 books), 'editions' (9), 'witnesses' (13), or 'all'.",
        autocompletion=shell_complete_bible_collection,
    ),
    section: str | None = typer.Option(None, "--section", help="Optional LXX section filter (Pentateuch, Wisdom, ...)."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List available NT books, Septuagint (LXX) books, NT editions, or early manuscript witnesses."""
    import aegean.greek.bible as bib

    col = collection.strip().lower()
    if col == "all":
        payload = {
            "nt": bib.nt_books(),
            "lxx": bib.lxx_books(section=section),
            "editions": bib.nt_editions(),
            "witnesses": bib.witnesses(),
        }
        if json_out:
            emit_json(payload)
            return
        c = console()
        from rich.table import Table

        summary = Table(title="Biblical & Koine Greek Catalogs")
        summary.add_column("Collection", style="cyan")
        summary.add_column("Count", justify="right", style="bold")
        summary.add_column("List command", style="dim")
        summary.add_row("nt", str(len(payload["nt"])), "aegean bible books nt")
        summary.add_row("lxx", str(len(payload["lxx"])), "aegean bible books lxx")
        summary.add_row("editions", str(len(payload["editions"])), "aegean bible books editions")
        summary.add_row("witnesses", str(len(payload["witnesses"])), "aegean bible books witnesses")
        c.print(summary)
        return

    if col == "nt":
        rows = bib.nt_books()
    elif col == "lxx":
        rows = bib.lxx_books(section=section)
    elif col == "editions":
        rows = bib.nt_editions()
    elif col == "witnesses":
        rows = bib.witnesses()
    else:
        raise fail(f"unknown collection {collection!r}; expected 'nt', 'lxx', 'editions', 'witnesses', or 'all'")

    if json_out:
        emit_json(rows)
        return

    c = console()
    from rich.table import Table

    if col == "nt":
        table = Table(title=f"Greek New Testament Books ({len(rows)})")
        table.add_column("OSIS", style="cyan")
        table.add_column("Aliases")
        for r in rows:
            table.add_row(_escape(r["name"]), _escape(", ".join(r["aliases"])))
        c.print(table)
        c.print("[dim]Read one:  aegean bible read John 1.1-18[/dim]")
    elif col == "lxx":
        table = Table(title=f"Septuagint (LXX) Books ({len(rows)})")
        table.add_column("Name", style="cyan")
        table.add_column("Title", style="bold")
        table.add_column("Section", style="green")
        table.add_column("Work ID", style="dim")
        for r in rows:
            table.add_row(
                _escape(r["name"]),
                _escape(r["title"]),
                _escape(r["section"]),
                _escape(r["work_id"]),
            )
        c.print(table)
        c.print("[dim]Read one:  aegean bible read Gen 1:1-5   |   MT Psalm:  aegean bible read Ps 23 --mt[/dim]")
    elif col == "editions":
        table = Table(title=f"Greek New Testament Editions ({len(rows)})")
        table.add_column("ID", style="cyan")
        table.add_column("Edition", style="bold")
        table.add_column("License", style="dim")
        for r in rows:
            table.add_row(_escape(r["id"]), _escape(r["name"]), _escape(r["license"]))
        c.print(table)
    else:
        table = Table(title=f"Early Greek NT Manuscript Witnesses ({len(rows)})")
        table.add_column("Siglum", style="cyan")
        table.add_column("Alias", style="bold")
        table.add_column("Manuscript")
        table.add_column("Date", style="green")
        table.add_column("Text Type", style="dim")
        for r in rows:
            table.add_row(
                _escape(r["siglum"]),
                _escape(r["alias"]),
                _escape(r["name"]),
                _escape(r["century"]),
                _escape(r["text_type"]),
            )
        c.print(table)


@bible_app.command("psalm")
def psalm_cmd(
    number: int = typer.Argument(..., help="Psalm number to convert (LXX 1–151 or MT 1–150)."),
    from_system: str = typer.Option("mt", "--from", help="Input numbering system: 'mt' (Masoretic/English) or 'lxx' (Septuagint)."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Convert Psalm numbers between Masoretic (Hebrew/English) and Septuagint (LXX) numbering."""
    import aegean.greek.bible as bib

    src = from_system.strip().lower()
    try:
        if src == "mt":
            mapped = bib.psalm_mt_to_lxx(number)
            target = "lxx"
        elif src == "lxx":
            mapped = bib.psalm_lxx_to_mt(number)
            target = "mt"
        else:
            raise ValueError(f"--from must be 'mt' or 'lxx', got {from_system!r}")
    except Exception as exc:
        raise fail(str(exc)) from None

    if json_out:
        emit_json({"from": src, "input": number, "to": target, "psalms": list(mapped)})
        return

    c = console()
    if not mapped:
        c.print(f"[cyan]LXX Psalm {number}[/cyan] has no Masoretic counterpart (extra-canonical in MT).")
    else:
        rhs = ", ".join(str(n) for n in mapped)
        c.print(f"[cyan]{src.upper()} Psalm {number}[/cyan] ↔ [bold green]{target.upper()} Psalm {rhs}[/bold green]")


@bible_app.command("status")
def status_cmd(
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Show which Biblical & Koine Greek texts, editions, witnesses, and commentaries are installed."""
    import aegean.greek.bible as bib
    from aegean.library import format_size, list_items, list_packs

    pack = next(p for p in list_packs() if p.pack.id == "biblical")
    bundles = list_items(category="bible")
    bundle_rows = [it for it in bundles if it.kind == "dataset" and it.id in pack.pack.items]
    comms_installed = list_items(category="commentary", status="downloaded")
    total_comms = len(bib.patristic_commentaries())

    if json_out:
        emit_json(
            {
                "pack": pack.to_dict(),
                "bundles": [it.to_dict() for it in bundle_rows],
                "installed_commentaries": [it.to_dict() for it in comms_installed],
            }
        )
        return

    c = console()
    from rich.table import Table

    tbl = Table(title=f"Biblical & Koine Greek Texts ({pack.installed_count}/{pack.total_count} bundles installed)")
    tbl.add_column("ID", style="cyan")
    tbl.add_column("Status")
    tbl.add_column("Size", style="dim")
    tbl.add_column("Contents")
    for it in bundle_rows:
        st = "[green]installed[/green]" if it.installed else "[yellow]not installed[/yellow]"
        sz = format_size(it.bytes) if it.installed and it.bytes else it.size_hint
        tbl.add_row(_escape(it.id), st, _escape(sz), _escape(it.title))
    c.print(tbl)
    c.print(f"[dim]Patristic commentaries available locally: {len(comms_installed)} of {total_comms}[/dim]")
    if pack.missing_ids:
        c.print(
            "[bold]Install all missing bundles:[/bold] `aegean bible install` "
            "(or e.g. `aegean bible install editions lxx`)"
        )


@bible_app.command("install")
def install_cmd(
    targets: list[str] | None = typer.Argument(
        None,
        help=(
            "What to install (default: all 5 Biblical bundles). Accepts: biblical, nt, editions, "
            "witnesses, strongs, lxx, commentary:<book>, or a TLG work ID."
        ),
        autocompletion=shell_complete_bible_install,
    ),
    force: bool = typer.Option(False, "--force", help="Re-download even if already installed."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Download Biblical & Koine Greek texts, editions, witnesses, Strong's, LXX, or commentaries."""
    from aegean.data import FetchAborted
    from aegean.library import format_size, install

    wanted = list(targets) if targets else ["biblical"]
    # Accept bare "all" as an alias for the biblical pack
    wanted = ["biblical" if t.strip().lower() == "all" else t for t in wanted]

    def _on_progress(msg: str) -> None:
        if not json_out:
            print(msg, file=sys.stderr, flush=True)

    try:
        results = install(wanted, force=force, progress=_on_progress)
    except (LookupError, FetchAborted) as exc:
        raise fail(str(exc)) from None

    if json_out:
        emit_json([r.to_dict() for r in results])
        if any(r.status == "failed" for r in results):
            raise typer.Exit(1)
        return

    c = console()
    failed = 0
    for r in results:
        if r.status == "installed":
            sz = f" ({format_size(r.bytes)})" if r.bytes else ""
            c.print(f"[green]installed[/green] {_escape(r.id)}{_escape(sz)} — {_escape(r.title)}")
        elif r.status == "already_installed":
            sz = f" ({format_size(r.bytes)})" if r.bytes else ""
            c.print(f"[dim]already installed[/dim] {_escape(r.id)}{_escape(sz)}")
        elif r.status == "bundled":
            c.print(f"[dim]bundled[/dim] {_escape(r.id)}")
        else:
            failed += 1
            c.print(f"[red]failed[/red] {_escape(r.id)}: {_escape(str(r.error or ''))}")
    if failed:
        raise typer.Exit(1)

