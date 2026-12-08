"""Unit tests for the staged library installer (:mod:`aegean._setup`)."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

import aegean.data as aegean_data
import aegean.library as aegean_library
from aegean._library_meta import InstallResult
from aegean._setup import (
    SETUP_PROFILES,
    SETUP_STAGES,
    SetupPlan,
    SetupResult,
    SetupStage,
    SetupStagePlan,
    _is_noncommercial_license,
    run_setup,
    setup_plan,
)
from aegean.data import DataSpec, FetchAborted


def _write_fake_dataset(spec: DataSpec, root: Path, payload: bytes = b"payload-bytes") -> Path:
    """Create a real on-disk artifact for ``spec`` under ``root``."""
    target = aegean_data.on_disk_paths(spec, root)[0]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target


# ── Coverage, stage ordering, and BYO handling ───────────────────────────────


def test_setup_plan_all_covers_100_percent_of_downloadable_remote_without_duplicates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "env-cache"))
    store = tmp_path / "empty-store"
    plan = setup_plan("all", root=store)

    assert isinstance(plan, SetupPlan)
    assert plan.profile == "all"
    assert plan.exclude_nc is False
    assert plan.store_path == str(store)

    expected_stage_order = (
        "lexica",
        "aegean",
        "biblical",
        "models-core",
        "syntax",
        "corpora-literary",
        "corpora-documentary",
        "extras",
    )
    assert tuple(stage.id for stage in SETUP_STAGES) == expected_stage_order
    assert tuple(stage.id for stage in plan.stages) == expected_stage_order

    planned_ids = [iid for stage in plan.stages for iid in stage.items]
    assert len(planned_ids) == len(set(planned_ids)), "duplicate dataset ID across stages"

    downloadable_remote = {
        name for name, spec in aegean_data._REMOTE.items() if bool(spec.url)
    }
    assert set(planned_ids) == downloadable_remote
    assert plan.total_items == len(downloadable_remote)
    assert plan.installed_count == 0
    assert plan.missing_count == len(downloadable_remote)
    assert plan.installed_bytes == 0

    for stage in plan.stages:
        assert isinstance(stage, SetupStagePlan)
        assert stage.installed_ids == ()
        assert stage.missing_ids == stage.items
        assert stage.skipped_ids == ()
        assert stage.installed_bytes == 0


def test_extras_stage_dynamically_resolves_future_remote_datasets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    patched_remote = dict(aegean_data._REMOTE)
    patched_remote["zzz-future-corpus"] = DataSpec(
        name="zzz-future-corpus",
        url="https://example.invalid/zzz-future-corpus.json.gz",
        license="CC BY 4.0",
        note="Synthetic future downloadable dataset.",
    )
    patched_remote["aaa-future-lexicon"] = DataSpec(
        name="aaa-future-lexicon",
        url="https://example.invalid/aaa-future-lexicon.json.gz",
        license="CC0-1.0",
        note="Synthetic future lexicon.",
    )
    monkeypatch.setattr(aegean_data, "_REMOTE", patched_remote)

    plan = setup_plan("all", root=tmp_path)
    extras = plan.stages[-1]
    assert extras.id == "extras"
    assert "aaa-future-lexicon" in extras.items
    assert "zzz-future-corpus" in extras.items
    assert list(extras.items) == sorted(extras.items)


def test_linearb_byo_is_skipped_as_byo_manual_and_never_installed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan = setup_plan("all", root=tmp_path)
    all_stage_items = {iid for stage in plan.stages for iid in stage.items}
    assert "linearb-corpus" not in all_stage_items

    byo_entries = [entry for entry in plan.skipped_items if entry["id"] == "linearb-corpus"]
    assert len(byo_entries) == 1
    assert byo_entries[0]["reason"] == "byo-manual"
    assert byo_entries[0]["detail"] == aegean_data._REMOTE["linearb-corpus"].note

    called_targets: list[str] = []

    def fake_install(
        targets: str | Sequence[str],
        *,
        force: bool = False,
        progress: Callable[[str], None] | None = None,
        root: Path | None = None,
    ) -> list[InstallResult]:
        tlist = [targets] if isinstance(targets, str) else list(targets)
        called_targets.extend(tlist)
        return [
            InstallResult(id=tid, title=tid, kind="dataset", status="installed", bytes=10)
            for tid in tlist
        ]

    monkeypatch.setattr(aegean_library, "install", fake_install)

    for force_flag in (False, True):
        called_targets.clear()
        res = run_setup("all", force=force_flag, root=tmp_path)
        assert "linearb-corpus" not in called_targets
        assert any(
            entry["id"] == "linearb-corpus" and entry["reason"] == "byo-manual"
            for entry in res.skipped
        )


# ── NonCommercial license filtering & word-boundary checks ───────────────────


@pytest.mark.parametrize(
    ("license_text", "expected"),
    [
        ("CC BY-NC 4.0", True),
        ("CC-BY-NC-4.0 (IIP — M. L. Satlow, Brown University)", True),
        ("CC BY-NC-SA 4.0 (DAMOS — F. Aurora; NonCommercial, never bundled)", True),
        ("CC-BY-NC-SA-4.0 (IGCyr2/GVCyr2)", True),
        ("NonCommercial use only", True),
        ("non-commercial research license", True),
        ("NC", True),
        ("© École Française d'Athènes and other rightsholders — academic reference only", True),
        ("CC BY 4.0 (French Academy)", False),
        ("CC BY 4.0 (Princeton University Press)", False),
        ("CC-BY-SA-4.0 (Heidelberg Academy of Sciences and Humanities)", False),
        ("CC BY-SA 4.0 (derived parses; zero NonCommercial texts)", False),
        ("CC BY-SA 4.0 (no NonCommercial texts)", False),
        ("CC0-1.0 (morphology); base Greek text public domain", False),
        ("Public Domain / CC BY-SA 3.0", False),
        ("Apache-2.0", False),
        ("", False),
    ],
)
def test_noncommercial_license_word_boundary_matching(license_text: str, expected: bool) -> None:
    assert _is_noncommercial_license(license_text) is expected


def test_exclude_nc_filters_nc_datasets_and_keeps_open_datasets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    patched_remote = dict(aegean_data._REMOTE)
    patched_remote["french-open-corpus"] = DataSpec(
        name="french-open-corpus",
        url="https://example.invalid/french.json.gz",
        license="CC BY 4.0 (French Institute of Classical Studies)",
        note="Open corpus with 'nc' substring in French.",
    )
    patched_remote["princeton-open-corpus"] = DataSpec(
        name="princeton-open-corpus",
        url="https://example.invalid/princeton.json.gz",
        license="CC BY-SA 4.0 (Princeton University Digital Library)",
        note="Open corpus with 'nc' substring in Princeton.",
    )
    patched_remote["ud-grc"] = DataSpec(
        name="ud-grc",
        url="https://example.invalid/ud-grc.conllu.gz",
        license="CC BY-NC-SA 2.5 (UD Ancient Greek Perseus)",
        note="Synthetic NC treebank.",
    )
    monkeypatch.setattr(aegean_data, "_REMOTE", patched_remote)

    plan = setup_plan("all", exclude_nc=True, root=tmp_path)
    missing_ids = {iid for stage in plan.stages for iid in stage.missing_ids}
    stage_skipped_ids = {iid for stage in plan.stages for iid in stage.skipped_ids}
    skipped_by_id = {entry["id"]: entry for entry in plan.skipped_items}

    expected_nc_excluded = {
        "damos-corpus",
        "sigla-corpus",
        "homer-scholia-corpus",
        "crete-corpus",
        "igcyr-corpus",
        "iip-corpus",
        "lineara-images",
        "ud-grc",
    }
    for nc_id in expected_nc_excluded:
        assert nc_id not in missing_ids
        assert nc_id in stage_skipped_ids
        assert skipped_by_id[nc_id]["reason"] == "non-commercial-excluded"

    assert skipped_by_id["linearb-corpus"]["reason"] == "byo-manual"

    expected_open_kept = {
        "lsj-index",
        "nt-corpus",
        "lxx-corpus",
        "grc-joint",
        "nt-syntax-db",
        "lxx-syntax-db",
        "classical-core-syntax-db",
        "apostolic-fathers-syntax-db",
        "patristic-core-syntax-db",
        "hellenistic-imperial-syntax-db",
        "classical-greek-corpus",
        "isicily-corpus",
        "iospe-corpus",
        "aphrodisias-corpus",
        "edh-corpus",
        "ddbdp-corpus",
        "workbench-app",
        "french-open-corpus",
        "princeton-open-corpus",
    }
    assert expected_open_kept <= missing_ids
    assert plan.total_items == plan.installed_count + plan.missing_count

    # Even if an NC dataset is already on disk, exclude_nc=True + force=True never installs it.
    _write_fake_dataset(aegean_data._REMOTE["damos-corpus"], tmp_path)
    dispatched: list[str] = []

    def fake_install(
        targets: str | Sequence[str],
        *,
        force: bool = False,
        progress: Callable[[str], None] | None = None,
        root: Path | None = None,
    ) -> list[InstallResult]:
        tlist = [targets] if isinstance(targets, str) else list(targets)
        dispatched.extend(tlist)
        return [
            InstallResult(id=tid, title=tid, kind="dataset", status="installed", bytes=5)
            for tid in tlist
        ]

    monkeypatch.setattr(aegean_library, "install", fake_install)
    res = run_setup("core", exclude_nc=True, force=True, root=tmp_path)
    assert "damos-corpus" not in dispatched
    assert "sigla-corpus" not in dispatched
    assert "classical-core-syntax-db" in dispatched
    assert any(
        entry["id"] == "damos-corpus" and entry["reason"] == "non-commercial-excluded"
        for entry in res.skipped
    )


# ── Profile monotonicity & validation ────────────────────────────────────────


@pytest.mark.parametrize("exclude_nc", [False, True])
def test_profile_monotonicity_core_subset_scholar_subset_all(
    exclude_nc: bool, tmp_path: Path
) -> None:
    core = setup_plan("core", exclude_nc=exclude_nc, root=tmp_path)
    scholar = setup_plan("scholar", exclude_nc=exclude_nc, root=tmp_path)
    full = setup_plan("all", exclude_nc=exclude_nc, root=tmp_path)

    core_stages = [stage.id for stage in core.stages]
    scholar_stages = [stage.id for stage in scholar.stages]
    full_stages = [stage.id for stage in full.stages]

    assert core_stages == scholar_stages[: len(core_stages)]
    assert scholar_stages == full_stages[: len(scholar_stages)]
    assert len(core_stages) < len(scholar_stages) < len(full_stages)

    core_items = {iid for stage in core.stages for iid in stage.missing_ids}
    scholar_items = {iid for stage in scholar.stages for iid in stage.missing_ids}
    full_items = {iid for stage in full.stages for iid in stage.missing_ids}

    assert core_items < scholar_items < full_items
    assert core.total_items < scholar.total_items < full.total_items


def test_profile_normalization_and_invalid_profile_rejection(tmp_path: Path) -> None:
    assert setup_plan("  CORE ", root=tmp_path).profile == "core"
    assert setup_plan("Scholar", root=tmp_path).profile == "scholar"
    assert setup_plan("ALL", root=tmp_path).profile == "all"

    for bad in ("", "   ", "minimal", "full", "everything"):
        with pytest.raises(ValueError, match="core.*scholar.*all"):
            setup_plan(bad, root=tmp_path)
        with pytest.raises(ValueError, match="core.*scholar.*all"):
            run_setup(bad, root=tmp_path)

    with pytest.raises(ValueError, match="core.*scholar.*all"):
        setup_plan(123, root=tmp_path)  # type: ignore[arg-type]


# ── dry_run, stage ordering, idempotency, force, and fault tolerance ─────────


def test_run_setup_dry_run_calls_no_downloaders_and_emits_stage_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail_install(*_args: Any, **_kwargs: Any) -> list[InstallResult]:
        raise AssertionError("library.install must not be called during dry_run=True")

    def fail_fetch(*_args: Any, **_kwargs: Any) -> Path:
        raise AssertionError("data.fetch must not be called during dry_run=True")

    monkeypatch.setattr(aegean_library, "install", fail_install)
    monkeypatch.setattr(aegean_data, "fetch", fail_fetch)

    messages: list[str] = []
    res = run_setup("all", exclude_nc=True, dry_run=True, progress=messages.append, root=tmp_path)

    assert isinstance(res, SetupResult)
    assert res.profile == "all"
    assert res.exclude_nc is True
    assert res.dry_run is True
    assert res.stages_completed == ()
    assert res.installed == ()
    assert res.already_installed == ()
    assert res.failed == ()
    assert res.total_bytes_installed == 0
    assert any(entry["id"] == "linearb-corpus" and entry["reason"] == "byo-manual" for entry in res.skipped)
    assert any(
        entry["id"] == "crete-corpus" and entry["reason"] == "non-commercial-excluded"
        for entry in res.skipped
    )
    assert len(messages) == len(SETUP_STAGES)
    for idx, stage in enumerate(SETUP_STAGES, start=1):
        assert messages[idx - 1].startswith(f"[Stage {idx}/{len(SETUP_STAGES)}: {stage.title}]")


def test_run_setup_executes_in_predetermined_stage_order_and_respects_force(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Pre-install one item in lexica and all items in aegean.
    _write_fake_dataset(aegean_data._REMOTE["lsj-index"], tmp_path, b"L" * 120)
    _write_fake_dataset(aegean_data._REMOTE["damos-corpus"], tmp_path, b"D" * 200)
    _write_fake_dataset(aegean_data._REMOTE["sigla-corpus"], tmp_path, b"S" * 300)

    plan_before = setup_plan("core", root=tmp_path)
    assert plan_before.installed_count == 3
    assert plan_before.installed_bytes == 620
    assert plan_before.stages[0].installed_ids == ("lsj-index",)
    assert "lsj-index" not in plan_before.stages[0].missing_ids
    assert plan_before.stages[1].missing_ids == ()

    calls: list[tuple[list[str], bool, Path | None]] = []

    def fake_install(
        targets: str | Sequence[str],
        *,
        force: bool = False,
        progress: Callable[[str], None] | None = None,
        root: Path | None = None,
    ) -> list[InstallResult]:
        tlist = [targets] if isinstance(targets, str) else list(targets)
        calls.append((tlist, force, root))
        return [
            InstallResult(id=tid, title=tid, kind="dataset", status="installed", bytes=50)
            for tid in tlist
        ]

    monkeypatch.setattr(aegean_library, "install", fake_install)

    messages: list[str] = []
    res = run_setup("core", force=False, progress=messages.append, root=tmp_path)

    # Stages 1 (7 missing), 3 (5 missing), 4 (5 missing), 5 (3 missing) were dispatched;
    # stage 2 (aegean) was already 100% installed and skipped install() cleanly.
    assert len(calls) == 4
    assert calls[0][0] == list(plan_before.stages[0].missing_ids)
    assert "lsj-index" not in calls[0][0]
    assert calls[1][0] == list(plan_before.stages[2].items)
    assert calls[2][0] == list(plan_before.stages[3].items)
    assert calls[3][0] == list(plan_before.stages[4].items)
    assert all(call_force is False and call_root == tmp_path for _, call_force, call_root in calls)

    assert res.stages_completed == ("lexica", "aegean", "biblical", "models-core", "syntax")
    assert {r.id for r in res.already_installed} == {"lsj-index", "damos-corpus", "sigla-corpus"}
    assert sum(r.bytes or 0 for r in res.already_installed) == 620
    assert len(res.installed) == 22
    assert res.total_bytes_installed == 22 * 50
    assert res.failed == ()

    # Stage headers emitted in exact order 1..5.
    stage_lines = [m for m in messages if m.startswith("[Stage ")]
    assert len(stage_lines) == 5
    for idx, stage in enumerate(plan_before.stages, start=1):
        assert stage_lines[idx - 1].startswith(f"[Stage {idx}/5: {stage.title}]")

    # With force=True, every item in all 5 stages (including already-installed ones) is dispatched.
    calls.clear()
    forced = run_setup("core", force=True, root=tmp_path)
    assert len(calls) == 5
    assert [t for t, _, _ in calls] == [list(stage.items) for stage in plan_before.stages]
    assert all(call_force is True for _, call_force, _ in calls)
    assert len(forced.installed) == 25
    assert forced.already_installed == ()
    assert forced.total_bytes_installed == 25 * 50


def test_run_setup_continues_across_stages_on_partial_and_stage_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dispatched_batches: list[list[str]] = []

    def flaky_install(
        targets: str | Sequence[str],
        *,
        force: bool = False,
        progress: Callable[[str], None] | None = None,
        root: Path | None = None,
    ) -> list[InstallResult]:
        tlist = [targets] if isinstance(targets, str) else list(targets)
        dispatched_batches.append(tlist)
        if "damos-corpus" in tlist:
            # Stage 2 returns one failed item and one installed item.
            return [
                InstallResult(
                    id="damos-corpus",
                    title="DAMOS",
                    kind="dataset",
                    status="failed",
                    error="HTTP 503",
                ),
                InstallResult(
                    id="sigla-corpus",
                    title="SigLA",
                    kind="dataset",
                    status="installed",
                    bytes=100,
                ),
            ]
        if "nt-syntax-db" in tlist:
            # Stage 5 raises an unexpected exception directly.
            raise OSError("temporary network outage")
        return [
            InstallResult(id=tid, title=tid, kind="dataset", status="installed", bytes=25)
            for tid in tlist
        ]

    monkeypatch.setattr(aegean_library, "install", flaky_install)

    res = run_setup("core", root=tmp_path)

    # All 5 stages were attempted despite failures in stage 2 and stage 5.
    assert len(dispatched_batches) == 5
    assert res.stages_completed == ("lexica", "biblical", "models-core")
    failed_ids = {r.id for r in res.failed}
    assert failed_ids == {"damos-corpus", "nt-syntax-db", "lxx-syntax-db", "classical-core-syntax-db"}
    assert any(r.id == "damos-corpus" and r.error == "HTTP 503" for r in res.failed)
    assert any(r.id == "nt-syntax-db" and "temporary network outage" in (r.error or "") for r in res.failed)

    installed_ids = {r.id for r in res.installed}
    assert "sigla-corpus" in installed_ids
    assert "lsj-index" in installed_ids
    assert "nt-corpus" in installed_ids
    assert "grc-joint" in installed_ids
    assert len(res.installed) == 8 + 1 + 7 + 5
    assert res.total_bytes_installed == 100 + (8 + 7 + 5) * 25


def test_run_setup_propagates_fetch_aborted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def aborting_install(*_args: Any, **_kwargs: Any) -> list[InstallResult]:
        raise FetchAborted("canceled by user")

    monkeypatch.setattr(aegean_library, "install", aborting_install)
    with pytest.raises(FetchAborted, match="canceled by user"):
        run_setup("core", root=tmp_path)


# ── End-to-end roundtrip through real library.install + JSON serialization ───


def test_end_to_end_roundtrip_with_empty_cache_and_json_serialization(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    store = tmp_path / "store"

    def fake_fetch(name: str, **_kwargs: Any) -> Path:
        spec = aegean_data._REMOTE[name]
        return _write_fake_dataset(spec, store, payload=f"data:{name}".encode())

    monkeypatch.setattr(aegean_data, "fetch", fake_fetch)

    plan1 = setup_plan("core", exclude_nc=True, root=store)
    assert plan1.installed_count == 0
    assert plan1.missing_count == 23
    assert plan1.total_items == 23

    res1 = run_setup("core", exclude_nc=True, root=store)
    assert res1.failed == ()
    assert len(res1.installed) == 23
    assert res1.already_installed == ()
    assert res1.total_bytes_installed > 0
    assert res1.stages_completed == ("lexica", "aegean", "biblical", "models-core", "syntax")

    plan2 = setup_plan("core", exclude_nc=True, root=store)
    assert plan2.installed_count == 23
    assert plan2.missing_count == 0
    assert plan2.installed_bytes == res1.total_bytes_installed

    # Second run is a clean idempotent no-op.
    res2 = run_setup("core", exclude_nc=True, root=store)
    assert res2.installed == ()
    assert res2.failed == ()
    assert len(res2.already_installed) == 23
    assert res2.total_bytes_installed == 0

    # All public dataclasses serialize cleanly to JSON and return defensive copies.
    for stage in SETUP_STAGES:
        assert isinstance(stage, SetupStage)
        raw_stage = json.loads(json.dumps(stage.to_dict()))
        assert set(raw_stage) == {"id", "title", "description", "profiles", "items", "size_hint"}

    plan_dict = plan2.to_dict()
    assert json.loads(json.dumps(plan_dict)) == plan_dict
    assert set(plan_dict) == {
        "profile",
        "exclude_nc",
        "store_path",
        "stages",
        "total_items",
        "installed_count",
        "missing_count",
        "skipped_items",
        "installed_bytes",
    }
    plan_dict["skipped_items"][0]["reason"] = "mutated"
    assert plan2.skipped_items[0]["reason"] == "non-commercial-excluded"

    res_dict = res1.to_dict()
    assert json.loads(json.dumps(res_dict)) == res_dict
    assert set(res_dict) == {
        "profile",
        "exclude_nc",
        "dry_run",
        "stages_completed",
        "installed",
        "already_installed",
        "skipped",
        "failed",
        "total_bytes_installed",
    }
    res_dict["skipped"][0]["reason"] = "mutated"
    assert res1.skipped[0]["reason"] == "non-commercial-excluded"

    assert SETUP_PROFILES == ("core", "scholar", "all")


def test_cli_setup_and_library_install_all_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    runner = CliRunner()
    app = _build_app()

    # 1. Top-level `aegean setup --dry-run --json`
    res_all = runner.invoke(app, ["setup", "--dry-run", "--json"])
    assert res_all.exit_code == 0, res_all.output
    data_all = json.loads(res_all.stdout)
    assert data_all["profile"] == "all"
    assert len(data_all["stages"]) == 8
    assert data_all["total_items"] >= 50
    skipped_ids = {s["id"]: s["reason"] for s in data_all["skipped_items"]}
    assert skipped_ids["linearb-corpus"] == "byo-manual"

    # 2. `aegean setup --profile scholar --exclude-nc --dry-run --json`
    res_sch = runner.invoke(
        app, ["setup", "--profile", "scholar", "--exclude-nc", "--dry-run", "--json"]
    )
    assert res_sch.exit_code == 0, res_sch.output
    data_sch = json.loads(res_sch.stdout)
    assert data_sch["profile"] == "scholar"
    assert data_sch["exclude_nc"] is True
    sch_skipped = {s["id"]: s["reason"] for s in data_sch["skipped_items"]}
    assert sch_skipped["damos-corpus"] == "non-commercial-excluded"
    assert "classical-core-syntax-db" not in sch_skipped

    # 3. `aegean library install --all --dry-run --json`
    res_lib = runner.invoke(app, ["library", "install", "--all", "--dry-run", "--json"])
    assert res_lib.exit_code == 0, res_lib.output
    data_lib = json.loads(res_lib.stdout)
    assert data_lib["profile"] == "all"
    assert len(data_lib["stages"]) == 8

    # 4. Human-readable dry-run table renders cleanly
    res_pretty = runner.invoke(app, ["setup", "--profile", "core", "--dry-run"])
    assert res_pretty.exit_code == 0, res_pretty.output
    assert "lexica" in res_pretty.output.lower() or "Lexica" in res_pretty.output

    # 5. Hostile / unknown profile exits cleanly with code 1
    res_bad = runner.invoke(app, ["setup", "--profile", "invalid-tier", "--dry-run"])
    assert res_bad.exit_code == 1

