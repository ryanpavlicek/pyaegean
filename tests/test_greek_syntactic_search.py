"""Tests for the Greek morpho-syntactic query engine, SQLite syntactic index, and valency profiler."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from aegean import db
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind
from aegean.greek._joint_types import SentenceAnalysis
from aegean.greek.syntactic_search import (
    NAMED_SYNTACTIC_PATTERNS,
    SyntacticNode,
    build_syntactic_index,
    compare_valency,
    list_named_patterns,
    named_pattern,
    parse_syntax_query,
    profile_valency,
    search_syntax,
    syntactic_index_status,
)
from aegean.greek.ud import UDDocument, UDSentence, UDToken

_PERSEUS_DEV = Path.home() / ".cache" / "pyaegean" / "ud-grc" / "grc_perseus-ud-dev.conllu"
_PROIEL_DEV = Path.home() / ".cache" / "pyaegean" / "ud-grc" / "grc_proiel-ud-dev.conllu"


# ── Helpers for Hand-Built Syntactic Sentences ────────────────────────────


def _ud_sent(
    sent_id: str,
    rows: list[tuple[int, str, str, str, str, str, int | None, str]],
    *,
    text: str = "",
) -> UDSentence:
    tokens = tuple(
        UDToken(
            id=tid,
            form=form,
            lemma=lemma,
            upos=upos,
            xpos=xpos,
            feats=feats,
            head=head,
            deprel=deprel,
        )
        for tid, form, lemma, upos, xpos, feats, head, deprel in rows
    )
    rendered = text or " ".join(t.form for t in tokens)
    return UDSentence(sent_id=sent_id, text=rendered, tokens=tokens)


def _doc_from_ud(
    doc_id: str,
    sentences: list[UDSentence],
    *,
    period: str = "",
    site: str = "",
    name: str = "",
    scribe: str = "",
    int_heads: bool = False,
) -> Document:
    tokens: list[Token] = []
    for sent in sentences:
        for t in sent.tokens:
            ann: dict[str, Any] = {
                "lemma": t.lemma,
                "upos": t.upos,
                "xpos": t.xpos,
                "feats": t.feats,
                "deprel": t.deprel,
                "dependency_sentence_id": sent.sent_id,
                "dependency_index": str(t.id),
            }
            if t.head is not None:
                ann["head"] = t.head if int_heads else str(t.head)
            kind = TokenKind.PUNCT if t.upos == "PUNCT" else TokenKind.WORD
            tokens.append(Token(t.form, kind=kind, position=len(tokens), annotations=ann))
    return Document(
        id=doc_id,
        script_id="greek",
        tokens=tokens,
        lines=[list(range(len(tokens)))] if tokens else [],
        meta=DocumentMeta(period=period, site=site, name=name, scribe=scribe),
    )


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _classical_greek_fixture() -> list[UDSentence]:
    """Curated sentences exercising every named scholarly pattern and negative controls."""
    return [
        # 1. Genitive absolute: Κύρου ἀναβαίνοντος οἱ Ἕλληνες εἵποντο
        _ud_sent(
            "s_gen_abs",
            [
                (1, "Κύρου", "Κῦρος", "PROPN", "n-s---mg-", "Case=Gen|Gender=Masc|Number=Sing", 2, "nsubj"),
                (2, "ἀναβαίνοντος", "ἀναβαίνω", "VERB", "v-sppamg-", "Case=Gen|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act", 5, "advcl"),
                (3, "οἱ", "ὁ", "DET", "l-p---mn-", "Case=Nom|Gender=Masc|Number=Plur", 4, "det"),
                (4, "Ἕλληνες", "Ἕλλην", "PROPN", "n-p---mn-", "Case=Nom|Gender=Masc|Number=Plur", 5, "nsubj"),
                (5, "εἵποντο", "ἕπομαι", "VERB", "v3piim---", "Aspect=Imp|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid", 0, "root"),
            ],
        ),
        # 2. Negative control for genitive absolute: attributive genitive participle (no genitive subject)
        _ud_sent(
            "s_gen_part_non_abs",
            [
                (1, "τοῦ", "ὁ", "DET", "l-s---mg-", "Case=Gen|Gender=Masc|Number=Sing", 3, "det"),
                (2, "ἀναβαίνοντος", "ἀναβαίνω", "VERB", "v-sppamg-", "Case=Gen|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act", 3, "acl"),
                (3, "στρατηγοῦ", "στρατηγός", "NOUN", "n-s---mg-", "Case=Gen|Gender=Masc|Number=Sing", 4, "obj"),
                (4, "ἤκουσαν", "ἀκούω", "VERB", "v3paia---", "Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
            ],
        ),
        # 3. Articular infinitive: τὸ λέγειν καλόν ἐστιν
        _ud_sent(
            "s_art_inf",
            [
                (1, "τὸ", "ὁ", "DET", "l-s---nn-", "Case=Nom|Gender=Neut|Number=Sing", 2, "det"),
                (2, "λέγειν", "λέγω", "VERB", "v--pna---", "Tense=Pres|VerbForm=Inf|Voice=Act", 3, "csubj"),
                (3, "καλόν", "καλός", "ADJ", "a-s---nn-", "Case=Nom|Gender=Neut|Number=Sing", 0, "root"),
                (4, "ἐστιν", "εἰμί", "AUX", "v3spia---", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act", 3, "cop"),
            ],
        ),
        # 4. Accusative and infinitive (AcI): λέγουσι τὸν ἄνδρα ἐλθεῖν
        _ud_sent(
            "s_aci",
            [
                (1, "λέγουσι", "λέγω", "VERB", "v3ppia---", "Mood=Ind|Number=Plur|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act", 0, "root"),
                (2, "τὸν", "ὁ", "DET", "l-s---ma-", "Case=Acc|Gender=Masc|Number=Sing", 3, "det"),
                (3, "ἄνδρα", "ἀνήρ", "NOUN", "n-s---ma-", "Case=Acc|Gender=Masc|Number=Sing", 4, "nsubj"),
                (4, "ἐλθεῖν", "ἔρχομαι", "VERB", "v--ana---", "Tense=Past|VerbForm=Inf|Voice=Act", 1, "ccomp"),
            ],
        ),
        # 5. Periphrastic participle: ἦν γεγραμμένον (with aux:pass subtype!)
        _ud_sent(
            "s_periphrastic",
            [
                (1, "ἦν", "εἰμί", "AUX", "v3siia---", "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 2, "aux:pass"),
                (2, "γεγραμμένον", "γράφω", "VERB", "v-srpenn-", "Aspect=Perf|Case=Nom|Gender=Neut|Number=Sing|Tense=Past|VerbForm=Part|Voice=Pass", 0, "root"),
            ],
        ),
        # 6. Conditional protasis: εἰ ταῦτα λέγεις, ἁμαρτάνεις
        _ud_sent(
            "s_cond",
            [
                (1, "εἰ", "εἰ", "SCONJ", "c--------", "_", 3, "mark"),
                (2, "ταῦτα", "οὗτος", "PRON", "p-p---na-", "Case=Acc|Gender=Neut|Number=Plur", 3, "obj"),
                (3, "λέγεις", "λέγω", "VERB", "v2spia---", "Mood=Ind|Number=Sing|Person=2|Tense=Pres|VerbForm=Fin|Voice=Act", 4, "advcl"),
                (4, "ἁμαρτάνεις", "ἁμαρτάνω", "VERB", "v2spia---", "Mood=Ind|Number=Sing|Person=2|Tense=Pres|VerbForm=Fin|Voice=Act", 0, "root"),
            ],
        ),
        # 7. Purpose clause: ἦλθεν ἵνα ἴδῃ (subjunctive + ἵνα)
        _ud_sent(
            "s_purpose",
            [
                (1, "ἦλθεν", "ἔρχομαι", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (2, "ἵνα", "ἵνα", "SCONJ", "c--------", "_", 3, "mark"),
                (3, "ἴδῃ", "ὁράω", "VERB", "v3sasa---", "Mood=Sub|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 1, "advcl"),
            ],
        ),
        # 8. Indirect statement with ὅτι (copular ADJ head): οἶδα ὅτι ἀληθές ἐστιν
        _ud_sent(
            "s_hoti",
            [
                (1, "οἶδα", "οἶδα", "VERB", "v1sria---", "Aspect=Perf|Mood=Ind|Number=Sing|Person=1|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (2, "ὅτι", "ὅτι", "SCONJ", "c--------", "_", 3, "mark"),
                (3, "ἀληθές", "ἀληθής", "ADJ", "a-s---nn-", "Case=Nom|Gender=Neut|Number=Sing", 1, "ccomp"),
                (4, "ἐστιν", "εἰμί", "AUX", "v3spia---", "Mood=Ind|Number=Sing|Person=3|Tense=Pres|VerbForm=Fin|Voice=Act", 3, "cop"),
            ],
        ),
        # 9. Bare instrumental dative vs prepositional dative: λίθῳ ἔβαλε ἐν τῇ πόλει
        _ud_sent(
            "s_datives",
            [
                (1, "λίθῳ", "λίθος", "NOUN", "n-s---md-", "Case=Dat|Gender=Masc|Number=Sing", 2, "obl"),
                (2, "ἔβαλε", "βάλλω", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (3, "ἐν", "ἐν", "ADP", "r--------", "_", 5, "case"),
                (4, "τῇ", "ὁ", "DET", "l-s---fd-", "Case=Dat|Gender=Fem|Number=Sing", 5, "det"),
                (5, "πόλει", "πόλις", "NOUN", "n-s---fd-", "Case=Dat|Gender=Fem|Number=Sing", 2, "obl:arg"),
            ],
        ),
    ]


# ── 1. SQLite Syntactic Index Lifecycle & Invariants ──────────────────────


def test_sqlite_syntactic_index_lifecycle_invalidation_and_readonly(tmp_path: Path) -> None:
    sents = _classical_greek_fixture()
    doc1 = _doc_from_ud(
        "doc1",
        sents[:5],
        period="Classical",
        site="Athens",
        name="Thucydides excerpt",
        scribe="ScribeA",
    )
    doc2 = _doc_from_ud(
        "doc2",
        sents[5:],
        period="Koine",
        site="Alexandria",
        name="Koine excerpt",
        scribe="ScribeB",
        int_heads=True,
    )
    # Add an unparsed document to verify parsed_tokens < indexed_tokens.
    unparsed_doc = Document(
        id="doc_unparsed",
        script_id="greek",
        tokens=[
            Token("λόγος", TokenKind.WORD, position=0, annotations={"lemma": "λόγος", "upos": "NOUN"}),
            Token("ἀγαθός", TokenKind.WORD, position=1, annotations={"lemma": "ἀγαθός", "upos": "ADJ"}),
        ],
        lines=[[0, 1]],
        meta=DocumentMeta(period="Classical", site="Athens"),
    )
    corpus = Corpus([doc1, doc2, unparsed_doc], script_id="greek")
    db_path = tmp_path / "syntax.sqlite"
    db.to_sqlite(corpus, db_path)

    # Absent before build; status + search must never mutate the database file.
    before_hash = _sha256_file(db_path)
    st_absent = syntactic_index_status(db_path)
    assert st_absent["state"] == "absent"
    assert st_absent["indexed_tokens"] is None
    assert st_absent["parsed_tokens"] is None
    assert st_absent["source_generation"] is None
    assert st_absent["indexed_generation"] is None

    pre_hits = search_syntax(db_path, "@genitive_absolute", limit=0, use_index=True)
    assert len(pre_hits) == 1
    assert pre_hits[0].bindings["participle"]["form"] == "ἀναβαίνοντος"
    assert _sha256_file(db_path) == before_hash

    # Build index -> current, exact token and parsed counts.
    expected_total = sum(len(d.tokens) for d in corpus.documents)
    expected_parsed = expected_total - 2
    st_built = build_syntactic_index(db_path)
    assert st_built["state"] == "current"
    assert st_built["indexed_tokens"] == expected_total
    assert st_built["parsed_tokens"] == expected_parsed
    assert st_built["source_generation"] == 0
    assert st_built["indexed_generation"] == 0

    # No-op when already current and force=False.
    assert build_syntactic_index(db_path, force=False)["state"] == "current"

    # Indexed search equals unindexed scan for every named pattern and metadata filter.
    for entry in list_named_patterns():
        q = f"@{entry['name']}"
        assert search_syntax(db_path, q, limit=0, use_index=True) == search_syntax(
            db_path, q, limit=0, use_index=False
        )
    assert len(search_syntax(db_path, "@genitive_absolute", period="Classical", use_index=True)) == 1
    assert len(search_syntax(db_path, "@genitive_absolute", period="Koine", use_index=True)) == 0
    assert len(search_syntax(db_path, "@dative_instrumental", site="Alexandria", use_index=True)) == 1
    assert len(search_syntax(db_path, "@dative_instrumental", doc_id="doc2", use_index=True)) == 1
    assert len(search_syntax(db_path, "@dative_instrumental", doc_id="doc1", use_index=True)) == 0

    # Mutating a token row via raw SQL invalidates the index via trigger.
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tokens SET annotations = json_set(annotations, '$.lemma', 'νεολεμμα') "
            "WHERE doc_id = 'doc_unparsed' AND token_order = 0"
        )
        conn.commit()
    st_stale = syntactic_index_status(db_path)
    assert st_stale["state"] == "stale"
    assert st_stale["source_generation"] == 1
    assert st_stale["indexed_generation"] == 0

    # Stale index is NOT trusted: search falls back to live tokens and sees 'νεολεμμα'!
    live_hits = search_syntax(db_path, "lemma=νεολεμμα", use_index=True)
    assert len(live_hits) == 1
    assert live_hits[0].doc_id == "doc_unparsed"

    # Inserting a new token bumps source_generation again.
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO tokens(doc_id, token_order, position, line_no, text, kind, status, "
            "signs, alt, annotations) VALUES ('doc_unparsed', 2, 2, 1, 'σοφός', 'word', "
            "'certain', '[]', '[]', '{\"lemma\": \"σοφός\", \"upos\": \"ADJ\"}')"
        )
        conn.commit()
    assert syntactic_index_status(db_path)["source_generation"] == 2

    # Rebuild refreshes to current.
    st_rebuilt = build_syntactic_index(db_path)
    assert st_rebuilt["state"] == "current"
    assert st_rebuilt["source_generation"] == 2
    assert st_rebuilt["indexed_generation"] == 2
    assert st_rebuilt["indexed_tokens"] == expected_total + 1

    # Tampering with syntactic_tokens directly invalidates indexed_generation -> stale.
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE syntactic_tokens SET upos = 'X' WHERE doc_id = 'doc_unparsed'")
        conn.commit()
    assert syntactic_index_status(db_path)["state"] == "stale"
    assert build_syntactic_index(db_path)["state"] == "current"

    # Tampering storage_version -> unsupported; force=False fails, force=True rebuilds.
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE syntactic_index_state SET storage_version = 999 WHERE id = 1")
        conn.commit()
    assert syntactic_index_status(db_path)["state"] == "unsupported"
    with pytest.raises(ValueError, match="unsupported syntactic index"):
        build_syntactic_index(db_path, force=False)
    assert build_syntactic_index(db_path, force=True)["state"] == "current"

    # Read-only DB: status and search work without writing, build fails cleanly.
    ro_path = tmp_path / "readonly.sqlite"
    db.to_sqlite(corpus, ro_path)
    os.chmod(ro_path, 0o444)
    try:
        assert syntactic_index_status(ro_path)["state"] == "absent"
        ro_hits = search_syntax(ro_path, "@purpose_clause", use_index=True)
        assert len(ro_hits) == 1
        assert ro_hits[0].bindings["verb"]["form"] == "ἴδῃ"
        with pytest.raises(ValueError, match="read-only"):
            build_syntactic_index(ro_path)
    finally:
        os.chmod(ro_path, 0o644)


def test_sqlite_feature_fallbacks_xpos_robinson_and_multival(tmp_path: Path) -> None:
    """Verify udfeats.feats_from_xpos, Robinson morph fallback, and multi-value features."""
    doc_xpos = Document(
        id="xpos_only",
        script_id="greek",
        tokens=[
            Token("Κύρου", TokenKind.WORD, position=0, annotations={
                "lemma": "Κῦρος", "upos": "PROPN", "xpos": "n-s---mg-", "head": 2, "deprel": "nsubj",
            }),
            Token("ἀναβαίνοντος", TokenKind.WORD, position=1, annotations={
                "lemma": "ἀναβαίνω", "upos": "VERB", "xpos": "v-sppamg-", "head": 3, "deprel": "advcl",
            }),
            Token("εἵποντο", TokenKind.WORD, position=2, annotations={
                "lemma": "ἕπομαι", "upos": "VERB", "xpos": "v3piim---", "head": 0, "deprel": "root",
            }),
        ],
        lines=[[0, 1, 2]],
    )
    doc_robinson = Document(
        id="robinson_only",
        script_id="greek",
        tokens=[
            Token("Πέτρου", TokenKind.WORD, position=0, annotations={
                "lemma": "Πέτρος", "morph": "N-GSM", "head": "2", "deprel": "nsubj",
            }),
            Token("εἰπόντος", TokenKind.WORD, position=1, annotations={
                "lemma": "λέγω", "morph": "V-2AAP-GSM", "head": "3", "deprel": "advcl",
            }),
            Token("ἀπῆλθεν", TokenKind.WORD, position=2, annotations={
                "lemma": "ἀπέρχομαι", "morph": "V-2AAI-3S", "head": "0", "deprel": "root",
            }),
        ],
        lines=[[0, 1, 2]],
    )
    doc_multival = Document(
        id="multival",
        script_id="greek",
        tokens=[
            Token("αὐτοῦ", TokenKind.WORD, position=0, annotations={
                "lemma": "αὐτός", "upos": "PRON", "feats": "Case=Gen|Gender=Masc,Neut|Number=Sing",
                "head": 2, "deprel": "nsubj",
            }),
            Token("λέγοντος", TokenKind.WORD, position=1, annotations={
                "lemma": "λέγω", "upos": "VERB",
                "feats": "Case=Gen|Gender=Masc|Number=Sing|Tense=Pres|VerbForm=Part|Voice=Act",
                "head": 0, "deprel": "root",
            }),
        ],
        lines=[[0, 1]],
    )
    db_path = tmp_path / "fallbacks.sqlite"
    db.to_sqlite(Corpus([doc_xpos, doc_robinson, doc_multival], script_id="greek"), db_path)
    st = build_syntactic_index(db_path)
    assert st["state"] == "current"
    assert st["indexed_tokens"] == 8
    assert st["parsed_tokens"] == 8

    # Both xpos-only and Robinson-only docs must match @genitive_absolute via indexed query!
    ga_idx = search_syntax(db_path, "@genitive_absolute", use_index=True)
    ga_scan = search_syntax(db_path, "@genitive_absolute", use_index=False)
    assert ga_idx == ga_scan
    assert [m.doc_id for m in ga_idx] == ["xpos_only", "robinson_only"]

    # Multi-value Gender=Masc,Neut must match BOTH Gender=Masc and Gender=Neut via index!
    for q in ("Gender=Masc Case=Gen upos=PRON", "Gender=Neut Case=Gen upos=PRON"):
        idx_hits = search_syntax(db_path, q, use_index=True)
        scan_hits = search_syntax(db_path, q, use_index=False)
        assert idx_hits == scan_hits
        assert len(idx_hits) == 1
        assert idx_hits[0].doc_id == "multival"


def test_sqlite_index_actually_uses_btree_indexes(tmp_path: Path) -> None:
    corpus = Corpus([_doc_from_ud("d1", _classical_greek_fixture())], script_id="greek")
    db_path = tmp_path / "plan.sqlite"
    db.to_sqlite(corpus, db_path)
    build_syntactic_index(db_path)
    with sqlite3.connect(db_path) as conn:
        plan_lemma = " ".join(
            r[3]
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT doc_id, sentence_id FROM syntactic_tokens "
                "WHERE lemma_folded = 'λεγω' AND upos = 'VERB'"
            ).fetchall()
        )
        assert "idx_syntactic_lemma_upos" in plan_lemma
        plan_dep = " ".join(
            r[3]
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT doc_id, sentence_id FROM syntactic_tokens "
                "WHERE deprel = 'obj' AND head_lemma_folded = 'λεγω'"
            ).fetchall()
        )
        assert "idx_syntactic_dep_head" in plan_dep
        plan_sent = " ".join(
            r[3]
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM syntactic_tokens "
                "WHERE doc_id = 'd1' AND sentence_id = 's_aci' ORDER BY sent_idx"
            ).fetchall()
        )
        assert "idx_syntactic_sent" in plan_sent


# ── 2. Structural Matching, Named Patterns, Distinct-Child Backtracking ───


def test_all_named_patterns_positive_negative_and_query_roundtrip() -> None:
    sents = _classical_greek_fixture()
    assert len(list_named_patterns()) == 9

    expected_sent_ids = {
        "genitive_absolute": ["s_gen_abs"],
        "articular_infinitive": ["s_art_inf"],
        "accusative_infinitive": ["s_aci"],
        "periphrastic": ["s_periphrastic"],
        "conditional_protasis": ["s_cond"],
        "purpose_clause": ["s_purpose"],
        "indirect_statement_hoti": ["s_hoti"],
        "dative_instrumental": ["s_datives"],
        "verb_with_preposition": ["s_datives"],
    }

    for name, want_ids in expected_sent_ids.items():
        entry = NAMED_SYNTACTIC_PATTERNS[name]
        by_at = search_syntax(sents, f"@{name}", limit=0)
        by_node = search_syntax(sents, named_pattern(name), limit=0)
        by_query = search_syntax(sents, entry["query"], limit=0)
        assert by_at == by_node == by_query
        assert [m.sentence_id for m in by_at] == want_ids

    # Specifically verify s_datives distinguishes bare dative (λίθῳ, idx 1) from prepositional (πόλει, idx 5).
    dat_hit = search_syntax(sents, "@dative_instrumental")[0]
    assert dat_hit.head_index == 1
    assert dat_hit.bindings["oblique"]["form"] == "λίθῳ"

    prep_hit = search_syntax(sents, "@verb_with_preposition")[0]
    assert prep_hit.head_index == 2
    assert prep_hit.bindings["verb"]["form"] == "ἔβαλε"
    assert prep_hit.bindings["oblique"]["form"] == "πόλει"
    assert prep_hit.bindings["prep"]["form"] == "ἐν"

    # Verify JSON serializability of dataclasses.
    assert json.loads(json.dumps(named_pattern("genitive_absolute").to_dict()))["role"] == "participle"
    assert json.loads(json.dumps(prep_hit.to_dict()))["head_index"] == 2


def test_distinct_child_backtracking_matching() -> None:
    """Two child specs must never bind to the same child token, and must backtrack."""
    # Only ONE noun child (Case=Gen): two child constraints must FAIL.
    one_child = _ud_sent(
        "s_one",
        [
            (1, "ἤκουσε", "ἀκούω", "VERB", "v3saia---", "Voice=Act", 0, "root"),
            (2, "λόγου", "λόγος", "NOUN", "n-s---mg-", "Case=Gen", 1, "obj"),
        ],
    )
    # TWO noun children in adversarial order: first matches BOTH specs, second matches ONLY spec 1!
    # A greedy matcher assigning spec 1 -> tok 2 would wrongly fail on spec 2 -> tok 3.
    two_children = _ud_sent(
        "s_two",
        [
            (1, "ἔδωκε", "δίδωμι", "VERB", "v3saia---", "Voice=Act", 0, "root"),
            (2, "ἀνδρός", "ἀνήρ", "NOUN", "n-s---mg-", "Case=Gen", 1, "obl"),
            (3, "δῶρον", "δῶρον", "NOUN", "n-s---na-", "Case=Acc", 1, "obj"),
        ],
    )
    pattern = SyntacticNode(
        upos="VERB",
        children=(
            SyntacticNode(upos="NOUN", role="any_noun"),
            SyntacticNode(upos="NOUN", feats={"Case": "Gen"}, role="gen_noun"),
        ),
        role="verb",
    )
    assert search_syntax([one_child], pattern) == []
    hits = search_syntax([two_children], pattern)
    assert len(hits) == 1
    assert hits[0].bindings["any_noun"]["form"] == "δῶρον"
    assert hits[0].bindings["gen_noun"]["form"] == "ἀνδρός"
    assert hits[0].matched_indices == (1, 2, 3)


def test_exact_lemma_deprel_subtypes_head_distance_and_all_source_types(tmp_path: Path) -> None:
    # Distinguish εἰμί vs εἶμι with exact_lemma=True vs folded exact_lemma=False.
    s_homographs = _ud_sent(
        "s_hom",
        [
            (1, "ἐστίν", "εἰμί", "VERB", "v3spia---", "Mood=Ind|Tense=Pres|VerbForm=Fin|Voice=Act", 0, "root"),
            (2, "εἶσι", "εἶμι", "VERB", "v3spia---", "Mood=Ind|Tense=Pres|VerbForm=Fin|Voice=Act", 1, "conj"),
            (3, "πόλει", "πόλις", "NOUN", "n-s---fd-", "Case=Dat|Gender=Fem|Number=Sing", 2, "obl:arg"),
        ],
    )
    assert len(search_syntax([s_homographs], SyntacticNode(lemma="εἰμί", exact_lemma=False))) == 2
    exact_hits = search_syntax([s_homographs], SyntacticNode(lemma="εἰμί", exact_lemma=True))
    assert len(exact_hits) == 1
    assert exact_hits[0].head_index == 1

    # UD subtype matching: obl matches obl:arg by default, not with exact_deprel=True.
    assert len(search_syntax([s_homographs], SyntacticNode(deprel="obl"))) == 1
    assert len(search_syntax([s_homographs], SyntacticNode(deprel="obl", exact_deprel=True))) == 0
    assert len(search_syntax([s_homographs], SyntacticNode(deprel="obl:arg"))) == 1

    # Head constraint + linear distance + xpos_prefix + not_deprel.
    dist_hit = search_syntax(
        [s_homographs],
        parse_syntax_query("deprel=obl min_distance=1 max_distance=1 xpos=n-s < [upos=VERB lemma=εἶμι]"),
    )
    assert len(dist_hit) == 1
    assert dist_hit[0].head_index == 3
    assert search_syntax([s_homographs], parse_syntax_query("deprel=obl min_distance=2")) == []
    assert len(search_syntax([s_homographs], parse_syntax_query("upos=VERB !deprel=conj"))) == 1

    # Offset and limit pagination.
    all_v = search_syntax([s_homographs], "upos=VERB", limit=0)
    assert len(all_v) == 2
    assert search_syntax([s_homographs], "upos=VERB", limit=1, offset=1) == [all_v[1]]

    # Test SentenceAnalysis, UDDocument, Document, Corpus, and .conllu file inputs!
    analysis = SentenceAnalysis(
        tokens=("τὸ", "λέγειν"),
        upos=("DET", "VERB"),
        xpos=("l-s---nn-", "v--pna---"),
        feats=("Case=Nom|Gender=Neut|Number=Sing", "Tense=Pres|VerbForm=Inf|Voice=Act"),
        head=(2, 0),
        deprel=("det", "root"),
        lemma=("ὁ", "λέγω"),
    )
    sa_hits = search_syntax([analysis], "@articular_infinitive")
    assert len(sa_hits) == 1
    assert sa_hits[0].bindings["infinitive"]["form"] == "λέγειν"

    ud_doc = UDDocument(sentences=(s_homographs,))
    assert len(search_syntax(ud_doc, "deprel=obl:arg")) == 1
    doc = _doc_from_ud("d_single", [s_homographs])
    assert len(search_syntax(doc, "deprel=obl:arg")) == 1
    assert len(search_syntax(Corpus([doc], script_id="greek"), "deprel=obl:arg")) == 1

    conllu_path = tmp_path / "mini.conllu"
    conllu_path.write_text(
        "# sent_id = mini1\n"
        "# text = τὸ λέγειν\n"
        "1\tτὸ\tὁ\tDET\tl-s---nn-\tCase=Nom|Gender=Neut|Number=Sing\t2\tdet\t_\t_\n"
        "2\tλέγειν\tλέγω\tVERB\tv--pna---\tTense=Pres|VerbForm=Inf|Voice=Act\t0\troot\t_\t_\n\n",
        encoding="utf-8",
    )
    assert len(search_syntax(conllu_path, "@articular_infinitive")) == 1
    assert search_syntax([], "@articular_infinitive") == []

    with pytest.raises(FileNotFoundError):
        search_syntax(tmp_path / "does_not_exist.sqlite", "@genitive_absolute")
    with pytest.raises(TypeError):
        search_syntax(12345, "@genitive_absolute")


# ── 3. Query String Parser & Hostile Inputs ───────────────────────────────


def test_parse_syntax_query_valid_forms_and_refinements() -> None:
    node = parse_syntax_query(
        'upos=VERB|AUX !Case=Nom !deprel=aux > [deprel=obl > [deprel=case lemma="περί"|εἰς role=prep]] '
        "!> [deprel=cop]"
    )
    assert node.upos == ("VERB", "AUX")
    assert node.not_feats == {"Case": "Nom"}
    assert node.not_deprel == "aux"
    assert len(node.children) == 1
    assert len(node.children[0].children) == 1
    assert node.children[0].children[0].lemma == ("περί", "εἰς")
    assert node.children[0].children[0].role == "prep"
    assert len(node.not_children) == 1
    assert node.not_children[0].deprel == "cop"

    # Tight spacing without whitespace around brackets + @pattern refinement.
    tight = parse_syntax_query("upos=VERB>[deprel=obj]!>[deprel=case]")
    assert len(tight.children) == 1 and len(tight.not_children) == 1

    refined = parse_syntax_query("@verb_with_preposition lemma=ἀκούω")
    assert refined.lemma == "ἀκούω"
    assert refined.upos == ("VERB", "AUX")
    assert len(refined.children) == 1

    # Case-insensitive feature override on a named pattern replaces the prior key cleanly.
    overridden = parse_syntax_query("@genitive_absolute case=Dat")
    assert overridden.feats == {"VerbForm": "Part", "case": "Dat"}


@pytest.mark.parametrize(
    "bad_query",
    [
        "",
        "   \t\n ",
        "@",
        "@nonexistent_pattern",
        "upos=VERB > [",
        "upos=VERB ]",
        "upos=VERB > []",
        "upos=VERB !> []",
        "upos=VERB >",
        "upos=VERB > deprel=obj",
        "upos=VERB [deprel=obj]",
        "Case=",
        "=Gen",
        "bareword",
        "deprel=obj|",
        "deprel=|obj",
        "!lemma=λόγος",
        "!!Case=Gen",
        "min_distance=-1",
        "min_distance=abc",
        "min_distance=5 max_distance=2",
        "exact_lemma=maybe",
        "upos=VERB upos=NOUN",
        "upos=VERB < [upos=VERB] < [upos=NOUN]",
        'lemma="unterminated',
        "upos=VERB @genitive_absolute",
        "upos=VERB" + " > [upos=NOUN" * 40 + "]" * 40,
        "upos=VERB " * 2000,
    ],
)
def test_parse_syntax_query_rejects_hostile_and_malformed_inputs(bad_query: str) -> None:
    with pytest.raises(ValueError):
        parse_syntax_query(bad_query)


# ── 4. Hand-Computed Verb Valency Profiler & Cross-Register Comparator ────


def _akouo_frame_sentence(sid: str, kind: str) -> UDSentence:
    """Build one synthetic ἀκούω sentence for exact hand-computed valency checks."""
    if kind == "gen":
        return _ud_sent(
            sid,
            [
                (1, "ὁ", "ὁ", "DET", "l-s---mn-", "Case=Nom|Gender=Masc|Number=Sing", 2, "det"),
                (2, "ἀνήρ", "ἀνήρ", "NOUN", "n-s---mn-", "Case=Nom|Gender=Masc|Number=Sing", 3, "nsubj"),
                (3, "ἤκουσε", "ἀκούω", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (4, "λόγου", "λόγος", "NOUN", "n-s---mg-", "Case=Gen|Gender=Masc|Number=Sing", 3, "obj"),
            ],
        )
    if kind == "acc":
        return _ud_sent(
            sid,
            [
                (1, "ἤκουσε", "ἀκούω", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (2, "λόγον", "λόγος", "NOUN", "n-s---ma-", "Case=Acc|Gender=Masc|Number=Sing", 1, "obj"),
            ],
        )
    if kind == "peri_gen":
        return _ud_sent(
            sid,
            [
                (1, "ἤκουσε", "ἀκούω", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (2, "περὶ", "περί", "ADP", "r--------", "_", 3, "case"),
                (3, "πολέμου", "πόλεμος", "NOUN", "n-s---mg-", "Case=Gen|Gender=Masc|Number=Sing", 1, "obl"),
            ],
        )
    if kind == "hoti":
        return _ud_sent(
            sid,
            [
                (1, "ἤκουσε", "ἀκούω", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 0, "root"),
                (2, "ὅτι", "ὅτι", "SCONJ", "c--------", "_", 3, "mark"),
                (3, "ἦλθεν", "ἔρχομαι", "VERB", "v3saia---", "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act", 1, "ccomp"),
            ],
        )
    if kind == "mid_intr":
        return _ud_sent(
            sid,
            [
                (1, "ἠκούετο", "ἀκούω", "VERB", "v3siim---", "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Mid", 0, "root"),
            ],
        )
    raise AssertionError(kind)


def _exact_g2_2x2(a: int, n1: int, b: int, n2: int) -> float:
    total = n1 + n2
    c_in = a + b
    c_out = total - c_in
    cells = [
        (a, n1 * c_in / total),
        (n1 - a, n1 * c_out / total),
        (b, n2 * c_in / total),
        (n2 - b, n2 * c_out / total),
    ]
    return 2.0 * sum(o * math.log(o / e) for o, e in cells if o > 0 and e > 0)


def test_valency_profiler_and_comparator_hand_computed_exact(tmp_path: Path) -> None:
    classical = [
        *(_akouo_frame_sentence(f"cl_gen_{i}", "gen") for i in range(6)),
        *(_akouo_frame_sentence(f"cl_acc_{i}", "acc") for i in range(2)),
        _akouo_frame_sentence("cl_peri_0", "peri_gen"),
        _akouo_frame_sentence("cl_mid_0", "mid_intr"),
    ]
    koine = [
        _akouo_frame_sentence("ko_gen_0", "gen"),
        *(_akouo_frame_sentence(f"ko_acc_{i}", "acc") for i in range(5)),
        *(_akouo_frame_sentence(f"ko_hoti_{i}", "hoti") for i in range(3)),
        _akouo_frame_sentence("ko_peri_0", "peri_gen"),
    ]

    # Put Koine in an indexed SQLite database to also test indexed SQLite valency profiling!
    koine_db = tmp_path / "koine.sqlite"
    db.to_sqlite(Corpus([_doc_from_ud("koine_doc", koine)], script_id="greek"), koine_db)
    assert build_syntactic_index(koine_db)["state"] == "current"

    prof_cl = profile_valency(classical, "ακουω", max_examples=2, label="Classical")
    assert prof_cl.total_occurrences == 10
    assert prof_cl.voice_counts == {"Act": 9, "Mid": 1}
    assert prof_cl.case_counts == {"Gen": 7, "Acc": 2}
    assert prof_cl.preposition_counts == {"περί": 1}
    cl_by_sig = {f.signature: f for f in prof_cl.frames}
    assert cl_by_sig["Act: obj[Gen]"].count == 6
    assert cl_by_sig["Act: obj[Gen]"].share == pytest.approx(0.6)
    assert len(cl_by_sig["Act: obj[Gen]"].examples) == 2
    assert cl_by_sig["Act: obj[Gen]"].examples[0]["subjects"] == ["nsubj[Nom]"]
    assert cl_by_sig["Act: obl[περί+Gen]"].count == 1
    assert cl_by_sig["Mid: intransitive"].count == 1

    cmp = compare_valency("ἀκούω", {"Classical": classical, "Koine": koine_db}, max_examples=2)
    assert cmp.profiles["Classical"].total_occurrences == 10
    assert cmp.profiles["Koine"].total_occurrences == 10
    assert set(cmp.shared_frames) == {"Act: obj[Gen]", "Act: obj[Acc]", "Act: obl[περί+Gen]"}

    assert cmp.frame_matrix["Act: obj[Gen]"] == pytest.approx({"Classical": 0.6, "Koine": 0.1})
    assert cmp.frame_matrix["Act: obj[Acc]"] == pytest.approx({"Classical": 0.2, "Koine": 0.5})
    assert cmp.frame_matrix["Act: ccomp[ὅτι]"] == pytest.approx({"Classical": 0.0, "Koine": 0.3})
    assert cmp.frame_matrix["Act: obl[περί+Gen]"] == pytest.approx({"Classical": 0.1, "Koine": 0.1})

    # Identical 0.1 vs 0.1 frame is NOT divergent.
    div_by_sig = {row["signature"]: row for row in cmp.divergent_frames}
    assert "Act: obl[περί+Gen]" not in div_by_sig

    # Hand-computed exact G2 and ranking!
    g2_gen = _exact_g2_2x2(6, 10, 1, 10)
    g2_hoti = _exact_g2_2x2(0, 10, 3, 10)
    g2_acc = _exact_g2_2x2(2, 10, 5, 10)
    assert div_by_sig["Act: obj[Gen]"]["g2"] == pytest.approx(g2_gen, rel=1e-12)
    assert div_by_sig["Act: obj[Gen]"]["max_share_delta"] == pytest.approx(0.5)
    assert div_by_sig["Act: obj[Gen]"]["max_source"] == "Classical"
    assert div_by_sig["Act: obj[Gen]"]["min_source"] == "Koine"
    assert div_by_sig["Act: ccomp[ὅτι]"]["g2"] == pytest.approx(g2_hoti, rel=1e-12)
    assert div_by_sig["Act: obj[Acc]"]["g2"] == pytest.approx(g2_acc, rel=1e-12)
    # Top divergent frame is Act: obj[Gen] (highest G2 ~5.937 > ~4.661 > ~2.017).
    assert cmp.divergent_frames[0]["signature"] == "Act: obj[Gen]"
    assert cmp.divergent_frames[1]["signature"] == "Act: ccomp[ὅτι]"

    # JSON round-trip succeeds cleanly.
    assert json.loads(json.dumps(cmp.to_dict()))["lemma"] == "ἀκούω"


def test_valency_word_order_invariance_and_three_way_comparison() -> None:
    """Free word order must yield identical canonical frame signatures, and 3-way G2 works."""
    s_order_a = _ud_sent(
        "s_a",
        [
            (1, "ἔδωκε", "δίδωμι", "VERB", "v3saia---", "Voice=Act", 0, "root"),
            (2, "ἀνδρί", "ἀνήρ", "NOUN", "n-s---md-", "Case=Dat", 1, "iobj"),
            (3, "δῶρον", "δῶρον", "NOUN", "n-s---na-", "Case=Acc", 1, "obj"),
        ],
    )
    s_order_b = _ud_sent(
        "s_b",
        [
            (1, "δῶρον", "δῶρον", "NOUN", "n-s---na-", "Case=Acc", 3, "obj"),
            (2, "ἀνδρί", "ἀνήρ", "NOUN", "n-s---md-", "Case=Dat", 3, "iobj"),
            (3, "ἔδωκε", "δίδωμι", "VERB", "v3saia---", "Voice=Act", 0, "root"),
        ],
    )
    prof = profile_valency([s_order_a, s_order_b], "δίδωμι")
    assert prof.total_occurrences == 2
    assert len(prof.frames) == 1
    assert prof.frames[0].signature == "Act: obj[Acc] + iobj[Dat]"
    assert prof.frames[0].count == 2

    # 3-way comparison (df=2 -> p = exp(-G2 / 2)).
    cmp3 = compare_valency(
        "ἀκούω",
        {
            "Archaic": [_akouo_frame_sentence(f"a{i}", "gen") for i in range(4)],
            "Classical": [_akouo_frame_sentence(f"c{i}", "gen") for i in range(2)]
            + [_akouo_frame_sentence(f"c2_{i}", "acc") for i in range(2)],
            "Koine": [_akouo_frame_sentence(f"k{i}", "acc") for i in range(4)],
        },
    )
    top = cmp3.divergent_frames[0]
    assert top["df"] == 2
    assert top["p_value"] == pytest.approx(math.exp(-top["g2"] / 2.0), rel=1e-12)


# ── 5. Real Cached UD Perseus CoNLL-U Verification ────────────────────────


@pytest.mark.skipif(not _PERSEUS_DEV.exists(), reason="cached UD Perseus dev CoNLL-U not present")
def test_live_ud_perseus_dev_patterns_and_valency() -> None:
    """Verify structural queries and valency profiling against real UD Ancient Greek-Perseus dev."""
    ga_hits = search_syntax(_PERSEUS_DEV, "@genitive_absolute", limit=0)
    assert len(ga_hits) == 125
    assert all("participle" in m.bindings and "subject" in m.bindings for m in ga_hits)
    assert all("Case=Gen" in m.bindings["participle"]["feats"] for m in ga_hits)
    assert all("Case=Gen" in m.bindings["subject"]["feats"] for m in ga_hits)

    art_inf = search_syntax(_PERSEUS_DEV, "@articular_infinitive", limit=0)
    assert len(art_inf) == 56
    assert all("VerbForm=Inf" in m.bindings["infinitive"]["feats"] for m in art_inf)

    aci = search_syntax(_PERSEUS_DEV, "@accusative_infinitive", limit=0)
    assert len(aci) == 76

    dat_inst = search_syntax(_PERSEUS_DEV, "@dative_instrumental", limit=0)
    assert len(dat_inst) == 235

    vprep = search_syntax(_PERSEUS_DEV, "@verb_with_preposition", limit=10)
    assert len(vprep) == 10
    assert all("prep" in m.bindings for m in vprep)

    prof_poieo = profile_valency(_PERSEUS_DEV, "ποιέω", max_examples=2, label="Perseus-dev")
    assert prof_poieo.total_occurrences == 71
    assert prof_poieo.voice_counts["Act"] > 0 and prof_poieo.voice_counts["Mid"] > 0
    assert any(f.signature == "Mid: obj[Acc]" for f in prof_poieo.frames)

    if _PROIEL_DEV.exists():
        cmp_lego = compare_valency("λέγω", {"Perseus": _PERSEUS_DEV, "PROIEL": _PROIEL_DEV})
        assert cmp_lego.profiles["Perseus"].total_occurrences == 70
        assert cmp_lego.profiles["PROIEL"].total_occurrences == 176
        assert cmp_lego.divergent_frames[0]["g2"] > 20.0


def test_sqlite_index_scan_parity_duplicate_keys_comma_whitespace_and_case(
    tmp_path: Path,
) -> None:
    """Indexed search must exactly match full scan on duplicate keys, spaced commas, and casing."""
    cases: list[tuple[str, str, list[str]]] = [
        (
            "dup_keys",
            "Case=Nom|Case=Acc",
            [
                "Case=Nom",
                "Case=Acc",
                "Case=NOM",
                "Case=acc",
                "upos=VERB > [Case=Nom]",
                "upos=VERB > [Case=Acc]",
            ],
        ),
        (
            "dup_mixed_case_keys",
            "Case=Nom|case=Acc",
            ["Case=Nom", "Case=Acc", "upos=VERB > [Case=NOM]"],
        ),
        (
            "comma_whitespace",
            "Case=Nom, Acc",
            [
                "Case=Nom",
                "Case=Acc",
                "Case=NOM",
                "Case=acc",
                "upos=VERB > [Case=Acc]",
                "upos=VERB > [Case=NOM]",
            ],
        ),
        (
            "single_canonical",
            "Case=Nom",
            ["Case=NOM", "Case=nom", "Case=Nom", "upos=VERB > [Case=NOM]"],
        ),
        (
            "single_lowercase_row",
            "Case=dat",
            ["Case=Dat", "Case=DAT", "Case=dat", "upos=VERB > [Case=Dat]"],
        ),
    ]

    for label, feats_str, queries in cases:
        doc = Document(
            id=f"doc_{label}",
            script_id="greek",
            tokens=[
                Token(
                    "λόγος",
                    TokenKind.WORD,
                    position=0,
                    annotations={
                        "lemma": "λόγος",
                        "upos": "NOUN",
                        "feats": feats_str,
                        "head": 2,
                        "deprel": "nsubj",
                    },
                ),
                Token(
                    "εἶπεν",
                    TokenKind.WORD,
                    position=1,
                    annotations={
                        "lemma": "λέγω",
                        "upos": "VERB",
                        "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
                        "head": 0,
                        "deprel": "root",
                    },
                ),
            ],
            lines=[[0, 1]],
        )
        db_path = tmp_path / f"{label}.sqlite"
        db.to_sqlite(Corpus([doc], script_id="greek"), db_path)
        st = build_syntactic_index(db_path)
        assert st["state"] == "current"

        for q in queries:
            idx_hits = search_syntax(db_path, q, limit=0, use_index=True)
            scan_hits = search_syntax(db_path, q, limit=0, use_index=False)
            assert idx_hits == scan_hits, f"index/scan mismatch for {label} query={q!r}"
            assert len(idx_hits) == 1, f"expected 1 hit for {label} query={q!r}"

        # Confirm non-matching case queries stay 0 in both modes.
        no_idx = search_syntax(db_path, "Case=Voc", limit=0, use_index=True)
        no_scan = search_syntax(db_path, "Case=Voc", limit=0, use_index=False)
        assert no_idx == no_scan == []

    # Verify COLLATE NOCASE single-value lookup still uses the idx_syntactic_morph B-tree index.
    single_db = tmp_path / "single_canonical.sqlite"
    with sqlite3.connect(single_db) as conn:
        plan = " ".join(
            r[3]
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT doc_id, sentence_id FROM syntactic_tokens "
                "WHERE upos = 'NOUN' AND case_val IN ('NOM')"
            ).fetchall()
        )
        assert "idx_syntactic_morph" in plan


def test_syntactic_index_portable_semantics_version_across_unicode(tmp_path: Path) -> None:
    """Prebuilt syntactic indexes stay current across Python Unicode database versions."""
    doc = Document(
        id="portable_1",
        script_id="greek",
        tokens=[
            Token(
                "τοῦ",
                TokenKind.WORD,
                position=0,
                annotations={
                    "lemma": "ὁ",
                    "upos": "DET",
                    "feats": "Case=Gen|Gender=Neut|Number=Sing",
                    "head": 2,
                    "deprel": "det",
                },
            ),
            Token(
                "ἀπολέσαι",
                TokenKind.WORD,
                position=1,
                annotations={
                    "lemma": "ἀπόλλυμι",
                    "upos": "VERB",
                    "feats": "Tense=Past|VerbForm=Inf|Voice=Act",
                    "head": 0,
                    "deprel": "root",
                },
            ),
        ],
        lines=[[0, 1]],
    )
    db_path = tmp_path / "portable.sqlite"
    db.to_sqlite(Corpus([doc], script_id="greek"), db_path)
    st = build_syntactic_index(db_path)
    assert st["state"] == "current"
    assert st["semantics_version"] == "syntactic-2;fold=greek-nfd-v1"

    # Legacy Python-version-stamped v2 databases remain current across Python 3.10-3.14.
    for legacy_stamp in (
        "syntactic-2;unicode=13.0.0",
        "syntactic-2;unicode=15.0.0",
        "syntactic-2;unicode=15.1.0",
        "syntactic-2;unicode=16.0.0",
    ):
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "UPDATE syntactic_index_state SET semantics_version = ? WHERE id = 1",
                (legacy_stamp,),
            )
        st_leg = syntactic_index_status(db_path)
        assert st_leg["state"] == "current", f"expected current for {legacy_stamp}: {st_leg}"

    # Future or mismatched storage semantics versions still invalidate cleanly.
    for stale_stamp in ("syntactic-1;unicode=15.1.0", "syntactic-3;fold=greek-nfd-v1", "bogus"):
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "UPDATE syntactic_index_state SET semantics_version = ? WHERE id = 1",
                (stale_stamp,),
            )
        st_stale = syntactic_index_status(db_path)
        assert st_stale["state"] == "stale", f"expected stale for {stale_stamp}: {st_stale}"


def test_correlated_exists_uses_sentence_index(tmp_path: Path) -> None:
    """Correlated child EXISTS subqueries must probe idx_syntactic_sent, never a global lemma index."""
    from aegean.greek.syntactic_search import _node_sql_predicates, parse_syntax_query

    doc = Document(
        id="plan_1",
        script_id="greek",
        tokens=[
            Token(
                "τοῦ",
                TokenKind.WORD,
                position=0,
                annotations={
                    "lemma": "ὁ",
                    "upos": "DET",
                    "feats": "Case=Gen|Gender=Neut|Number=Sing",
                    "head": 2,
                    "deprel": "det",
                },
            ),
            Token(
                "ἀπολέσαι",
                TokenKind.WORD,
                position=1,
                annotations={
                    "lemma": "ἀπόλλυμι",
                    "upos": "VERB",
                    "feats": "Tense=Past|VerbForm=Inf|Voice=Act",
                    "head": 0,
                    "deprel": "root",
                },
            ),
        ],
        lines=[[0, 1]],
    )
    db_path = tmp_path / "plan.sqlite"
    db.to_sqlite(Corpus([doc], script_id="greek"), db_path)
    assert build_syntactic_index(db_path)["state"] == "current"

    node = parse_syntax_query("@articular_infinitive")
    rc, rp = _node_sql_predicates("t", node, multival_cols=frozenset())
    cc, cp = _node_sql_predicates("c0", node.children[0], multival_cols=frozenset())
    sql = (
        "EXPLAIN QUERY PLAN SELECT t.doc_id, t.sentence_id FROM syntactic_tokens AS t "
        "WHERE "
        + " AND ".join(rc)
        + " AND EXISTS (SELECT 1 FROM syntactic_tokens AS c0 INDEXED BY idx_syntactic_sent "
        "WHERE c0.doc_id = t.doc_id AND c0.sentence_id = t.sentence_id "
        "AND c0.head = t.sent_idx AND "
        + " AND ".join(cc)
        + ")"
    )
    with sqlite3.connect(db_path) as conn:
        conn.execute("ANALYZE")
        plan_rows = [r[3] for r in conn.execute(sql, [*rp, *cp]).fetchall()]
    plan_text = " | ".join(plan_rows)
    assert "idx_syntactic_sent" in plan_text
    assert "idx_syntactic_lemma_upos" not in plan_text
    assert len(search_syntax(db_path, "@articular_infinitive", use_index=True)) == 1


def test_prebuilt_syntactic_corpora_offline_cached_cli_and_browser(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Pre-parsed syntax DB helpers enforce strict offline mode and integrate with CLI & browser."""
    import json

    from aegean import data, greek
    from aegean.browser._workspace import syntax_patterns_payload, syntax_search_payload

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    # Empty cache: zero network, clean status and strict offline errors.
    assert set(greek.PREBUILT_SYNTACTIC_CORPORA) == {
        "nt-syntax",
        "lxx-syntax",
        "classical-core-syntax",
        "apostolic-fathers-syntax",
        "patristic-core-syntax",
        "hellenistic-imperial-syntax",
    }
    for meta in greek.PREBUILT_SYNTACTIC_CORPORA.values():
        ds = str(meta["dataset"])
        assert ds in data._REMOTE
        spec = data._REMOTE[ds]
        assert spec.extract is True
        assert len(spec.sha256) == 64
        assert "/syntax-db-v1/" in spec.url or "/syntax-db-v2/" in spec.url
    st_empty = greek.syntax_db_status()
    assert all(not entry["installed"] for entry in st_empty.values())
    with pytest.raises(FileNotFoundError, match="offline=True"):
        greek.syntax_db_path("nt-syntax", offline=True)
    for bad in ("", "   ", "unknown-syntax-db", "../etc/passwd"):
        with pytest.raises(ValueError):
            greek.syntax_db_path(bad, offline=True)

    # Hostile corrupt non-SQLite stub in cache must not be treated as installed.
    nt_dir = data.cache_dir() / "nt-syntax-db"
    nt_dir.mkdir(parents=True)
    corrupt_stub = nt_dir / "nt-syntax.db"
    corrupt_stub.write_bytes(b"not a real sqlite file")
    assert greek.syntax_db_status()["nt-syntax"]["installed"] is False
    with pytest.raises(FileNotFoundError):
        greek.syntax_db_path("nt-syntax", offline=True)
    corrupt_stub.unlink()

    # Stage real indexed SQLite DBs for nt-syntax and lxx-syntax in cache.
    def _make_prebuilt(dest_dir: Path, db_name: str, doc_id: str, prep: str) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        doc = Document(
            id=doc_id,
            script_id="greek",
            tokens=[
                Token(
                    "πιστεύω",
                    TokenKind.WORD,
                    position=0,
                    annotations={
                        "lemma": "πιστεύω",
                        "upos": "VERB",
                        "feats": "Mood=Ind|Number=Sing|Person=1|Tense=Pres|VerbForm=Fin|Voice=Act",
                        "head": 0,
                        "deprel": "root",
                        "dependency_sentence_id": "s1",
                        "dependency_index": "1",
                    },
                ),
                Token(
                    prep,
                    TokenKind.WORD,
                    position=1,
                    annotations={
                        "lemma": prep,
                        "upos": "ADP",
                        "feats": "",
                        "head": 3,
                        "deprel": "case",
                        "dependency_sentence_id": "s1",
                        "dependency_index": "2",
                    },
                ),
                Token(
                    "αὐτόν",
                    TokenKind.WORD,
                    position=2,
                    annotations={
                        "lemma": "αὐτός",
                        "upos": "PRON",
                        "feats": "Case=Acc|Gender=Masc|Number=Sing",
                        "head": 1,
                        "deprel": "obl",
                        "dependency_sentence_id": "s1",
                        "dependency_index": "3",
                    },
                ),
                Token(
                    "τοῦ",
                    TokenKind.WORD,
                    position=3,
                    annotations={
                        "lemma": "ὁ",
                        "upos": "DET",
                        "feats": "Case=Gen|Gender=Neut|Number=Sing",
                        "head": 5,
                        "deprel": "det",
                        "dependency_sentence_id": "s1",
                        "dependency_index": "4",
                    },
                ),
                Token(
                    "ἀπολέσαι",
                    TokenKind.WORD,
                    position=4,
                    annotations={
                        "lemma": "ἀπόλλυμι",
                        "upos": "VERB",
                        "feats": "Tense=Past|VerbForm=Inf|Voice=Act",
                        "head": 1,
                        "deprel": "advcl",
                        "dependency_sentence_id": "s1",
                        "dependency_index": "5",
                    },
                ),
            ],
            lines=[[0, 1, 2, 3, 4]],
        )
        p = dest_dir / db_name
        db.to_sqlite(Corpus([doc], script_id="greek"), p)
        assert build_syntactic_index(p)["state"] == "current"
        (dest_dir / "manifest.json").write_text(
            json.dumps({"documents": 1, "sentences": 1, "model_id": "grc-joint-v4"}),
            encoding="utf-8",
        )
        return p

    nt_db = _make_prebuilt(nt_dir, "nt-syntax.db", "John 1", "εἰς")
    lxx_db = _make_prebuilt(data.cache_dir() / "lxx-syntax-db", "lxx-syntax.db", "Gen 15", "ἐν")

    # Alias resolution + status inspection.
    assert greek.syntax_db_path("nt-syntax", offline=True) == nt_db
    assert greek.syntax_db_path("NT-SYNTAX-DB", offline=True) == nt_db
    assert greek.syntax_db_path("lxx-syntax", offline=True) == lxx_db
    st_ready = greek.syntax_db_status()
    assert st_ready["nt-syntax"]["installed"] is True
    assert st_ready["nt-syntax"]["index_state"] == "current"
    assert st_ready["nt-syntax"]["indexed_tokens"] == 5
    assert st_ready["nt-syntax"]["documents"] == 1
    assert st_ready["classical-core-syntax"]["installed"] is False

    # Direct Python API transparent resolution.
    hits = greek.search_syntax("nt-syntax", "@articular_infinitive", offline=True)
    assert len(hits) == 1 and hits[0].doc_id == "John 1"
    comp = greek.compare_valency(
        "πιστεύω", {"NT": "nt-syntax", "LXX": "lxx-syntax"}, offline=True
    )
    assert comp.profiles["NT"].total_occurrences == 1
    assert comp.profiles["LXX"].total_occurrences == 1
    assert comp.profiles["NT"].frames[0].signature == "Act: obl[εἰς+Acc]"
    assert comp.profiles["LXX"].frames[0].signature == "Act: obl[ἐν+Acc]"

    # Browser workspace integration.
    pat_payload = syntax_patterns_payload()
    assert pat_payload["prebuilt_corpora"]["nt-syntax"]["installed"] is True
    web_hits = syntax_search_payload("@articular_infinitive", target="nt-syntax", offline=True)
    assert web_hits["count"] == 1
    assert web_hits["target"] == "nt-syntax"
    assert web_hits["hits"][0]["doc_index"] == 0

    # CLI integration (--list-corpora, --offline syntax-search, --offline valency).
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from aegean.cli import _build_app

    app = _build_app()
    runner = CliRunner()
    res_list = runner.invoke(app, ["greek", "syntax-search", "--list-corpora", "--json"])
    assert res_list.exit_code == 0, res_list.output
    listed = json.loads(res_list.output)
    by_key = {row["key"]: row for row in listed}
    assert by_key["nt-syntax"]["installed"] is True
    assert by_key["classical-core-syntax"]["installed"] is False

    res_search = runner.invoke(
        app,
        ["greek", "syntax-search", "@articular_infinitive", "--source", "nt-syntax", "--offline", "--json"],
    )
    assert res_search.exit_code == 0, res_search.output
    assert json.loads(res_search.output)["count"] == 1

    res_val = runner.invoke(
        app,
        ["greek", "valency", "πιστεύω", "--source", "NT=nt-syntax", "--source", "LXX=lxx-syntax", "--offline", "--json"],
    )
    assert res_val.exit_code == 0, res_val.output
    val_json = json.loads(res_val.output)
    assert val_json["profiles"]["NT"]["total_occurrences"] == 1
    assert val_json["profiles"]["LXX"]["total_occurrences"] == 1

    res_missing = runner.invoke(
        app,
        ["greek", "syntax-search", "@articular_infinitive", "--source", "classical-core-syntax", "--offline"],
    )
    assert res_missing.exit_code != 0
