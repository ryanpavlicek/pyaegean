"""Strictly offline registry inspection, model readiness probes, and read-only loading tests."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from aegean import data, greek
from aegean.data import DataNotAvailableError, asset_info, registered_assets
from aegean.greek import joint, restore, runtime
from aegean.greek.model_variants import NeuralRuntimeVariant
from aegean.greek.neural_contract import ModelBundleError


def _sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _write_fake_joint_bundle(
    bundle_dir: Path,
    *,
    model_id: str = "grc-joint-v4",
    dataset: str = "grc-joint",
) -> tuple[Path, str]:
    """Write a complete, schema-1-consistent synthetic grc-joint bundle and return (dir, manifest_sha)."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    files_data: dict[str, bytes] = {
        "model.onnx": b"synthetic-onnx-model-bytes-v4",
        "tokenizer.json": b'{"truncation":{"max_length":512}}',
        "labels.json": b'{"tag_heads":["upos"],"maps":{"upos":{"NOUN":0},"deprel":{"root":0}},"n_scripts":1}',
        "lemma-scripts.json": b'["[]"]',
        "lemma-lookup.json": b'{"form":{},"form_upos":{},"form_lower":{}}',
    }
    files_table: dict[str, dict[str, Any]] = {}
    for name, blob in files_data.items():
        (bundle_dir / name).write_bytes(blob)
        files_table[name] = {"bytes": len(blob), "sha256": _sha256(blob)}

    manifest = {
        "schema_version": 1,
        "model_id": model_id,
        "dataset": dataset,
        "annotation_profile": "pyaegean-canonical-v1",
        "normalization": "NFC",
        "segmentation": "pretokenized",
        "preprocessing_version": "pyaegean-shared-v1",
        "output_heads": ["upos", "arc", "rel", "lemma"],
        "label_heads": ["upos"],
        "max_subwords": 512,
        "tokenizer_revision": files_table["tokenizer.json"]["sha256"],
        "special_token_policy": "cls_sep_only",
        "files": files_table,
    }
    manifest_blob = (json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    (bundle_dir / "manifest.json").write_bytes(manifest_blob)
    return bundle_dir, _sha256(manifest_blob)


def _write_fake_restore_bundle(bundle_dir: Path) -> Path:
    """Write a complete, manifest-valid synthetic grc-restore bundle."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    tokens = ["<PAD>", "<BOS>", "<EOS>", "<UNK>", "<GAP>", "<BOUNDARY_SEP>", "α", "β", "γ"]
    vocab_bytes = json.dumps(
        {
            "size": len(tokens),
            "output_start_id": 6,
            "output_end_exclusive": len(tokens),
            "tokens": tokens,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    enc_bytes = b"fake-restore-encoder-onnx"
    dec_bytes = b"fake-restore-decoder-onnx"
    tok_bytes = b'{"model":{"vocab":{"<s>":0,"<pad>":1,"</s>":2,"<mask>":4}}}'
    (bundle_dir / "encoder.onnx").write_bytes(enc_bytes)
    (bundle_dir / "decoder.onnx").write_bytes(dec_bytes)
    (bundle_dir / "tokenizer.json").write_bytes(tok_bytes)
    (bundle_dir / "char_vocab.json").write_bytes(vocab_bytes)

    manifest: dict[str, Any] = {
        "format": "pyaegean-grc-restore-onnx/1",
        "model_id": "grc-restore-v1",
        "architecture": "greberta512_char_boundary_v2_edge_countdown_decoder",
        "use_edge_ctx": True,
        "exploratory": True,
        "exploratory_note": restore.EXPLORATORY_RESTORATION_NOTE,
        "max_bpe_length": 64,
        "boundary_side_chars": 16,
        "max_lacuna_length": restore.MAX_LACUNA_LENGTH,
        "bpe_mask_token": "<mask>",
        "d_model": 16,
        "n_heads": 2,
        "num_char_enc_layers": 2,
        "num_dec_layers": 2,
        "char_vocab_size": len(tokens),
        "output_vocab_size": 3,
        "temperature": 1.0,
        "domains": {"unknown": 0, "papyrus": 1, "epigraphy": 2, "diplomatic_upper": 3},
        "quantization": {"encoder": "int8", "decoder": "int8"},
        "files": {
            "encoder.onnx": _sha256(enc_bytes),
            "decoder.onnx": _sha256(dec_bytes),
            "tokenizer.json": _sha256(tok_bytes),
            "char_vocab.json": _sha256(vocab_bytes),
        },
        "dataset_receipt_sha256": "0" * 64,
    }
    unsigned = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    manifest["manifest_sha256"] = _sha256(
        json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )
    return bundle_dir


def _variant_for_bundle(manifest_sha: str) -> NeuralRuntimeVariant:
    asset_sha = data._REMOTE["grc-joint"].sha256
    return NeuralRuntimeVariant(
        label="default",
        availability="available",
        model_id="grc-joint-v4",
        dataset="grc-joint",
        asset_sha256=asset_sha,
        bundle_manifest_sha256=manifest_sha,
        award_sha256=None,
        qualification_sha256=None,
    )


def test_data_asset_info_and_registered_assets_strictly_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """asset_info() and registered_assets() inspect registry metadata offline without creating dirs."""
    absent_cache = tmp_path / "never_created_cache"
    monkeypatch.setenv("PYAEGEAN_CACHE", str(absent_cache))
    monkeypatch.delenv("PYAEGEAN_APOSTOLIC_FATHERS_CORPUS_URL", raising=False)

    names = registered_assets()
    assert "apostolic-fathers-corpus" in names
    assert "pseudepigrapha-corpus" in names
    assert "lxx-corpus" in names
    assert "grc-joint" in names
    assert "grc-restore" in names

    info = asset_info("apostolic-fathers-corpus")
    assert info["name"] == "apostolic-fathers-corpus"
    assert "CC BY-SA 4.0" in info["license"]
    assert info["description"] and info["credit"] == info["description"]
    assert info["downloaded"] is False
    assert info["paths"] == []
    assert info["sha256_enforced"] is True
    assert len(info["sha256"]) == 64
    # Must not create cache directory on read-only inspection
    assert not absent_cache.exists()

    # Env URL override disables sha256 enforcement honestly
    monkeypatch.setenv("PYAEGEAN_APOSTOLIC_FATHERS_CORPUS_URL", "https://mirror.example/af.json.gz")
    overridden = asset_info("apostolic-fathers-corpus")
    assert overridden["url_overridden"] is True
    assert overridden["sha256_enforced"] is False
    assert overridden["sha256"] == ""
    monkeypatch.delenv("PYAEGEAN_APOSTOLIC_FATHERS_CORPUS_URL", raising=False)

    # Materializing the on-disk file flips downloaded=True and reports exact path
    custom_root = tmp_path / "store"
    custom_root.mkdir()
    af_file = custom_root / "apostolic-fathers-corpus.json.gz"
    af_file.write_bytes(b"placeholder")
    present = asset_info("apostolic-fathers-corpus", cache_root=custom_root)
    assert present["downloaded"] is True
    assert present["paths"] == [str(af_file)]

    with pytest.raises(DataNotAvailableError, match="unknown dataset"):
        asset_info("does-not-exist-corpus")


def test_offline_status_matrix_all_cache_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify disabled/missing-extras, runtime-only, missing, partial, invalid,
    parser-only, restorer-only, and complete caches strictly offline."""
    restore.disable_restorer()
    joint.disable_neural_pipeline()
    monkeypatch.delenv("PYAEGEAN_GRC_RESTORE_DIR", raising=False)
    monkeypatch.delenv("PYAEGEAN_GRC_JOINT_URL", raising=False)

    # Never allow network fetch during any offline status probe
    monkeypatch.setattr(
        joint,
        "fetch",
        lambda *_a, **_kw: pytest.fail("offline_status must never call fetch()"),
    )

    # 1. Missing cache dir (must NOT be created on disk)
    missing_cache = tmp_path / "missing_cache"
    monkeypatch.setenv("PYAEGEAN_CACHE", str(missing_cache))
    st_missing = joint.offline_status()
    rt_missing = restore.restore_backend_info()
    assert not missing_cache.exists()
    assert st_missing["ready_offline"] is False
    assert st_missing["model_downloaded"] is False
    assert st_missing["dataset"] == "grc-joint"
    assert st_missing["variant"] == "default"
    assert st_missing["paths"] == []
    assert st_missing["error"]
    assert rt_missing["ready_offline"] is False
    assert rt_missing["model_downloaded"] is False

    # 2. Runtime-only (extras installed, empty cache)
    empty_cache = tmp_path / "runtime_only"
    (empty_cache / "pyaegean").mkdir(parents=True)
    monkeypatch.setenv("PYAEGEAN_CACHE", str(empty_cache))
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    st_rt = joint.offline_status()
    assert st_rt["extras_installed"] is True
    assert st_rt["missing_extras"] == []
    assert st_rt["model_downloaded"] is False
    assert st_rt["ready_offline"] is False

    # 3. Reserved variant fails cleanly without touching cache/network
    st_res = joint.offline_status("fast")
    assert st_res["ready_offline"] is False
    assert st_res["dataset"] is None
    assert st_res["error"]

    # 4. Parser-only cache (complete valid grc-joint, missing grc-restore)
    parser_only_cache = tmp_path / "parser_only"
    store = parser_only_cache / "pyaegean"
    bundle_dir, manifest_sha = _write_fake_joint_bundle(store / "grc-joint")
    fake_variant = _variant_for_bundle(manifest_sha)
    monkeypatch.setenv("PYAEGEAN_CACHE", str(parser_only_cache))
    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v="default": fake_variant)

    st_po = joint.offline_status()
    rt_po = restore.restore_backend_info()
    assert st_po["extras_installed"] is True
    assert st_po["model_downloaded"] is True
    assert st_po["ready_offline"] is True
    assert st_po["error"] is None
    assert st_po["paths"] == [str(bundle_dir)]
    assert greek.neural_offline_status() == st_po
    assert rt_po["ready_offline"] is False
    assert rt_po["model_downloaded"] is False

    # 5. Disabled / missing runtime extras even when parser bundle is complete
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: None if name == "onnxruntime" else real_find_spec(name),
    )
    st_no_ort = joint.offline_status()
    assert st_no_ort["extras_installed"] is False
    assert st_no_ort["missing_extras"] == ["onnxruntime"]
    assert st_no_ort["model_downloaded"] is True
    assert st_no_ort["ready_offline"] is False
    assert "onnxruntime" in (st_no_ort["error"] or "")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())

    # 6. Partial parser cache (missing model.onnx or truncated file)
    partial_cache = tmp_path / "partial_cache"
    p_store = partial_cache / "pyaegean"
    p_dir, p_sha = _write_fake_joint_bundle(p_store / "grc-joint")
    (p_dir / "model.onnx").unlink()
    monkeypatch.setenv("PYAEGEAN_CACHE", str(partial_cache))
    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v="default": _variant_for_bundle(p_sha))
    st_part = joint.offline_status()
    assert st_part["ready_offline"] is False
    assert st_part["model_downloaded"] is False
    assert "model.onnx" in (st_part["error"] or "")

    # Truncated model.onnx (wrong byte count)
    (p_dir / "model.onnx").write_bytes(b"short")
    st_trunc = joint.offline_status()
    assert st_trunc["ready_offline"] is False
    assert "bytes" in (st_trunc["error"] or "")

    # 7. Invalid parser cache (corrupt manifest.json and mismatched manifest digest)
    invalid_cache = tmp_path / "invalid_cache"
    i_store = invalid_cache / "pyaegean"
    i_dir, i_sha = _write_fake_joint_bundle(i_store / "grc-joint")
    (i_dir / "manifest.json").write_text("{corrupt", encoding="utf-8")
    monkeypatch.setenv("PYAEGEAN_CACHE", str(invalid_cache))
    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v="default": _variant_for_bundle(i_sha))
    st_inv = joint.offline_status()
    assert st_inv["ready_offline"] is False
    assert "manifest.json" in (st_inv["error"] or "")

    # Same-length byte corruption in a small bundle file caught by SHA-256 check
    _write_fake_joint_bundle(i_dir)
    orig_model = (i_dir / "model.onnx").read_bytes()
    (i_dir / "model.onnx").write_bytes(b"X" * len(orig_model))
    st_corrupt_sha = joint.offline_status()
    assert st_corrupt_sha["ready_offline"] is False
    assert "SHA-256" in (st_corrupt_sha["error"] or "")

    # 8. Restorer-only cache (valid grc-restore, missing grc-joint)
    restorer_only_cache = tmp_path / "restorer_only"
    r_store = restorer_only_cache / "pyaegean"
    _write_fake_restore_bundle(r_store / "grc-restore")
    monkeypatch.setenv("PYAEGEAN_CACHE", str(restorer_only_cache))
    assert joint.offline_status()["ready_offline"] is False
    rt_ro = restore.restore_backend_info()
    assert rt_ro["model_downloaded"] is True
    assert rt_ro["ready_offline"] is True
    assert rt_ro["error"] is None

    # Partial / invalid restorer cache must NOT report ready_offline=True
    (r_store / "grc-restore" / "decoder.onnx").unlink()
    rt_part = restore.restore_backend_info()
    assert rt_part["model_downloaded"] is False
    assert rt_part["ready_offline"] is False
    assert "decoder.onnx" in (rt_part["error"] or "")

    # 9. Complete cache (both parser and restorer valid)
    complete_cache = tmp_path / "complete_cache"
    c_store = complete_cache / "pyaegean"
    _, c_sha = _write_fake_joint_bundle(c_store / "grc-joint")
    _write_fake_restore_bundle(c_store / "grc-restore")
    monkeypatch.setenv("PYAEGEAN_CACHE", str(complete_cache))
    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v="default": _variant_for_bundle(c_sha))
    assert joint.offline_status()["ready_offline"] is True
    assert restore.restore_backend_info()["ready_offline"] is True


def test_greek_pipeline_neural_offline_is_strictly_readonly_without_locks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GreekPipeline.neural(offline=True) and load_offline_neural_pipeline() load directly
    from present_paths() without calling fetch() or creating .lock files on read-only mounts."""
    cache_base = tmp_path / "ro_cache"
    store = cache_base / "pyaegean"
    bundle_dir, manifest_sha = _write_fake_joint_bundle(store / "grc-joint")
    fake_variant = _variant_for_bundle(manifest_sha)

    monkeypatch.setenv("PYAEGEAN_CACHE", str(cache_base))
    monkeypatch.delenv("PYAEGEAN_GRC_JOINT_URL", raising=False)
    monkeypatch.setattr(joint, "_resolve_neural_variant", lambda _v="default": fake_variant)
    monkeypatch.setattr(joint, "_require_neural_extra", lambda: None)
    monkeypatch.setattr(
        joint,
        "fetch",
        lambda *_a, **_kw: pytest.fail("offline=True must never call fetch()"),
    )

    loaded_dirs: list[Path] = []

    class _FakeSession:
        def get_providers(self) -> list[str]:
            return ["CPUExecutionProvider"]

    class _FakeManifest:
        model_id = "grc-joint-v4"
        dataset = "grc-joint"
        manifest_sha256 = manifest_sha
        tokenizer_revision = "0" * 64
        annotation_profile = "pyaegean-canonical-v1"
        normalization = "NFC"
        segmentation = "pretokenized"
        preprocessing_version = "pyaegean-shared-v1"

    class _FakeJointModel:
        def __init__(self, model_dir: Path, **kwargs: Any) -> None:
            loaded_dirs.append(model_dir)
            self.manifest = _FakeManifest()
            self.runtime_variant = kwargs["runtime_variant"]
            self._sess = _FakeSession()

    monkeypatch.setattr(joint, "_JointModel", _FakeJointModel)

    # Make the cache store read-only on POSIX to prove no .lock files or temp files are written
    if os.name == "posix":
        store.chmod(stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP)
    try:
        p1 = runtime.GreekPipeline.neural(offline=True)
        assert p1.neural_active is True
        p2 = runtime.load_offline_neural_pipeline()
        assert p2.neural_active is True
        assert loaded_dirs == [bundle_dir, bundle_dir]
        assert not (store / "grc-joint.lock").exists()

        # force=True + offline=True is refused cleanly
        with pytest.raises(ValueError, match="offline=True"):
            runtime.GreekPipeline.neural(offline=True, force=True)

        # ModelBundleError offline is re-raised directly without attempting fetch(force=True)
        class _BrokenModel:
            def __init__(self, *_a: Any, **_kw: Any) -> None:
                raise ModelBundleError("corrupt bundle")

        monkeypatch.setattr(joint, "_JointModel", _BrokenModel)
        with pytest.raises(ModelBundleError, match="corrupt bundle"):
            runtime.GreekPipeline.neural(offline=True)
    finally:
        if os.name == "posix":
            store.chmod(0o755)

    # Empty cache with offline=True raises DataNotAvailableError without calling fetch()
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "empty_ro"))
    with pytest.raises(DataNotAvailableError, match="not cached locally"):
        runtime.load_offline_neural_pipeline()
