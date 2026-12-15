"""``aegean library …``: unified corpus, text, lexicon, and model manager.

One command group for every resource pyaegean supports: bundled corpora,
downloadable corpora, Biblical & Koine Greek bundles, all 1,778 Perseus /
First1KGreek literary works, 112 Greek patristic commentaries, lexica, models,
and named packs (``biblical``, ``church-fathers``, ``patristic``,
``ancient-greek``, ``byzantine-pack``, ``aegean``, ``epigraphy``, ``literary``,
``lexica``, ``translations``, ``neural``, ``syntax``).
"""

from __future__ import annotations

import sys

import typer

from ._common import JSON_OPT, console, emit_json, fail, table
from ._complete import (
    shell_complete_library_category,
    shell_complete_library_install_target,
    shell_complete_library_remove_target,
)

library_app = typer.Typer(
    pretty_exceptions_show_locals=False,
    help=(
        "Manage all corpora, Biblical texts, Greek literary works, commentaries, "
        "lexica, and models in one place."
    ),
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _status_badge(status: str, nbytes: int | None, size_hint: str) -> str:
    from aegean.library import format_size

    if status == "bundled":
        return "bundled"
    if status == "installed":
        sz = format_size(nbytes) if nbytes else ""
        return f"installed ({sz})" if sz else "installed"
    return f"available ({size_hint})" if size_hint else "available"


def _render_status(json_out: bool = False) -> None:
    from aegean.library import format_size, summary

    snap = summary()
    if json_out:
        emit_json(snap)
        return

    c = console()
    c.print(
        f"[bold cyan]Local library[/bold cyan]  [dim]{snap['store_path']}[/dim]\n"
        f"  [green]{snap['bundled_count']} bundled[/green] · "
        f"[green]{snap['downloaded_count']} downloaded[/green] "
        f"({snap['installed_size'] or '0 B'} on disk)\n"
    )

    cat_labels = {
        "corpus": "Corpora (Aegean & Greek)",
        "bible": "Biblical & Koine Greek",
        "patristics": "Church Fathers & Patristics",
        "classical": "Ancient, Classical & Imperial Greek",
        "byzantine": "Byzantine Greek",
        "work": "Greek literary works (TEI)",
        "commentary": "Patristic commentaries",
        "lexicon": "Greek dictionaries",
        "model": "NLP & neural models",
        "other": "Benchmarks & media",
    }
    rows: list[list[str]] = []
    for key, label in cat_labels.items():
        info = snap["categories"][key]
        rows.append(
            [
                key,
                label,
                str(info["bundled"]),
                str(info["downloaded"]),
                str(info["available"]),
                format_size(info["bytes"]) if info["bytes"] else "—",
            ]
        )
    table(
        "Resources by category",
        ["category", "group", "bundled", "downloaded", "available", "on disk"],
        rows,
    )

    pack_rows: list[list[str]] = []
    for p in snap["packs"]:
        prog = f"{p['installed_count']}/{p['total_count']}"
        state = "complete" if p["complete"] else f"{prog} installed"
        pack_rows.append([p["id"], p["title"], state, p["size_hint"]])
    table(
        "Installable packs  (`aegean library install <pack>`)",
        ["pack", "contents", "status", "size"],
        pack_rows,
    )
    c.print(
        "[dim]Examples: aegean library install biblical · aegean library search Plato · "
        "aegean library list --installed · aegean library remove <name>[/dim]"
    )


@library_app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    json_out: bool = JSON_OPT,
) -> None:
    """Show local library status when invoked without a subcommand."""
    if ctx.invoked_subcommand is None:
        _render_status(json_out=json_out)


@library_app.command("status")
def status_cmd(json_out: bool = JSON_OPT) -> None:
    """Show installed resources, disk usage, and pack completion across all categories."""
    _render_status(json_out=json_out)


@library_app.command("packs")
def packs_cmd(json_out: bool = JSON_OPT) -> None:
    """List named resource packs for one-command installation."""
    from aegean.library import list_packs

    packs = list_packs()
    if json_out:
        emit_json([p.to_dict() for p in packs])
        return

    rows: list[list[str]] = []
    for st in packs:
        p = st.pack
        state = (
            "complete"
            if st.complete
            else f"{st.installed_count}/{st.total_count} installed"
        )
        rows.append([p.id, p.title, state, p.size_hint, ", ".join(p.items)])
    table(
        "Named packs  (`aegean library install <pack>`)",
        ["pack", "title", "status", "size", "items"],
        rows,
    )


@library_app.command("list")
def list_cmd(
    category: str | None = typer.Argument(
        None,
        help="Optional category: corpus, bible, patristics, classical, byzantine, work, commentary, lexicon, model, other.",
        autocompletion=shell_complete_library_category,
    ),
    installed: bool = typer.Option(False, "--installed", "-i", help="Show bundled and downloaded items."),
    downloaded: bool = typer.Option(False, "--downloaded", "-d", help="Show downloaded items only."),
    available: bool = typer.Option(False, "--available", "-a", help="Show not-yet-downloaded items only."),
    show_all: bool = typer.Option(False, "--all", help="Include all 1,778 Perseus / First1KGreek literary works."),
    query: str | None = typer.Option(None, "--query", "-q", help="Filter by id, title, author, or alias."),
    limit: int | None = typer.Option(None, "--limit", "--top", "-n", min=0, help="Cap the number of rows displayed (0 = all)."),
    json_out: bool = JSON_OPT,
) -> None:
    """List corpora, Biblical texts, Greek works, commentaries, lexica, and models."""
    from aegean.library import list_items

    flags = [f for f, on in (("installed", installed), ("downloaded", downloaded), ("available", available)) if on]
    if len(flags) > 1:
        raise fail("use only one of --installed, --downloaded, or --available")
    status_filter = flags[0] if flags else None

    eff_limit = None if (limit is None or limit <= 0) else limit
    try:
        items = list_items(
            category=category,
            status=status_filter,
            query=query,
            include_works=show_all,
            limit=eff_limit,
        )
    except ValueError as exc:
        raise fail(str(exc)) from None

    if json_out:
        emit_json([it.to_dict() for it in items])
        return

    if not items:
        console().print("No matching library items.")
        return

    if limit == 0:
        cap = len(items)
    elif limit is not None:
        cap = limit
    else:
        cap = 60 if category in ("work", "commentary") or show_all else len(items)
    shown = items[:cap]
    rows = [
        [
            it.id,
            it.category,
            _status_badge(it.status, it.bytes, it.size_hint),
            it.title,
        ]
        for it in shown
    ]
    title = f"Library items ({len(items)} total)"
    if category:
        title = f"Library: {category} ({len(items)} total)"
    table(title, ["id", "category", "status", "title"], rows)
    if len(items) > len(shown):
        console().print(
            f"[dim]Showing {len(shown)} of {len(items)} — pass --limit 0 or `aegean library search <query>` to narrow.[/dim]"
        )


@library_app.command("search")
def search_cmd(
    query: str = typer.Argument(..., help="Search term (id, author, English or Greek title, alias)."),
    category: str | None = typer.Option(
        None,
        "--category",
        "-c",
        help="Restrict to one category (corpus, bible, patristics, classical, byzantine, work, commentary, lexicon, model, other).",
        autocompletion=shell_complete_library_category,
    ),
    installed: bool = typer.Option(False, "--installed", "-i", help="Only search installed items."),
    limit: int = typer.Option(30, "--limit", "--top", "-n", min=0, help="Maximum matches to show (0 = all)."),
    json_out: bool = JSON_OPT,
) -> None:
    """Search across all corpora, Biblical bundles, 1,778 Perseus/First1K works, 3,844 collection works, commentaries, lexica, and models."""
    from aegean.library import search

    try:
        hits = search(
            query,
            category=category,
            status="installed" if installed else None,
            limit=limit,
        )
    except ValueError as exc:
        raise fail(str(exc)) from None

    if json_out:
        emit_json([it.to_dict() for it in hits])
        return

    if not hits:
        console().print(f"No library items matching {query!r}.")
        return

    rows = [
        [
            it.id,
            it.category,
            _status_badge(it.status, it.bytes, it.size_hint),
            it.title,
        ]
        for it in hits
    ]
    table(f"Search results for {query!r} ({len(hits)})", ["id", "category", "status", "title"], rows)
    console().print("[dim]Install any match with: aegean library install <id>[/dim]")


@library_app.command("info")
def info_cmd(
    target: str = typer.Argument(
        ...,
        help="Item id, pack name, alias, or work title (e.g. nt-editions, biblical, damos, Iliad).",
        autocompletion=shell_complete_library_install_target,
    ),
    json_out: bool = JSON_OPT,
) -> None:
    """Show full metadata, status, license, aliases, and usage for one item or pack."""
    from aegean.library import format_size, get_item, get_pack, list_packs

    pack = get_pack(target)
    if pack is not None:
        st = next(p for p in list_packs() if p.pack.id == pack.id)
        if json_out:
            emit_json(st.to_dict())
            return
        c = console()
        c.print(f"[bold cyan]{pack.id}[/bold cyan] — {pack.title}")
        c.print(f"  {pack.description}")
        c.print(f"  Status: {st.installed_count}/{st.total_count} installed ({pack.size_hint})")
        c.print(f"  Items:  {', '.join(pack.items)}")
        if st.missing_ids:
            c.print(f"  Missing: {', '.join(st.missing_ids)}")
            c.print(f"  Install: [bold]aegean library install {pack.id}[/bold]")
        return

    item = get_item(target)
    if item is None:
        raise fail(f"unknown library item {target!r}; try `aegean library search {target}`")

    if json_out:
        emit_json(item.to_dict())
        return

    c = console()
    c.print(f"[bold cyan]{item.id}[/bold cyan] — {item.title}")
    c.print(f"  Category:    {item.category} ({item.kind})")
    c.print(f"  Status:      {item.status}" + (f" ({format_size(item.bytes)})" if item.bytes else f" ({item.size_hint})"))
    if item.aliases:
        c.print(f"  Aliases:     {', '.join(item.aliases)}")
    if item.author:
        c.print(f"  Author:      {item.author}")
    if item.greek_title:
        c.print(f"  Greek title: {item.greek_title}")
    c.print(f"  License:     {item.license}")
    if item.description:
        c.print(f"  Notes:       {item.description}")
    if item.open_spec:
        c.print(f"  Open:        aegean info {item.open_spec}")
    if not item.installed:
        c.print(f"  Install:     [bold]aegean library install {item.id}[/bold]")
    elif item.removable:
        c.print(f"  Remove:      aegean library remove {item.id}")


def _run_staged_setup_cli(
    *,
    profile: str,
    exclude_nc: bool,
    force: bool,
    dry_run: bool,
    json_out: bool,
) -> None:
    from aegean.data import FetchAborted
    from aegean.library import format_size, setup, setup_plan

    try:
        plan = setup_plan(profile=profile, exclude_nc=exclude_nc)
    except ValueError as exc:
        raise fail(str(exc)) from None

    if dry_run:
        if json_out:
            emit_json(plan.to_dict())
            return
        c = console()
        c.print(
            f"[bold cyan]Staged setup plan[/bold cyan]  profile=[bold]{plan.profile}[/bold]  "
            f"[dim]{plan.store_path}[/dim]"
            + ("  [yellow](excluding NonCommercial/academic-only)[/yellow]" if plan.exclude_nc else "")
        )
        rows = [
            [
                f"{idx}/{len(plan.stages)}",
                st.id,
                st.title,
                f"{len(st.installed_ids)}/{len(st.items)}",
                str(len(st.missing_ids)),
                st.size_hint,
            ]
            for idx, st in enumerate(plan.stages, start=1)
        ]
        table(
            f"Stages ({plan.installed_count}/{plan.total_items} installed, {plan.missing_count} to download)",
            ["step", "stage", "contents", "installed", "to fetch", "est. size"],
            rows,
        )
        if plan.skipped_items:
            skipped_str = ", ".join(f"{s['id']} ({s['reason']})" for s in plan.skipped_items)
            c.print(f"[dim]Skipped: {skipped_str}[/dim]")
        c.print(
            f"[dim]Run without --dry-run to download: aegean setup --profile {plan.profile}"
            + (" --exclude-nc" if plan.exclude_nc else "")
            + "[/dim]"
        )
        return

    def _on_progress(msg: str) -> None:
        if not json_out:
            print(msg, file=sys.stderr, flush=True)

    try:
        result = setup(
            profile=profile,
            exclude_nc=exclude_nc,
            force=force,
            dry_run=False,
            progress=_on_progress,
        )
    except (LookupError, ValueError, FetchAborted) as exc:
        raise fail(str(exc)) from None

    if json_out:
        emit_json(result.to_dict())
        if result.failed:
            raise typer.Exit(1)
        return

    c = console()
    c.print(
        f"[bold cyan]Setup complete[/bold cyan] (profile={result.profile}): "
        f"[green]{len(result.installed)} installed[/green] "
        f"({format_size(result.total_bytes_installed) or '0 B'}), "
        f"[dim]{len(result.already_installed)} already installed[/dim], "
        f"[dim]{len(result.skipped)} skipped[/dim]"
        + (f", [red]{len(result.failed)} failed[/red]" if result.failed else "")
    )
    if result.skipped:
        skipped_str = ", ".join(f"{s['id']} ({s['reason']})" for s in result.skipped)
        c.print(f"[dim]Skipped: {skipped_str}[/dim]")
    for r in result.failed:
        c.print(f"[red]failed[/red] {r.id}: {r.error}")
    if result.failed:
        raise typer.Exit(1)


@library_app.command("install")
def install_cmd(
    targets: list[str] | None = typer.Argument(
        None,
        help=(
            "One or more packs, datasets, corpora, aliases, work IDs, titles, or author:<name> "
            "(e.g. biblical, nt-editions, lxx, damos, Iliad, tlg0012.tlg001, author:Homer). "
            "Omit and pass --all for one-stop staged installation of all hosted assets."
        ),
        autocompletion=shell_complete_library_install_target,
    ),
    install_all: bool = typer.Option(
        False,
        "--all",
        help="Download all hosted datasets in predetermined staged order (same as `aegean setup`).",
    ),
    profile: str = typer.Option(
        "all",
        "--profile",
        help="Staged profile when using --all: core, scholar, or all.",
    ),
    exclude_nc: bool = typer.Option(
        False,
        "--exclude-nc",
        help="With --all, skip NonCommercial and academic-only datasets.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Preview what would be downloaded without downloading.",
    ),
    force: bool = typer.Option(False, "--force", help="Re-download even if already installed."),
    version: str | None = typer.Option(
        None,
        "--version",
        help="Fetch a pinned historical dataset release (see `aegean library versions`).",
    ),
    json_out: bool = JSON_OPT,
) -> None:
    """Download and install corpora, Biblical bundles, packs, literary works, lexica, or models."""
    from aegean.data import FetchAborted
    from aegean.library import format_size, install, resolve_targets

    if install_all:
        if targets:
            raise fail("do not combine explicit targets with --all")
        if version is not None:
            raise fail("do not combine --version with --all")
        _run_staged_setup_cli(
            profile=profile,
            exclude_nc=exclude_nc,
            force=force,
            dry_run=dry_run,
            json_out=json_out,
        )
        return

    if not targets:
        raise fail("specify target(s) to install or pass --all (or run `aegean setup`)")
    if profile != "all":
        raise fail("--profile requires --all (or run `aegean setup --profile ...`)")
    if exclude_nc:
        raise fail("--exclude-nc requires --all (or run `aegean setup --exclude-nc`)")

    if dry_run:
        try:
            resolved = resolve_targets(targets)
        except LookupError as exc:
            raise fail(str(exc)) from None
        if json_out:
            emit_json({"dry_run": True, "targets": [it.to_dict() for it in resolved]})
            return
        rows = [
            [
                it.id,
                it.category,
                _status_badge(it.status, it.bytes, it.size_hint),
                it.title,
            ]
            for it in resolved
        ]
        table(
            f"Install preview ({len(resolved)} target(s), dry run)",
            ["id", "category", "status", "title"],
            rows,
        )
        console().print("[dim]Run without --dry-run to download.[/dim]")
        return

    def _on_progress(msg: str) -> None:
        if not json_out:
            print(msg, file=sys.stderr, flush=True)

    try:
        results = install(targets, force=force, version=version, progress=_on_progress)
    except (LookupError, ValueError) as exc:
        raise fail(str(exc)) from None
    except FetchAborted as exc:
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
            c.print(f"[green]installed[/green] {r.id}{sz} — {r.title}")
        elif r.status == "already_installed":
            sz = f" ({format_size(r.bytes)})" if r.bytes else ""
            c.print(f"[dim]already installed[/dim] {r.id}{sz}")
        elif r.status == "bundled":
            c.print(f"[dim]bundled[/dim] {r.id} (always available offline)")
        else:
            failed += 1
            c.print(f"[red]failed[/red] {r.id}: {r.error}")
    if failed:
        raise typer.Exit(1)


def setup_cmd(
    profile: str = typer.Option(
        "all",
        "--profile",
        "-p",
        help="Staged download profile: all (every hosted dataset), scholar (lexica + models + syntax + all Greek corpora), or core (lexica + Aegean + Biblical + neural models + syntax DBs).",
    ),
    exclude_nc: bool = typer.Option(
        False,
        "--exclude-nc",
        help="Skip NonCommercial and academic-reference-only datasets.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Show the ordered staged download plan without fetching anything.",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Re-download items even if already installed.",
    ),
    json_out: bool = JSON_OPT,
) -> None:
    """One-stop staged downloader for all hosted pyaegean lexica, models, corpora, and syntax DBs."""
    _run_staged_setup_cli(
        profile=profile,
        exclude_nc=exclude_nc,
        force=force,
        dry_run=dry_run,
        json_out=json_out,
    )


def register_setup(app: typer.Typer) -> None:
    """Register the top-level ``aegean setup`` command on the root Typer app."""
    app.command("setup")(setup_cmd)


@library_app.command("remove")
def remove_cmd(
    targets: list[str] | None = typer.Argument(
        None,
        help="Pack, dataset, corpus, work ID, title, or author:<name> to delete from disk.",
        autocompletion=shell_complete_library_remove_target,
    ),
    remove_all: bool = typer.Option(False, "--all", help="Delete every downloaded dataset and Greek work."),
    version: str | None = typer.Option(
        None,
        "--version",
        help="Remove only one cached historical dataset release (see `aegean library versions`).",
    ),
    json_out: bool = JSON_OPT,
) -> None:
    """Delete downloaded datasets, corpora, works, commentaries, or packs to reclaim disk space."""
    from aegean.library import format_size, remove

    if targets and remove_all:
        raise fail("do not combine explicit targets with --all")
    if version is not None and remove_all:
        raise fail("do not combine --version with --all")
    if not targets and not remove_all:
        raise fail("specify target(s) to remove or pass --all (see `aegean library list --downloaded`)")

    try:
        results = remove(targets, remove_all=remove_all, version=version)
    except (LookupError, ValueError) as exc:
        raise fail(str(exc)) from None

    total_reclaimed = sum(r.bytes_reclaimed for r in results)
    if json_out:
        emit_json(
            {
                "results": [r.to_dict() for r in results],
                "reclaimed_bytes": total_reclaimed,
            }
        )
        if any(r.status == "failed" for r in results):
            raise typer.Exit(1)
        return

    c = console()
    if not results:
        c.print("Nothing to remove: no downloaded items matched.")
        return

    failed = 0
    removed_count = 0
    for r in results:
        if r.status == "removed":
            removed_count += 1
            c.print(
                f"[green]removed[/green] {r.id} ({format_size(r.bytes_reclaimed)} reclaimed)"
            )
        elif r.status == "not_installed":
            c.print(f"[dim]not installed[/dim] {r.id}")
        elif r.status == "bundled":
            c.print(f"[yellow]bundled[/yellow] {r.id}: cannot be removed")
        else:
            failed += 1
            c.print(f"[red]failed[/red] {r.id}: {r.error}")
    if removed_count > 1:
        c.print(f"Reclaimed {format_size(total_reclaimed)} across {removed_count} items.")
    if failed:
        raise typer.Exit(1)


@library_app.command("store")
def store_cmd(json_out: bool = JSON_OPT) -> None:
    """Show the local data store directory and every downloaded entry on disk."""
    from aegean.data import cache_dir
    from aegean.library import format_size

    root = cache_dir()
    entries: list[dict[str, object]] = []
    display_rows: list[list[str]] = []
    if root.exists():
        for child in sorted(root.iterdir()):
            if child.name.endswith((".lock", ".sha256")):
                continue
            size = (
                sum(f.stat().st_size for f in child.rglob("*") if f.is_file())
                if child.is_dir()
                else child.stat().st_size
            )
            entries.append({"name": child.name, "mb": round(size / 1e6, 1)})
            display_rows.append([child.name, format_size(size)])
    if json_out:
        emit_json({"store": str(root), "cache_dir": str(root), "entries": entries})
        return
    table(
        f"local data store: {root} (override with PYAEGEAN_CACHE)",
        ["entry", "size"],
        display_rows,
    )
    print(
        "entries are permanent local downloads: nothing is re-fetched, evicted, or "
        "expires; delete with `aegean library remove NAME` (or --all)."
    )


@library_app.command("versions")
def versions_cmd(json_out: bool = JSON_OPT) -> None:
    """Show the dataset reproducibility manifest (every pinned version and SHA-256)."""
    from aegean.data import versions as _versions

    manifest = _versions()
    if json_out:
        emit_json(manifest)
        return
    rows = [["package", str(manifest["package"]), ""]]
    rows += [
        [f"bundled/{name}", str(info["sha256"])[:16] + "…", f"{info['bytes']} B"]
        for name, info in manifest["bundled"].items()
    ]
    for name, info in manifest["fetched"].items():
        if info["sha256"]:
            sha = str(info["sha256"])[:16] + "…"
        elif info.get("url_overridden"):
            sha = "(overridden: sha not enforced)"
        else:
            sha = "(unpinned)"
        rows.append(
            [f"fetched/{name}", sha, "cached" if info["cached"] else "not cached"]
        )
        for pin in info.get("history", []):
            status = "cached" if pin.get("cached") else "not cached"
            note = f"{status} (superseded by {pin['superseded']})" if pin.get("superseded") else status
            rows.append(
                [f"fetched/{name}@{pin['version']}", str(pin["sha256"])[:16] + "…", note]
            )
    table("library versions (pin with --json for reproducibility)", ["dataset", "sha256", "status"], rows)
