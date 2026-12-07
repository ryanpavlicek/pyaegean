"""Read-only Library Manager MCP tools (status, packs, and resource discovery)."""

from __future__ import annotations

from typing import Any


def library_status() -> dict[str, Any]:
    """Inspect the unified pyaegean library: bundled vs installed corpora, 12 themed packs
    (biblical, church-fathers, patristic, ancient-greek, byzantine-pack, aegean, epigraphy,
    literary, lexica, translations, neural, syntax), 3,844 categorized Greek collection works, cached Perseus/
    First1KGreek works, and total disk footprint. Strictly read-only, never downloads."""
    from .. import library as lib

    return {
        "summary": lib.summary(),
        "packs": [ps.to_dict() for ps in lib.list_packs()],
    }


def library_search(
    query: str,
    category: str | None = None,
    installed_only: bool = False,
    limit: int = 25,
) -> dict[str, Any]:
    """Search across all 58 hosted datasets, 5 bundled corpora, 3,844 categorized Greek
    collection works, 1,778 Perseus/First1KGreek works, 112 patristic commentaries,
    8 hosted lexica, and neural models by ID, author, title, or alias. Offline, strictly read-only."""
    from .. import library as lib

    q = query.strip()
    if not q:
        return {"error": "query must be non-empty (e.g. 'patrologia', 'Iliad', 'Cyril', 'damos')"}
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        return {"error": f"limit must be a non-negative integer; got {limit!r}"}
    try:
        hits = lib.search(
            q,
            category=category,
            status="installed" if installed_only else None,
            limit=0 if limit == 0 else min(limit, 100),
        )
        return {
            "query": q,
            "category": category,
            "count": len(hits),
            "items": [it.to_dict() for it in hits],
        }
    except ValueError as exc:
        return {"error": str(exc)}


def library_setup_plan(
    profile: str = "all",
    exclude_nc: bool = False,
) -> dict[str, Any]:
    """Inspect the predetermined staged download plan for one-stop setup (`core`, `scholar`,
    or `all`), showing per-stage installed vs missing counts, estimated sizes, and any skipped
    bring-your-own or NonCommercial items. Strictly read-only, never downloads."""
    from .. import library as lib

    try:
        plan = lib.setup_plan(profile=profile, exclude_nc=exclude_nc)
    except ValueError as exc:
        return {"error": str(exc)}
    return plan.to_dict()
