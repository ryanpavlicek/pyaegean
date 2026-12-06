"""Regression tests for platform, storage, bundle, search, and loader audit fixes."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import aegean
from aegean import db, library, search
from aegean.bundle import (
    create_bundle,
    hydrate_bundle,
    is_redistributable_license,
)
from aegean.core.corpus import Corpus
from aegean.core.model import (
    Document,
    DocumentMeta,
    FormSegment,
    ReadingStatus,
    Sign,
    SignInventory,
    SourceAlignment,
    Token,
    TokenFormState,
    TokenKind,
)
from aegean.core.provenance import Provenance
from aegean.core.resolve import open_corpus
from aegean.data import DataNotAvailableError, DataSpec, FetchAborted


# ── 1. Bundle lossless serialization, license, dataset-ID, allow_fetch, sha256, gzip bomb ──


def test_bundle_lossless_roundtrip_preserves_all_fields_and_determinism(tmp_path: Path) -> None:
    source_text = "KU-RO 10"
    alignment_0 = SourceAlignment(
        document_id="HT1",
        sentence_id="s0",
        source_token_id="t0",
        original_text="KU-RO",
        start_char=0,
        end_char=5,
        whitespace_before="",
        normalized_text="KU-RO",
    )
    alignment_1 = SourceAlignment(
        document_id="HT1",
        sentence_id="s0",
        source_token_id="t1",
        original_text="10",
        start_char=6,
        end_char=8,
        whitespace_before=" ",
        normalized_text="10",
    )
    form_state = TokenFormState(
        diplomatic="KU-RO",
        segments=(
            FormSegment(text="KU", status=ReadingStatus.CERTAIN),
            FormSegment(text="RO", status=ReadingStatus.UNCLEAR),
        ),
    )
    doc = Document(
        id="HT1",
        script_id="lineara",
        tokens=(
            Token(
                text="KU-RO",
                kind=TokenKind.WORD,
                signs=("KU", "RO"),
                glyphs="𐘠𐘁",
                line_no=0,
                position=0,
                status=ReadingStatus.UNCLEAR,
                annotations={"lemma": "total", "confidence": 0.9},
                alignment=alignment_0,
                form_state=form_state,
            ),
            Token(
                text="10",
                kind=TokenKind.NUMERAL,
                line_no=0,
                position=1,
                alt=("10?",),
                alignment=alignment_1,
            ),
        ),
        lines=((0, 1),),
        source_text=source_text,
        transcription="KU-RO 10",
        meta=DocumentMeta(site="Haghia Triada", period="LM IB"),
    )
    inv = SignInventory(
        script_id="lineara",
        signs=(
            Sign(label="KU", codepoint=0x10620, glyph="𐘠", phonetic="ku", attrs={"sharedWithLinearB": True}),
            Sign(label="RO", codepoint=0x10601, glyph="𐘁", phonetic="ro"),
        ),
    )
    corpus = Corpus(
        documents=(doc,),
        sign_inventory=inv,
        provenance=Provenance(
            source="Test Linear A",
            license="Apache-2.0",
            citation="Test (2026)",
            url="https://example.org/la",
        ),
        script_id="lineara",
    )

    b1 = tmp_path / "b1.zip"
    b2 = tmp_path / "b2.zip"
    fixed_ts = "2026-11-29T00:00:00+00:00"
    create_bundle(b1, corpus=corpus, created_at=fixed_ts)
    create_bundle(b2, corpus=corpus, created_at=fixed_ts)
    assert hashlib.sha256(b1.read_bytes()).hexdigest() == hashlib.sha256(b2.read_bytes()).hexdigest()

    hydrated = hydrate_bundle(b1)
    assert hydrated.corpus is not None
    assert json.loads(hydrated.corpus.to_json()) == json.loads(corpus.to_json())
    hdoc = hydrated.corpus.documents[0]
    assert len(hdoc.tokens) == 2
    assert hdoc.lines == [[0, 1]]
    assert hdoc.tokens[0].annotations == {"lemma": "total", "confidence": 0.9}
    assert hdoc.tokens[0].alignment == alignment_0
    assert hdoc.tokens[0].form_state == form_state
    assert hydrated.corpus.sign_inventory is not None
    assert hydrated.corpus.sign_inventory.by_label("KU") is not None
    assert hydrated.corpus.provenance is not None
    assert hydrated.corpus.provenance.source == "Test Linear A"


def test_bundle_license_external_imagery_disclaimer_and_restrictions(tmp_path: Path) -> None:
    la_license = "Apache-2.0 (corpus JSON); facsimile imagery © École Française d'Athènes, not redistributed"
    assert is_redistributable_license(la_license) is True
    assert is_redistributable_license("© École Française d'Athènes") is False
    assert is_redistributable_license("Apache-2.0; © Third Party") is False
    assert is_redistributable_license("Apache-2.0; CC BY-NC-SA 4.0") is False
    assert is_redistributable_license("All rights reserved") is False

    la = aegean.load("lineara").subset(["HT1"])
    out = tmp_path / "lineara_auto.zip"
    manifest = create_bundle(out, corpus=la)
    assert manifest.corpus_embedded is True
    assert manifest.redistributable is True
    hydrated = hydrate_bundle(out)
    assert hydrated.corpus is not None
    assert len(hydrated.corpus) == 1
    assert len(hydrated.corpus.documents[0].tokens) == len(la.documents[0].tokens)


def test_bundle_dataset_id_resolution_allow_fetch_and_sha256_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    damos_spec = aegean.data._REMOTE["damos-corpus"]

    # Creating a pointer bundle with dataset="damos" resolves _REMOTE["damos-corpus"]
    ptr = tmp_path / "damos_ptr.zip"
    manifest = create_bundle(ptr, dataset="damos", embed_corpus="never")
    assert manifest.corpus_ref is not None
    assert manifest.corpus_ref.sha256 == damos_spec.sha256
    assert manifest.corpus_ref.url == damos_spec.url

    # allow_fetch=False must fail BEFORE calling aegean.load() for uncached remote datasets
    load_called = False

    def poison_load(*_a: Any, **_k: Any) -> Corpus:
        nonlocal load_called
        load_called = True
        raise AssertionError("aegean.load should never be called when allow_fetch=False and uncached")

    monkeypatch.setattr(aegean, "load", poison_load)
    for ds_id in ("damos", "damos-corpus", "isicily", "nt", "lxx"):
        z = tmp_path / f"{ds_id}_ptr.zip"
        create_bundle(z, dataset=ds_id, embed_corpus="never")
        with pytest.raises(RuntimeError, match="not cached locally"):
            hydrate_bundle(z, allow_fetch=False)
    assert load_called is False

    # Cached asset with tampered bytes must fail ref.sha256 verification before load()
    cached_damos = aegean.data.on_disk_paths(damos_spec, aegean.data.cache_dir())[0]
    cached_damos.parent.mkdir(parents=True, exist_ok=True)
    cached_damos.write_bytes(b"corrupted-not-matching-sha")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        hydrate_bundle(ptr, allow_fetch=False)


def test_bundle_hydrate_blocks_gzip_bomb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import aegean.bundle as bundle_mod

    corpus = aegean.load("greek").subset([aegean.load("greek").documents[0].id])
    z = tmp_path / "bomb.zip"
    create_bundle(z, corpus=corpus)
    monkeypatch.setattr(bundle_mod, "_MAX_CORPUS_DECOMPRESS_BYTES", 64)
    with pytest.raises(ValueError, match="decompresses to more than"):
        hydrate_bundle(z)


# ── 2. Collections & Patrologia punctuation, transcription, & bounded LRU cache ──


def test_collections_punctuation_transcription_and_bounded_lru_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.scripts.greek import _collections as col_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    col_mod.clear_bundle_cache()

    def _seed_col(cid: str, wid: str, passage: str) -> None:
        payload = {
            "_meta": {"collection": cid, "title": cid},
            "works": {
                wid: {
                    "_info": {"work_id": wid, "author": "Author", "title": "Title"},
                    "passages": [["1.1", passage]],
                }
            },
        }
        spec = aegean.data._REMOTE[f"{cid}-corpus"]
        p = aegean.data.on_disk_paths(spec, aegean.data.cache_dir())[0]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8")))

    _seed_col("chrysostom", "ogc002060", "Ἐν ἀρχῇ ἦν ὁ λόγος. Καὶ θεὸς ἦν ὁ λόγος;")
    _seed_col("classical-greek", "ogc000001", "Μῆνιν ἄειδε, θεά.")
    _seed_col("byzantine-lit", "ogc000002", "Ὁ χρόνος ῥεῖ.")

    c1 = col_mod.load_collection("chrysostom", offline=True)
    doc = c1.documents[0]
    assert doc.transcription == "Ἐν ἀρχῇ ἦν ὁ λόγος. Καὶ θεὸς ἦν ὁ λόγος;"
    assert doc.source_text is None
    punct_texts = [t.text for t in doc.tokens if t.kind is TokenKind.PUNCT]
    assert punct_texts == [".", ";"]
    assert len(doc.words) == 10
    assert len(doc.tokens) == 12
    # Lossless JSON round-trip succeeds cleanly
    reloaded = Corpus.from_json(c1.to_json())
    assert reloaded.documents[0].transcription == doc.transcription
    assert len(reloaded.documents[0].words) == 10

    # Loading 3 distinct collections keeps _BUNDLE_CACHE bounded at _BUNDLE_CACHE_MAXSIZE (1)
    col_mod.load_collection("classical-greek", offline=True)
    col_mod.load_collection("byzantine-lit", offline=True)
    assert len(col_mod._BUNDLE_CACHE) == col_mod._BUNDLE_CACHE_MAXSIZE == 1
    col_mod.clear_bundle_cache()
    assert len(col_mod._BUNDLE_CACHE) == 0


def test_patrologia_punctuation_transcription_and_bounded_lru_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.scripts.greek import patrologia as pg_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    pg_mod.clear_bundle_cache()

    fake_bundle = {
        "_meta": {"name": "Fake PG", "license": "CC BY 4.0"},
        "volumes": {
            "PG073": {
                "_info": {"pg": "73", "author": "Cyril", "title": "In Joannem"},
                "pages": [
                    {"page": "10", "text": "Ὁ λόγος σὰρξ ἐγένετο.\nΤί οὖν λέγομεν;"},
                ],
            }
        },
    }
    spec = aegean.data._REMOTE["patrologia-graeca-corpus"]
    p = aegean.data.on_disk_paths(spec, aegean.data.cache_dir())[0]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(json.dumps(fake_bundle, ensure_ascii=False).encode("utf-8")))

    corp = pg_mod.load_patrologia("PG073", offline=True)
    doc = corp.documents[0]
    assert doc.transcription == "Ὁ λόγος σὰρξ ἐγένετο.\nΤί οὖν λέγομεν;"
    assert [t.text for t in doc.tokens if t.kind is TokenKind.PUNCT] == [".", ";"]
    assert len(doc.words) == 7
    assert len(Corpus.from_json(corp.to_json()).documents[0].words) == 7
    assert pg_mod._PG_BUNDLE_CACHE is not None
    assert len(pg_mod._PG_BUNDLE_CACHE) == 1
    pg_mod.clear_bundle_cache()
    assert len(pg_mod._PG_BUNDLE_CACHE) == 0


# ── 3. No silent partial-sample masquerade on checksum/corruption/force errors ──


def test_nt_and_lxx_propagate_integrity_corruption_bomb_and_force_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aegean.greek.bible import _lxx as lxx_mod
    from aegean.scripts.greek import _load_lxx_registered
    from aegean.scripts.greek.nt import load_nt

    # 1. Checksum mismatch must NOT silently fall back to the 2-chapter sample
    monkeypatch.setattr(
        aegean.data,
        "fetch",
        lambda *_a, **_k: (_ for _ in ()).throw(
            DataNotAvailableError("checksum mismatch for 'nt-corpus': expected aaa, got bbb")
        ),
    )
    with pytest.raises(DataNotAvailableError, match="checksum mismatch"):
        load_nt()

    # 2. Gzip bomb must NOT silently fall back
    monkeypatch.setattr(
        aegean.data,
        "fetch",
        lambda *_a, **_k: (_ for _ in ()).throw(
            DataNotAvailableError("nt-corpus decompresses to more than 512 MiB (decompression bomb)")
        ),
    )
    with pytest.raises(DataNotAvailableError, match="decompression bomb"):
        load_nt()

    # 3. FetchAborted must NOT silently fall back
    monkeypatch.setattr(
        aegean.data,
        "fetch",
        lambda *_a, **_k: (_ for _ in ()).throw(FetchAborted("canceled")),
    )
    with pytest.raises(FetchAborted):
        load_nt()

    # 4. Explicit force=True failure must NOT silently fall back
    monkeypatch.setattr(
        aegean.data,
        "fetch",
        lambda *_a, **_k: (_ for _ in ()).throw(DataNotAvailableError("network offline")),
    )
    with pytest.raises(DataNotAvailableError, match="network offline"):
        load_nt(force=True)

    # 5. Benign offline miss with force=False warns and falls back to bundled sample
    with pytest.warns(UserWarning, match="bundled 2-chapter"):
        sample_nt = load_nt()
    assert len(sample_nt) == 2

    # 6. LXX registered loader propagates checksum/corruption errors
    monkeypatch.setattr(
        lxx_mod,
        "load_lxx",
        lambda *a, **k: (_ for _ in ()).throw(
            DataNotAvailableError("checksum mismatch for 'lxx-corpus'")
        ),
    )
    with pytest.raises(DataNotAvailableError, match="checksum mismatch"):
        _load_lxx_registered()

    # 7. LXX benign offline error warns and falls back to offline=True
    def _offline_then_sample(*_a: Any, offline: bool = False, **_k: Any) -> str:
        if not offline:
            raise DataNotAvailableError("network unreachable")
        return "sample-lxx"

    monkeypatch.setattr(lxx_mod, "load_lxx", _offline_then_sample)
    with pytest.warns(UserWarning, match="bundled 2-chapter"):
        assert _load_lxx_registered() == "sample-lxx"


# ── 4. open_corpus offline forwarding & nt/lxx routing ──


def test_open_corpus_forwards_offline_and_routes_nt_lxx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    # Downloadable registered corpora, PG volumes, and TLG works must refuse network offline
    for spec in ("damos", "isicily", "PG073", "tlg0012.tlg001", "chrysostom"):
        with pytest.raises(DataNotAvailableError):
            open_corpus(spec, offline=True)

    # Full "nt" and "lxx" with offline=True return bundled samples cleanly without network
    nt_off = open_corpus("nt", offline=True)
    assert len(nt_off) == 2
    lxx_off = open_corpus("lxx", offline=True)
    assert len(lxx_off) == 2

    # "nt" with non-nestle1904 edition routes to bible.load_nt(None, edition=..., offline=...)
    with pytest.raises(DataNotAvailableError):
        open_corpus("nt", edition="sblgnt", offline=True)

    # Seed synthetic nt-editions bundle and verify open_corpus("nt", edition="sblgnt", offline=True)
    from aegean.greek.bible import _editions as ed_mod

    monkeypatch.setattr(ed_mod, "_EDITIONS_CACHE", None)
    ed_payload = {
        "_meta": {"version": 2, "license": "CC BY 4.0"},
        "editions": {
            "sblgnt": {
                "_info": {"name": "SBLGNT", "license": "CC BY 4.0"},
                "books": {"John": {"1.1": "Ἐν ἀρχῇ ἦν ὁ λόγος."}},
            }
        },
    }
    ed_spec = aegean.data._REMOTE["nt-editions"]
    ed_path = aegean.data.on_disk_paths(ed_spec, aegean.data.cache_dir())[0]
    ed_path.parent.mkdir(parents=True, exist_ok=True)
    ed_path.write_bytes(gzip.compress(json.dumps(ed_payload, ensure_ascii=False).encode("utf-8")))

    sbl = open_corpus("nt", edition="sblgnt", offline=True)
    assert len(sbl) == 1
    assert sbl.documents[0].id == "John 1"
    assert sbl.documents[0].tokens[0].annotations["edition"] == "sblgnt"


# ── 5. Search, warm fetch(), _db_lexical, & gzip bomb caps ──


def test_search_offline_ddbdp_and_tlg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    with pytest.raises(DataNotAvailableError):
        search.search_text("λογος", "ddbdp", offline=True)
    with pytest.raises(DataNotAvailableError):
        search.search_text("μηνιν", "tlg0012.tlg001", offline=True)


def test_search_sqlite_diacritic_insensitive_and_exact(tmp_path: Path) -> None:
    doc1 = Document(
        id="p1",
        script_id="greek",
        tokens=(
            Token(text="Ἐν", kind=TokenKind.WORD, position=0),
            Token(text="ἀρχῇ", kind=TokenKind.WORD, position=1),
            Token(text="ἦν", kind=TokenKind.WORD, position=2),
            Token(text="ὁ", kind=TokenKind.WORD, position=3),
            Token(text="λόγος", kind=TokenKind.WORD, position=4),
        ),
        lines=((0, 1, 2, 3, 4),),
    )
    doc2 = Document(
        id="p2",
        script_id="greek",
        tokens=(Token(text="ΛΌΓΟΣ", kind=TokenKind.WORD, position=0),),
        lines=((0,),),
    )
    db_path = tmp_path / "papyri.sqlite"
    db.to_sqlite(Corpus([doc1, doc2], script_id="greek"), db_path)

    # Diacritic-insensitive single token finds both λόγος and ΛΌΓΟΣ
    folded_hits = search.search_text("λογος", str(db_path))
    assert {h.text for h in folded_hits} == {"λόγος", "ΛΌΓΟΣ"}

    # Diacritic-insensitive multi-word phrase finds Ἐν ἀρχῇ
    phrase_hits = search.search_text("εν αρχη", str(db_path))
    assert [h.doc_id for h in phrase_hits] == ["p1"]

    # Exact match distinguishes case and diacritics
    exact_hits = search.search_text("λόγος", str(db_path), exact=True)
    assert [(h.doc_id, h.text) for h in exact_hits] == [("p1", "λόγος")]


def test_search_fts5_exact_nfc_case_and_token_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    src = tmp_path / "mixed.json"
    payload = {
        "documents": [
            {"id": "d_lower", "tokens": [{"text": "ὁ"}, {"text": "λόγος"}, {"text": "ἦν"}]},
            {"id": "d_upper", "tokens": [{"text": "Ὁ"}, {"text": "ΛΌΓΟΣ"}, {"text": "ἮΝ"}]},
            {"id": "d_nfd", "tokens": [{"text": "λο\u0301γος"}]},
            {"id": "d_sub", "tokens": [{"text": "PA-KU-RO-SE"}]},
            {"id": "d_exact_la", "tokens": [{"text": "A-DU"}, {"text": "KU-RO"}, {"text": "10"}]},
        ]
    }
    src.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    # Exact Greek match: NFC and NFD queries both match lower NFC/NFD docs, NOT uppercase ΛΌΓΟΣ
    hits_nfc = search.search_text("λόγος", str(src), exact=True)
    assert {h.doc_id for h in hits_nfc} == {"d_lower", "d_nfd"}
    hits_nfd = search.search_text("λο\u0301γος", str(src), exact=True)
    assert {h.doc_id for h in hits_nfd} == {"d_lower", "d_nfd"}

    # Exact hyphenated Linear A token: KU-RO must NOT match inside PA-KU-RO-SE
    hits_la = search.search_text("KU-RO", str(src), exact=True)
    assert [h.doc_id for h in hits_la] == ["d_exact_la"]


def test_search_nt_editions_unknown_edition_raises_and_bundled_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    with pytest.raises(ValueError, match="unknown Greek NT edition"):
        search.search_text("λογος", "nt-editions", edition="not_real_edition", offline=True)

    # Also test direct JSON file with editions map
    ed_file = tmp_path / "eds.json"
    ed_file.write_text(
        json.dumps({"editions": {"sblgnt": {"books": {"John": {"1.1": "λόγος"}}}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown NT edition"):
        search.search_text("λογος", str(ed_file), edition="bogus")

    # Bundled corpus caching in search_text avoids repeated aegean.load() calls
    search._BUNDLED_CORPUS_CACHE.clear()
    load_calls = 0
    real_load = aegean.load

    def counting_load(name: str, **kwargs: Any) -> Corpus:
        nonlocal load_calls
        load_calls += 1
        return real_load(name, **kwargs)

    monkeypatch.setattr(aegean, "load", counting_load)
    h1 = search.search_text("KU-RO", "lineara", limit=5)
    h2 = search.search_text("KU-RO", "lineara", limit=5)
    assert len(h1) == len(h2) > 0
    assert load_calls == 1
    search._BUNDLED_CORPUS_CACHE.clear()


def test_gzip_bomb_caps_in_search_and_codec(tmp_path: Path) -> None:
    from aegean.core._codec import _read_json_text

    gz_path = tmp_path / "big.json.gz"
    gz_path.write_bytes(gzip.compress(b'{"documents": "' + b"a" * 5000 + b'"}'))

    with pytest.raises(ValueError, match="decompresses to more than"):
        _read_json_text(gz_path, max_bytes=256)
    with pytest.raises(ValueError, match="decompresses to more than"):
        search._read_json_any(gz_path, max_bytes=256)


def test_data_fetch_warm_cache_skips_rehash_and_detects_tamper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aegean.data as data_mod

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    data_mod._clear_verified_cache()

    src = tmp_path / "src.bin"
    payload = b"verified-asset-payload-1234567890"
    src.write_bytes(payload)
    good_sha = data_mod.sha256_file(src)
    monkeypatch.setitem(
        data_mod._REMOTE,
        "warm-test-ds",
        DataSpec(name="warm-test-ds", url=src.as_uri(), license="CC0", sha256=good_sha),
    )

    p1 = data_mod.fetch("warm-test-ds")
    assert p1.read_bytes() == payload

    # Warm second fetch must NOT re-hash or acquire _DatasetLock
    hash_calls = 0
    real_sha = data_mod.sha256_file

    def spy_sha(path: Path) -> str:
        nonlocal hash_calls
        hash_calls += 1
        return real_sha(path)

    monkeypatch.setattr(data_mod, "sha256_file", spy_sha)
    p2 = data_mod.fetch("warm-test-ds")
    assert p2 == p1
    assert hash_calls == 0

    # Tampering on disk changes stat signature -> forces re-verification & re-download
    p1.write_bytes(b"TAMPERED-asset-payload-1234567890-corrupt")
    p3 = data_mod.fetch("warm-test-ds")
    assert p3.read_bytes() == payload
    assert hash_calls >= 1

    # force=True invalidates warm cache and re-fetches
    hash_calls = 0
    p4 = data_mod.fetch("warm-test-ds", force=True)
    assert p4.read_bytes() == payload
    assert hash_calls >= 1


def test_db_lexical_lazy_fts_and_skips_json_loads_for_surface_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aegean._db_lexical as lex_mod

    docs = [
        Document(
            id=f"d{i}",
            script_id="greek",
            tokens=(
                Token(
                    text="λόγος",
                    kind=TokenKind.WORD,
                    position=0,
                    annotations={"lemma": "λόγος"},
                ),
            ),
            lines=((0,),),
        )
        for i in range(5)
    ]
    db_path = tmp_path / "lex.sqlite"
    db.to_sqlite(Corpus(docs, script_id="greek"), db_path)

    # Surface view scan must never call json.loads on token annotations
    loads_calls = 0
    real_loads = lex_mod.json.loads

    def spy_loads(*a: Any, **k: Any) -> Any:
        nonlocal loads_calls
        loads_calls += 1
        return real_loads(*a, **k)

    monkeypatch.setattr(lex_mod.json, "loads", spy_loads)
    res_surface = db.search(db_path, "λόγος", view="surface", limit=2)
    assert len(res_surface) == 2
    assert loads_calls == 0

    # Legacy FTS5 search with limit=2 returns 2 hits via lazy cursor iteration
    res_fts = db.search(db_path, "λόγος", limit=2)
    assert len(res_fts) == 2


# ── 6. Perseus, Library, Workbench, Diagnose, Merge, Geo, Doctor, Viz, LinearB, Cypriot ──


def test_perseus_ref_scopes_speaker_contexts_xml_cache_and_fetch_work_xml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.scripts.greek import perseus

    xml_bytes = (
        b'<TEI xmlns="http://www.tei-c.org/ns/1.0">'
        b'<teiHeader><fileDesc><titleStmt><title xml:lang="grc">\xce\x88\xcf\x81\xce\xb3\xce\xbf\xce\xbd</title>'
        b'<author>Test</author></titleStmt></fileDesc></teiHeader>'
        b'<text><body><div type="edition">'
        b'<div type="textpart" subtype="book" n="1"><l n="1">\xce\xbc\xe1\xbf\x86\xce\xbd\xce\xb9\xce\xbd</l></div>'
        b'<div type="textpart" subtype="book" n="2"><p><said who="#soc"><label>S.</label> \xce\xbb\xcf\x8c\xce\xb3\xce\xbf\xcf\x82</said></p></div>'
        b'</div></body></text></TEI>'
    )

    seen_roots: list[str] = []
    real_sc = perseus._speaker_contexts

    def spy_sc(root: Any) -> dict[Any, dict[str, str]]:
        seen_roots.append(root.get("n") or root.get("type") or "other")
        return real_sc(root)

    monkeypatch.setattr(perseus, "_speaker_contexts", spy_sc)
    _t, _a, docs = perseus.parse_tei_work(xml_bytes, "tlg0012.tlg001", ref="1")
    assert len(docs) == 1
    # _speaker_contexts ran on book div n="1", NOT the whole edition div!
    assert seen_roots == ["1"]

    # Cached XML path + @lru_cache + fetch_work_xml + offline=True
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    commit = perseus._ref("perseus")[:12]
    xml_dest = aegean.data.cache_dir() / "greek-works" / "perseus" / commit / "tlg0012.tlg001.perseus-grc2.xml"
    xml_dest.parent.mkdir(parents=True, exist_ok=True)
    xml_dest.write_bytes(xml_bytes)

    perseus._parse_tei_tree_cached.cache_clear()
    got_path = perseus.fetch_work_xml("tlg0012.tlg001", offline=True)
    assert got_path == xml_dest
    assert perseus._parse_tei_tree_cached.cache_info().currsize == 0  # fetch_work_xml did not parse XML

    c1 = perseus.load_work("tlg0012.tlg001", ref="1", offline=True)
    c2 = perseus.load_work("tlg0012.tlg001", ref="2", offline=True)
    assert c1.documents[0].words[0].text == "μῆνιν"
    assert c2.documents[0].words[0].annotations["speaker"] == "soc"
    assert perseus._parse_tei_tree_cached.cache_info().hits >= 1


def test_library_root_forwarding_and_summary_accounting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.greek.bible._catalogs import patristic_commentaries
    from aegean.scripts.greek import perseus

    default_cache = tmp_path / "default_cache"
    custom_root = tmp_path / "custom_store"
    monkeypatch.setenv("PYAEGEAN_CACHE", str(default_cache))

    # Seed a work ONLY inside custom_root
    commit = perseus._ref("perseus")[:12]
    work_xml = custom_root / "greek-works" / "perseus" / commit / "tlg0012.tlg001.perseus-grc2.xml"
    work_xml.parent.mkdir(parents=True, exist_ok=True)
    work_xml.write_text("<TEI/>", encoding="utf-8")

    # Seed patrologia-graeca-corpus ONLY inside custom_root
    pg_spec = aegean.data._REMOTE["patrologia-graeca-corpus"]
    pg_path = aegean.data.on_disk_paths(pg_spec, custom_root)[0]
    pg_path.parent.mkdir(parents=True, exist_ok=True)
    pg_path.write_bytes(b"fake-pg-bytes")

    # resolve_targets("author:Homer", root=custom_root) sees Iliad installed ONLY in custom_root
    homer_custom = library.resolve_targets("author:Homer", root=custom_root)
    iliad_custom = next(it for it in homer_custom if it.id == "tlg0012.tlg001")
    assert iliad_custom.installed is True
    homer_default = library.resolve_targets("author:Homer")
    iliad_default = next(it for it in homer_default if it.id == "tlg0012.tlg001")
    assert iliad_default.installed is False

    # summary(root=custom_root) counts PG commentaries and computes exact work.total
    snap = library.summary(root=custom_root)
    cat_ids = {w["id"] for w in perseus.catalog()}
    comm_ids = {c["work_id"] for c in patristic_commentaries()}
    expected_work_total = len(cat_ids) - len(cat_ids & comm_ids)
    expected_pg_comms = len({w for w in comm_ids if w.upper().startswith("PG") and w not in cat_ids})
    assert snap["categories"]["work"]["total"] == expected_work_total
    assert snap["categories"]["work"]["downloaded"] == 1
    assert snap["categories"]["commentary"]["downloaded"] == expected_pg_comms

    # remove(root=custom_root) removes work from custom_root cleanly
    rem = library.remove("tlg0012.tlg001", root=custom_root)
    assert rem[0].status == "removed"
    assert not work_xml.exists()


def test_workbench_camelcase_attrs_and_zero_confidence() -> None:
    from aegean.io.workbench import to_workbench_bundle

    inv = SignInventory(
        script_id="lineara",
        signs=(
            Sign(
                label="AB01",
                codepoint=0x10600,
                glyph="𐘀",
                phonetic="da",
                attrs={
                    "sharedWithLinearB": True,
                    "linearAOnly": False,
                    "confidence": 0.0,
                    "altGlyphs": ["𐘁"],
                },
            ),
            Sign(
                label="A301",
                codepoint=0x10700,
                glyph="𐜀",
                attrs={
                    "linear_a_only": True,
                    "alt_glyphs": ["𐜁"],
                },
            ),
        ),
    )
    corp = Corpus(
        documents=(Document(id="HT1", script_id="lineara", tokens=(), lines=()),),
        sign_inventory=inv,
        script_id="lineara",
    )
    bundle = to_workbench_bundle(corp)
    by_label = {s["label"]: s for s in bundle["signs"]}
    assert by_label["AB01"]["sharedWithLinearB"] is True
    assert by_label["AB01"]["confidence"] == 0.0
    assert by_label["AB01"]["altGlyphs"] == ["𐘁"]
    assert by_label["A301"]["linearAOnly"] is True
    assert by_label["A301"]["confidence"] == 1.0
    assert by_label["A301"]["altGlyphs"] == ["𐜁"]


def test_diagnose_case_insensitive_sign_inventory() -> None:
    # Cypriot IG XV 1 lowercase signs must match uppercase syllabary inventory (0 OOV!)
    cyp = aegean.load("cypriot")
    cyp_rep = cyp.diagnose(level="full")
    assert cyp_rep.signs.out_of_inventory_occurrences == 0
    assert cyp_rep.signs.out_of_inventory_distinct == 0

    # Lowercase Linear B / DAMOS signs match uppercase Linear B inventory
    lb = aegean.load("linearb")
    lower_doc = Document(
        id="PY_lower",
        script_id="linearb",
        tokens=(Token(text="ti-ri-po-de", kind=TokenKind.WORD, signs=("ti", "ri", "po", "de")),),
        lines=((0,),),
    )
    lb_rep = Corpus([lower_doc], sign_inventory=lb.sign_inventory, script_id="linearb").diagnose(level="full")
    assert lb_rep.signs.out_of_inventory_occurrences == 0

    # Linear A pinned counts remain exact
    la_rep = aegean.load("lineara").diagnose(level="full")
    assert la_rep.signs.out_of_inventory_distinct == 66
    assert la_rep.signs.out_of_inventory_occurrences == 157


def test_corpus_merge_suffix_collision_and_alignment_document_id(tmp_path: Path) -> None:
    def _aligned_doc(doc_id: str, word: str) -> Document:
        return Document(
            id=doc_id,
            script_id="greek",
            tokens=(
                Token(
                    text=word,
                    kind=TokenKind.WORD,
                    position=0,
                    line_no=0,
                    alignment=SourceAlignment(
                        document_id=doc_id,
                        sentence_id="s0",
                        source_token_id="t0",
                        original_text=word,
                        start_char=0,
                        end_char=len(word),
                        whitespace_before="",
                        normalized_text=word,
                    ),
                ),
            ),
            lines=((0,),),
            source_text=word,
        )

    c1 = Corpus([_aligned_doc("doc", "α"), _aligned_doc("doc#2", "β")], script_id="greek")
    c2 = Corpus([_aligned_doc("doc", "γ")], script_id="greek")
    merged = c1.merge(c2, dedupe="suffix")
    assert [d.id for d in merged] == ["doc", "doc#2", "doc#3"]
    assert merged.documents[2].tokens[0].alignment is not None
    assert merged.documents[2].tokens[0].alignment.document_id == "doc#3"

    # Both to_json() and to_sql() validate alignment.document_id == doc.id and must succeed
    roundtrip = Corpus.from_json(merged.to_json())
    assert [d.id for d in roundtrip] == ["doc", "doc#2", "doc#3"]
    sql_path = tmp_path / "merged.db"
    db.to_sqlite(merged, sql_path)
    assert [d.id for d in db.from_sqlite(sql_path)] == ["doc", "doc#2", "doc#3"]


def test_geo_cached_site_coordinates_and_precision_column() -> None:
    from aegean import geo

    geo._load_site_coordinates.cache_clear()
    c1 = geo.site_coordinates()
    c1["__mutated__"] = c1["Knossos"]
    c2 = geo.site_coordinates()
    assert "__mutated__" not in c2
    assert geo._load_site_coordinates.cache_info().hits >= 1

    pytest.importorskip("geopandas")
    la = aegean.load("lineara").subset(["HT1", "KN1"])
    gdf_ins = geo.to_geodataframe(la, level="inscription")
    assert "precision" in gdf_ins.columns
    assert set(gdf_ins["precision"]) <= {"monument", "site", "region"}

    gdf_site = geo.to_geodataframe(la, level="site")
    assert "precision" in gdf_site.columns
    assert set(gdf_site["precision"]) <= {"monument", "site", "region"}


def test_doctor_store_section_avoids_double_rglob(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aegean.data as data_mod
    from aegean import _doctor

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    root = data_mod.cache_dir()
    # Create an extracted directory dataset + single-file dataset
    ddbdp_dir = root / "ddbdp-corpus"
    ddbdp_dir.mkdir(parents=True)
    (ddbdp_dir / "ddbdp.sqlite").write_bytes(b"x" * 1000)
    nt_file = root / "nt-corpus"
    nt_file.write_bytes(b"y" * 500)

    walked: list[Path] = []
    real_dir_bytes = data_mod._dir_bytes

    def spy_dir_bytes(path: Path) -> int:
        walked.append(path)
        return real_dir_bytes(path)

    monkeypatch.setattr(data_mod, "_dir_bytes", spy_dir_bytes)
    report = _doctor.build_report()
    assert report["data_store"]["total_bytes"] == 1500
    by_name = {d["name"]: d for d in report["data_store"]["datasets"]}
    assert by_name["ddbdp-corpus"]["bytes"] == 1000
    assert by_name["nt-corpus"]["bytes"] == 500
    # Each top-level store child was walked only ONCE
    assert walked.count(ddbdp_dir) == 1
    assert walked.count(nt_file) == 1


def test_viz_century_c_prefix_bounded() -> None:
    from aegean import viz

    assert viz.parse_period("C3 AD") == (201, 300)
    assert viz.parse_period("C999 AD") is None
    assert viz.parse_period("C0 AD") is None
    assert viz.parse_period("999th century AD") is None


def test_linearb_loader_cache_keyed_on_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.scripts.linearb import loader as lb_loader

    lb_loader._load_linearb_cached.cache_clear()
    monkeypatch.delenv("PYAEGEAN_LINEARB_CORPUS", raising=False)
    sample = lb_loader.load_linearb()
    assert len(sample) > 1

    # Point env var at a minimal EpiDoc XML file; cache must NOT return stale sample
    epidoc_xml = tmp_path / "custom_lb.xml"
    epidoc_xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<TEI xmlns="http://www.tei-c.org/ns/1.0">'
        '<teiHeader><fileDesc><titleStmt><title>KN Custom 1</title></titleStmt></fileDesc></teiHeader>'
        '<text><body><div type="edition"><ab><lb n="1"/>ti-ri-po-de</ab></div></body></text>'
        "</TEI>",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYAEGEAN_LINEARB_CORPUS", str(epidoc_xml))
    custom = lb_loader.load_linearb()
    assert len(custom) == 1
    assert custom.documents[0].id != sample.documents[0].id

    # Clearing the env var immediately returns the bundled sample again
    monkeypatch.delenv("PYAEGEAN_LINEARB_CORPUS", raising=False)
    back = lb_loader.load_linearb()
    assert len(back) == len(sample)


def test_cypriot_word_tokens_rejects_bad_inputs() -> None:
    from aegean.scripts.cypriot.analysis import bridge_coverage, syllabary_profile

    valid_doc = aegean.load("cypriot").documents[0]
    for bad in ("cypriot", b"bytes", {"a": 1}, [valid_doc, "not-a-doc"]):
        with pytest.raises(TypeError):
            syllabary_profile(bad)
        with pytest.raises(TypeError):
            bridge_coverage(bad)
