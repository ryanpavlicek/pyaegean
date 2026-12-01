"""End-to-end multi-step journey tests for the Ancient Greek philology & syntax depth stack.

Verifies cross-surface round-trips completely offline (zero network calls):
1. Multi-document parsed SQLite corpus -> syntactic index -> structural search
   (indexed vs unindexed parity) -> cross-register verb valency comparison ->
   live loopback ``aegean browse`` scholarly workspace (string-head parsing,
   construction recognition, calibrated uncertainty flagging, dependency/clause
   SVG diagrams, LSJ valency sense narrowing, exploratory pro-drop & reflexive
   discourse tracking, inline editorial correction + reviewer history, transactional
   SQLite save + trigger invalidation, verifiable research bundle export/re-read,
   and scholarly exports in LaTeX, Markdown, DOCX, Commentary Markdown, BibTeX) ->
   Typer CLI round-trip over the same saved SQLite database.
2. Multi-configuration translation fidelity evaluation through
   ``aegean.translate.translate(...)`` with a deterministic stub ``LLMClient``
   verifying exact corrections, regressions, net gain, per-dimension deltas,
   deterministic SHA-256 receipt, and plain-text report rendering.
"""

from __future__ import annotations

import gzip
import io
import json
import urllib.parse
import urllib.request
import warnings
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pytest

from aegean.ai.client import LLMClient, LLMResponse
from aegean.browser import create_server
from aegean.bundle import hydrate_bundle, verify_bundle
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind
from aegean.core.provenance import Provenance
from aegean.db import from_sqlite, to_sqlite
from aegean.greek import lexicon, lexicons
from aegean.greek.lexicon import LSJEntry, LSJLexicon, Sense, _entry_to_dict
from aegean.greek.syntactic_search import (
    build_syntactic_index,
    compare_valency,
    search_syntax,
    syntactic_index_status,
)
from aegean.translate.eval import (
    DEFAULT_FIDELITY_CASES,
    ConfigDelta,
    FidelityComparisonReport,
    TranslationConfigSpec,
    evaluate_translation_fidelity,
    render_fidelity_report,
)


def _http_get(url: str) -> tuple[int, str, bytes]:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return (resp.status, resp.headers.get("Content-Type", ""), resp.read())


def _http_post(url: str, body: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return (resp.status, dict(resp.headers.items()), resp.read())


def _stdout(res: Any) -> str:
    try:
        return str(res.stdout)
    except (ValueError, AttributeError):
        return str(res.output)


def _parsed_tok(
    text: str,
    *,
    pos: int,
    line_no: int,
    sent_id: str,
    lemma: str,
    upos: str,
    xpos: str,
    feats: str,
    head: str,
    deprel: str,
    gloss: str,
    conf_pos: str = "0.97",
    conf_lemma: str = "0.97",
    conf_morph: str = "0.97",
    conf_head: str = "0.97",
    conf_deprel: str = "0.97",
    extra: dict[str, str] | None = None,
) -> Token:
    """Create a parsed Greek Token with string-encoded UD fields and calibrated confidences."""
    ann: dict[str, str] = {
        "lemma": lemma,
        "upos": upos,
        "xpos": xpos,
        "feats": feats,
        "head": head,
        "deprel": deprel,
        "gloss": gloss,
        "dependency_sentence_id": sent_id,
        "confidence_pos": conf_pos,
        "confidence_lemma": conf_lemma,
        "confidence_morph": conf_morph,
        "confidence_head": conf_head,
        "confidence_deprel": conf_deprel,
    }
    if extra:
        ann.update(extra)
    kind = TokenKind.PUNCT if upos == "PUNCT" else TokenKind.WORD
    return Token(text=text, kind=kind, line_no=line_no, position=pos, annotations=ann)


def _build_journey_corpora() -> tuple[Corpus, Corpus, Corpus]:
    """Construct a philologically realistic 2-document Classical + Koine parsed Greek corpus.

    Document 1 (Classical Attic):
      - Sentence 1 (``cl.s1``):
        ``τοῦ στρατηγοῦ ἀπελθόντος, ὁ βασιλεὺς ἐβουλεύσατο διὰ τὸ ἀκούειν τῆς φωνῆς.``
        Contains a Genitive Absolute (Smyth §2070: ``στρατηγοῦ ἀπελθόντος``),
        a causal Articular Infinitive (Smyth §2025: ``διὰ τὸ ἀκούειν``),
        ``ἀκούω`` taking a Genitive object (``τῆς φωνῆς``), and one deliberately
        low-confidence token (``ἀπελθόντος,`` with ``confidence_head="0.62"``;
        all other tokens are ``"0.97"``). ``στρατηγοῦ`` intentionally begins with
        the mis-lemmatized verb lemma ``στρατηγέω`` so inline scholarly editing
        performs a genuine correction to ``στρατηγός``.
      - Sentence 2 (``cl.s2``):
        ``ἤκουσεν δὲ τοῦ ἑαυτοῦ ἀγγέλου.``
        Contains a 3sg pro-drop finite verb (``ἤκουσεν``, resolving to ``βασιλεύς``),
        a reflexive pronoun (``ἑαυτοῦ``, binding to the resolved pro-drop subject
        ``βασιλεύς``), and finite ``ἀκούω`` taking a Genitive object (``ἀγγέλου``).

    Document 2 (Koine):
      - Sentence 1 (``ko.s1``):
        ``ὁ μαθητὴς ἤκουσεν τὸν λόγον.`` (``ἀκούω`` -> ``Act: obj[Acc]``)
      - Sentence 2 (``ko.s2``):
        ``καὶ ἤκουσεν ὅτι ὁ διδάσκαλος ἦλθεν.`` (``ἀκούω`` -> ``Act: ccomp[ὅτι]``)
    """
    cl_s1 = [
        _parsed_tok(
            "τοῦ",
            pos=0,
            line_no=1,
            sent_id="cl.s1",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---mg-",
            feats="Case=Gen|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="2",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "στρατηγοῦ",
            pos=1,
            line_no=1,
            sent_id="cl.s1",
            lemma="στρατηγέω",  # Deliberate pre-review error corrected to στρατηγός in Step 2
            upos="NOUN",
            xpos="n-s---mg-",
            feats="Case=Gen|Gender=Masc|Number=Sing",
            head="3",
            deprel="nsubj",
            gloss="military leader",
            extra={"custom_folio": "fol. 14v"},
        ),
        _parsed_tok(
            "ἀπελθόντος,",
            pos=2,
            line_no=1,
            sent_id="cl.s1",
            lemma="ἀπέρχομαι",
            upos="VERB",
            xpos="v-sapamg-",
            feats="Aspect=Perf|Case=Gen|Gender=Masc|Number=Sing|Tense=Past|VerbForm=Part|Voice=Act",
            head="6",
            deprel="advcl",
            gloss="having departed",
            conf_head="0.62",  # Sole low-confidence token (< 0.85 threshold)
        ),
        _parsed_tok(
            "ὁ",
            pos=3,
            line_no=1,
            sent_id="cl.s1",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---mn-",
            feats="Case=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="5",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "βασιλεὺς",
            pos=4,
            line_no=1,
            sent_id="cl.s1",
            lemma="βασιλεύς",
            upos="NOUN",
            xpos="n-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
            head="6",
            deprel="nsubj",
            gloss="king",
        ),
        _parsed_tok(
            "ἐβουλεύσατο",
            pos=5,
            line_no=1,
            sent_id="cl.s1",
            lemma="βουλεύω",
            upos="VERB",
            xpos="v3saim---",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid",
            head="0",
            deprel="root",
            gloss="deliberated",
        ),
        _parsed_tok(
            "διὰ",
            pos=6,
            line_no=1,
            sent_id="cl.s1",
            lemma="διά",
            upos="ADP",
            xpos="r--------",
            feats="",
            head="9",
            deprel="case",
            gloss="because of",
        ),
        _parsed_tok(
            "τὸ",
            pos=7,
            line_no=1,
            sent_id="cl.s1",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---na-",
            feats="Case=Acc|Definite=Def|Gender=Neut|Number=Sing|PronType=Art",
            head="9",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "ἀκούειν",
            pos=8,
            line_no=1,
            sent_id="cl.s1",
            lemma="ἀκούω",
            upos="VERB",
            xpos="v--pna---",
            feats="Aspect=Imp|Tense=Pres|VerbForm=Inf|Voice=Act",
            head="6",
            deprel="advcl",
            gloss="hearing",
        ),
        _parsed_tok(
            "τῆς",
            pos=9,
            line_no=1,
            sent_id="cl.s1",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---fg-",
            feats="Case=Gen|Definite=Def|Gender=Fem|Number=Sing|PronType=Art",
            head="11",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "φωνῆς.",
            pos=10,
            line_no=1,
            sent_id="cl.s1",
            lemma="φωνή",
            upos="NOUN",
            xpos="n-s---fg-",
            feats="Case=Gen|Gender=Fem|Number=Sing",
            head="9",
            deprel="obj",
            gloss="voice",
        ),
    ]

    cl_s2 = [
        _parsed_tok(
            "ἤκουσεν",
            pos=11,
            line_no=2,
            sent_id="cl.s2",
            lemma="ἀκούω",
            upos="VERB",
            xpos="v3saia---",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            head="0",
            deprel="root",
            gloss="heard",
        ),
        _parsed_tok(
            "δὲ",
            pos=12,
            line_no=2,
            sent_id="cl.s2",
            lemma="δέ",
            upos="ADV",
            xpos="d--------",
            feats="",
            head="1",
            deprel="advmod",
            gloss="and",
        ),
        _parsed_tok(
            "τοῦ",
            pos=13,
            line_no=2,
            sent_id="cl.s2",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---mg-",
            feats="Case=Gen|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="5",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "ἑαυτοῦ",
            pos=14,
            line_no=2,
            sent_id="cl.s2",
            lemma="ἑαυτοῦ",
            upos="PRON",
            xpos="p-s---mg-",
            feats="Case=Gen|Gender=Masc|Number=Sing|Person=3|PronType=Prs|Reflex=Yes",
            head="5",
            deprel="nmod",
            gloss="of himself",
        ),
        _parsed_tok(
            "ἀγγέλου.",
            pos=15,
            line_no=2,
            sent_id="cl.s2",
            lemma="ἄγγελος",
            upos="NOUN",
            xpos="n-s---mg-",
            feats="Case=Gen|Gender=Masc|Number=Sing",
            head="1",
            deprel="obj",
            gloss="messenger",
        ),
    ]

    ko_s1 = [
        _parsed_tok(
            "ὁ",
            pos=0,
            line_no=1,
            sent_id="ko.s1",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---mn-",
            feats="Case=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="2",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "μαθητὴς",
            pos=1,
            line_no=1,
            sent_id="ko.s1",
            lemma="μαθητής",
            upos="NOUN",
            xpos="n-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
            head="3",
            deprel="nsubj",
            gloss="disciple",
        ),
        _parsed_tok(
            "ἤκουσεν",
            pos=2,
            line_no=1,
            sent_id="ko.s1",
            lemma="ἀκούω",
            upos="VERB",
            xpos="v3saia---",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            head="0",
            deprel="root",
            gloss="heard",
        ),
        _parsed_tok(
            "τὸν",
            pos=3,
            line_no=1,
            sent_id="ko.s1",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---ma-",
            feats="Case=Acc|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="5",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "λόγον.",
            pos=4,
            line_no=1,
            sent_id="ko.s1",
            lemma="λόγος",
            upos="NOUN",
            xpos="n-s---ma-",
            feats="Case=Acc|Gender=Masc|Number=Sing",
            head="3",
            deprel="obj",
            gloss="word",
        ),
    ]

    ko_s2 = [
        _parsed_tok(
            "καὶ",
            pos=5,
            line_no=2,
            sent_id="ko.s2",
            lemma="καί",
            upos="CCONJ",
            xpos="c--------",
            feats="",
            head="2",
            deprel="cc",
            gloss="and",
        ),
        _parsed_tok(
            "ἤκουσεν",
            pos=6,
            line_no=2,
            sent_id="ko.s2",
            lemma="ἀκούω",
            upos="VERB",
            xpos="v3saia---",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            head="0",
            deprel="root",
            gloss="heard",
        ),
        _parsed_tok(
            "ὅτι",
            pos=7,
            line_no=2,
            sent_id="ko.s2",
            lemma="ὅτι",
            upos="SCONJ",
            xpos="c--------",
            feats="",
            head="6",
            deprel="mark",
            gloss="that",
        ),
        _parsed_tok(
            "ὁ",
            pos=8,
            line_no=2,
            sent_id="ko.s2",
            lemma="ὁ",
            upos="DET",
            xpos="l-s---mn-",
            feats="Case=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Art",
            head="5",
            deprel="det",
            gloss="the",
        ),
        _parsed_tok(
            "διδάσκαλος",
            pos=9,
            line_no=2,
            sent_id="ko.s2",
            lemma="διδάσκαλος",
            upos="NOUN",
            xpos="n-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
            head="6",
            deprel="nsubj",
            gloss="teacher",
        ),
        _parsed_tok(
            "ἦλθεν.",
            pos=10,
            line_no=2,
            sent_id="ko.s2",
            lemma="ἔρχομαι",
            upos="VERB",
            xpos="v3saia---",
            feats="Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            head="2",
            deprel="ccomp",
            gloss="came",
        ),
    ]

    cl_tokens = cl_s1 + cl_s2
    ko_tokens = ko_s1 + ko_s2

    doc1 = Document(
        id="classical-attic-1",
        script_id="greek",
        tokens=cl_tokens,
        lines=[list(range(len(cl_s1))), list(range(len(cl_s1), len(cl_tokens)))],
        transcription=" ".join(t.text for t in cl_tokens),
        translations=[
            "When the general had departed, the king deliberated because he heard the voice. "
            "And he listened to his own messenger."
        ],
        meta=DocumentMeta(name="Attic Royal Deliberation", period="Classical", site="Athens"),
    )
    doc2 = Document(
        id="koine-gospel-1",
        script_id="greek",
        tokens=ko_tokens,
        lines=[list(range(len(ko_s1))), list(range(len(ko_s1), len(ko_tokens)))],
        transcription=" ".join(t.text for t in ko_tokens),
        translations=["The disciple heard the word. And he heard that the teacher had come."],
        meta=DocumentMeta(name="Koine Testimony Passage", period="Koine", site="Antioch"),
    )

    prov = Provenance(
        source="Greek Philology Depth Journey Fixture",
        license="CC BY-SA 4.0",
        citation="Test Editor, Attic & Koine Comparative Reader (2026).",
    )
    return (
        Corpus(documents=[doc1, doc2], provenance=prov, script_id="greek"),
        Corpus(documents=[doc1], provenance=prov, script_id="greek"),
        Corpus(documents=[doc2], provenance=prov, script_id="greek"),
    )


def _write_local_lsj_fixture(tmp_path: Path) -> LSJLexicon:
    """Create and load an offline temporary LSJ index with structured senses for ἀκούω."""
    entry = LSJEntry(
        headword="ἀκούω",
        raw_key="a)kou/w",
        lead="fut. ἀκούσομαι, aor. ἤκουσα",
        senses=(
            Sense(
                marker="I",
                level=1,
                text="hear, listen to a person or sound, c. gen.",
            ),
            Sense(
                marker="II",
                level=1,
                text="hear a word or report, learn of, c. acc.",
            ),
            Sense(
                marker="III",
                level=1,
                text="Pass., be heard, be spoken of, be called",
            ),
        ),
        short="hear, listen to",
    )
    gz_path = tmp_path / "local-lsj-index.json.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
        json.dump({"ἀκούω": _entry_to_dict(entry)}, fh, ensure_ascii=False)
    return LSJLexicon.load(gz_path)


def test_journey_parsed_sqlite_browser_edit_bundle_handout_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Full end-to-end journey: SQLite -> Index/Search/Valency -> Browser -> Edit/Save/Bundle/Exports -> CLI."""
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    # Isolate cache to an empty directory so zero network or ambient user-cache state is touched.
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path / "empty-cache"))

    corpus, doc1_corpus, doc2_corpus = _build_journey_corpora()
    db_path = tmp_path / "greek-depth-journey.db"

    # ── Step 1: SQLite + Syntactic Index + Structural Search + Valency ───────
    to_sqlite(corpus, db_path)

    status_before = syntactic_index_status(db_path)
    assert status_before["state"] == "absent"
    assert status_before["indexed_tokens"] is None

    built = build_syntactic_index(db_path)
    assert built["state"] == "current"
    assert built["indexed_tokens"] == 27
    assert syntactic_index_status(db_path)["state"] == "current"

    for pattern, expected_head_form, expected_roles in (
        ("@genitive_absolute", "ἀπελθόντος,", {"participle": "ἀπελθόντος,", "subject": "στρατηγοῦ"}),
        ("@articular_infinitive", "ἀκούειν", {"infinitive": "ἀκούειν", "article": "τὸ"}),
    ):
        hits_idx = search_syntax(db_path, pattern, use_index=True)
        hits_scan = search_syntax(db_path, pattern, use_index=False)
        assert [m.to_dict() for m in hits_idx] == [m.to_dict() for m in hits_scan]
        assert len(hits_idx) == 1
        hit = hits_idx[0]
        assert hit.doc_id == "classical-attic-1"
        assert hit.sentence_id == "cl.s1"
        by_idx = {int(t["index"]): str(t["form"]) for t in hit.tokens}
        assert by_idx[hit.head_index] == expected_head_form
        resolved_roles = {role: str(tok["form"]) for role, tok in hit.bindings.items()}
        assert resolved_roles == expected_roles

    valency_cmp = compare_valency("ἀκούω", {"classical": doc1_corpus, "koine": doc2_corpus})
    assert valency_cmp.lemma == "ἀκούω"
    assert valency_cmp.shared_frames == ()
    assert valency_cmp.profiles["classical"].total_occurrences == 2
    assert valency_cmp.profiles["koine"].total_occurrences == 2
    assert [f.signature for f in valency_cmp.profiles["classical"].frames] == ["Act: obj[Gen]"]
    assert {f.signature for f in valency_cmp.profiles["koine"].frames} == {
        "Act: obj[Acc]",
        "Act: ccomp[ὅτι]",
    }
    assert valency_cmp.frame_matrix["Act: obj[Gen]"] == {"classical": 1.0, "koine": 0.0}
    assert valency_cmp.frame_matrix["Act: obj[Acc]"] == {"classical": 0.0, "koine": 0.5}
    assert valency_cmp.frame_matrix["Act: ccomp[ὅτι]"] == {"classical": 0.0, "koine": 0.5}
    assert {row["signature"] for row in valency_cmp.divergent_frames} == {
        "Act: obj[Gen]",
        "Act: obj[Acc]",
        "Act: ccomp[ὅτι]",
    }

    # ── Step 2: Live Loopback `aegean browse` Workspace ──────────────────────
    lsj_fixture = _write_local_lsj_fixture(tmp_path)
    orig_lexicon_active = lexicon.active
    orig_lexicons_active = dict(lexicons._ACTIVE)
    scholar_note_text = "Attic military magistrate & gen. abs. (100% Classical, Smyth §2070)."

    try:
        monkeypatch.setattr(lexicon, "active", lambda: lsj_fixture)
        monkeypatch.setattr(lexicons, "_ACTIVE", {})

        with create_server(str(db_path), port=0, offline=True) as srv:
            # 2a. GET /api/open?target=<db_path>
            st_open, _, raw_open = _http_get(
                f"{srv.url}api/open?target={urllib.parse.quote(str(db_path))}&offline=1"
            )
            assert st_open == 200
            doc = json.loads(raw_open)
            assert doc["doc_id"] == "classical-attic-1"
            assert doc["total_documents"] == 2
            assert len(doc["sentences"]) == 2

            s0 = doc["sentences"][0]
            s1 = doc["sentences"][1]
            assert s0["has_dependencies"] is True
            assert s1["has_dependencies"] is True
            assert [t["head"] for t in s0["tokens"]] == [2, 3, 6, 5, 6, 0, 9, 9, 6, 11, 9]
            assert [t["head"] for t in s1["tokens"]] == [0, 1, 5, 5, 1]

            const_by_kind = {c["kind"]: c for c in s0["constructions"]}
            assert "genitive_absolute" in const_by_kind
            assert const_by_kind["genitive_absolute"]["smyth_ref"] == "Smyth §2070"
            assert "articular_infinitive" in const_by_kind
            assert const_by_kind["articular_infinitive"]["smyth_ref"] == "Smyth §2025"

            cal_summary = doc["calibration_summary"]
            assert cal_summary["calibrated"] is True
            assert cal_summary["calibrated_tokens"] == 16
            assert cal_summary["flagged_count"] == 1

            flat_toks = [t for blk in doc["blocks"] for t in blk["tokens"]]
            flagged_toks = [t for t in flat_toks if t["uncertainty_flagged"] is True]
            assert len(flagged_toks) == 1
            assert flagged_toks[0]["text"] == "ἀπελθόντος,"
            assert flagged_toks[0]["confidence_head"] == pytest.approx(0.62)
            assert flagged_toks[0]["calibrated_confidence_min"] == pytest.approx(0.62)
            assert all(
                t["uncertainty_flagged"] is False
                for t in flat_toks
                if t["text"] != "ἀπελθόντος,"
            )

            # 2b. POST /api/diagram -> strict XML parsing & construction badges
            st_diag, _, raw_diag = _http_post(
                f"{srv.url}api/diagram",
                {
                    "sentence_tokens": s0["tokens"],
                    "constructions": s0["constructions"],
                    "mode": "arcs",
                    "theme": "light",
                    "title": "Attic Royal Deliberation",
                    "highlight_uncertainty_below": 0.85,
                },
            )
            assert st_diag == 200
            diag = json.loads(raw_diag)
            dep_svg_root = ET.fromstring(diag["dependency_svg"])
            clause_svg_root = ET.fromstring(diag["clause_svg"])
            assert dep_svg_root.tag.endswith("svg")
            assert clause_svg_root.tag.endswith("svg")
            dep_text = "".join(dep_svg_root.itertext())
            clause_text = "".join(clause_svg_root.itertext())
            assert "Genitive Absolute" in dep_text
            assert "Articular Infinitive" in dep_text
            assert "Genitive Absolute" in clause_text
            assert "Smyth §2070" in clause_text
            assert "Articular Infinitive" in clause_text
            assert "Smyth §2025" in clause_text

            # 2c. POST /api/word for ἀκούω with sentence_tokens -> valency & LSJ narrowing
            st_word, _, raw_word = _http_post(
                f"{srv.url}api/word",
                {
                    "surface": "ἤκουσεν",
                    "lemma": "ἀκούω",
                    "upos": "VERB",
                    "sentence_tokens": s1["tokens"],
                    "token_index": 1,
                    "include_study": False,
                },
            )
            assert st_word == 200
            word_data = json.loads(raw_word)
            vc = word_data["valency_context"]
            assert vc is not None
            assert vc["voice"] == "Act"
            assert "gen" in vc["complement_cases"]
            narrowed = word_data["narrowed_lexicon_entries"]
            lsj_narrow = next(n for n in narrowed if n["lexicon"] == "lsj")
            assert lsj_narrow["headword"] == "ἀκούω"
            assert lsj_narrow["has_matches"] is True
            assert lsj_narrow["highlighted_indices"] == [0]
            by_marker = {s["marker"]: s for s in lsj_narrow["senses"]}
            assert by_marker["I"]["is_highlighted"] is True
            assert by_marker["II"]["is_highlighted"] is False
            assert by_marker["III"]["is_highlighted"] is False
            assert by_marker["I"]["score"] > by_marker["II"]["score"] > by_marker["III"]["score"]

            # 2d. POST /api/discourse -> exploratory pro-drop & reflexive resolution
            st_disc, _, raw_disc = _http_post(
                f"{srv.url}api/discourse",
                {"sentences": doc["sentences"], "blocks": doc["blocks"]},
            )
            assert st_disc == 200
            disc = json.loads(raw_disc)
            assert disc["exploratory"] is True
            assert disc["sentence_count"] == 2
            pro_hits = [p for p in disc["pro_drop_subjects"] if p["verb_form"] == "ἤκουσεν"]
            assert len(pro_hits) == 1
            assert pro_hits[0]["antecedent"] is not None
            assert pro_hits[0]["antecedent"]["lemma"] == "βασιλεύς"

            refl_hits = [
                a
                for a in disc["anaphora_links"]
                if a["kind"] == "reflexive" and a["pronoun_form"] == "ἑαυτοῦ"
            ]
            assert len(refl_hits) == 1
            assert refl_hits[0]["antecedent"] is not None
            assert refl_hits[0]["antecedent"]["lemma"] == "βασιλεύς"

            # 2e. POST /api/annotations/edit -> lemma, gloss, scholar_note, reviewer, review_history
            target_tok = doc["blocks"][0]["tokens"][1]
            assert target_tok["text"] == "στρατηγοῦ"
            assert target_tok["lemma"] == "στρατηγέω"

            st_ed, _, raw_ed = _http_post(
                f"{srv.url}api/annotations/edit",
                {
                    "token": target_tok,
                    "edits": {
                        "lemma": "στρατηγός",
                        "gloss": "general / commander",
                        "scholar_note": scholar_note_text,
                    },
                    "reviewer": "Prof. Example",
                    "sentence_tokens": s0["tokens"],
                },
            )
            assert st_ed == 200
            ed = json.loads(raw_ed)
            edited_tok = ed["token"]
            assert edited_tok["lemma"] == "στρατηγός"
            assert edited_tok["lemma_source"] == "user"
            assert edited_tok["lemma_verified"] is True
            assert edited_tok["gloss"] == "general / commander"
            assert edited_tok["scholar_note"] == scholar_note_text
            assert edited_tok["reviewer"] == "Prof. Example"
            assert edited_tok["reviewed_at"].endswith("Z")
            history_fields = {entry["field"] for entry in edited_tok["review_history"]}
            assert {"lemma", "gloss"} <= history_fields
            assert all(entry["reviewer"] == "Prof. Example" for entry in edited_tok["review_history"])

            # Apply edited token back into blocks and sentences (matching browser workspace state)
            doc["blocks"][0]["tokens"][1] = edited_tok
            doc["sentences"][0]["tokens"] = ed["sentence_tokens"]
            doc["sentences"][0]["constructions"] = ed["constructions"]

            # 2f. POST /api/annotations/save-sqlite -> reload verification & index invalidation
            st_sv, _, raw_sv = _http_post(
                f"{srv.url}api/annotations/save-sqlite",
                {
                    "db_path": str(db_path),
                    "doc_id": doc["doc_id"],
                    "title": doc["title"],
                    "blocks": doc["blocks"],
                    "sentences": doc["sentences"],
                    "reviewer": "Prof. Example",
                    "provenance": doc["provenance"],
                },
            )
            assert st_sv == 200
            saved = json.loads(raw_sv)
            assert saved["saved"] is True
            assert saved["created_db"] is False
            assert saved["updated_tokens"] == 16

            reloaded = from_sqlite(db_path)
            assert len(reloaded.documents) == 2
            reloaded_tok = reloaded.documents[0].tokens[1]
            assert reloaded_tok.text == "στρατηγοῦ"
            assert reloaded_tok.annotations["lemma"] == "στρατηγός"
            assert reloaded_tok.annotations["lemma_source"] == "user"
            assert reloaded_tok.annotations["lemma_verified"] == "true"
            assert reloaded_tok.annotations["gloss"] == "general / commander"
            assert reloaded_tok.annotations["scholar_note"] == scholar_note_text
            assert reloaded_tok.annotations["reviewer"] == "Prof. Example"
            assert reloaded_tok.annotations["custom_folio"] == "fol. 14v"
            reloaded_history = json.loads(reloaded_tok.annotations["review_history"])
            assert len(reloaded_history) >= 2
            assert any(
                h["field"] == "lemma"
                and h["prediction"] == "στρατηγέω"
                and h["value"] == "στρατηγός"
                and h["reviewer"] == "Prof. Example"
                for h in reloaded_history
            )

            # Trigger invalidation fired on UPDATE tokens -> stale, then rebuild -> current
            assert syntactic_index_status(db_path)["state"] == "stale"
            rebuilt = build_syntactic_index(db_path)
            assert rebuilt["state"] == "current"
            assert syntactic_index_status(db_path)["state"] == "current"

            # 2g. POST /api/annotations/export-bundle -> verify_bundle + hydrate_bundle
            st_bun, hdrs_bun, bun_bytes = _http_post(
                f"{srv.url}api/annotations/export-bundle",
                {
                    "title": doc["title"],
                    "doc_id": doc["doc_id"],
                    "blocks": doc["blocks"],
                    "sentences": doc["sentences"],
                    "provenance": doc["provenance"],
                    "reviewer": "Prof. Example",
                },
            )
            assert st_bun == 200
            assert "application/zip" in hdrs_bun.get("Content-Type", "")
            bundle_zip = tmp_path / "bundle.zip"
            bundle_zip.write_bytes(bun_bytes)

            ver = verify_bundle(bundle_zip)
            assert ver.ok is True, ver.errors
            hydrated = hydrate_bundle(bundle_zip, allow_fetch=False)
            assert hydrated.corpus is not None
            hyd_tok = hydrated.corpus.documents[0].tokens[1]
            assert hyd_tok.annotations["lemma"] == "στρατηγός"
            assert hyd_tok.annotations["lemma_source"] == "user"
            assert hyd_tok.annotations["scholar_note"] == scholar_note_text
            assert hyd_tok.annotations["reviewer"] == "Prof. Example"

            # 2h. POST /api/export across latex, markdown, docx, commentary_md, bibtex
            export_base = {
                "title": doc["title"],
                "subtitle": doc["subtitle"],
                "blocks": doc["blocks"],
                "sentences": doc["sentences"],
                "provenance": doc["provenance"],
                "translation": doc["translation"],
                "sentence_index": 0,
                "theme": "light",
            }

            # LaTeX: polytonic Greek preserved, special chars (& and %) properly escaped
            st_tex, _, tex_bytes = _http_post(
                f"{srv.url}api/export",
                {**export_base, "format": "latex"},
            )
            assert st_tex == 200
            tex_str = tex_bytes.decode("utf-8")
            assert r"\documentclass" in tex_str
            assert "στρατηγοῦ" in tex_str
            assert r"\&" in tex_str
            assert r"100\%" in tex_str
            assert "100% Classical" not in tex_str

            # Markdown (interlinear)
            st_md, _, md_bytes = _http_post(
                f"{srv.url}api/export",
                {**export_base, "format": "markdown"},
            )
            assert st_md == 200
            md_str = md_bytes.decode("utf-8")
            assert "στρατηγοῦ" in md_str
            assert "general / commander" in md_str
            assert scholar_note_text in md_str

            # Commentary Markdown
            st_cmd, _, cmd_bytes = _http_post(
                f"{srv.url}api/export",
                {**export_base, "format": "commentary_md"},
            )
            assert st_cmd == 200
            cmd_str = cmd_bytes.decode("utf-8")
            assert "Genitive Absolute" in cmd_str
            assert "Smyth §2070" in cmd_str
            assert "Articular Infinitive" in cmd_str
            assert "Smyth §2025" in cmd_str
            assert scholar_note_text in cmd_str

            # DOCX: valid OOXML ZIP + valid XML containing scholar note and polytonic Greek
            st_docx, hdrs_docx, docx_bytes = _http_post(
                f"{srv.url}api/export",
                {**export_base, "format": "docx"},
            )
            assert st_docx == 200
            assert "wordprocessingml.document" in hdrs_docx.get("Content-Type", "")
            with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
                assert {"[Content_Types].xml", "word/document.xml"} <= set(zf.namelist())
                docx_root = ET.fromstring(zf.read("word/document.xml"))
                docx_plain = "".join(docx_root.itertext())
                assert "στρατηγοῦ" in docx_plain
                assert "ἀπελθόντος," in docx_plain
                assert "ἀκούειν" in docx_plain
                assert scholar_note_text in docx_plain
                assert "Prof. Example" in docx_plain

            # BibTeX: includes @software{pyaegean entry
            st_bib, _, bib_bytes = _http_post(
                f"{srv.url}api/export",
                {**export_base, "format": "bibtex"},
            )
            assert st_bib == 200
            bib_str = bib_bytes.decode("utf-8")
            assert "@software{pyaegean" in bib_str
    finally:
        monkeypatch.setattr(lexicon, "active", orig_lexicon_active)
        monkeypatch.setattr(lexicons, "_ACTIVE", orig_lexicons_active)

    # ── Step 3: CLI Round-Trip Over the Same Saved SQLite DB ─────────────────
    app = _build_app()
    runner = CliRunner()

    # 3a. aegean db index-syntax <db_path> --status --json
    res_idx = runner.invoke(app, ["db", "index-syntax", str(db_path), "--status", "--json"])
    assert res_idx.exit_code == 0, res_idx.output
    idx_payload = json.loads(_stdout(res_idx))
    assert idx_payload["state"] == "current"
    assert idx_payload["indexed_tokens"] == 27

    # 3b. aegean greek constructions --source <db_path> --json
    res_const = runner.invoke(app, ["greek", "constructions", "--source", str(db_path), "--json"])
    assert res_const.exit_code == 0, res_const.output
    const_payload = json.loads(_stdout(res_const))
    const_kinds = {c["kind"]: c for c in const_payload["constructions"]}
    assert "genitive_absolute" in const_kinds
    assert const_kinds["genitive_absolute"]["smyth_ref"] == "Smyth §2070"
    assert "articular_infinitive" in const_kinds
    assert const_kinds["articular_infinitive"]["smyth_ref"] == "Smyth §2025"

    # 3c. aegean greek diagram --source <db_path> --mode clauses -o <tmp/clause.svg>
    clause_svg_path = tmp_path / "clause.svg"
    res_diag_cli = runner.invoke(
        app,
        [
            "greek",
            "diagram",
            "--source",
            str(db_path),
            "--mode",
            "clauses",
            "-o",
            str(clause_svg_path),
        ],
    )
    assert res_diag_cli.exit_code == 0, res_diag_cli.output
    assert clause_svg_path.exists()
    cli_svg_root = ET.fromstring(clause_svg_path.read_text(encoding="utf-8"))
    assert cli_svg_root.tag.endswith("svg")
    cli_svg_text = "".join(cli_svg_root.itertext())
    assert "Genitive Absolute" in cli_svg_text
    assert "Articular Infinitive" in cli_svg_text

    # 3d. aegean greek discourse --source <db_path> --json
    res_disc_cli = runner.invoke(app, ["greek", "discourse", "--source", str(db_path), "--json"])
    assert res_disc_cli.exit_code == 0, res_disc_cli.output
    disc_cli = json.loads(_stdout(res_disc_cli))
    assert disc_cli["exploratory"] is True
    assert disc_cli["sentence_count"] == 4
    assert any(
        p["verb_form"] == "ἤκουσεν"
        and p["antecedent"] is not None
        and p["antecedent"]["lemma"] == "βασιλεύς"
        for p in disc_cli["pro_drop_subjects"]
    )
    assert any(
        a["kind"] == "reflexive"
        and a["pronoun_form"] == "ἑαυτοῦ"
        and a["antecedent"] is not None
        and a["antecedent"]["lemma"] == "βασιλεύς"
        for a in disc_cli["anaphora_links"]
    )

    # 3e. aegean greek syntax-search "@genitive_absolute" --source <db_path> --json
    res_syn_cli = runner.invoke(
        app,
        ["greek", "syntax-search", "@genitive_absolute", "--source", str(db_path), "--json"],
    )
    assert res_syn_cli.exit_code == 0, res_syn_cli.output
    syn_cli = json.loads(_stdout(res_syn_cli))
    assert syn_cli["count"] == 1
    assert syn_cli["matches"][0]["doc_id"] == "classical-attic-1"
    assert syn_cli["matches"][0]["sentence_id"] == "cl.s1"

    # 3f. aegean greek valency ἀκούω --source <db_path> --json
    res_val_cli = runner.invoke(
        app,
        ["greek", "valency", "ἀκούω", "--source", str(db_path), "--json"],
    )
    assert res_val_cli.exit_code == 0, res_val_cli.output
    val_cli = json.loads(_stdout(res_val_cli))
    assert val_cli["lemma"] == "ἀκούω"
    assert val_cli["total_occurrences"] == 4
    counts_by_sig = {f["signature"]: f["count"] for f in val_cli["frames"]}
    assert counts_by_sig == {
        "Act: obj[Gen]": 2,
        "Act: obj[Acc]": 1,
        "Act: ccomp[ὅτι]": 1,
    }

    # 3g. aegean greek handout <db_path> --format docx --template commentary --with-constructions
    handout_docx = tmp_path / "handout.docx"
    res_handout = runner.invoke(
        app,
        [
            "greek",
            "handout",
            str(db_path),
            "--format",
            "docx",
            "--template",
            "commentary",
            "--with-constructions",
            "-o",
            str(handout_docx),
        ],
    )
    assert res_handout.exit_code == 0, res_handout.output
    assert handout_docx.exists()
    assert zipfile.is_zipfile(handout_docx)
    with zipfile.ZipFile(handout_docx, "r") as zf:
        assert {"[Content_Types].xml", "word/document.xml"} <= set(zf.namelist())
        handout_root = ET.fromstring(zf.read("word/document.xml"))
        handout_plain = "".join(handout_root.itertext())
        assert scholar_note_text in handout_plain
        assert "Prof. Example" in handout_plain
        assert "Smyth §2070" in handout_plain
        assert "Smyth §2025" in handout_plain
        assert "στρατηγοῦ" in handout_plain


class _JourneyFidelityClient(LLMClient):
    """Deterministic offline stub LLMClient exercising ``aegean.translate.translate``."""

    provider = "journey-stub"

    def __init__(self, *, model: str = "stub-depth-v1") -> None:
        super().__init__(model)
        self.prompts: list[str] = []

    def _complete(self, *, prompt: str, system: str | None, max_tokens: int) -> LLMResponse:
        self.prompts.append(prompt)
        is_clause_check = "<<<DRAFT" in prompt and "analysis:morphology" in prompt

        # Case 0: classical-ovs-role-reversal
        if "τὸν βασιλέα ἀπέκτεινεν ὁ δοῦλος" in prompt:
            if is_clause_check:
                payload = {
                    "translation": "The slave killed the king, not the general.",
                    "uncertainties": [],
                    "changes": [
                        {
                            "before": "The king killed the slave, not the general.",
                            "after": "The slave killed the king, not the general.",
                            "reason": "Nominative ὁ δοῦλος is subject; accusative τὸν βασιλέα is object.",
                            "evidence": ["βασιλέα", "δοῦλος"],
                        }
                    ],
                    "clause_checks": [],
                }
            else:
                payload = {
                    "translation": "The king killed the slave, not the general.",
                    "uncertainties": [],
                    "changes": [],
                }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        # Case 1: classical-genabs-emphatic-negation
        if "τοῦ ἡλίου δύνοντος οἱ πολῖται" in prompt:
            if is_clause_check:
                payload = {
                    "translation": (
                        "While the sun is setting, the citizens will by no means flee from the city."
                    ),
                    "uncertainties": [],
                    "changes": [
                        {
                            "before": "will certainly flee",
                            "after": "will by no means flee",
                            "reason": "Attic οὐ μή with aorist subjunctive expresses emphatic negation.",
                            "evidence": ["οὐ", "μὴ", "φύγωσιν"],
                        }
                    ],
                    "clause_checks": [],
                }
            else:
                payload = {
                    "translation": (
                        "While the sun is setting, the citizens will certainly flee from the city."
                    ),
                    "uncertainties": [],
                    "changes": [],
                }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        # Case 2: koine-articular-infinitive-causal
        if "διὰ τὸ ἀκοῦσαι τῆς φωνῆς" in prompt:
            if is_clause_check:
                # Fixes causal articular infinitive (+1 correction), but replaces
                # "teacher" with "elder" (-1 lexical_choice regression) to verify
                # simultaneous correction & regression accounting.
                payload = {
                    "translation": (
                        "Because they heard the voice of the elder, the disciples were not afraid."
                    ),
                    "uncertainties": [],
                    "changes": [
                        {
                            "before": "In order to hear",
                            "after": "Because they heard",
                            "reason": "διὰ τό + infinitive expresses cause, not purpose.",
                            "evidence": ["διὰ", "τὸ", "ἀκοῦσαι"],
                        }
                    ],
                    "clause_checks": [],
                }
            else:
                payload = {
                    "translation": (
                        "In order to hear the voice of the teacher, the disciples were not afraid."
                    ),
                    "uncertainties": [],
                    "changes": [],
                }
            return LLMResponse(json.dumps(payload), self.provider, self.model)

        raise AssertionError(f"Unexpected Greek source prompt in stub client: {prompt[:160]!r}")


def test_journey_translation_fidelity_comparison_end_to_end() -> None:
    """End-to-end translation fidelity evaluation over DEFAULT_FIDELITY_CASES[:3] via translate()."""
    cases = DEFAULT_FIDELITY_CASES[:3]
    configs = [
        TranslationConfigSpec(
            name="none",
            grounding="none",
            check_policy="off",
            include_source_context=False,
        ),
        TranslationConfigSpec(
            name="morphology-clauses",
            grounding="morphology",
            check_policy="clauses",
            include_source_context=False,
        ),
    ]

    client = _JourneyFidelityClient()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = evaluate_translation_fidelity(cases, configs, client=client)

    assert isinstance(report, FidelityComparisonReport)
    assert report.configs == ("none", "morphology-clauses")

    # 3 ungrounded calls + (3 draft + 3 clause-check verification) calls = 9 calls total.
    assert len(client.prompts) == 9
    none_prompts = client.prompts[:3]
    clause_prompts = client.prompts[3:]
    assert all("analysis:morphology" not in p and "<<<DRAFT" not in p for p in none_prompts)
    # Odd indices inside clause_prompts are the grounded clause-verification passes.
    verify_prompts = clause_prompts[1::2]
    assert len(verify_prompts) == 3
    assert all("<<<DRAFT" in p for p in verify_prompts)
    assert all("analysis:morphology" in p for p in verify_prompts)
    assert all("EVIDENCE_REFS" in p for p in verify_prompts)

    assert len(report.deltas) == 1
    delta = report.deltas[0]
    assert isinstance(delta, ConfigDelta)
    assert delta.baseline_name == "none"
    assert delta.candidate_name == "morphology-clauses"

    # Exact corrections (3) vs regressions (1) -> net_gain = +2.
    assert len(delta.corrections) == 3
    assert [(c["case_id"], c["check_index"], c["dimension"]) for c in delta.corrections] == [
        ("classical-ovs-role-reversal", 0, "grammatical_role"),
        ("classical-genabs-emphatic-negation", 1, "negation"),
        ("koine-articular-infinitive-causal", 0, "clause_coverage"),
    ]
    assert len(delta.regressions) == 1
    assert [(r["case_id"], r["check_index"], r["dimension"]) for r in delta.regressions] == [
        ("koine-articular-infinitive-causal", 1, "lexical_choice"),
    ]
    assert delta.net_gain == 2

    # Hand-computed exact mean_score_delta and per-dimension deltas across the 3 cases:
    # - none weighted scores: 3.5/5.5, 3.5/5.5, 4.0/6.0 -> mean = 64/99
    # - morphology-clauses weighted scores: 1.0, 1.0, 4.5/6.0 -> mean = 11/12
    # - delta = 11/12 - 64/99 = 107/396
    assert delta.mean_score_delta == pytest.approx(107.0 / 396.0)
    assert delta.by_dimension_delta == {
        "meaning": pytest.approx(0.0),
        "grammatical_role": pytest.approx(0.5),
        "negation": pytest.approx(0.4),
        "clause_coverage": pytest.approx(4.0 / 7.0),
        "lexical_choice": pytest.approx(-1.0),
        "hallucination": pytest.approx(0.0),
    }

    # Determinism: fresh identical client produces byte-identical SHA-256 receipt.
    assert len(report.receipt_sha256) == 64
    client_repeat = _JourneyFidelityClient()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report_repeat = evaluate_translation_fidelity(cases, configs, client=client_repeat)
    assert report_repeat.receipt_sha256 == report.receipt_sha256
    assert report_repeat.to_dict() == report.to_dict()

    # Plain-text report rendering includes receipt, counts, corrections, and regression.
    rendered = render_fidelity_report(report)
    assert "Translation Fidelity Evaluation Report" in rendered
    assert f"Receipt SHA-256: {report.receipt_sha256}" in rendered
    assert "none -> morphology-clauses: +3 corrections, -1 regressions (net=+2" in rendered
    assert "[+] correction classical-ovs-role-reversal#0 [grammatical_role]" in rendered
    assert "[+] correction classical-genabs-emphatic-negation#1 [negation]" in rendered
    assert "[+] correction koine-articular-infinitive-causal#0 [clause_coverage]" in rendered
    assert "[-] regression koine-articular-infinitive-causal#1 [lexical_choice]" in rendered
