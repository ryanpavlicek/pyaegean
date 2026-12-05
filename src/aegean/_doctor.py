"""The doctor report builder: the offline environment check as one JSON-ready document.

Measures Python/pyaegean versions, which optional extras are importable, the local
data-store state (per-dataset download state, leftover partial downloads, writability),
the neural model bundles, and the opt-in analysis cache. Entirely offline; nothing heavy
is imported (extras are detected with find_spec only).

Deliberately free of CLI dependencies: both the ``aegean doctor`` command and the
terminal UI's data screen render this same report, and the TUI must be able to build it
in a ``[tui]``-only environment (no typer).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_MIN_PYTHON = (3, 10)

# extra -> (modules that must be importable, what the extra unlocks). Detection
# is find_spec-only, so nothing heavy is actually imported: onnxruntime,
# geopandas, matplotlib and friends all stay unloaded while doctor runs.
_EXTRAS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("data", ("pandas",), "DataFrame interop (to_dataframe)"),
    ("neural", ("onnxruntime", "tokenizers", "numpy"), "the neural Greek pipeline"),
    ("spacy", ("spacy",), "loss-aware spaCy Doc interoperability"),
    ("stanza", ("stanza",), "loss-aware Stanza Document interoperability"),
    ("cltk", ("cltk",), "loss-aware CLTK Doc and Process interoperability"),
    (
        "interop",
        ("spacy", "stanza", "cltk"),
        "spaCy and Stanza adapters, plus CLTK on Python 3.13+",
    ),
    ("anthropic", ("anthropic",), "the Anthropic provider (aegean.ai)"),
    ("openai", ("openai",), "the OpenAI, Grok, OpenRouter, and local providers (aegean.ai)"),
    ("gemini", ("google.genai",), "the Gemini provider (aegean.ai)"),
    ("epidoc", ("lxml",), "schema-valid EpiDoc export"),
    ("geo", ("geopandas", "shapely"), "the geospatial layer (aegean.geo)"),
    ("viz", ("matplotlib",), "one-line plots (aegean plot)"),
    ("parquet", ("pyarrow",), "Parquet export"),
    ("cli", ("typer", "rich", "prompt_toolkit"), "this command-line interface"),
    ("mcp", ("mcp",), "the aegean-mcp server"),
    ("tui", ("textual",), "the terminal UI (aegean tui)"),
)

# The fetchable neural model bundles, surfaced in their own section (they are
# regular datasets; this answers "are the models here?" directly).
_MODEL_BUNDLES = ("grc-joint", "grc-embed", "grc-restore", "grc-lemma-neural")

# Store files that only exist mid-download, mid-extraction, or mid-swap; found at rest
# they are leftovers from an interrupted fetch (``.old`` is a superseded extraction the
# re-pin swap renames aside — normally deleted a moment later). Longest suffix first so
# ``name.part.info`` strips to ``name``, not ``name.info``.
_ORPHAN_SUFFIXES = (".part.info", ".part", ".extract", ".old")


def build_report() -> dict[str, Any]:
    """The full doctor report as one JSON-ready document (measured, offline)."""
    issues: list[dict[str, Any]] = []
    versions = _versions_section(issues)
    extras = _extras_section()
    store = _store_section(issues)
    models = _models_section(store)
    cache = _cache_section()
    return {
        "ok": not issues,
        "issues": issues,
        "versions": versions,
        "extras": extras,
        "data_store": store,
        "models": models,
        "analysis_cache": cache,
    }


# ── section 1: versions ──────────────────────────────────────────────────────
def _python_ok(version_info: Any | None = None) -> bool:
    """Whether the running Python meets pyaegean's floor (3.10)."""
    vi = sys.version_info if version_info is None else version_info
    return bool(tuple(vi[:2]) >= _MIN_PYTHON)


def _versions_section(issues: list[dict[str, Any]]) -> dict[str, Any]:
    import platform

    import aegean

    ok = _python_ok()
    if not ok:
        issues.append(
            {
                "section": "versions",
                "message": f"Python {platform.python_version()} is below pyaegean's 3.10 floor",
                "fix": "run pyaegean on Python 3.10 or newer",
            }
        )
    return {
        "python": platform.python_version(),
        "python_ok": ok,
        "pyaegean": aegean.__version__,
        "platform": platform.platform(),
    }


# ── section 2: optional extras (informational) ───────────────────────────────
def _module_present(name: str) -> bool:
    """Whether ``name`` is importable, without importing it (find_spec only)."""
    import importlib.util

    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):  # a broken/half-removed parent package
        return False


def _extras_section(version_info: Any | None = None) -> list[dict[str, Any]]:
    vi = sys.version_info if version_info is None else version_info
    out: list[dict[str, Any]] = []
    for extra, modules, unlocks in _EXTRAS:
        if extra == "interop" and tuple(vi[:2]) < (3, 13):
            # This mirrors the environment marker in pyproject.toml: installing
            # [interop] on 3.10-3.12 intentionally installs spaCy and Stanza but
            # cannot install CLTK 2.5, whose own Python floor is 3.13.
            modules = tuple(module for module in modules if module != "cltk")
        missing = [m for m in modules if not _module_present(m)]
        out.append(
            {
                "extra": extra,
                "modules": list(modules),
                "installed": not missing,
                "missing": missing,
                "unlocks": unlocks,
                "pip": f'pip install "pyaegean[{extra}]"',
            }
        )
    return out


# ── section 3: the data store ────────────────────────────────────────────────
def _probe_writable(root: Path) -> bool:
    """Whether the store directory accepts a write, proven by one (os.access is
    unreliable on Windows, so a real probe file is created and removed)."""
    import uuid

    probe = root / f".doctor-{uuid.uuid4().hex}.probe"
    try:
        probe.write_bytes(b"")
    except OSError:
        return False
    try:
        probe.unlink()
    except OSError:  # pragma: no cover - written but undeletable is still writable
        pass
    return True


def _store_section(issues: list[dict[str, Any]]) -> dict[str, Any]:
    from aegean.data import _REMOTE, _dir_bytes, present_paths

    try:
        from aegean.data import cache_dir

        root = cache_dir()
    except OSError as exc:
        issues.append(
            {
                "section": "data store",
                "message": f"store directory unavailable: {exc}",
                "fix": "point PYAEGEAN_CACHE at a writable directory",
            }
        )
        return {
            "path": None,
            "writable": False,
            "total_bytes": None,
            "datasets": [],
            "orphans": [],
            "error": str(exc),
        }

    writable = _probe_writable(root)
    if not writable:
        issues.append(
            {
                "section": "data store",
                "message": f"store directory is not writable: {root}",
                "fix": "point PYAEGEAN_CACHE at a writable directory",
            }
        )

    total = 0
    orphans: list[dict[str, Any]] = []
    child_bytes: dict[Path, int] = {}
    versioned_by_dataset: dict[str, int] = {}
    for child in sorted(root.iterdir()):
        size = _dir_bytes(child)
        child_bytes[child] = size
        total += size
        name = child.name
        if "@" in name and not name.endswith(".lock"):
            ds_prefix = name.split("@", 1)[0]
            versioned_by_dataset[ds_prefix] = versioned_by_dataset.get(ds_prefix, 0) + size
        suffix = next((s for s in _ORPHAN_SUFFIXES if name.endswith(s)), None)
        if suffix is None:
            continue
        dataset = name[: -len(suffix)]
        if suffix == ".old":
            # A superseded extraction the re-pin swap renamed aside: the healthy current
            # copy sits next to it, so the fix is deleting the leftover, NOT `data remove`
            # (which would purge the good copy too and force a re-download).
            fix = f"delete {child}"
            message = f"superseded extraction left behind: {name}"
        else:
            fix = f"aegean data remove {dataset}" if dataset in _REMOTE else f"delete {child}"
            message = f"leftover partial download: {name}"
        orphans.append({"file": name, "dataset": dataset, "fix": fix})
        issues.append({"section": "data store", "message": message, "fix": fix})

    def _entry_bytes(p: Path) -> int:
        if p in child_bytes:
            return child_bytes[p]
        size = _dir_bytes(p)
        child_bytes[p] = size
        return size

    datasets = []
    for name in sorted(_REMOTE):  # the same per-dataset state `aegean data list` reports
        spec = _REMOTE[name]
        # Probe the real on-disk footprint (prebuilt indexes land under their
        # built-index filename, agdt-derived members are copied out), matching
        # `aegean data list`; a bare root/name check missed those.
        present = present_paths(spec, root)
        downloaded = bool(present)
        nbytes = (
            sum(_entry_bytes(p) for p in present) + versioned_by_dataset.get(spec.name, 0)
            if downloaded
            else None
        )
        datasets.append(
            {
                "name": name,
                "downloaded": downloaded,
                "bytes": nbytes,
            }
        )
    return {
        "path": str(root),
        "writable": writable,
        "total_bytes": total,
        "datasets": datasets,
        "orphans": orphans,
        "error": None,
    }


# ── section 4: neural model bundles (informational) ──────────────────────────
def _models_section(store: dict[str, Any]) -> list[dict[str, Any]]:
    from aegean.data import _REMOTE

    by_name = {d["name"]: d for d in store["datasets"]}
    out: list[dict[str, Any]] = []
    for name in _MODEL_BUNDLES:
        row = by_name.get(name)
        downloaded: bool | None
        if store["path"] is None:
            downloaded = None  # the store itself is unavailable; nothing to measure
        else:
            downloaded = bool(row and row["downloaded"])
        spec = _REMOTE.get(name)
        out.append(
            {
                "name": name,
                "downloaded": downloaded,
                "note": spec.note if spec is not None else "",
                "fetch": f"aegean data fetch {name}",
            }
        )
    return out


# ── section 5: the opt-in analysis cache (informational) ────────────────────
def _cache_section() -> dict[str, Any]:
    from aegean import cache as analysis_cache

    try:
        info = analysis_cache.stats()
    except OSError as exc:  # PYAEGEAN_ANALYSIS_CACHE set but its directory unusable
        return {"enabled": None, "path": None, "entries": None, "bytes": None, "error": str(exc)}
    size: int | None = None
    if info.get("path"):
        p = Path(str(info["path"]))
        if p.exists():
            size = p.stat().st_size
    return {
        "enabled": info["enabled"],
        "path": info["path"],
        "entries": info["entries"],
        "bytes": size,
        "error": None,
    }


# ── human rendering ──────────────────────────────────────────────────────────
