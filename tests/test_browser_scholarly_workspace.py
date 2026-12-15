"""Tests for the interactive scholarly workspace features of `aegean browse`."""

from __future__ import annotations

import errno
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from aegean.browser import create_server
from aegean.browser._workspace import extract_live_calibrated_confidences
from aegean.bundle import hydrate_bundle, verify_bundle
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind
from aegean.core.provenance import Provenance
from aegean.db import build_lexical_index, from_sqlite, lexical_index_status, to_sqlite
from aegean.greek import lexicon, lexicons
from aegean.greek._joint_types import SentenceAnalysis
from aegean.greek.confidence import ConfidenceResult, TokenConfidence
from aegean.greek.syntactic_search import build_syntactic_index, syntactic_index_status


def _http_get(url: str) -> tuple[int, str, bytes]:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return (resp.status, resp.headers.get("Content-Type", ""), resp.read())


def _http_post(
    url: str,
    body: dict[str, Any],
    *,
    origin: str | None = None,
    sec_fetch_site: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Content-Type": "application/json"}
    if origin is not None:
        headers["Origin"] = origin
    if sec_fetch_site is not None:
        headers["Sec-Fetch-Site"] = sec_fetch_site
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return (resp.status, dict(resp.headers.items()), resp.read())


def _build_preparsed_greek_corpus(*, calibrated: bool = True) -> Corpus:
    """Construct a two-sentence parsed Greek corpus with a Genitive Absolute and pro-drop."""

    def _tok(
        text: str,
        *,
        pos: int,
        line_no: int,
        lemma: str,
        upos: str,
        feats: str,
        head: str,
        deprel: str,
        gloss: str = "",
        conf_pos: str | None = None,
        conf_lemma: str | None = None,
        conf_morph: str | None = None,
        conf_head: str | None = None,
        conf_deprel: str | None = None,
        extra: dict[str, str] | None = None,
    ) -> Token:
        ann: dict[str, str] = {
            "lemma": lemma,
            "upos": upos,
            "feats": feats,
            "head": head,  # Stored as string (exact format persisted by annotate_corpus/SQLite)
            "deprel": deprel,
        }
        if gloss:
            ann["gloss"] = gloss
        if calibrated:
            if conf_pos is not None:
                ann["confidence_pos"] = conf_pos
            if conf_lemma is not None:
                ann["confidence_lemma"] = conf_lemma
            if conf_morph is not None:
                ann["confidence_morph"] = conf_morph
            if conf_head is not None:
                ann["confidence_head"] = conf_head
            if conf_deprel is not None:
                ann["confidence_deprel"] = conf_deprel
        if extra:
            ann.update(extra)
        kind = TokenKind.PUNCT if upos == "PUNCT" else TokenKind.WORD
        return Token(text=text, kind=kind, line_no=line_no, position=pos, annotations=ann)

    # Sentence 1: τοῦ στρατηγοῦ ἀπελθόντος, ὁ δῆμος ἐβουλεύσατο.
    # Classic Genitive Absolute (Smyth §2070): ἀπελθόντος (idx 3, advcl) + στρατηγοῦ (idx 2, nsubj)
    # Token 3 ("ἀπελθόντος") carries low calibrated head confidence (0.62) for uncertainty testing.
    s1 = [
        _tok(
            "τοῦ",
            pos=0,
            line_no=1,
            lemma="ὁ",
            upos="DET",
            feats="Case=Gen|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="2",
            deprel="det",
            gloss="the",
            conf_pos="0.99",
            conf_lemma="0.99",
            conf_morph="0.98",
            conf_head="0.98",
            conf_deprel="0.99",
        ),
        _tok(
            "στρατηγοῦ",
            pos=1,
            line_no=1,
            lemma="στρατηγός",
            upos="NOUN",
            feats="Case=Gen|Gender=Masc|Number=Sing",
            head="3",
            deprel="nsubj",
            gloss="general",
            conf_pos="0.98",
            conf_lemma="0.97",
            conf_morph="0.97",
            conf_head="0.96",
            conf_deprel="0.96",
            extra={"custom_folio": "f.12r"},
        ),
        _tok(
            "ἀπελθόντος,",
            pos=2,
            line_no=1,
            lemma="ἀπέρχομαι",
            upos="VERB",
            feats="Aspect=Perf|Case=Gen|Gender=Masc|Number=Sing|Tense=Past|VerbForm=Part|Voice=Act",
            head="6",
            deprel="advcl",
            gloss="having departed",
            conf_pos="0.95",
            conf_lemma="0.89",
            conf_morph="0.91",
            conf_head="0.62",
            conf_deprel="0.74",
        ),
        _tok(
            "ὁ",
            pos=3,
            line_no=1,
            lemma="ὁ",
            upos="DET",
            feats="Case=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="5",
            deprel="det",
            gloss="the",
            conf_pos="0.99",
            conf_lemma="0.99",
            conf_morph="0.99",
            conf_head="0.99",
            conf_deprel="0.99",
        ),
        _tok(
            "δῆμος",
            pos=4,
            line_no=1,
            lemma="δῆμος",
            upos="NOUN",
            feats="Case=Nom|Gender=Masc|Number=Sing",
            head="6",
            deprel="nsubj",
            gloss="people",
            conf_pos="0.99",
            conf_lemma="0.98",
            conf_morph="0.98",
            conf_head="0.97",
            conf_deprel="0.98",
        ),
        _tok(
            "ἐβουλεύσατο.",
            pos=5,
            line_no=1,
            lemma="βουλεύω",
            upos="VERB",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid",
            head="0",
            deprel="root",
            gloss="deliberated",
            conf_pos="0.99",
            conf_lemma="0.96",
            conf_morph="0.96",
            conf_head="0.99",
            conf_deprel="0.99",
        ),
    ]
    # Sentence 2: εἶπεν αὐτῷ. (pro-drop 3sg verb + anaphoric dative pronoun)
    s2 = [
        _tok(
            "εἶπεν",
            pos=6,
            line_no=2,
            lemma="λέγω",
            upos="VERB",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            head="0",
            deprel="root",
            gloss="said",
            conf_pos="0.99",
            conf_lemma="0.98",
            conf_morph="0.97",
            conf_head="0.99",
            conf_deprel="0.99",
        ),
        _tok(
            "αὐτῷ.",
            pos=7,
            line_no=2,
            lemma="αὐτός",
            upos="PRON",
            feats="Case=Dat|Gender=Masc|Number=Sing|Person=3|PronType=Prs",
            head="1",
            deprel="obl",
            gloss="to him",
            conf_pos="0.99",
            conf_lemma="0.99",
            conf_morph="0.98",
            conf_head="0.97",
            conf_deprel="0.96",
        ),
    ]
    all_toks = s1 + s2
    doc = Document(
        id="attic-sample-1",
        script_id="greek",
        tokens=all_toks,
        lines=[[0, 1, 2, 3, 4, 5], [6, 7]],
        transcription=" ".join(t.text for t in all_toks),
        translations=["When the general had departed, the assembly deliberated. He spoke to him."],
        meta=DocumentMeta(name="Attic Deliberation Sample", period="Classical"),
    )
    prov = Provenance(
        source="Attic Test Corpus",
        license="CC BY-SA 4.0",
        citation="Test Editor, Attic Sample (2026).",
    )
    return Corpus(documents=[doc], provenance=prov, script_id="greek")


def test_preparsed_sqlite_string_heads_constructions_and_calibrated_uncertainty(
    tmp_path: Path,
) -> None:
    """Opening a pre-parsed SQLite DB parses string heads, detects constructions, and flags calibrated uncertainty."""
    cal_db = tmp_path / "parsed-cal.db"
    uncal_db = tmp_path / "parsed-uncal.db"
    to_sqlite(_build_preparsed_greek_corpus(calibrated=True), cal_db)
    to_sqlite(_build_preparsed_greek_corpus(calibrated=False), uncal_db)

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        # 1. Calibrated pre-parsed SQLite DB
        st, _, raw = _http_get(
            f"{srv.url}api/open?target={urllib.parse.quote(str(cal_db))}&offline=1"
        )
        assert st == 200
        doc = json.loads(raw)

        assert doc["context"]["source_db_path"] == str(cal_db.resolve())
        assert len(doc["sentences"]) == 2
        s0 = doc["sentences"][0]
        assert s0["has_dependencies"] is True

        # Regression guard for the `isinstance(head_raw, int)` bug: string heads MUST be parsed!
        heads = [t["head"] for t in s0["tokens"]]
        assert heads == [2, 3, 6, 5, 6, 0]
        flat_toks = [t for b in doc["blocks"] for t in b["tokens"]]
        assert flat_toks[0]["head_sent"] == 2
        assert flat_toks[0]["head_global"] == flat_toks[1]["id"]
        assert flat_toks[2]["head_sent"] == 6
        assert flat_toks[2]["head_global"] == flat_toks[5]["id"]

        # Automatic grammatical construction recognition
        const_kinds = {c["kind"] for c in s0["constructions"]}
        assert "genitive_absolute" in const_kinds
        assert doc["constructions_count"] >= 1

        # Calibrated uncertainty highlighting
        cal_sum = doc["calibration_summary"]
        assert cal_sum["calibrated"] is True
        assert cal_sum["calibrated_tokens"] == 8
        assert cal_sum["flagged_count"] >= 1
        assert cal_sum["threshold"] == 0.85

        participle = flat_toks[2]  # confidence_head=0.62
        assert participle["confidence_head"] == 0.62
        assert participle["calibrated_confidence_min"] == 0.62
        assert participle["uncertainty_score"] == round(1.0 - 0.62, 4)
        assert participle["uncertainty_flagged"] is True

        article = flat_toks[0]  # min conf = 0.98
        assert article["calibrated_confidence_min"] == 0.98
        assert article["uncertainty_flagged"] is False

        # 2. Uncalibrated DB must never fabricate uncertainty flags
        st_u, _, raw_u = _http_get(
            f"{srv.url}api/open?target={urllib.parse.quote(str(uncal_db))}&offline=1"
        )
        assert st_u == 200
        uncal_doc = json.loads(raw_u)
        assert uncal_doc["calibration_summary"]["calibrated"] is False
        assert uncal_doc["calibration_summary"]["flagged_count"] == 0
        for blk in uncal_doc["blocks"]:
            for tok in blk["tokens"]:
                assert tok["uncertainty_score"] is None
                assert tok["uncertainty_flagged"] is False


def test_live_calibrated_confidence_never_exposes_uncalibrated_softmax() -> None:
    """`extract_live_calibrated_confidences` returns None when uncalibrated and Schema-2 values when calibrated."""
    cal_sha = "a" * 64

    def _cr(task: str, value: float) -> ConfidenceResult:
        return ConfidenceResult(
            task=task,
            value=value,
            calibration_id=cal_sha,
            scope="exact",
            model="grc-joint-v4",
            source="neural",
            domain="literary",
            n=1000,
            ece=0.012,
        )

    tc = TokenConfidence(
        index=0,
        upos=_cr("upos", 0.94),
        lemma=_cr("lemma", 0.88),
        feats=_cr("feats", 0.79),
        head=_cr("head", 0.71),
        relation=_cr("relation", 0.82),
    )
    sa = SentenceAnalysis(
        tokens=("λόγος",),
        upos=("NOUN",),
        xpos=("n-s---mn-",),
        feats=("Case=Nom|Gender=Masc|Number=Sing",),
        head=(0,),
        deprel=("root",),
        lemma=("λόγος",),
        upos_prob=(0.94,),
        lemma_script_prob=(0.88,),
        token_confidences=(tc,),
    )
    uncal = extract_live_calibrated_confidences(sa, 0, cal_active=False)
    assert all(v is None for v in uncal.values())

    cal = extract_live_calibrated_confidences(sa, 0, cal_active=True)
    assert cal == {
        "confidence_pos": 0.94,
        "confidence_lemma": 0.88,
        "confidence_morph": 0.79,
        "confidence_head": 0.71,
        "confidence_deprel": 0.82,
    }


def test_diagram_endpoint_and_static_workspace_markup(tmp_path: Path) -> None:
    """POST /api/diagram produces valid XML SVGs for arcs & clauses, and static assets expose workspace controls."""
    db_path = tmp_path / "diag.db"
    to_sqlite(_build_preparsed_greek_corpus(calibrated=True), db_path)

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        _, _, raw_open = _http_get(
            f"{srv.url}api/open?target={urllib.parse.quote(str(db_path))}&offline=1"
        )
        doc = json.loads(raw_open)
        sent0 = doc["sentences"][0]

        for theme in ("light", "dark"):
            st, _, raw = _http_post(
                f"{srv.url}api/diagram",
                {
                    "sentence_tokens": sent0["tokens"],
                    "constructions": sent0["constructions"],
                    "mode": "arcs",
                    "theme": theme,
                    "title": "Attic Sample",
                    "highlight_uncertainty_below": 0.85,
                },
            )
            assert st == 200
            payload = json.loads(raw)
            dep_root = ET.fromstring(payload["dependency_svg"])
            clause_root = ET.fromstring(payload["clause_svg"])
            assert dep_root.tag.endswith("svg")
            assert clause_root.tag.endswith("svg")
            assert 'data-token-index="1"' in payload["dependency_svg"]
            assert any(c["kind"] == "genitive_absolute" for c in payload["constructions"])
            assert payload["clause_text"].strip()
            assert "<!DOCTYPE html>" in payload["html"]

        # Hostile diagram requests -> 400
        with pytest.raises(urllib.error.HTTPError) as bad_empty:
            _http_post(f"{srv.url}api/diagram", {"sentence_tokens": []})
        assert bad_empty.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as bad_theme:
            _http_post(
                f"{srv.url}api/diagram",
                {"sentence_tokens": sent0["tokens"], "theme": "neon"},
            )
        assert bad_theme.value.code == 400

        # Static HTML/JS/CSS workspace assertions
        _, _, html_bytes = _http_get(srv.url)
        _, _, js_bytes = _http_get(f"{srv.url}js/core.js")
        _, _, css_bytes = _http_get(f"{srv.url}styles.css")
        assert b"toggle-uncertainty" in html_bytes
        assert b"btn-syntax-mode-clause" in html_bytes
        assert b"syntax-constructions-bar" in html_bytes
        assert b"save-sqlite-modal" in html_bytes
        assert b'data-export="docx"' in html_bytes
        assert b'data-export="bundle"' in html_bytes
        assert b"Domain-robust OOV lemma recovery" in js_bytes
        assert b"Stage 1B" not in js_bytes
        assert b".tok.is-uncertain" in css_bytes
        assert b".tok.is-edited" in css_bytes


def test_post_word_valency_and_nested_lsj_sense_narrowing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/word extracts valency context and narrows nested LSJ senses with parent voice inheritance."""
    fake_entry = lexicon.LSJEntry(
        headword="ἄρχω",
        raw_key="a)/rxw",
        lead="fut. ἄρξω",
        senses=(
            lexicon.Sense(marker="A", level=1, text="Act., rule over, govern, c. gen."),
            lexicon.Sense(marker="A.II", level=2, text="lead the way, c. dat."),
            lexicon.Sense(marker="B", level=1, text="Med., begin, make a beginning"),
            lexicon.Sense(marker="B.2", level=2, text="begin from, c. gen."),
        ),
        short="rule over; Med. begin",
    )

    class _FakeLSJ:
        def lookup(self, word: str) -> lexicon.LSJEntry | None:
            if word in ("ἄρχω", "ἄρχει", "αρχω"):
                return fake_entry
            return None

        def gloss(self, word: str) -> str | None:
            e = self.lookup(word)
            return None if e is None else e.short

    fake_lsj = _FakeLSJ()
    monkeypatch.setattr(lexicon, "_ACTIVE", fake_lsj)
    monkeypatch.setattr(lexicons, "_ACTIVE", {})

    sentence_tokens = [
        {
            "index": 1,
            "text": "ὁ",
            "lemma": "ὁ",
            "upos": "DET",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head": 2,
            "relation": "det",
        },
        {
            "index": 2,
            "text": "στρατηγὸς",
            "lemma": "στρατηγός",
            "upos": "NOUN",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head": 3,
            "relation": "nsubj",
        },
        {
            "index": 3,
            "text": "ἄρχει",
            "lemma": "ἄρχω",
            "upos": "VERB",
            "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act",
            "head": 0,
            "relation": "root",
        },
        {
            "index": 4,
            "text": "τῆς",
            "lemma": "ὁ",
            "upos": "DET",
            "feats": "Case=Gen|Gender=Fem|Number=Sing",
            "head": 5,
            "relation": "det",
        },
        {
            "index": 5,
            "text": "πόλεως",
            "lemma": "πόλις",
            "upos": "NOUN",
            "feats": "Case=Gen|Gender=Fem|Number=Sing",
            "head": 3,
            "relation": "obj",
        },
    ]

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        # Test both 1-based token_index=3 and 0-based token_index=2 normalization
        for idx_arg in (3, 2):
            st, _, raw = _http_post(
                f"{srv.url}api/word",
                {
                    "surface": "ἄρχει",
                    "lemma": "ἄρχω",
                    "upos": "VERB",
                    "sentence_tokens": sentence_tokens,
                    "token_index": idx_arg,
                    "include_study": False,
                },
            )
            assert st == 200
            data = json.loads(raw)
            vc = data["valency_context"]
            assert vc is not None
            assert vc["voice"] == "Act"
            assert "gen" in vc["complement_cases"]
            assert len(data["lexicon_entries"]) >= 1
            narrowed = data["narrowed_lexicon_entries"]
            assert len(narrowed) >= 1
            lsj_narrow = next(n for n in narrowed if n["lexicon"] == "lsj")
            assert lsj_narrow["has_matches"] is True
            # All 4 senses preserved; sense A (Act. + c. gen.) highlighted, Med. child B.2 NOT highlighted!
            assert len(lsj_narrow["senses"]) == 4
            assert lsj_narrow["senses"][0]["marker"] == "A"
            assert lsj_narrow["senses"][0]["is_highlighted"] is True
            assert lsj_narrow["senses"][3]["marker"] == "B.2"
            assert lsj_narrow["senses"][3]["is_highlighted"] is False


def test_inline_edit_sqlite_save_bundle_export_and_index_invalidation(
    tmp_path: Path,
) -> None:
    """Inline edit -> save-sqlite -> reload verifies provenance & index invalidation; bundle verifies cleanly."""
    db_path = tmp_path / "editable.db"
    to_sqlite(_build_preparsed_greek_corpus(calibrated=True), db_path)
    build_lexical_index(db_path)
    build_syntactic_index(db_path)
    assert lexical_index_status(db_path)["state"] == "ready"
    assert syntactic_index_status(db_path)["state"] == "current"

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        _, _, raw_open = _http_get(
            f"{srv.url}api/open?target={urllib.parse.quote(str(db_path))}&offline=1"
        )
        doc = json.loads(raw_open)
        sent0 = doc["sentences"][0]
        target_tok = doc["blocks"][0]["tokens"][1]  # στρατηγοῦ

        # 1. Inline edit via POST /api/annotations/edit
        st_ed, _, raw_ed = _http_post(
            f"{srv.url}api/annotations/edit",
            {
                "token": target_tok,
                "edits": {
                    "lemma": "στρατηγός",
                    "gloss": "commander",
                    "scholar_note": "Technical Attic military title (Smyth §2070).",
                },
                "reviewer": "Dr. E. Vance",
                "sentence_tokens": sent0["tokens"],
            },
        )
        assert st_ed == 200
        ed = json.loads(raw_ed)
        updated_tok = ed["token"]
        assert updated_tok["gloss"] == "commander"
        assert updated_tok["scholar_note"] == "Technical Attic military title (Smyth §2070)."
        assert updated_tok["reviewer"] == "Dr. E. Vance"
        assert updated_tok["reviewed_at"].endswith("Z")
        assert updated_tok["edited"] is True
        assert updated_tok["gloss_review_decision"] == "corrected"
        assert len(updated_tok["review_history"]) >= 1
        assert any(c["kind"] == "genitive_absolute" for c in ed["constructions"])

        # Also edit lemma explicitly to verify lemma_source="user" and lemma_verified=True
        st_ed2, _, raw_ed2 = _http_post(
            f"{srv.url}api/annotations/edit",
            {
                "token": updated_tok,
                "edits": {"lemma": "ἀρχιστράτηγος"},
                "reviewer": "Dr. E. Vance",
                "sentence_tokens": ed["sentence_tokens"],
            },
        )
        assert st_ed2 == 200
        ed2 = json.loads(raw_ed2)
        updated_tok = ed2["token"]
        assert updated_tok["lemma"] == "ἀρχιστράτηγος"
        assert updated_tok["lemma_source"] == "user"
        assert updated_tok["lemma_verified"] is True
        assert updated_tok["lemma_review_decision"] == "corrected"
        assert len(updated_tok["review_history"]) >= 2

        # Hostile edit validations -> 400
        with pytest.raises(urllib.error.HTTPError) as bad_head:
            _http_post(
                f"{srv.url}api/annotations/edit",
                {"token": target_tok, "edits": {"head_sent": -1}, "reviewer": "scholar"},
            )
        assert bad_head.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as bad_rev:
            _http_post(
                f"{srv.url}api/annotations/edit",
                {"token": target_tok, "edits": {"gloss": "x"}, "reviewer": "   "},
            )
        assert bad_rev.value.code == 400

        # Apply updated token back into document blocks & sentences
        doc["blocks"][0]["tokens"][1] = updated_tok
        doc["sentences"][0]["tokens"] = ed2["sentence_tokens"]

        # 2. Save to existing SQLite DB
        st_sv, _, raw_sv = _http_post(
            f"{srv.url}api/annotations/save-sqlite",
            {
                "db_path": str(db_path),
                "doc_id": doc["doc_id"],
                "title": doc["title"],
                "blocks": doc["blocks"],
                "sentences": doc["sentences"],
                "reviewer": "Dr. E. Vance",
                "provenance": doc["provenance"],
            },
        )
        assert st_sv == 200
        saved = json.loads(raw_sv)
        assert saved["saved"] is True
        assert saved["created_db"] is False
        assert saved["updated_tokens"] == 8

        # Round-trip reload via aegean.db.from_sqlite
        reloaded = from_sqlite(db_path)
        t1 = reloaded.documents[0].tokens[1]
        assert t1.annotations["lemma"] == "ἀρχιστράτηγος"
        assert t1.annotations["lemma_source"] == "user"
        assert t1.annotations["lemma_verified"] == "true"
        assert t1.annotations["gloss"] == "commander"
        assert t1.annotations["scholar_note"] == "Technical Attic military title (Smyth §2070)."
        assert t1.annotations["reviewer"] == "Dr. E. Vance"
        assert t1.annotations["custom_folio"] == "f.12r"  # Unrelated key preserved!

        # Both lexical AND syntactic SQLite index triggers must have fired (marked stale)
        assert lexical_index_status(db_path)["state"] == "stale"
        assert syntactic_index_status(db_path)["state"] == "stale"

        # Save to brand-new SQLite DB path -> created_db=True
        fresh_db = tmp_path / "new-annotations.sqlite"
        st_new, _, raw_new = _http_post(
            f"{srv.url}api/annotations/save-sqlite",
            {
                "db_path": str(fresh_db),
                "doc_id": doc["doc_id"],
                "title": doc["title"],
                "blocks": doc["blocks"],
                "sentences": doc["sentences"],
                "reviewer": "Dr. E. Vance",
                "provenance": doc["provenance"],
            },
        )
        assert st_new == 200
        assert json.loads(raw_new)["created_db"] is True
        assert from_sqlite(fresh_db).documents[0].tokens[1].annotations["lemma"] == "ἀρχιστράτηγος"

        # Hostile path extension (.py) and non-PyAegean SQLite DB -> 400
        with pytest.raises(urllib.error.HTTPError) as bad_ext:
            _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(tmp_path / "evil.py"),
                    "doc_id": doc["doc_id"],
                    "title": doc["title"],
                    "blocks": doc["blocks"],
                    "sentences": doc["sentences"],
                },
            )
        assert bad_ext.value.code == 400

        other_db = tmp_path / "not-pyaegean.db"
        conn = sqlite3.connect(other_db)
        conn.execute("CREATE TABLE unrelated (x TEXT)")
        conn.commit()
        conn.close()
        with pytest.raises(urllib.error.HTTPError) as bad_schema:
            _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(other_db),
                    "doc_id": doc["doc_id"],
                    "title": doc["title"],
                    "blocks": doc["blocks"],
                    "sentences": doc["sentences"],
                },
            )
        assert bad_schema.value.code == 400

        # 3. Export verifiable Research Bundle (.zip)
        st_bun, hdrs_bun, zip_bytes = _http_post(
            f"{srv.url}api/annotations/export-bundle",
            {
                "title": doc["title"],
                "doc_id": doc["doc_id"],
                "blocks": doc["blocks"],
                "sentences": doc["sentences"],
                "provenance": doc["provenance"],
                "reviewer": "Dr. E. Vance",
            },
        )
        assert st_bun == 200
        assert "application/zip" in hdrs_bun.get("Content-Type", "")
        assert ".aegean-bundle.zip" in hdrs_bun.get("Content-Disposition", "")
        out_zip = tmp_path / "exported.aegean-bundle.zip"
        out_zip.write_bytes(zip_bytes)

        ver = verify_bundle(out_zip)
        assert ver.ok is True, ver.errors
        hydrated = hydrate_bundle(out_zip, allow_fetch=False)
        assert hydrated.corpus is not None
        assert hydrated.corpus.documents[0].tokens[1].annotations["lemma"] == "ἀρχιστράτηγος"
        assert (
            hydrated.corpus.documents[0].tokens[1].annotations["scholar_note"]
            == "Technical Attic military title (Smyth §2070)."
        )


def test_extended_exports_discourse_and_syntactic_search(tmp_path: Path) -> None:
    """Exercise all extended export formats, exploratory discourse tracking, and syntactic search."""
    db_path = tmp_path / "exports.db"
    to_sqlite(_build_preparsed_greek_corpus(calibrated=True), db_path)

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        _, _, raw_open = _http_get(
            f"{srv.url}api/open?target={urllib.parse.quote(str(db_path))}&offline=1"
        )
        doc = json.loads(raw_open)
        base_export_body = {
            "title": doc["title"],
            "subtitle": doc["subtitle"],
            "blocks": doc["blocks"],
            "sentences": doc["sentences"],
            "provenance": doc["provenance"],
            "translation": doc["translation"],
            "sentence_index": 0,
            "theme": "light",
        }

        # Text scholarly formats
        for fmt, suffix, needle in (
            ("latex", ".tex", r"\documentclass"),
            ("commentary_tex", ".tex", r"\documentclass"),
            ("markdown", ".md", "στρατηγοῦ"),
            ("commentary_md", ".md", "Genitive Absolute"),
            ("bibtex", ".bib", "@"),
            ("html", ".html", "<!DOCTYPE html>"),
        ):
            st, hdrs, payload = _http_post(
                f"{srv.url}api/export",
                {**base_export_body, "format": fmt},
            )
            assert st == 200, fmt
            assert suffix in hdrs.get("Content-Disposition", ""), fmt
            text = payload.decode("utf-8")
            assert needle in text, fmt

        # SVG formats -> strict XML validation
        for fmt in ("svg", "clause_svg"):
            st, hdrs, payload = _http_post(
                f"{srv.url}api/export",
                {**base_export_body, "format": fmt},
            )
            assert st == 200, fmt
            assert "image/svg+xml" in hdrs.get("Content-Type", ""), fmt
            root = ET.fromstring(payload.decode("utf-8"))
            assert root.tag.endswith("svg")

        # Binary OOXML .docx formats
        for fmt in ("docx", "commentary_docx"):
            st, hdrs, payload = _http_post(
                f"{srv.url}api/export",
                {**base_export_body, "format": fmt},
            )
            assert st == 200, fmt
            assert "wordprocessingml.document" in hdrs.get("Content-Type", ""), fmt
            assert ".docx" in hdrs.get("Content-Disposition", ""), fmt
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                assert "word/document.xml" in zf.namelist()
                xml_bytes = zf.read("word/document.xml")
                ET.fromstring(xml_bytes)
                assert "στρατηγοῦ" in xml_bytes.decode("utf-8")

        # Unsupported format -> 400
        with pytest.raises(urllib.error.HTTPError) as bad_fmt:
            _http_post(f"{srv.url}api/export", {**base_export_body, "format": "unsupported_xyz"})
        assert bad_fmt.value.code == 400

        # Exploratory Discourse & Pro-Drop Tracking (POST /api/discourse)
        st_d, _, raw_d = _http_post(
            f"{srv.url}api/discourse",
            {"sentences": doc["sentences"], "blocks": doc["blocks"]},
        )
        assert st_d == 200
        disc = json.loads(raw_d)
        assert disc["exploratory"] is True
        assert disc["sentence_count"] == 2
        assert any(
            p["verb_form"] == "εἶπεν" and p["antecedent"] is not None
            for p in disc["pro_drop_subjects"]
        )
        assert any(
            a["pronoun_form"] == "αὐτῷ." and a["antecedent"] is not None
            for a in disc["anaphora_links"]
        )

        # Named syntactic patterns (GET /api/search/syntax-patterns)
        st_p, _, raw_p = _http_get(f"{srv.url}api/search/syntax-patterns")
        assert st_p == 200
        pats = json.loads(raw_p)
        pat_names = {p["name"] for p in pats["patterns"]}
        assert {"genitive_absolute", "articular_infinitive", "accusative_infinitive"} <= pat_names

        # Active-document syntactic search (POST /api/search/syntax)
        st_s1, _, raw_s1 = _http_post(
            f"{srv.url}api/search/syntax",
            {
                "q": "@genitive_absolute",
                "sentences": doc["sentences"],
                "blocks": doc["blocks"],
                "limit": 10,
            },
        )
        assert st_s1 == 200
        s1_res = json.loads(raw_s1)
        assert s1_res["count"] >= 1
        assert s1_res["hits"][0]["sentence_index"] == 0
        assert len(s1_res["hits"][0]["matched_token_ids"]) >= 2

        # File-backed syntactic search (GET /api/search/syntax?q=...&target=<db_path>)
        st_s2, _, raw_s2 = _http_get(
            f"{srv.url}api/search/syntax?q={urllib.parse.quote('@genitive_absolute')}"
            f"&target={urllib.parse.quote(str(db_path))}&limit=10"
        )
        assert st_s2 == 200
        s2_res = json.loads(raw_s2)
        assert s2_res["count"] >= 1
        assert s2_res["hits"][0]["doc_index"] == 0

        # Invalid syntax query -> 400
        with pytest.raises(urllib.error.HTTPError) as bad_syn:
            _http_post(
                f"{srv.url}api/search/syntax",
                {"q": "@nonexistent_pattern_xyz", "sentences": doc["sentences"]},
            )
        assert bad_syn.value.code == 400


def test_csrf_rejection_on_all_new_post_routes() -> None:
    """Every new POST endpoint rejects cross-origin Origin and cross-site Sec-Fetch-Site with HTTP 403."""
    routes_and_bodies: list[tuple[str, dict[str, Any]]] = [
        ("api/word", {"surface": "λόγος"}),
        ("api/diagram", {"sentence_tokens": [{"index": 1, "text": "λόγος"}]}),
        ("api/discourse", {"sentences": []}),
        ("api/annotations/edit", {"token": {"text": "λόγος"}, "edits": {"gloss": "word"}}),
        (
            "api/annotations/save-sqlite",
            {"db_path": "/tmp/nope.db", "doc_id": "d1", "title": "t", "blocks": [], "sentences": []},
        ),
        (
            "api/annotations/export-bundle",
            {"doc_id": "d1", "title": "t", "blocks": [], "sentences": []},
        ),
        ("api/search/syntax", {"q": "upos=NOUN", "sentences": []}),
        ("api/export", {"format": "markdown", "title": "t", "blocks": [], "sentences": []}),
    ]

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        for route, body in routes_and_bodies:
            with pytest.raises(urllib.error.HTTPError) as exc_origin:
                _http_post(f"{srv.url}{route}", body, origin="https://evil.example")
            assert exc_origin.value.code == 403, f"Origin CSRF failed on {route}"

            with pytest.raises(urllib.error.HTTPError) as exc_sec:
                _http_post(f"{srv.url}{route}", body, sec_fetch_site="cross-site")
            assert exc_sec.value.code == 403, f"Sec-Fetch-Site CSRF failed on {route}"


def test_save_sqlite_rejects_symlinks_and_leaves_zero_lock_on_rejected_files(
    tmp_path: Path,
) -> None:
    """Symlinked .db targets/parents and foreign/non-SQLite files fail with 400 and leave zero .lock files."""
    sample_blocks = [
        {
            "ref": "1.1",
            "line_no": 1,
            "tokens": [{"id": 0, "text": "λόγος", "lemma": "λόγος", "upos": "NOUN"}],
        }
    ]

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        # 1. Foreign SQLite DB (missing PyAegean tables) -> HTTP 400 and ZERO .lock file created
        foreign_db = tmp_path / "foreign.db"
        conn = sqlite3.connect(foreign_db)
        conn.execute("CREATE TABLE other_app (x TEXT)")
        conn.commit()
        conn.close()
        with pytest.raises(urllib.error.HTTPError) as exc_foreign:
            _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(foreign_db),
                    "doc_id": "d1",
                    "title": "t",
                    "blocks": sample_blocks,
                    "sentences": [],
                },
            )
        assert exc_foreign.value.code == 400
        assert not (tmp_path / "foreign.db.lock").exists()

        # 2. Non-SQLite file with .db extension -> HTTP 400 and ZERO .lock file created
        fake_db = tmp_path / "plain-text.db"
        fake_db.write_text("definitely not sqlite", encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as exc_fake:
            _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(fake_db),
                    "doc_id": "d1",
                    "title": "t",
                    "blocks": sample_blocks,
                    "sentences": [],
                },
            )
        assert exc_fake.value.code == 400
        assert not (tmp_path / "plain-text.db.lock").exists()

        # 3. Symlink .db -> arbitrary.py (target absent) and symlinked parent dir
        target_py = tmp_path / "arbitrary.py"
        link_db = tmp_path / "sneaky.db"
        real_dir = tmp_path / "real_dir"
        real_dir.mkdir()
        sym_dir = tmp_path / "sym_dir"
        try:
            link_db.symlink_to(target_py)
            sym_dir.symlink_to(real_dir)
        except OSError:
            pytest.skip("symlinks unavailable in this environment")

        with pytest.raises(urllib.error.HTTPError) as exc_sym:
            _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(link_db),
                    "doc_id": "d1",
                    "title": "t",
                    "blocks": sample_blocks,
                    "sentences": [],
                },
            )
        assert exc_sym.value.code == 400
        assert not target_py.exists()
        assert not (tmp_path / "arbitrary.py.lock").exists()
        assert not (tmp_path / "sneaky.db.lock").exists()

        with pytest.raises(urllib.error.HTTPError) as exc_parent_sym:
            _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(sym_dir / "nested.db"),
                    "doc_id": "d1",
                    "title": "t",
                    "blocks": sample_blocks,
                    "sentences": [],
                },
            )
        assert exc_parent_sym.value.code == 400
        assert not (real_dir / "nested.db").exists()
        assert not (real_dir / "nested.db.lock").exists()


def test_app_js_safe_href_blocks_javascript_uris_and_guards_all_links() -> None:
    """`js/core.js` defines `safeHref`, guards provenance/external links, and rejects non-http(s) URIs."""
    static_dir = Path(__file__).resolve().parents[1] / "src" / "aegean" / "browser" / "static"
    core_source = (static_dir / "js" / "core.js").read_text(encoding="utf-8")
    all_source = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted([static_dir / "app.js", *(static_dir / "js").glob("*.js")])
    )

    # Verify static usage: safeHref guards prov.url and lk.url, and no raw `href="${esc(prov.url)}` remains.
    assert "function safeHref(" in core_source
    assert "safeHref(prov.url)" in all_source
    assert "safeHref(lk && lk.url)" in all_source
    assert 'href="${esc(prov.url)}"' not in all_source
    assert 'href="${esc(lk.url)}"' not in all_source

    # Extract safeHref implementation and execute it directly in Node when available.
    match = re.search(r"function safeHref\(raw\)\s*\{.*?\n\}", core_source, flags=re.DOTALL)
    assert match is not None
    node_bin = shutil.which("node")
    if node_bin is not None:
        script = (
            match.group(0)
            + """
const assert = (cond, msg) => { if (!cond) { console.error(msg); process.exit(1); } };
assert(safeHref("javascript:alert(1)") === "", "must reject javascript:");
assert(safeHref("  JaVaScRiPt:alert(1)") === "", "must reject mixed-case javascript:");
assert(safeHref("java\\tscript:alert(1)") === "", "must reject control chars in scheme");
assert(safeHref("data:text/html,<script>alert(1)</script>") === "", "must reject data:");
assert(safeHref("vbscript:msgbox(1)") === "", "must reject vbscript:");
assert(safeHref("//evil.example/foo") === "", "must reject protocol-relative");
assert(safeHref("https://example.org\\nX: 1") === "", "must reject newlines");
assert(safeHref("https://example.org") === "https://example.org", "must allow https");
assert(safeHref("  http://example.org/path?a=1 ") === "http://example.org/path?a=1", "must trim http");
"""
        )
        res = subprocess.run(
            [node_bin, "-e", script],
            check=False,
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr


def test_save_sqlite_legacy_db_without_token_order_updates_in_exact_rowid_order(
    tmp_path: Path,
) -> None:
    """Legacy SQLite DBs without `token_order` (per-line `position` 0,1 / 0,1) update all 4 tokens without scrambling."""
    legacy_db = tmp_path / "legacy-no-order.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE documents (
            doc_order INTEGER, id TEXT PRIMARY KEY, script_id TEXT, glyphs TEXT, transcription TEXT,
            translations TEXT, site TEXT, support TEXT, scribe TEXT, findspot TEXT, period TEXT,
            name TEXT, images TEXT, notes TEXT, lines TEXT
        );
        CREATE TABLE tokens (
            doc_id TEXT, position INTEGER, line_no INTEGER, text TEXT, kind TEXT,
            glyphs TEXT, status TEXT, signs TEXT, alt TEXT, annotations TEXT
        );
        """
    )
    conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '1')")
    conn.execute(
        "INSERT INTO meta(key, value) VALUES ('provenance', ?)",
        (json.dumps({"source": "Legacy Test", "license": "CC0", "citation": "", "url": "", "notes": []}),),
    )
    conn.execute(
        "INSERT INTO documents(doc_order, id, script_id, glyphs, transcription, translations, "
        "site, support, scribe, findspot, period, name, images, notes, lines) "
        "VALUES (0, 'leg-1', 'greek', '', 'α β γ δ', '[]', '', '', '', '', '', 'Legacy', '[]', '[]', '[[0,1],[2,3]]')"
    )
    legacy_rows = [
        ("leg-1", 0, 1, "α", "word", "", "certain", "[]", "[]", json.dumps({"lemma": "α", "strongs": "G0001"})),
        ("leg-1", 1, 1, "β", "word", "", "certain", "[]", "[]", json.dumps({"lemma": "β", "strongs": "G0002"})),
        ("leg-1", 0, 2, "γ", "word", "", "certain", "[]", "[]", json.dumps({"lemma": "γ", "strongs": "G0003"})),
        ("leg-1", 1, 2, "δ", "word", "", "certain", "[]", "[]", json.dumps({"lemma": "δ", "strongs": "G0004"})),
    ]
    conn.executemany(
        "INSERT INTO tokens(doc_id, position, line_no, text, kind, glyphs, status, signs, alt, annotations) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        legacy_rows,
    )
    conn.commit()
    conn.close()

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        # Pass 1: explicit sequential token_order 0..3
        blocks_with_order = [
            {
                "line_no": 1,
                "tokens": [
                    {"text": "α", "token_order": 0, "position": 0, "gloss": "first"},
                    {"text": "β", "token_order": 1, "position": 1, "gloss": "second"},
                ],
            },
            {
                "line_no": 2,
                "tokens": [
                    {"text": "γ", "token_order": 2, "position": 0, "gloss": "third"},
                    {"text": "δ", "token_order": 3, "position": 1, "gloss": "fourth"},
                ],
            },
        ]
        st1, _, raw1 = _http_post(
            f"{srv.url}api/annotations/save-sqlite",
            {
                "db_path": str(legacy_db),
                "doc_id": "leg-1",
                "title": "Legacy",
                "blocks": blocks_with_order,
                "sentences": [],
            },
        )
        assert st1 == 200
        assert json.loads(raw1)["updated_tokens"] == 4

        # Pass 2: missing token_order on incoming dicts -> matches sequentially by rowid
        blocks_no_order = [
            {
                "line_no": 1,
                "tokens": [
                    {"text": "α", "position": 0, "scholar_note": "n0"},
                    {"text": "β", "position": 1, "scholar_note": "n1"},
                ],
            },
            {
                "line_no": 2,
                "tokens": [
                    {"text": "γ", "position": 0, "scholar_note": "n2"},
                    {"text": "δ", "position": 1, "scholar_note": "n3"},
                ],
            },
        ]
        st2, _, raw2 = _http_post(
            f"{srv.url}api/annotations/save-sqlite",
            {
                "db_path": str(legacy_db),
                "doc_id": "leg-1",
                "title": "Legacy",
                "blocks": blocks_no_order,
                "sentences": [],
            },
        )
        assert st2 == 200
        assert json.loads(raw2)["updated_tokens"] == 4

    check = sqlite3.connect(legacy_db)
    try:
        rows = check.execute(
            "SELECT text, annotations FROM tokens WHERE doc_id = 'leg-1' ORDER BY rowid"
        ).fetchall()
    finally:
        check.close()

    assert len(rows) == 4
    expected = [
        ("α", "first", "n0", "G0001"),
        ("β", "second", "n1", "G0002"),
        ("γ", "third", "n2", "G0003"),
        ("δ", "fourth", "n3", "G0004"),
    ]
    for (row_text, ann_raw), (exp_text, exp_gloss, exp_note, exp_strongs) in zip(
        rows, expected, strict=True
    ):
        ann = json.loads(ann_raw)
        assert row_text == exp_text
        assert ann["gloss"] == exp_gloss
        assert ann["scholar_note"] == exp_note
        assert ann["strongs"] == exp_strongs


def test_save_sqlite_clears_emptied_editable_fields_and_preserves_untouched_keys(
    tmp_path: Path,
) -> None:
    """Explicitly clearing editable fields removes them from SQLite while keeping untouched metadata."""
    db_path = tmp_path / "clear-fields.db"
    tok = Token(
        text="στρατηγοῦ",
        kind=TokenKind.WORD,
        line_no=1,
        position=0,
        annotations={
            "lemma": "στρατηγός",
            "upos": "NOUN",
            "xpos": "n-s---mg-",
            "feats": "Case=Gen|Gender=Masc|Number=Sing",
            "deprel": "nsubj",
            "relation": "nsubj",
            "head": "0",
            "gloss": "general",
            "scholar_note": "Initial note",
            "reviewer_note": "Initial note",
            "strongs": "G4755",
            "morph": "N-GSM",
            "custom_folio": "f.12r",
        },
    )
    doc_obj = Document(
        id="clear-doc-1",
        script_id="greek",
        tokens=[tok],
        lines=[[0]],
        transcription="στρατηγοῦ",
        meta=DocumentMeta(name="Clear Test"),
    )
    to_sqlite(
        Corpus(
            documents=[doc_obj],
            provenance=Provenance(source="Test", license="CC0"),
            script_id="greek",
        ),
        db_path,
    )

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        _, _, raw_open = _http_get(
            f"{srv.url}api/open?target={urllib.parse.quote(str(db_path))}&offline=1"
        )
        doc = json.loads(raw_open)
        target_tok = doc["blocks"][0]["tokens"][0]

        # Clear scholar_note, gloss, and relation via inline edit -> save-sqlite
        st_ed, _, raw_ed = _http_post(
            f"{srv.url}api/annotations/edit",
            {
                "token": target_tok,
                "edits": {"scholar_note": "", "gloss": "", "relation": ""},
                "reviewer": "Dr. E. Vance",
                "sentence_tokens": doc["sentences"][0]["tokens"],
            },
        )
        assert st_ed == 200
        ed = json.loads(raw_ed)
        doc["blocks"][0]["tokens"][0] = ed["token"]
        doc["sentences"][0]["tokens"] = ed["sentence_tokens"]

        st_sv, _, _ = _http_post(
            f"{srv.url}api/annotations/save-sqlite",
            {
                "db_path": str(db_path),
                "doc_id": "clear-doc-1",
                "title": "Clear Test",
                "blocks": doc["blocks"],
                "sentences": doc["sentences"],
                "reviewer": "Dr. E. Vance",
            },
        )
        assert st_sv == 200

        reloaded = from_sqlite(db_path).documents[0].tokens[0].annotations
        assert "scholar_note" not in reloaded
        assert "reviewer_note" not in reloaded
        assert "gloss" not in reloaded
        assert "deprel" not in reloaded
        assert "relation" not in reloaded
        assert reloaded["strongs"] == "G4755"
        assert reloaded["morph"] == "N-GSM"
        assert reloaded["custom_folio"] == "f.12r"
        assert reloaded["feats"] == "Case=Gen|Gender=Masc|Number=Sing"
        assert reloaded["xpos"] == "n-s---mg-"

        # Also clear feats="" and xpos=None directly while omitting strongs/morph/custom keys
        st_sv2, _, _ = _http_post(
            f"{srv.url}api/annotations/save-sqlite",
            {
                "db_path": str(db_path),
                "doc_id": "clear-doc-1",
                "title": "Clear Test",
                "blocks": [
                    {
                        "line_no": 1,
                        "tokens": [
                            {
                                "text": "στρατηγοῦ",
                                "token_order": 0,
                                "feats": "",
                                "xpos": None,
                            }
                        ],
                    }
                ],
                "sentences": [],
            },
        )
        assert st_sv2 == 200

        reloaded2 = from_sqlite(db_path).documents[0].tokens[0].annotations
        assert "feats" not in reloaded2
        assert "xpos" not in reloaded2
        assert reloaded2["lemma"] == "στρατηγός"
        assert reloaded2["upos"] == "NOUN"
        assert reloaded2["strongs"] == "G4755"
        assert reloaded2["morph"] == "N-GSM"
        assert reloaded2["custom_folio"] == "f.12r"


def test_server_distinguishes_os_permission_error_from_offline_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OS PermissionError (with errno) returns type='PermissionError'; offline guard returns type='OfflineError'."""
    sample_blocks = [
        {
            "ref": "1.1",
            "line_no": 1,
            "tokens": [{"id": 0, "text": "λόγος", "lemma": "λόγος", "upos": "NOUN"}],
        }
    ]

    with create_server("John 1:1-2", port=0, offline=True, open_browser=False) as srv:
        # 1. Explicit offline guard (PermissionError without errno) -> type == "OfflineError"
        with pytest.raises(urllib.error.HTTPError) as exc_off:
            _http_post(f"{srv.url}api/library/fetch", {"dataset": "lxx"})
        assert exc_off.value.code == 403
        off_payload = json.loads(exc_off.value.read().decode("utf-8"))
        assert off_payload["type"] == "OfflineError"

        # 2. Real OS PermissionError saving into a read-only directory -> type == "PermissionError"
        can_enforce_chmod = os.name == "posix" and getattr(os, "geteuid", lambda: 0)() != 0
        ro_dir = tmp_path / "readonly_dir"
        ro_dir.mkdir()
        if can_enforce_chmod:
            ro_dir.chmod(0o555)
            try:
                with pytest.raises(urllib.error.HTTPError) as exc_perm:
                    _http_post(
                        f"{srv.url}api/annotations/save-sqlite",
                        {
                            "db_path": str(ro_dir / "blocked.db"),
                            "doc_id": "d1",
                            "title": "Blocked",
                            "blocks": sample_blocks,
                            "sentences": [],
                        },
                    )
                assert exc_perm.value.code == 403
                perm_payload = json.loads(exc_perm.value.read().decode("utf-8"))
                assert perm_payload["type"] == "PermissionError"
            finally:
                ro_dir.chmod(0o755)
        else:
            from aegean.browser import _service

            def _raise_eacces(*_a: Any, **_kw: Any) -> Any:
                raise PermissionError(errno.EACCES, "Permission denied", str(ro_dir / "blocked.db"))

            monkeypatch.setattr(_service, "save_annotations_to_sqlite", _raise_eacces)
            with pytest.raises(urllib.error.HTTPError) as exc_perm:
                _http_post(
                    f"{srv.url}api/annotations/save-sqlite",
                    {
                        "db_path": str(ro_dir / "blocked.db"),
                        "doc_id": "d1",
                        "title": "Blocked",
                        "blocks": sample_blocks,
                        "sentences": [],
                    },
                )
            assert exc_perm.value.code == 403
            perm_payload = json.loads(exc_perm.value.read().decode("utf-8"))
            assert perm_payload["type"] == "PermissionError"

        # 3. Also verify do_GET classifies OS PermissionError (with errno) as PermissionError
        #    and offline PermissionError (without errno) as OfflineError.
        from aegean.browser import _service

        def _raise_get_eacces(*_a: Any, **_kw: Any) -> Any:
            raise PermissionError(errno.EACCES, "Permission denied", "/restricted.db")

        monkeypatch.setattr(_service, "document_payload", _raise_get_eacces)
        with pytest.raises(urllib.error.HTTPError) as exc_get_perm:
            _http_get(f"{srv.url}api/open?target=restricted.db&offline=1")
        assert exc_get_perm.value.code == 403
        assert json.loads(exc_get_perm.value.read().decode("utf-8"))["type"] == "PermissionError"

        def _raise_get_offline(*_a: Any, **_kw: Any) -> Any:
            raise PermissionError("remote download disabled in offline mode")

        monkeypatch.setattr(_service, "document_payload", _raise_get_offline)
        with pytest.raises(urllib.error.HTTPError) as exc_get_off:
            _http_get(f"{srv.url}api/open?target=remote-only&offline=1")
        assert exc_get_off.value.code == 403
        assert json.loads(exc_get_off.value.read().decode("utf-8"))["type"] == "OfflineError"

