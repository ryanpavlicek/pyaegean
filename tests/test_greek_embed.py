"""Comprehensive unit, adversarial, CLI, and browser tests for aegean.greek.embed."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind
from aegean.data import DataNotAvailableError
from aegean.greek import embed as embed_mod
from aegean.greek.embed import (
    DEFAULT_INDEX_DIM,
    MATRYOSHKA_DIMS,
    EmbedBundleError,
    EmbedManifest,
    GreekEmbedder,
    ParallelHit,
    SemanticHit,
    build_semantic_index,
    clear_semantic_cache,
    disable_embedder,
    embed_backend_info,
    embed_text,
    embed_texts,
    find_parallels,
    fuse_rrf,
    highlight_greek_overlap,
    semantic_index_path,
    semantic_index_status,
    semantic_search,
    semantic_similarity,
    use_embedder,
)
from aegean.search import SearchHit, search_corpus, search_text


class _DeterministicFakeEmbedder:
    """Fast deterministic bag-of-concepts fake embedder matching GreekEmbedder's contract."""

    def __init__(self, *, onnx_sha256: str = "fake-onnx-sha-v1", model_id: str = "grc-embed-v1-test") -> None:
        self.manifest = EmbedManifest(
            format="pyaegean-grc-embed-manifest/1",
            model_id=model_id,
            quant_mode="fake",
            pooling="mean_l2",
            embedding_dim=768,
            matryoshka_dims=MATRYOSHKA_DIMS,
            max_length=512,
            onnx_sha256=onnx_sha256,
            tokenizer_sha256="fake-tok-sha",
            manifest_sha256="fake-man-sha",
            bundle_dir=Path("/tmp/fake-embed"),
        )
        self.default_dim = 768
        self.max_length = 512

    def info(self) -> dict[str, Any]:
        return {
            "model_id": self.manifest.model_id,
            "embedding_dim": self.manifest.embedding_dim,
            "onnx_sha256": self.manifest.onnx_sha256,
            "providers": ["FakeCPU"],
        }

    def _concept_vec(self, text: str, dim: int) -> np.ndarray:
        """Assign deterministic unit vectors so Greek + English conceptual pairs align cleanly."""
        low = embed_mod._fold_greek_local(text)
        vec = np.zeros(768, dtype=np.float32)
        # Concept axes (all within first 64 dims so every Matryoshka slice 128..768 preserves them)
        concept_groups = [
            (0, ("λογο", "word", "αρχη", "beginning", "θεο", "god", "φωσ", "light")),
            (1, ("μηνιν", "μηνισ", "wrath", "αχιλ", "achilles", "οργη", "anger", "αειδε", "sing")),
            (2, ("πολι", "city", "πολιτικ", "political", "ανθρωπ", "human", "ζωον", "animal")),
            (3, ("αγαπ", "love", "ελεο", "mercy", "χαρι", "grace", "ειρην", "peace")),
            (4, ("οδυσσ", "odysseus", "πολυτροπ", "wandering", "νοστ", "return", "θαλασσ", "sea")),
            (5, ("ψυχ", "soul", "αθανατ", "immortal", "αρετ", "virtue", "σοφι", "wisdom")),
        ]
        matched = False
        for axis, cues in concept_groups:
            hits = sum(1 for c in cues if c in low)
            if hits:
                vec[axis] = float(hits)
                matched = True
        # Deterministic hashed lexical signature across dims 16..127 for tie-breaking
        for tok in low.split():
            if len(tok) >= 3:
                h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
                slot = 16 + (h % 108)
                vec[slot] += 0.25 if matched else 1.0
        if not np.any(vec):
            vec[12] = 1.0
        sub = vec[:dim]
        norm = float(np.linalg.norm(sub))
        return sub / max(norm, 1e-12)

    def encode(
        self,
        texts: Any,
        *,
        dim: int | None = None,
        batch_size: int = 32,
        max_length: int | None = None,
        normalize: bool = True,
        length_bucket: bool = True,
        progress_callback: Any = None,
    ) -> np.ndarray:
        if isinstance(texts, (str, bytes)):
            raise TypeError("texts must be a sequence of strings")
        d = self.default_dim if dim is None else int(dim)
        if not 1 <= d <= 768:
            raise ValueError(f"dim out of range: {d}")
        if len(texts) == 0:
            return np.zeros((0, d), dtype=np.float32)
        rows = [self._concept_vec(str(t), d) for t in texts]
        arr = np.stack(rows, axis=0).astype(np.float32)
        if progress_callback is not None:
            progress_callback(len(texts), len(texts))
        return arr

    def encode_one(
        self,
        text: str,
        *,
        dim: int | None = None,
        max_length: int | None = None,
        normalize: bool = True,
    ) -> np.ndarray:
        return self.encode([text], dim=dim, max_length=max_length, normalize=normalize)[0]

    def similarity(self, text_a: str, text_b: str, *, dim: int | None = None) -> float:
        vecs = self.encode([text_a, text_b], dim=dim)
        return max(-1.0, min(1.0, float(np.dot(vecs[0], vecs[1]))))


@pytest.fixture(autouse=True)
def _clean_embedder_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """Isolate PYAEGEAN_CACHE and reset global embedder singleton per test."""
    disable_embedder()
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("PYAEGEAN_GRC_EMBED_DIR", raising=False)
    with embed_mod._VEC_CACHE_LOCK:
        embed_mod._VEC_CACHE.clear()
    with embed_mod._CORPUS_VEC_CACHE_LOCK:
        embed_mod._CORPUS_VEC_CACHE.clear()
    yield
    disable_embedder()


def _write_sample_json_corpus(path: Path, *, gzipped: bool = False) -> Path:
    payload = {
        "works": {
            "tlg0012.tlg001": {
                "_info": {"author": "Homer", "title": "Iliad", "tlg": "tlg0012.tlg001"},
                "passages": [
                    ["1.1", "μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος οὐλομένην"],
                    ["1.2", "ἣ μυρίʼ Ἀχαιοῖς ἄλγεʼ ἔθηκεν"],
                ],
            },
            "tlg0086.tlg035": {
                "_info": {"author": "Aristotle", "title": "Politics", "tlg": "tlg0086.tlg035"},
                "passages": [
                    ["1253a", "ὁ ἄνθρωπος φύσει πολιτικὸν ζῷον ἐστίν"],
                ],
            },
            "nt.john": {
                "_info": {"author": "John", "title": "Gospel of John", "tlg": ""},
                "passages": [
                    ["1.1", "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν."],
                    ["1.4", "ἐν αὐτῷ ζωὴ ἦν, καὶ ἡ ζωὴ ἦν τὸ φῶς τῶν ἀνθρώπων."],
                    ["3.16", "οὕτως γὰρ ἠγάπησεν ὁ θεὸς τὸν κόσμον"],
                ],
            },
        }
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if gzipped:
        with gzip.open(path, "wb") as gz:
            gz.write(raw)
    else:
        path.write_bytes(raw)
    return path


def _write_sample_sqlite_corpus(path: Path) -> Path:
    con = sqlite3.connect(str(path))
    try:
        con.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, name TEXT, period TEXT)")
        con.execute("CREATE TABLE tokens (doc_id TEXT NOT NULL, position INTEGER, text TEXT NOT NULL)")
        con.executemany(
            "INSERT INTO documents VALUES (?, ?, ?)",
            [
                ("john_1_1", "John 1:1", "Koine"),
                ("homer_1_1", "Iliad 1.1", "Archaic"),
            ],
        )
        rows = [
            ("john_1_1", 1, "Ἐν"),
            ("john_1_1", 2, "ἀρχῇ"),
            ("john_1_1", 3, "ἦν"),
            ("john_1_1", 4, "ὁ"),
            ("john_1_1", 5, "λόγος"),
            ("homer_1_1", 1, "μῆνιν"),
            ("homer_1_1", 2, "ἄειδε"),
            ("homer_1_1", 3, "θεὰ"),
            ("homer_1_1", 4, "Ἀχιλῆος"),
        ]
        con.executemany("INSERT INTO tokens VALUES (?, ?, ?)", rows)
        con.commit()
    finally:
        con.close()
    return path


# ── 1. Zero-Dependency Import Hygiene ────────────────────────────────────────


def test_import_embed_is_zero_heavy_deps_and_sqlite_free() -> None:
    code = (
        "import sys, aegean\n"
        "import aegean.greek.embed\n"
        "bad = [m for m in ('numpy', 'onnxruntime', 'tokenizers', 'torch', 'sqlite3') "
        "if m in sys.modules]\n"
        "assert not bad, f'unexpected eager imports: {bad}'\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr or proc.stdout


# ── 2. Manifest & Integrity Verification ─────────────────────────────────────


def test_embed_manifest_validation_and_sha_mismatch(tmp_path: Path) -> None:
    bundle = tmp_path / "grc-embed-v1"
    bundle.mkdir()
    model_bytes = b"fake-onnx-model-payload"
    tok_bytes = b'{"version":"1.0"}'
    (bundle / "model.onnx").write_bytes(model_bytes)
    (bundle / "tokenizer.json").write_bytes(tok_bytes)
    onnx_sha = hashlib.sha256(model_bytes).hexdigest()
    tok_sha = hashlib.sha256(tok_bytes).hexdigest()

    manifest = {
        "format": "pyaegean-grc-embed-manifest/1",
        "model_id": "grc-embed-v1",
        "quant_mode": "int8_matmul_int8_emb",
        "pooling": "mean_l2",
        "embedding_dim": 768,
        "matryoshka_dims": [128, 256, 384, 768],
        "max_length": 512,
        "onnx_sha256": onnx_sha,
        "tokenizer_sha256": tok_sha,
        "manifest_sha256": "abc123",
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    loaded = EmbedManifest.load(bundle, verify_sha256=True)
    assert loaded.model_id == "grc-embed-v1"
    assert loaded.embedding_dim == 768
    assert loaded.matryoshka_dims == (128, 256, 384, 768)

    # Nested directory layout resolves cleanly
    assert embed_mod._resolve_bundle_dir(tmp_path) == bundle

    # Tampered model.onnx fails SHA-256 verification before ORT parses it
    (bundle / "model.onnx").write_bytes(b"corrupted-bytes")
    with pytest.raises(EmbedBundleError, match="SHA-256 mismatch"):
        EmbedManifest.load(bundle, verify_sha256=True)

    # Bad format fails cleanly
    manifest["format"] = "wrong-format/99"
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(EmbedBundleError, match="unsupported grc-embed manifest format"):
        EmbedManifest.load(bundle, verify_sha256=False)


# ── 3. Strict Offline & Empty Cache Path ─────────────────────────────────────


def test_strict_offline_never_fetches_on_empty_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_fetch(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("fetch() must never be called when offline=True")

    monkeypatch.setattr("aegean.data.fetch", _forbid_fetch)
    info = embed_backend_info()
    assert info["active"] is False
    assert info["model_downloaded"] is False
    assert info["ready_offline"] is False
    assert info["install_hint"]

    with pytest.raises(DataNotAvailableError):
        use_embedder(offline=True)


# ── 4. Greek Content-Stem Overlap & Diff Highlighting ────────────────────────


def test_highlight_greek_overlap_inflections_and_stopwords() -> None:
    q = "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν."
    t = "Ὁ λόγος τοῦ θεοῦ ζῶν καὶ ἐνεργής."
    shared, jaccard, q_hl, t_hl = highlight_greek_overlap(q, t)
    assert "".join(sp["text"] for sp in q_hl) == q
    assert "".join(sp["text"] for sp in t_hl) == t
    # Inflected θεόν / θεοῦ and λόγος / λόγος share stems; stopwords like ὁ/καί are excluded
    assert len(shared) >= 2
    assert "ο" not in shared
    assert "και" not in shared
    assert 0.0 < jaccard <= 1.0
    shared_q_words = [sp["text"] for sp in q_hl if sp["shared"]]
    assert "λόγος" in shared_q_words
    assert "θεόν" in shared_q_words

    # Zero-overlap paraphrase
    s0, j0, _, _ = highlight_greek_overlap("μῆνιν ἄειδε θεά", "ὁ ἄνθρωπος πολιτικὸν ζῷον")
    assert s0 == ()
    assert j0 == 0.0


# ── 5. Embedding API & Matryoshka Truncation ─────────────────────────────────


def test_embed_texts_and_similarity_with_fake_embedder() -> None:
    fake = _DeterministicFakeEmbedder()
    with pytest.raises(TypeError, match="sequence of strings"):
        embed_texts("μῆνιν ἄειδε", embedder=fake)  # type: ignore[arg-type]

    empty = embed_texts([], dim=256, embedder=fake)
    assert empty.shape == (0, 256)

    for dim in MATRYOSHKA_DIMS:
        vecs = embed_texts(["Ἐν ἀρχῇ ἦν ὁ λόγος", "In the beginning was the Word"], dim=dim, embedder=fake)
        assert vecs.shape == (2, dim)
        norms = np.linalg.norm(vecs, axis=1)
        assert np.allclose(norms, 1.0, atol=1e-5)

    v1 = embed_text("μῆνιν ἄειδε θεὰ Ἀχιλῆος", dim=256, embedder=fake)
    assert v1.shape == (256,)
    sim_related = semantic_similarity("μῆνιν ἄειδε θεὰ Ἀχιλῆος", "wrath of Achilles", dim=256, embedder=fake)
    sim_unrelated = semantic_similarity("μῆνιν ἄειδε θεὰ Ἀχιλῆος", "political animal city", dim=256, embedder=fake)
    assert sim_related > sim_unrelated + 0.5


# ── 6. Atomic Semantic Sidecar Index Build, Staleness & Cache Clear ──────────


def test_semantic_index_build_query_invalidation_and_clear(tmp_path: Path) -> None:
    fake_v1 = _DeterministicFakeEmbedder(onnx_sha256="sha-model-v1")
    src = _write_sample_json_corpus(tmp_path / "sample.json.gz", gzipped=True)

    st0 = semantic_index_status(src, dim=DEFAULT_INDEX_DIM)
    assert st0.ready is False
    assert st0.stale is False

    # auto_build=False refuses cleanly before build
    with pytest.raises(FileNotFoundError, match="index-semantic"):
        semantic_search("wrath of Achilles", src, auto_build=False, embedder=fake_v1)

    st1 = build_semantic_index(src, dim=256, embedder=fake_v1)
    assert st1.ready is True
    assert st1.rows == 6
    assert st1.dim == 256
    assert st1.bytes > 0
    assert Path(st1.index_path).is_file()

    # Cross-lingual English -> Greek semantic retrieval works out of the box
    hits = semantic_search("wrath of Achilles", src, limit=3, dim=256, embedder=fake_v1)
    assert hits
    assert hits[0].doc_id == "tlg0012.tlg001"
    assert hits[0].ref == "tlg0012.tlg001 1.1"
    assert hits[0].score > 0.5

    # Scope filter restricts to Aristotle
    scoped = semantic_search("political animal", src, book="tlg0086.tlg035", limit=5, dim=256, embedder=fake_v1)
    assert len(scoped) == 1
    assert scoped[0].doc_id == "tlg0086.tlg035"

    # Model SHA change triggers automatic rebuild
    fake_v2 = _DeterministicFakeEmbedder(onnx_sha256="sha-model-v2", model_id="grc-embed-v2")
    hits_v2 = semantic_search("In the beginning was the Word", src, limit=3, dim=256, embedder=fake_v2)
    assert hits_v2[0].ref == "nt.john 1.1"
    st2 = semantic_index_status(src, dim=256)
    assert st2.onnx_sha256 == "sha-model-v2"

    # Source file modification marks index stale and rebuilds cleanly
    idx_file = semantic_index_path(src, dim=256)
    assert idx_file.is_file()
    os.utime(src, (src.stat().st_atime + 10, src.stat().st_mtime + 10))
    st_stale = semantic_index_status(src, dim=256)
    assert st_stale.ready is False
    assert st_stale.stale is True

    reclaimed = clear_semantic_cache()
    assert reclaimed > 0
    assert not idx_file.exists()


def test_semantic_index_sqlite_and_in_memory_corpus(tmp_path: Path) -> None:
    fake = _DeterministicFakeEmbedder()
    db_path = _write_sample_sqlite_corpus(tmp_path / "mini.db")
    st = build_semantic_index(db_path, dim=128, embedder=fake)
    assert st.ready is True
    assert st.rows == 2

    hits = semantic_search("wrath of Achilles", db_path, dim=128, limit=2, embedder=fake)
    assert hits[0].doc_id == "homer_1_1"

    # In-memory Corpus support
    corp = Corpus(
        script_id="greek",
        documents=[
            Document(
                id="doc_john",
                script_id="greek",
                lines=(),
                meta=DocumentMeta(name="John"),
                tokens=[
                    Token(text="Ἐν", kind=TokenKind.WORD),
                    Token(text="ἀρχῇ", kind=TokenKind.WORD),
                    Token(text="ἦν", kind=TokenKind.WORD),
                    Token(text="ὁ", kind=TokenKind.WORD),
                    Token(text="λόγος", kind=TokenKind.WORD),
                ],
            ),
            Document(
                id="doc_aristotle",
                script_id="greek",
                lines=(),
                meta=DocumentMeta(name="Politics"),
                tokens=[
                    Token(text="ἄνθρωπος", kind=TokenKind.WORD),
                    Token(text="πολιτικὸν", kind=TokenKind.WORD),
                    Token(text="ζῷον", kind=TokenKind.WORD),
                ],
            ),
        ],
    )
    sem_c = search_corpus(corp, "political animal", mode="semantic", dim=128, embedder=fake)
    assert sem_c[0].doc_id == "doc_aristotle"
    assert sem_c[0].meta["search_mode"] == "semantic"


# ── 7. Unified search_text Modes & Hybrid RRF Fusion ─────────────────────────


def test_search_text_modes_and_hybrid_rrf_fusion(tmp_path: Path) -> None:
    fake = _DeterministicFakeEmbedder()
    src = _write_sample_json_corpus(tmp_path / "library.json")

    with pytest.raises(ValueError, match="unknown search mode"):
        search_text("λόγος", str(src), mode="invalid")  # type: ignore[arg-type]

    # Default lexical mode stays completely unchanged and needs no embedder
    lex_hits = search_text("λόγος", str(src))
    assert len(lex_hits) == 1
    assert lex_hits[0].ref == "nt.john 1.1"

    # Semantic mode finds Greek text from English conceptual query
    sem_hits = search_text("wrath of Achilles", str(src), mode="semantic", dim=256, embedder=fake)
    assert sem_hits[0].ref == "tlg0012.tlg001 1.1"
    assert sem_hits[0].meta["search_mode"] == "semantic"

    # Hybrid mode fuses lexical + semantic; John 1.1 matches BOTH lexical & semantic for "λόγος"
    hyb_hits = search_text("λόγος", str(src), mode="hybrid", dim=256, limit=5, embedder=fake)
    assert hyb_hits[0].ref == "nt.john 1.1"
    assert hyb_hits[0].meta["search_mode"] == "hybrid"
    assert "lexical_score" in hyb_hits[0].meta
    assert "semantic_score" in hyb_hits[0].meta

    # Hybrid mode with English query (0 lexical hits) and Path target still returns semantic hits cleanly
    hyb_en = search_text("political animal", src, mode="hybrid", dim=256, limit=3, embedder=fake)
    assert hyb_en[0].ref == "tlg0086.tlg035 1253a"

    # Direct fuse_rrf property: document in both lists beats single-list rank-1 items
    l_list = [
        SearchHit(source="nt", doc_id="A", ref="A 1", snippet="a", text="a", score=10.0),
        SearchHit(source="nt", doc_id="B", ref="B 1", snippet="b", text="b", score=5.0),
    ]
    s_list = [
        SemanticHit(source="nt", doc_id="C", ref="C 1", snippet="c", text="c", score=0.95),
        SemanticHit(source="nt", doc_id="B", ref="B 1", snippet="b", text="b", score=0.90),
    ]
    fused = fuse_rrf(l_list, s_list, limit=3, rrf_k=60)
    assert fused[0].ref == "B 1"
    assert fused[0].score > fused[1].score


# ── 8. Intertextuality / Parallel Passage Finder ─────────────────────────────


def test_find_parallels_excludes_self_and_highlights_stems(tmp_path: Path) -> None:
    fake = _DeterministicFakeEmbedder()
    src = _write_sample_json_corpus(tmp_path / "corpus.json")

    query = "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν."
    parallels = find_parallels(
        query,
        src,
        top_k=5,
        dim=256,
        min_similarity=0.0,
        exclude_self=True,
        embedder=fake,
    )
    assert all(isinstance(p, ParallelHit) for p in parallels)
    # Exact self-match (nt.john 1.1) must be excluded
    assert all(p.ref != "nt.john 1.1" for p in parallels)
    # Top parallel should be another John passage sharing θεός/φῶς/λόγος concept
    assert parallels[0].doc_id == "nt.john"

    # exclude_refs works explicitly too
    parallels_excl = find_parallels(
        query,
        src,
        top_k=5,
        dim=256,
        min_similarity=0.0,
        exclude_self=False,
        exclude_refs=["nt.john 1.1"],
        embedder=fake,
    )
    assert all(p.ref != "nt.john 1.1" for p in parallels_excl)


# ── 9. CLI Commands (aegean find --mode, aegean greek embed/parallels/index-semantic) ──


def test_cli_embed_parallels_index_and_find_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    app = _build_app()

    fake = _DeterministicFakeEmbedder()
    monkeypatch.setattr(embed_mod, "_ACTIVE_EMBEDDER", fake)
    src = _write_sample_json_corpus(tmp_path / "cli_corpus.json")
    runner = CliRunner()

    # aegean greek embed --compare --json
    r_emb = runner.invoke(app, ["greek", "embed", "μῆνιν ἄειδε", "wrath of Achilles", "--dim", "128", "--compare", "--json"])
    assert r_emb.exit_code == 0, r_emb.output
    data_emb = json.loads(r_emb.output)
    assert data_emb["dim"] == 128
    assert data_emb["similarity_matrix"][0][1] > 0.5

    # aegean greek index-semantic + --status + --clear
    r_idx = runner.invoke(app, ["greek", "index-semantic", str(src), "--dim", "128", "--json"])
    assert r_idx.exit_code == 0, r_idx.output
    assert json.loads(r_idx.output)["rows"] == 6

    r_st = runner.invoke(app, ["greek", "index-semantic", str(src), "--dim", "128", "--status", "--json"])
    assert r_st.exit_code == 0, r_st.output
    assert json.loads(r_st.output)["ready"] is True

    # aegean find --mode hybrid --json
    r_find = runner.invoke(app, ["find", "wrath of Achilles", str(src), "--mode", "hybrid", "--dim", "128", "--json"])
    assert r_find.exit_code == 0, r_find.output
    data_find = json.loads(r_find.output)
    assert data_find["mode"] == "hybrid"
    assert data_find["hits"][0]["ref"] == "tlg0012.tlg001 1.1"

    # aegean greek parallels --json
    r_par = runner.invoke(
        app,
        ["greek", "parallels", "μῆνιν ἄειδε θεὰ Ἀχιλῆος", "--target", str(src), "--dim", "128", "--min-similarity", "0.0", "--json"],
    )
    assert r_par.exit_code == 0, r_par.output
    data_par = json.loads(r_par.output)
    assert data_par["count"] >= 1
    assert "query_highlights" in data_par["parallels"][0]

    # Hostile inputs fail cleanly without tracebacks
    r_bad_mode = runner.invoke(app, ["find", "λόγος", str(src), "--mode", "nope"])
    assert r_bad_mode.exit_code != 0
    assert "Traceback" not in r_bad_mode.output

    r_bad_idx = runner.invoke(app, ["greek", "index-semantic"])
    assert r_bad_idx.exit_code != 0


# ── 10. Browser HTTP Endpoints (/api/embed/status, /api/search?mode, /api/parallels) ──


def test_browser_semantic_search_and_parallels_endpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.browser._server import create_server

    src = _write_sample_json_corpus(tmp_path / "browser_corpus.json")

    def _req(url: str, *, payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    with create_server(target="greek", port=0, offline=True, open_browser=False) as srv:
        base = srv.url.rstrip("/")

        # 1. Embed status works cleanly offline even without model
        st, info = _req(f"{base}/api/embed/status")
        assert st == 200
        assert info["dataset"] == "grc-embed"
        assert info["ready_offline"] is False

        # 2. Missing model in offline mode yields clean 503 JSON, not 500 traceback
        st_503, err_503 = _req(
            f"{base}/api/parallels",
            payload={"passage": "Ἐν ἀρχῇ ἦν ὁ λόγος", "target": str(src)},
        )
        assert st_503 == 503
        assert err_503["type"] in ("DataNotAvailableError", "EmbedderNotLoadedError")

        # 3. Hostile boolean/empty inputs yield clean 400 JSON
        st_400, _ = _req(f"{base}/api/parallels", payload={"passage": "", "target": str(src)})
        assert st_400 == 400
        st_400b, _ = _req(f"{base}/api/parallels", payload={"passage": "λόγος", "top_k": True})
        assert st_400b == 400

        # 4. Activate fake embedder -> /api/search?mode=hybrid and POST /api/parallels succeed
        monkeypatch.setattr(embed_mod, "_ACTIVE_EMBEDDER", _DeterministicFakeEmbedder())
        st_s, data_s = _req(
            f"{base}/api/search?q=wrath+of+Achilles&target={urllib.parse.quote(str(src))}&mode=hybrid&dim=128"
        )
        assert st_s == 200
        assert data_s["mode"] == "hybrid"
        assert data_s["hits"][0]["ref"] == "tlg0012.tlg001 1.1"

        st_p, data_p = _req(
            f"{base}/api/parallels",
            payload={
                "passage": "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν.",
                "target": str(src),
                "top_k": 3,
                "dim": 128,
                "min_similarity": 0.0,
            },
        )
        assert st_p == 200
        assert data_p["count"] >= 1
        assert all(p["ref"] != "nt.john 1.1" for p in data_p["parallels"])
        assert "target_highlights" in data_p["parallels"][0]


# ── 11. Real ONNX Runtime Smoke Test (when local unpacked grc-embed-v1 exists) ──


def test_real_onnx_embedder_smoke_if_present() -> None:
    """Run a 3-sentence live ONNX Runtime smoke test if PYAEGEAN_REAL_EMBED_SMOKE_DIR is set."""
    env_dir = os.environ.get("PYAEGEAN_REAL_EMBED_SMOKE_DIR", "").strip()
    if not env_dir or not Path(env_dir).is_dir():
        pytest.skip("PYAEGEAN_REAL_EMBED_SMOKE_DIR not set")
    emb = GreekEmbedder(env_dir, providers=["CPUExecutionProvider"])
    sim_en = emb.similarity(
        "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν.",
        "In the beginning was the Word, and the Word was with God.",
        dim=256,
    )
    sim_grc_para = emb.similarity(
        "μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος",
        "τὴν ὀργὴν τοῦ υἱοῦ Πηλέως ψάλλε, ὦ Μοῦσα",
        dim=256,
    )
    sim_lo = emb.similarity(
        "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν.",
        "The ship sailed to Sicily carrying grain and olive oil.",
        dim=256,
    )
    assert sim_en > sim_lo + 0.20
    assert sim_grc_para > sim_lo + 0.20
