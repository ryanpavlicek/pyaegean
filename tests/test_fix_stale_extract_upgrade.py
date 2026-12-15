"""Regression tests for upgrading unstamped/stale extract caches (grc-joint-v3 -> v4 class)."""

from __future__ import annotations

import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from aegean import data
from aegean.data import DataNotAvailableError, DataSpec, fetch, sha256_file
from aegean.greek import joint
from aegean.greek.neural_contract import ModelBundleError


def _make_targz(tmp_path: Path, name: str, files: dict[str, bytes]) -> tuple[Path, str]:
    src = tmp_path / f"{name}_src"
    src.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
    archive = tmp_path / f"{name}.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        for rel in files:
            tf.add(src / rel, arcname=rel)
    return archive, sha256_file(archive)


def test_superseded_extract_dataset_does_not_trust_unstamped_legacy_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When a dataset has superseded history in _REMOTE_HISTORY (e.g. grc-joint v3 -> v4),
    an unstamped legacy extraction must be refreshed instead of served under the new pin."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    v1_arch, v1_sha = _make_targz(tmp_path, "v1", {"manifest.json": b'{"version": 1}'})
    v2_arch, v2_sha = _make_targz(tmp_path, "v2", {"manifest.json": b'{"version": 2}'})

    monkeypatch.setitem(
        data._REMOTE,
        "superseded-model",
        DataSpec(
            name="superseded-model",
            url=v1_arch.as_uri(),
            license="CC BY-SA 4.0",
            sha256=v1_sha,
            extract=True,
        ),
    )
    out1 = fetch("superseded-model")
    assert (out1 / "manifest.json").read_bytes() == b'{"version": 1}'

    # Simulate a pre-stamp legacy cache directory on disk (no embedded or sibling stamp)
    (out1 / data._EMBEDDED_EXTRACT_STAMP).unlink()
    (data.cache_dir() / "superseded-model.sha256").unlink()

    # Now supersede the dataset in _REMOTE and record prior version in _REMOTE_HISTORY
    monkeypatch.setitem(
        data._REMOTE,
        "superseded-model",
        DataSpec(
            name="superseded-model",
            url=v2_arch.as_uri(),
            license="CC BY-SA 4.0",
            sha256=v2_sha,
            extract=True,
        ),
    )
    monkeypatch.setitem(
        data._REMOTE_HISTORY,
        "superseded-model",
        [
            data.HistoricalPin(
                version="v1",
                url=v1_arch.as_uri(),
                sha256=v1_sha,
                superseded="v2",
            )
        ],
    )

    out2 = fetch("superseded-model")
    assert out2 == out1
    assert (out2 / "manifest.json").read_bytes() == b'{"version": 2}'
    assert (out2 / data._EMBEDDED_EXTRACT_STAMP).read_text(encoding="ascii").strip() == v2_sha
    assert (data.cache_dir() / "superseded-model.sha256").read_text(encoding="ascii").strip() == v2_sha


def test_load_neural_backend_refreshes_unstamped_stale_bundle_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If _JointModel raises ModelBundleError on an unstamped cache dir, _load_neural_backend
    retries once with fetch(..., force=True) instead of crashing with a v3 mismatch error."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    expected_sha = "a" * 64
    stale_dir = data.cache_dir() / "grc-joint"
    stale_dir.mkdir(parents=True)
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir(parents=True)
    (fresh_dir / data._EMBEDDED_EXTRACT_STAMP).write_text(expected_sha, encoding="ascii")

    selected = SimpleNamespace(
        label="default",
        dataset="grc-joint",
        model_id="grc-joint-v4",
        asset_sha256=expected_sha,
    )
    fetch_calls: list[bool] = []

    def fake_fetch(dataset: str, *, force: bool = False) -> Path:
        fetch_calls.append(force)
        return fresh_dir if force else stale_dir

    class FakeModel:
        def __init__(self, model_dir: Path, **kwargs: object) -> None:
            if model_dir == stale_dir:
                raise ModelBundleError(
                    "the enforced archive SHA-256 does not match the immutable grc-joint-v3 asset"
                )
            self.model_dir = model_dir

    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v: selected)
    monkeypatch.setattr(joint, "_require_neural_extra", lambda: None)
    monkeypatch.setattr(
        joint,
        "versions",
        lambda: {"fetched": {"grc-joint": {"sha256": expected_sha, "sha256_enforced": True}}},
    )
    monkeypatch.setattr(joint, "fetch", fake_fetch)
    monkeypatch.setattr(joint, "_JointModel", FakeModel)

    loaded = joint._load_neural_backend(variant="default", force=False)
    assert fetch_calls == [False, True]
    assert loaded.model_dir == fresh_dir  # type: ignore[attr-defined]


def test_load_neural_backend_does_not_mask_corrupt_stamped_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bundle whose stamp ALREADY matches the pinned SHA-256 must raise ModelBundleError
    directly rather than silently re-fetching."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    expected_sha = "b" * 64
    stamped_dir = data.cache_dir() / "grc-joint"
    stamped_dir.mkdir(parents=True)
    (stamped_dir / data._EMBEDDED_EXTRACT_STAMP).write_text(expected_sha, encoding="ascii")

    selected = SimpleNamespace(
        label="default",
        dataset="grc-joint",
        model_id="grc-joint-v4",
        asset_sha256=expected_sha,
    )
    fetch_calls: list[bool] = []

    def fake_fetch(dataset: str, *, force: bool = False) -> Path:
        fetch_calls.append(force)
        return stamped_dir

    class FailingModel:
        def __init__(self, model_dir: Path, **kwargs: object) -> None:
            raise ModelBundleError("corrupt model.onnx digest")

    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v: selected)
    monkeypatch.setattr(joint, "_require_neural_extra", lambda: None)
    monkeypatch.setattr(
        joint,
        "versions",
        lambda: {"fetched": {"grc-joint": {"sha256": expected_sha, "sha256_enforced": True}}},
    )
    monkeypatch.setattr(joint, "fetch", fake_fetch)
    monkeypatch.setattr(joint, "_JointModel", FailingModel)

    with pytest.raises(ModelBundleError, match="corrupt model.onnx digest"):
        joint._load_neural_backend(variant="default", force=False)
    assert fetch_calls == [False]


def test_load_neural_backend_offline_stale_bundle_gives_actionable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When auto-refresh cannot reach the network, surface a clear refresh command."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    expected_sha = "c" * 64
    stale_dir = data.cache_dir() / "grc-joint"
    stale_dir.mkdir(parents=True)

    selected = SimpleNamespace(
        label="default",
        dataset="grc-joint",
        model_id="grc-joint-v4",
        asset_sha256=expected_sha,
    )

    def fake_fetch(dataset: str, *, force: bool = False) -> Path:
        if force:
            raise DataNotAvailableError("offline")
        return stale_dir

    class FailingModel:
        def __init__(self, model_dir: Path, **kwargs: object) -> None:
            raise ModelBundleError(
                "the enforced archive SHA-256 does not match the immutable grc-joint-v3 asset"
            )

    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v: selected)
    monkeypatch.setattr(joint, "_require_neural_extra", lambda: None)
    monkeypatch.setattr(
        joint,
        "versions",
        lambda: {"fetched": {"grc-joint": {"sha256": expected_sha, "sha256_enforced": True}}},
    )
    monkeypatch.setattr(joint, "fetch", fake_fetch)
    monkeypatch.setattr(joint, "_JointModel", FailingModel)

    with pytest.raises(DataNotAvailableError, match="aegean library install grc-joint --force"):
        joint._load_neural_backend(variant="default", force=False)


def test_browser_is_neural_model_cached_rejects_unstamped_or_stale_v3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Browser --offline precheck must not treat an unstamped or v3-stamped grc-joint
    directory as a ready v4 cache."""
    from aegean.browser import _service

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("PYAEGEAN_GRC_JOINT_PATH", raising=False)
    monkeypatch.delenv("PYAEGEAN_GRC_JOINT_URL", raising=False)

    cdir = data.cache_dir()
    target = cdir / "grc-joint"
    target.mkdir(parents=True)
    # Unstamped legacy dir -> NOT ready for v4
    assert _service._is_neural_model_cached() is False

    # Stale v3 stamp -> NOT ready for v4
    (target / data._EMBEDDED_EXTRACT_STAMP).write_text("0" * 64, encoding="ascii")
    assert _service._is_neural_model_cached() is False

    # Offline toggle raises clean PermissionError with --force refresh hint
    with pytest.raises(PermissionError, match="aegean library install grc-joint --force"):
        _service.configure_engine_payload({"neural": True}, offline=True)

    # Current v4 stamp -> ready
    expected_sha = data._REMOTE["grc-joint"].sha256
    (target / data._EMBEDDED_EXTRACT_STAMP).write_text(expected_sha, encoding="ascii")
    assert _service._is_neural_model_cached() is True
