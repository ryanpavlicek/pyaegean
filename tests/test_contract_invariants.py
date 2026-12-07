"""Automated CLI & MCP contract invariants and hostile-input fuzz guards.

These tests introspect the live Typer/Click CLI tree and the live MCP tool
registry so newly added commands or tools cannot silently ship without
non-negative numeric bounds, destructive-flag conflict guards, or structured
error handling on hostile inputs.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from aegean.cli import _build_app
from aegean.mcp_server import TOOLS

_BOUNDED_NUMERIC_OPTS: frozenset[str] = frozenset(
    {
        "--limit",
        "--top",
        "--min-frequency",
        "--min-target",
        "--min-size",
        "--min-docs",
        "--offset",
        "--max-tokens",
        "--budget",
        "--k",
        "--min-count",
        "--n",
        "--window",
        "--dim",
        "--max-iters",
        "--top-k",
        "--beam-size",
    }
)

# Read-only commands where a positional filter + --all is intentional (not destructive).
_READONLY_ALL_ALLOWLIST: frozenset[str] = frozenset({"aegean library list"})

# MCP tools whose docstrings explicitly document `limit <= 0` as "return all from offset".
_MCP_LEGACY_UNLIMITED_LIMIT: frozenset[str] = frozenset(
    {
        "search_signs",
        "balance_accounts",
        "query_corpus",
        "greek_catalog",
    }
)


def _walk_leaf_commands() -> list[tuple[list[str], Any]]:
    root = get_command(_build_app())
    out: list[tuple[list[str], Any]] = []

    def _visit(cmd: Any, path: list[str]) -> None:
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in sorted(subs.items()):
                _visit(sub, [*path, name])
            return
        out.append((path, cmd))

    _visit(root, ["aegean"])
    return out


def _option_min(param: Any) -> int | float | None:
    m = getattr(param, "min", None)
    if m is not None:
        return m
    ptype = getattr(param, "type", None)
    return getattr(ptype, "min", None)


def test_every_cli_numeric_bound_option_enforces_min_ge_zero() -> None:
    """Every --limit/--top/--offset/--dim/--budget/--min-* CLI option must enforce min >= 0."""
    leaves = _walk_leaf_commands()
    assert len(leaves) >= 120, f"expected >=120 CLI commands, found {len(leaves)}"

    offenders: list[str] = []
    for path, cmd in leaves:
        cmd_str = " ".join(path)
        for param in getattr(cmd, "params", ()):
            if getattr(param, "param_type_name", "") != "option":
                continue
            if getattr(param, "is_flag", False):
                continue
            opts = set(getattr(param, "opts", ()))
            for opt in sorted(opts & _BOUNDED_NUMERIC_OPTS):
                min_v = _option_min(param)
                if min_v is None or min_v < 0:
                    offenders.append(f"{cmd_str} {opt} (param={param.name!r}, min={min_v!r})")

    assert not offenders, (
        "CLI numeric options missing min>=0 (allows negative-slice or nonsensical args):\n  "
        + "\n  ".join(offenders)
    )


def test_every_destructive_or_mutating_cli_all_flag_rejects_explicit_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any mutating CLI command with both positional target(s) and --all must reject combining them."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    app = _build_app()
    runner = CliRunner()

    checked: list[str] = []
    for path, cmd in _walk_leaf_commands():
        cmd_str = " ".join(path)
        if cmd_str in _READONLY_ALL_ALLOWLIST:
            continue
        params = list(getattr(cmd, "params", ()))
        has_all = any(
            getattr(p, "param_type_name", "") == "option" and "--all" in set(getattr(p, "opts", ()))
            for p in params
        )
        pos_args = [p for p in params if getattr(p, "param_type_name", "") == "argument"]
        if not (has_all and pos_args):
            continue

        checked.append(cmd_str)
        argv = [*path[1:], "nonexistent-guard-target", "--all"]
        res = runner.invoke(app, argv, env={"COLUMNS": "160", "NO_COLOR": "1", "FORCE_COLOR": "", "TERM": "dumb"})
        assert res.exit_code != 0, f"{cmd_str} accepted positional target + --all (exit 0)"
        assert res.exception is None or isinstance(res.exception, SystemExit), (
            f"{cmd_str} raised uncaught exception: {res.exception!r}"
        )

    assert "aegean data remove" in checked
    assert "aegean library remove" in checked
    assert "aegean library install" in checked


@pytest.mark.parametrize(
    "argv",
    [
        ["library", "list", "--limit", "-5"],
        ["library", "search", "homer", "--limit", "-1"],
        ["load", "lineara", "--limit", "-1"],
        ["query", "lineara", "--limit", "-1"],
        ["stats", "lineara", "--top", "-5"],
        ["dispersion", "lineara", "--top", "-1"],
        ["keyness", "lineara", "--reference", "linearb", "--top", "-1"],
        ["find", "λόγος", "greek", "--offline", "--limit", "-3"],
        ["find", "λόγος", "greek", "--offline", "--dim", "-1"],
        ["plot", "freq", "lineara", "-o", "out.png", "--top", "-1"],
        ["plot", "network", "lineara", "--word", "KU-RO", "-o", "out.png", "--min-count", "0"],
        ["bible", "search", "λόγος", "--offline", "--limit", "-1"],
        ["bible", "word-study", "λόγος", "--offline", "--limit", "-1"],
        ["greek", "catalog", "--limit", "-1"],
        ["greek", "transliterate", "logos", "--limit", "-1"],
        ["greek", "syntax-search", "upos=VERB", "--limit", "-1"],
        ["greek", "syntax-search", "upos=VERB", "--offset", "-1"],
        ["greek", "parallels", "λόγος", "--offline", "--limit", "-1"],
        ["greek", "restore", "εδοξεν [..] τωι", "--offline", "--limit", "-1"],
        ["review", "export", "greek", "-o", "rev.csv", "--budget", "-1"],
    ],
)
def test_cli_negative_numeric_options_fail_cleanly_without_tracebacks(
    argv: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative bounds fail cleanly at CLI option parsing with zero raw Python tracebacks."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    app = _build_app()
    runner = CliRunner()
    res = runner.invoke(app, argv, env={"COLUMNS": "160", "NO_COLOR": "1", "FORCE_COLOR": "", "TERM": "dumb"})
    assert res.exit_code != 0, f"expected non-zero exit for {argv!r}, got 0: {res.output}"
    assert "Traceback (most recent call last)" not in res.output


def test_every_mcp_tool_validates_negative_offset_and_limit_contracts() -> None:
    """Every MCP tool with offset rejects <0; every strict-limit tool rejects <0 and bool."""
    by_name = {fn.__name__: fn for fn in TOOLS}

    # Verify our sample calls cover EVERY MCP tool that accepts `limit` or `offset`.
    declared_limit_or_offset = {
        fn.__name__
        for fn in TOOLS
        if set(inspect.signature(fn).parameters) & {"limit", "offset"}
    }
    probe_inputs: dict[str, dict[str, Any]] = {
        "search_signs": {"corpus": "lineara", "pattern": "KU"},
        "search_text": {"query": "λόγος", "target": "greek"},
        "balance_accounts": {"corpus": "lineara"},
        "query_corpus": {"corpus": "lineara", "where": [{"field": "site-is", "value": "Haghia Triada"}]},
        "library_search": {"query": "homer"},
        "greek_catalog": {"query": "homer"},
        "greek_transliterate": {"text": "logos"},
        "biblical_strongs": {"query": "love"},
        "biblical_word_study": {"query": "λόγος"},
        "biblical_lxx": {"book": "Gen", "query": "θεός"},
        "biblical_commentary": {"book": "John"},
    }
    assert set(probe_inputs) == declared_limit_or_offset, (
        "MCP tool with limit/offset parameter was added without contract coverage in "
        f"test_contract_invariants.py: {sorted(declared_limit_or_offset ^ set(probe_inputs))}"
    )

    for name, base_kwargs in sorted(probe_inputs.items()):
        fn = by_name[name]
        params = set(inspect.signature(fn).parameters)

        if "offset" in params:
            out = fn(**base_kwargs, offset=-1)
            assert isinstance(out, dict) and "error" in out, (
                f"MCP tool {name} accepted offset=-1 without structured error: {out!r}"
            )

        if "limit" in params and name not in _MCP_LEGACY_UNLIMITED_LIMIT:
            for bad_limit in (-1, -5, True):
                out = fn(**base_kwargs, limit=bad_limit)
                assert isinstance(out, dict) and "error" in out, (
                    f"MCP tool {name} accepted limit={bad_limit!r} without structured error: {out!r}"
                )
