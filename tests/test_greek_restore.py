"""Unit, adversarial, CLI, and browser API tests for ``aegean.greek.restore`` (``grc-restore-v1``)."""

from __future__ import annotations

import hashlib
import json
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from typer.testing import CliRunner

from aegean import greek
from aegean.greek.restore import (
    CONTEXT_GAP_TOKEN,
    EXPLORATORY_RESTORATION_NOTE,
    MAX_LACUNA_LENGTH,
    RESTORE_DATASET,
    RESTORE_DOMAINS,
    GreekRestorer,
    GreekRestoreVocab,
    RestorationResult,
    RestoreBundleError,
    RestoreManifest,
    RestorerNotLoadedError,
    disable_restorer,
    fold_greek_epigraphic,
    get_restorer,
    length_constrained_beam_search,
    make_diplomatic_uppercase,
    parse_leiden_lacuna,
    restore_backend_info,
    restore_lacuna,
    restore_leiden,
    use_restorer,
)


def _build_minimal_vocab() -> GreekRestoreVocab:
    specials = ["<PAD>", "<BOS>", "<EOS>", "<UNK>", "<GAP>", "<BOUNDARY_SEP>"]
    letters = list(" ’ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩαβγδεζηθικλμνξοπρςστυφχψωάέήίόύώὰὲὴὶὸὺὼᾶῆῖῦῶῆῇῷὑἐἔ")
    # Deduplicate preserving order
    seen: set[str] = set()
    uniq_letters: list[str] = []
    for ch in letters:
        if ch not in seen:
            seen.add(ch)
            uniq_letters.append(ch)
    punct = [",", ".", "·", ";", "-"]
    tokens = specials + uniq_letters + punct
    return GreekRestoreVocab(tokens=tokens, output_end_exclusive=len(specials) + len(uniq_letters))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_sha(obj: dict[str, Any]) -> str:
    payload = {k: v for k, v in obj.items() if k != "manifest_sha256"}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _write_fake_restore_bundle(
    bundle_dir: Path,
    vocab: GreekRestoreVocab,
    *,
    use_edge_ctx: bool = True,
    boundary_side_chars: int = 16,
) -> Path:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    enc_bytes = b"fake-encoder-onnx"
    dec_bytes = b"fake-decoder-onnx"
    tok_bytes = b'{"model": {"vocab": {"<s>": 0, "<pad>": 1, "</s>": 2, "<mask>": 4}}}'
    vocab_payload = {
        "size": vocab.size,
        "output_start_id": vocab.output_start_id,
        "output_end_exclusive": vocab.output_end_exclusive,
        "tokens": list(vocab.id_to_token),
    }
    vocab_bytes = (json.dumps(vocab_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    (bundle_dir / "encoder.onnx").write_bytes(enc_bytes)
    (bundle_dir / "decoder.onnx").write_bytes(dec_bytes)
    (bundle_dir / "tokenizer.json").write_bytes(tok_bytes)
    (bundle_dir / "char_vocab.json").write_bytes(vocab_bytes)

    manifest: dict[str, Any] = {
        "format": "pyaegean-grc-restore-onnx/1",
        "model_id": "grc-restore-v1",
        "architecture": (
            "greberta512_char_boundary_v2_edge_countdown_decoder"
            if use_edge_ctx
            else "greberta512_char_boundary_countdown_decoder"
        ),
        "use_edge_ctx": use_edge_ctx,
        "exploratory": True,
        "exploratory_note": EXPLORATORY_RESTORATION_NOTE,
        "max_bpe_length": 64,
        "boundary_side_chars": boundary_side_chars,
        "max_lacuna_length": MAX_LACUNA_LENGTH,
        "bpe_mask_token": "<mask>",
        "d_model": 16,
        "n_heads": 2,
        "num_char_enc_layers": 2,
        "num_dec_layers": 2,
        "char_vocab_size": vocab.size,
        "output_vocab_size": len(vocab.allowed_output_ids),
        "temperature": 1.0,
        "domains": {"unknown": 0, "papyrus": 1, "epigraphy": 2, "diplomatic_upper": 3},
        "quantization": {
            "encoder": "int8_matmul_int8_emb_fp32",
            "decoder": "int8_matmul_fp32",
            "activation_dtype": "fp32",
        },
        "files": {
            "encoder.onnx": _sha256_bytes(enc_bytes),
            "decoder.onnx": _sha256_bytes(dec_bytes),
            "tokenizer.json": _sha256_bytes(tok_bytes),
            "char_vocab.json": _sha256_bytes(vocab_bytes),
        },
        "dataset_receipt_sha256": "0" * 64,
    }
    manifest["manifest_sha256"] = _canonical_sha(manifest)
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return bundle_dir


def _install_mock_restorer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    target_text: str,
    *,
    use_edge_ctx: bool = True,
) -> tuple[GreekRestorer, dict[str, Any]]:
    vocab = _build_minimal_vocab()
    bundle_dir = _write_fake_restore_bundle(
        tmp_path / "grc-restore-v1", vocab, use_edge_ctx=use_edge_ctx, boundary_side_chars=16
    )
    target_ids = [vocab.token_to_id[ch] for ch in target_text]
    captured: dict[str, Any] = {"enc_feeds": [], "dec_feeds": []}

    class _FakeInput:
        def __init__(self, name: str) -> None:
            self.name = name

    class _FakeEncSession:
        def get_providers(self) -> list[str]:
            return ["CPUExecutionProvider"]

        def run(self, _outs: Any, feeds: dict[str, Any]) -> list[np.ndarray]:
            captured["enc_feeds"].append(feeds)
            ck = np.zeros((1, 2, 2, 37, 8), dtype=np.float32)
            cv = np.zeros((1, 2, 2, 37, 8), dtype=np.float32)
            em = np.ones((1, 37), dtype=np.int64)
            if use_edge_ctx:
                ec = np.zeros((1, 16), dtype=np.float32)
                return [ck, cv, em, ec]
            return [ck, cv, em]

    class _FakeDecSession:
        def get_inputs(self) -> list[_FakeInput]:
            names = ["dec_input_ids", "lacuna_length", "cross_k", "cross_v", "enc_mask"]
            if use_edge_ctx:
                names.append("edge_ctx")
            return [_FakeInput(n) for n in names]

        def run(self, _outs: Any, feeds: dict[str, Any]) -> list[np.ndarray]:
            captured["dec_feeds"].append(feeds)
            dec_ids = feeds["dec_input_ids"]
            bsz, seq_len = dec_ids.shape
            step_idx = seq_len - 1
            logits = np.full((bsz, seq_len, vocab.size), -3.0, dtype=np.float32)
            # Hostile special-token spike that beam search MUST mask out.
            logits[:, :, : vocab.output_start_id] = 50.0
            logits[:, :, vocab.output_end_exclusive :] = 50.0
            tid = target_ids[step_idx % len(target_ids)]
            logits[:, -1, tid] = 6.0
            alt_id = vocab.token_to_id["α"]
            logits[:, -1, alt_id] = 2.0 if alt_id != tid else 6.0
            return [logits]

    class _FakeEncoding:
        def __init__(self, ids: list[int]) -> None:
            self.ids = ids

    class _FakeTokenizer:
        def no_padding(self) -> None:
            pass

        def no_truncation(self) -> None:
            pass

        def token_to_id(self, tok: str) -> int | None:
            return {"<s>": 0, "<pad>": 1, "</s>": 2, "<mask>": 4}.get(tok)

        def encode(self, text: str, add_special_tokens: bool = False) -> _FakeEncoding:
            return _FakeEncoding([10 + (ord(ch) % 20) for ch in text[:16]])

    class _FakeSessionOptions:
        log_severity_level: int = 3
        intra_op_num_threads: int = 0

    def _fake_session(path: str, _opts: Any, providers: Any = None) -> Any:
        if path.endswith("encoder.onnx"):
            return _FakeEncSession()
        return _FakeDecSession()

    class _FakeTokenizerClass:
        @staticmethod
        def from_file(_p: str) -> _FakeTokenizer:
            return _FakeTokenizer()

    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.SessionOptions = _FakeSessionOptions  # type: ignore[attr-defined]
    fake_ort.InferenceSession = _fake_session  # type: ignore[attr-defined]
    fake_ort.get_available_providers = lambda: ["CPUExecutionProvider"]  # type: ignore[attr-defined]

    fake_tok = types.ModuleType("tokenizers")
    fake_tok.Tokenizer = _FakeTokenizerClass  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setitem(sys.modules, "tokenizers", fake_tok)

    restorer = use_restorer(path=bundle_dir, verify_sha256=True)
    return restorer, captured


# ── 1. Pure-Stdlib Leiden Parser, Epigraphic Folding & Vocab ─────────────────


def test_parse_leiden_lacuna_valid_and_hostile() -> None:
    l1, r1, n1 = parse_leiden_lacuna("ἔδοξεν τῇ βουλῇ [.......] δήμῳ")
    assert l1 == "ἔδοξεν τῇ βουλῇ "
    assert r1 == " δήμῳ"
    assert n1 == 7

    # Explicit numeric counts [5] and [..12..] work and preserve […] context gaps.
    l2, r2, n2 = parse_leiden_lacuna(f"ὑπὲρ {CONTEXT_GAP_TOKEN} σωτηρίας [..5..] βασιλέως")
    assert CONTEXT_GAP_TOKEN in l2
    assert r2 == " βασιλέως"
    assert n2 == 5

    l3, r3, n3 = parse_leiden_lacuna("ἐπὶ ἄρχο[4] Εὐβούλου")
    assert (l3, r3, n3) == ("ἐπὶ ἄρχο", " Εὐβούλου", 4)

    # Hostile / malformed inputs fail loudly with ValueError.
    for bad in (
        "",
        "   ",
        "no lacuna brackets here",
        "empty [] bracket",
        "two [..] lacunae [...] here",
        "zero [0] length",
        "too long [" + "." * (MAX_LACUNA_LENGTH + 1) + "] here",
        "too long [25] here",
        "[.....]",  # missing surrounding Greek context
    ):
        with pytest.raises(ValueError):
            parse_leiden_lacuna(bad)


def test_fold_greek_epigraphic_and_diplomatic_uppercase() -> None:
    src = "ὑπὲρ σωτηρίας τοῦ βασιλέως Ἀλεξάνδρου"
    folded = fold_greek_epigraphic(src)
    assert folded == "ΥΠΕΡ ΣΩΤΗΡΙΑΣ ΤΟΥ ΒΑΣΙΛΕΩΣ ΑΛΕΞΑΝΔΡΟΥ"
    assert len(folded) == len(src)

    with_gap = f"ἔδοξεν {CONTEXT_GAP_TOKEN} τῇ βουλῇ"
    dip = make_diplomatic_uppercase(with_gap)
    assert dip == f"ΕΔΟΞΕΝ {CONTEXT_GAP_TOKEN} ΤΗ ΒΟΥΛΗ"
    assert len(dip) == len(with_gap)


def test_vocab_boundary_window_and_non_output_guard() -> None:
    vocab = _build_minimal_vocab()
    b_ids, b_mask = vocab.encode_boundary_window(
        f"ἔδοξεν {CONTEXT_GAP_TOKEN} βουλῇ ",
        f" δήμῳ {CONTEXT_GAP_TOKEN}",
        side_chars=16,
    )
    assert len(b_ids) == 33
    assert len(b_mask) == 33
    assert b_ids[16] == 5  # <BOUNDARY_SEP>
    assert 4 in b_ids[:16] and 4 in b_ids[17:]  # <GAP>

    for bad_id in (0, 1, 2, 3, 4, 5, vocab.output_end_exclusive):
        with pytest.raises(ValueError, match="non-output"):
            vocab.decode_ids([bad_id])


# ── 2. Exact-Length Beam Search & Adversarial Guards ─────────────────────────


def test_length_constrained_beam_search_masks_specials_and_rejects_nan() -> None:
    vocab = _build_minimal_vocab()
    target = "ντος"
    tids = [vocab.token_to_id[ch] for ch in target]

    def _hostile_step(dec_ids: np.ndarray) -> np.ndarray:
        bsz, seq_len = dec_ids.shape
        logits = np.full((bsz, vocab.size), -2.0, dtype=np.float32)
        logits[:, : vocab.output_start_id] = 100.0
        logits[:, vocab.output_end_exclusive :] = 100.0
        logits[:, tids[seq_len - 1]] = 5.0
        logits[:, vocab.token_to_id["α"]] = 2.0
        return logits

    cands = length_constrained_beam_search(_hostile_step, vocab, 4, beam_size=5, top_k=5)
    assert len(cands) == 5
    assert cands[0].text == target
    assert all(len(c.text) == 4 for c in cands)
    assert all(c.exploratory and c.exploratory_note == EXPLORATORY_RESTORATION_NOTE for c in cands)
    assert sum(c.confidence for c in cands) == pytest.approx(1.0, abs=1e-4)

    def _nan_step(dec_ids: np.ndarray) -> np.ndarray:
        out = np.zeros((dec_ids.shape[0], vocab.size), dtype=np.float32)
        out[0, 10] = np.nan
        return out

    with pytest.raises(RuntimeError, match="non-finite"):
        length_constrained_beam_search(_nan_step, vocab, 3, beam_size=2, top_k=2)


# ── 3. Manifest Cryptographic Verification & Offline Firewall ────────────────


def test_restore_manifest_integrity_and_tamper_detection(tmp_path: Path) -> None:
    vocab = _build_minimal_vocab()
    bdir = _write_fake_restore_bundle(tmp_path / "bundle", vocab)

    m = RestoreManifest.load(bdir, verify_sha256=True)
    assert m.model_id == "grc-restore-v1"
    assert m.exploratory is True
    assert m.use_edge_ctx is True

    # Tampering decoder.onnx bytes must fail loudly.
    (bdir / "decoder.onnx").write_bytes(b"corrupted-decoder")
    with pytest.raises(RestoreBundleError, match="SHA-256 mismatch"):
        RestoreManifest.load(bdir, verify_sha256=True)

    # Restoring decoder.onnx but tampering manifest temperature breaks manifest_sha256.
    bdir2 = _write_fake_restore_bundle(tmp_path / "bundle2", vocab)
    raw = json.loads((bdir2 / "manifest.json").read_text(encoding="utf-8"))
    raw["temperature"] = 2.5
    (bdir2 / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(RestoreBundleError, match="integrity check failed"):
        RestoreManifest.load(bdir2, verify_sha256=True)

    # Missing manifest fails cleanly.
    with pytest.raises(RestoreBundleError, match="missing manifest.json"):
        RestoreManifest.load(tmp_path / "empty", verify_sha256=True)


def test_offline_status_and_empty_cache_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    disable_restorer()
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "empty_cache"))
    monkeypatch.delenv("PYAEGEAN_GRC_RESTORE_DIR", raising=False)

    info = restore_backend_info()
    assert info["dataset"] == RESTORE_DATASET
    assert info["active"] is False
    assert info["model_downloaded"] is False
    assert info["ready_offline"] is False
    assert info["exploratory"] is True
    assert info["exploratory_note"] == EXPLORATORY_RESTORATION_NOTE
    assert "grc-restore" in info["install_hint"]

    with pytest.raises(RestorerNotLoadedError):
        get_restorer(auto_load=False)

    from aegean.data import DataNotAvailableError

    with pytest.raises(DataNotAvailableError):
        use_restorer(offline=True)

    monkeypatch.setenv("PYAEGEAN_GRC_RESTORE_DIR", str(tmp_path / "nonexistent"))
    with pytest.raises(FileNotFoundError):
        use_restorer(offline=True)

    # Partial or corrupted cached bundles must never report ready_offline=True.
    monkeypatch.delenv("PYAEGEAN_GRC_RESTORE_DIR", raising=False)
    cache_root = tmp_path / "partial_cache"
    vocab = _build_minimal_vocab()
    bdir = _write_fake_restore_bundle(cache_root / RESTORE_DATASET, vocab)
    assert restore_backend_info(cache_root=cache_root)["model_downloaded"] is True
    (bdir / "decoder.onnx").unlink()
    partial_info = restore_backend_info(cache_root=cache_root)
    assert partial_info["model_downloaded"] is False
    assert partial_info["ready_offline"] is False
    assert partial_info["error"] is not None



# ── 4. End-to-End Mocked Restorer (v2 edge_ctx + v1 compat) & Registry ───────


@pytest.mark.parametrize("use_edge_ctx", [True, False])
def test_greek_restorer_end_to_end_and_hostile_inputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, use_edge_ctx: bool
) -> None:
    try:
        restorer, captured = _install_mock_restorer(
            monkeypatch, tmp_path, "ντος", use_edge_ctx=use_edge_ctx
        )
        res = restore_leiden("ἐπὶ ἄρχο[....] Εὐβούλου", domain="epigraphy", beam_size=5, top_k=3)
        assert isinstance(res, RestorationResult)
        assert res.exploratory is True
        assert res.exploratory_note == EXPLORATORY_RESTORATION_NOTE
        assert res.lacuna_length == 4
        assert res.domain == "epigraphy"
        assert res.top is not None
        assert res.top.text == "ντος"
        assert res.format_leiden(0) == "ἐπὶ ἄρχο[ντος] Εὐβούλου"
        assert res.masked_text == "ἐπὶ ἄρχο[....] Εὐβούλου"
        assert len(res.candidates) == 3
        assert all(len(c.text) == 4 and c.exploratory for c in res.candidates)

        d = res.to_dict()
        assert d["exploratory"] is True
        assert d["candidates"][0]["leiden_preview"] == "ἐπὶ ἄρχο[ντος] Εὐβούλου"

        assert len(captured["enc_feeds"]) == 1
        assert int(captured["enc_feeds"][0]["domain_id"][0]) == 2  # epigraphy
        assert ("edge_ctx" in captured["dec_feeds"][0]) is use_edge_ctx

        # Hostile inputs fail with clean ValueError / TypeError.
        with pytest.raises(ValueError, match="unknown domain"):
            restore_lacuna("ἐπὶ ἄρχο", " Εὐβούλου", 4, domain="linear_b")
        with pytest.raises(ValueError, match="outside supported range"):
            restore_lacuna("ἐπὶ ἄρχο", " Εὐβούλου", 21)
        with pytest.raises(TypeError, match="integer"):
            restore_lacuna("ἐπὶ ἄρχο", " Εὐβούλου", True)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="Greek context"):
            restore_lacuna("   ", "  ", 4)
        assert restorer.info()["exploratory"] is True
    finally:
        disable_restorer()


def test_registry_and_library_discover_grc_restore() -> None:
    from aegean import library
    from aegean.data import _REMOTE

    spec = _REMOTE.get("grc-restore")
    assert spec is not None
    assert "releases/download/grc-restore-v1/grc-restore-v1.tar.gz" in spec.url
    assert len(spec.sha256) == 64
    assert all(c in "0123456789abcdef" for c in spec.sha256)

    hits = library.search("grc-restore")
    assert any(h.id == "grc-restore" and h.category == "model" for h in hits)
    assert greek.RESTORE_DATASET == "grc-restore"
    assert greek.RESTORE_DOMAINS == RESTORE_DOMAINS


# ── 5. CLI & Browser API Surfaces ────────────────────────────────────────────


def test_cli_greek_restore_status_inference_and_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from aegean.cli import _build_app

    app = _build_app()
    runner = CliRunner()
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "empty_cache"))
    monkeypatch.delenv("PYAEGEAN_GRC_RESTORE_DIR", raising=False)
    disable_restorer()

    # --status --json works strictly offline with empty cache.
    r_st = runner.invoke(app, ["greek", "restore", "--status", "--json"])
    assert r_st.exit_code == 0, r_st.output
    st_json = json.loads(r_st.output)
    assert st_json["dataset"] == "grc-restore"
    assert st_json["exploratory"] is True
    assert st_json["ready_offline"] is False

    # Missing arguments fail cleanly (no raw traceback).
    r_bad = runner.invoke(app, ["greek", "restore"])
    assert r_bad.exit_code != 0
    assert "Traceback" not in r_bad.output

    # Full CLI inference with mocked restorer (both Leiden and --left/--right/--diplomatic).
    try:
        _install_mock_restorer(monkeypatch, tmp_path, "ΝΤΟΣ")
        r_ok = runner.invoke(
            app,
            ["greek", "restore", "ἐπὶ ἄρχο[....] Εὐβούλου", "--diplomatic", "--top", "2", "--json"],
        )
        assert r_ok.exit_code == 0, r_ok.output
        out = json.loads(r_ok.output)
        assert out["exploratory"] is True
        assert out["domain"] == "diplomatic_upper"
        assert out["left_context"] == "ΕΠΙ ΑΡΧΟ"
        assert out["candidates"][0]["text"] == "ΝΤΟΣ"
        assert out["candidates"][0]["leiden_preview"] == "ΕΠΙ ΑΡΧΟ[ΝΤΟΣ] ΕΥΒΟΥΛΟΥ"

        r_lr = runner.invoke(
            app,
            [
                "greek",
                "restore",
                "--left",
                "ΕΠΙ ΑΡΧΟ",
                "--right",
                " ΕΥΒΟΥΛΟΥ",
                "--length",
                "4",
                "--domain",
                "diplomatic_upper",
                "--json",
            ],
        )
        assert r_lr.exit_code == 0, r_lr.output
        assert json.loads(r_lr.output)["candidates"][0]["text"] == "ΝΤΟΣ"
    finally:
        disable_restorer()


def test_browser_restore_endpoints_status_inference_and_error_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from aegean.browser._server import create_server

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "empty_cache"))
    monkeypatch.delenv("PYAEGEAN_GRC_RESTORE_DIR", raising=False)
    disable_restorer()

    with create_server(target="greek", port=0, offline=True, open_browser=False) as srv:
        base = srv.url.rstrip("/")
        try:
            # 1. GET /api/restore/status -> 200 offline status
            with urllib.request.urlopen(f"{base}/api/restore/status") as resp:
                assert resp.status == 200
                st = json.loads(resp.read().decode("utf-8"))
                assert st["exploratory"] is True
                assert st["ready_offline"] is False

            # 2. POST /api/restore with missing model offline -> 503 (never 500!)
            req_503 = urllib.request.Request(
                f"{base}/api/restore",
                data=json.dumps({"text": "ἐπὶ ἄρχο[....] Εὐβούλου", "offline": True}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc503:
                urllib.request.urlopen(req_503)
            assert exc503.value.code == 503

            # 3. POST /api/restore with malformed lacuna -> 400
            req_400 = urllib.request.Request(
                f"{base}/api/restore",
                data=json.dumps({"text": "no brackets at all"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as exc400:
                urllib.request.urlopen(req_400)
            assert exc400.value.code == 400

            # 4. POST /api/restore with active restorer -> 200 JSON with EXPLORATORY candidates
            _install_mock_restorer(monkeypatch, tmp_path, "ντος")
            req_200 = urllib.request.Request(
                f"{base}/api/restore",
                data=json.dumps(
                    {"text": "ἐπὶ ἄρχο[....] Εὐβούλου", "domain": "epigraphy", "top_k": 3}
                ).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with urllib.request.urlopen(req_200) as resp:
                assert resp.status == 200
                body = json.loads(resp.read().decode("utf-8"))
                assert body["exploratory"] is True
                assert body["candidates"][0]["text"] == "ντος"
                assert body["candidates"][0]["leiden_preview"] == "ἐπὶ ἄρχο[ντος] Εὐβούλου"
        finally:
            disable_restorer()


def test_import_aegean_restore_keeps_heavy_deps_lazy() -> None:
    """Importing aegean.greek.restore in a fresh interpreter must not import torch or onnxruntime."""
    import subprocess

    code = (
        "import sys, aegean.greek.restore as r; "
        "assert 'torch' not in sys.modules; "
        "assert 'onnxruntime' not in sys.modules; "
        "assert r.RESTORE_DATASET == 'grc-restore'"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
