"""Tests for zero-dependency Greek SVG dependency and clause-indentation diagrams."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

import pytest

from aegean.greek._joint_types import SentenceAnalysis
from aegean.greek.confidence import ConfidenceResult, TokenConfidence
from aegean.greek.diagrams import (
    ClauseNode,
    SentenceDiagram,
    build_clause_tree,
    diagram_sentence,
    render_clause_diagram_svg,
    render_clause_diagram_text,
    render_dependency_svg,
    render_sentence_html,
)
from aegean.greek.lemmatize import LemmaSource
from aegean.greek.pipeline import TokenRecord
from aegean.greek.syntax import DepToken, DepTree
from aegean.greek.ud import UDMiscEntry, UDSentence, UDToken

_SVG_NS = "{http://www.w3.org/2000/svg}"


def _parse_svg(svg_text: str) -> ET.Element:
    root = ET.fromstring(svg_text)
    assert root.tag == f"{_SVG_NS}svg"
    assert root.attrib.get("viewBox")
    assert float(root.attrib["width"]) > 0
    assert float(root.attrib["height"]) > 0
    return root


def _complex_sentence_dicts() -> list[dict[str, Any]]:
    """Complex multi-clause Classical Greek sentence covering all 5 clause types.

    Translation:
      "When the king heard [advcl, Gen. Abs.] that the enemies were approaching [ccomp],
       the general, whom all praised [acl:relcl], spoke [MAIN],
       and marshaled the soldiers [conj]."
    """
    return [
        {
            "index": 1,
            "text": "τοῦ",
            "lemma": "ὁ",
            "upos": "DET",
            "feats": "Case=Gen|Gender=Masc|Number=Sing",
            "head": 2,
            "deprel": "det",
            "gloss": "the",
        },
        {
            "index": 2,
            "text": "βασιλέως",
            "lemma": "βασιλεύς",
            "upos": "NOUN",
            "feats": "Case=Gen|Gender=Masc|Number=Sing",
            "head": 3,
            "deprel": "nsubj",
            "gloss": "king",
        },
        {
            "index": 3,
            "text": "ἀκούσαντος",
            "lemma": "ἀκούω",
            "upos": "VERB",
            "xpos": "v-sapamg-",
            "feats": "Case=Gen|Gender=Masc|Number=Sing|Tense=Past|VerbForm=Part|Voice=Act",
            "head": 15,
            "deprel": "advcl",
            "gloss": "having heard",
        },
        {
            "index": 4,
            "text": "ὅτι",
            "lemma": "ὅτι",
            "upos": "SCONJ",
            "feats": "_",
            "head": 7,
            "deprel": "mark",
            "gloss": "that",
        },
        {
            "index": 5,
            "text": "οἱ",
            "lemma": "ὁ",
            "upos": "DET",
            "feats": "Case=Nom|Gender=Masc|Number=Plur",
            "head": 6,
            "deprel": "det",
            "gloss": "the",
        },
        {
            "index": 6,
            "text": "πολέμιοι",
            "lemma": "πολέμιος",
            "upos": "NOUN",
            "feats": "Case=Nom|Gender=Masc|Number=Plur",
            "head": 7,
            "deprel": "nsubj",
            "gloss": "enemies",
        },
        {
            "index": 7,
            "text": "προσέρχονται",
            "lemma": "προσέρχομαι",
            "upos": "VERB",
            "feats": "Mood=Ind|Number=Plur|Person=3|Tense=Pres|VerbForm=Fin|Voice=Mid",
            "head": 3,
            "deprel": "ccomp",
            "gloss": "approach",
        },
        {
            "index": 8,
            "text": ",",
            "lemma": ",",
            "upos": "PUNCT",
            "feats": "_",
            "head": 3,
            "deprel": "punct",
        },
        {
            "index": 9,
            "text": "ὁ",
            "lemma": "ὁ",
            "upos": "DET",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head": 10,
            "deprel": "det",
            "gloss": "the",
        },
        {
            "index": 10,
            "text": "στρατηγὸς",
            "lemma": "στρατηγός",
            "upos": "NOUN",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head": 15,
            "deprel": "nsubj",
            "gloss": "general",
        },
        {
            "index": 11,
            "text": ",",
            "lemma": ",",
            "upos": "PUNCT",
            "feats": "_",
            "head": 14,
            "deprel": "punct",
        },
        {
            "index": 12,
            "text": "ὃν",
            "lemma": "ὅς",
            "upos": "PRON",
            "feats": "Case=Acc|Gender=Masc|Number=Sing",
            "head": 14,
            "deprel": "obj",
            "gloss": "whom",
        },
        {
            "index": 13,
            "text": "πάντες",
            "lemma": "πᾶς",
            "upos": "ADJ",
            "feats": "Case=Nom|Gender=Masc|Number=Plur",
            "head": 14,
            "deprel": "nsubj",
            "gloss": "all",
        },
        {
            "index": 14,
            "text": "ἐπήνουν",
            "lemma": "ἐπαινέω",
            "upos": "VERB",
            "xpos": "v3piia---",
            "feats": "Aspect=Imp|Mood=Ind|Number=Plur|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            "head": 10,
            "deprel": "acl:relcl",
            "gloss": "praised",
        },
        {
            "index": 15,
            "text": "εἶπεν",
            "lemma": "λέγω",
            "upos": "VERB",
            "xpos": "v3saia---",
            "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            "head": 0,
            "deprel": "root",
            "gloss": "spoke",
        },
        {
            "index": 16,
            "text": "καὶ",
            "lemma": "καί",
            "upos": "CCONJ",
            "feats": "_",
            "head": 19,
            "deprel": "cc",
            "gloss": "and",
        },
        {
            "index": 17,
            "text": "τοὺς",
            "lemma": "ὁ",
            "upos": "DET",
            "feats": "Case=Acc|Gender=Masc|Number=Plur",
            "head": 18,
            "deprel": "det",
            "gloss": "the",
        },
        {
            "index": 18,
            "text": "στρατιώτας",
            "lemma": "στρατιώτης",
            "upos": "NOUN",
            "feats": "Case=Acc|Gender=Masc|Number=Plur",
            "head": 19,
            "deprel": "obj",
            "gloss": "soldiers",
        },
        {
            "index": 19,
            "text": "ἔταξεν",
            "lemma": "τάσσω",
            "upos": "VERB",
            "xpos": "v3saia---",
            "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
            "head": 15,
            "deprel": "conj",
            "gloss": "marshaled",
        },
        {
            "index": 20,
            "text": ".",
            "lemma": ".",
            "upos": "PUNCT",
            "feats": "_",
            "head": 15,
            "deprel": "punct",
        },
    ]


@dataclass(frozen=True)
class _DuckConstruction:
    label: str
    token_indices: tuple[int, ...]
    smyth_ref: str = ""
    bdf_ref: str = ""
    category: str = ""
    head_index: int | None = None


def _simple_sentence_analysis() -> SentenceAnalysis:
    return SentenceAnalysis(
        tokens=("ὁ", "λόγος", "ἦν"),
        upos=("DET", "NOUN", "VERB"),
        xpos=("l-s---mn-", "n-s---mn-", "v3siia---"),
        feats=(
            "Case=Nom|Gender=Masc|Number=Sing",
            "Case=Nom|Gender=Masc|Number=Sing",
            "Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
        ),
        head=(2, 3, 0),
        deprel=("det", "nsubj", "root"),
        lemma=("ὁ", "λόγος", "εἰμί"),
        upos_prob=(0.99, 0.94, 0.62),
        lemma_script_prob=(0.99, 0.96, 0.88),
    )


# ---------------------------------------------------------------------------
# 1. Input normalization across all 5 sentence representations
# ---------------------------------------------------------------------------


def test_accepts_all_sentence_representations_with_parity() -> None:
    sa = _simple_sentence_analysis()

    ud_sent = UDSentence(
        sent_id="jn1.1",
        text="ὁ λόγος ἦν",
        tokens=(
            UDToken(
                id=1,
                form="ὁ",
                lemma="ὁ",
                upos="DET",
                xpos="l-s---mn-",
                feats="Case=Nom|Gender=Masc|Number=Sing",
                head=2,
                deprel="det",
                misc=(UDMiscEntry("Gloss", "the"),),
            ),
            UDToken(
                id=2,
                form="λόγος",
                lemma="λόγος",
                upos="NOUN",
                xpos="n-s---mn-",
                feats="Case=Nom|Gender=Masc|Number=Sing",
                head=3,
                deprel="nsubj",
                misc=(UDMiscEntry("Gloss", "word"),),
            ),
            UDToken(
                id=3,
                form="ἦν",
                lemma="εἰμί",
                upos="VERB",
                xpos="v3siia---",
                feats="Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
                head=0,
                deprel="root",
                misc=(UDMiscEntry("Gloss", "was"),),
            ),
        ),
    )

    dep_tree = DepTree(
        tokens=(
            DepToken(id=1, form="ὁ", lemma="ὁ", upos="DET", head=2, relation="det", postag="l-s---mn-"),
            DepToken(id=2, form="λόγος", lemma="λόγος", upos="NOUN", head=3, relation="nsubj", postag="n-s---mn-"),
            DepToken(id=3, form="ἦν", lemma="εἰμί", upos="VERB", head=0, relation="root", postag="v3siia---"),
        )
    )

    records = [
        TokenRecord(
            sentence=0,
            index=1,
            text="ὁ",
            upos="DET",
            lemma="ὁ",
            lemma_source=LemmaSource.NEURAL_LOOKUP,
            head=2,
            relation="det",
            xpos="l-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
        ),
        TokenRecord(
            sentence=0,
            index=2,
            text="λόγος",
            upos="NOUN",
            lemma="λόγος",
            lemma_source=LemmaSource.NEURAL_LOOKUP,
            head=3,
            relation="nsubj",
            xpos="n-s---mn-",
            feats="Case=Nom|Gender=Masc|Number=Sing",
        ),
        TokenRecord(
            sentence=0,
            index=3,
            text="ἦν",
            upos="VERB",
            lemma="εἰμί",
            lemma_source=LemmaSource.NEURAL_LOOKUP,
            head=0,
            relation="root",
            xpos="v3siia---",
            feats="Aspect=Imp|Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
        ),
    ]

    # Browser token dicts use global document `id` alongside 1-based `head_sent`.
    browser_dicts = [
        {
            "id": 40,
            "text": "ὁ",
            "lemma": "ὁ",
            "upos": "DET",
            "xpos": "l-s---mn-",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head_sent": 2,
            "relation": "det",
            "gloss": "the",
        },
        {
            "id": 41,
            "text": "λόγος",
            "lemma": "λόγος",
            "upos": "NOUN",
            "xpos": "n-s---mn-",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head_sent": 3,
            "relation": "nsubj",
            "gloss": "word",
        },
        {
            "id": 42,
            "text": "ἦν",
            "lemma": "εἰμί",
            "upos": "VERB",
            "xpos": "v3siia---",
            "feats": {"Mood": "Ind", "Number": "Sing", "Person": "3", "Tense": "Past", "Aspect": "Imp", "VerbForm": "Fin", "Voice": "Act"},
            "head_sent": 0,
            "relation": "root",
            "gloss": "was",
        },
    ]

    for inp in (sa, ud_sent, dep_tree, records, browser_dicts, {"tokens": browser_dicts}):
        svg = render_dependency_svg(inp, show_glosses=True)
        root = _parse_svg(svg)
        tok_groups = [
            el
            for el in root.iter(f"{_SVG_NS}g")
            if "aegean-token" in el.attrib.get("class", "").split()
        ]
        assert len(tok_groups) == 3
        assert [g.attrib["data-token-index"] for g in tok_groups] == ["1", "2", "3"]
        assert [g.attrib["data-head"] for g in tok_groups] == ["2", "3", "0"]
        assert [g.attrib["data-relation"] for g in tok_groups] == ["det", "nsubj", "root"]
        assert "Nom.Sg.M" in svg
        assert "Impf.Act.Ind.3S" in svg

        clauses = build_clause_tree(inp)
        assert len(clauses) == 1
        assert clauses[0].relation == "MAIN"
        assert clauses[0].head_index == 3
        assert clauses[0].text == "ὁ λόγος ἦν"


def test_unparsed_token_records_render_cleanly() -> None:
    records = [
        TokenRecord(0, 1, "μῆνιν", "NOUN", "μῆνις", LemmaSource.SEED),
        TokenRecord(0, 2, "ἄειδε", "VERB", "ἀείδω", LemmaSource.SEED),
        TokenRecord(0, 3, "θεά", "NOUN", "θεά", LemmaSource.SEED),
    ]
    diag = diagram_sentence(records)
    assert diag.token_count == 3
    assert diag.has_dependencies is False
    _parse_svg(diag.dependency_svg)
    _parse_svg(diag.clause_svg)
    assert len(diag.clauses) == 1
    assert diag.clauses[0].head_index == 2  # picks VERB as fallback head
    assert diag.clauses[0].text == "μῆνιν ἄειδε θεά"


# ---------------------------------------------------------------------------
# 2. SVG themes, constructions, uncertainty rings, non-projective arcs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("theme", ["light", "dark", "print"])
def test_dependency_and_clause_svgs_valid_xml_across_themes(theme: str) -> None:
    sent = _complex_sentence_dicts()
    constructions = [
        _DuckConstruction(
            label="Genitive Absolute",
            token_indices=(1, 2, 3),
            smyth_ref="Smyth §2070",
            bdf_ref="§423",
            category="participle",
            head_index=3,
        ),
        {
            "label": "Indirect Statement (ὅτι)",
            "token_indices": [4, 5, 6, 7],
            "smyth_ref": "2577",
            "category": "clause",
            "head_index": 7,
        },
        # Overlapping outer span to verify non-overlapping bracket lane stacking
        {
            "label": "Preposed Background Frame",
            "token_indices": [1, 2, 3, 4, 5, 6, 7],
            "category": "discourse",
        },
        # Discontinuous span to verify member tick marks
        {
            "label": "Subject + Main Verb",
            "token_indices": [10, 15],
            "category": "clause",
        },
    ]

    dep_svg = render_dependency_svg(
        sent,
        constructions=constructions,
        theme=theme,  # type: ignore[arg-type]
        show_lemmas=True,
        show_morph=True,
        show_glosses=True,
        show_constructions=True,
        title="Xenophon-style Period",
    )
    dep_root = _parse_svg(dep_svg)
    assert dep_root.attrib["data-theme"] == theme
    assert "Genitive Absolute (Smyth §2070; BDF §423)" in dep_svg
    assert "Indirect Statement (ὅτι) (Smyth §2577)" in dep_svg
    assert "Aor.Act.Part.Gen.Sg.M" in dep_svg
    assert "Aor.Act.Ind.3S" in dep_svg

    # Every marker-end url(#id) must match a real <marker id="..."> in <defs>.
    defined_markers = {el.attrib["id"] for el in dep_root.iter(f"{_SVG_NS}marker")}
    assert defined_markers
    used_markers = set(re.findall(r'marker-end="url\(#([^)]+)\)"', dep_svg))
    assert used_markers
    assert used_markers <= defined_markers

    # Overlapping construction brackets must occupy distinct vertical lanes.
    const_groups = [
        el
        for el in dep_root.iter(f"{_SVG_NS}g")
        if "aegean-construction" in el.attrib.get("class", "").split()
    ]
    assert len(const_groups) == 4
    bracket_y_positions = set()
    for grp in const_groups:
        txt = grp.find(f"{_SVG_NS}text")
        assert txt is not None
        bracket_y_positions.add(float(txt.attrib["y"]))
    assert len(bracket_y_positions) >= 2

    clause_svg = render_clause_diagram_svg(
        sent,
        constructions=constructions,
        theme=theme,  # type: ignore[arg-type]
        title="Clause Structure",
    )
    clause_root = _parse_svg(clause_svg)
    assert clause_root.attrib["data-theme"] == theme
    assert "Genitive Absolute · Smyth §2070 · BDF §423" in clause_svg
    # Bold head verb <tspan font-weight="700"> present for clause heads.
    bold_heads = [
        el.text
        for el in clause_root.iter(f"{_SVG_NS}tspan")
        if el.attrib.get("font-weight") == "700"
    ]
    assert {"εἶπεν", "ἀκούσαντος", "προσέρχονται", "ἐπήνουν", "ἔταξεν"} <= set(bold_heads)


def test_calibrated_uncertainty_highlighting() -> None:
    # 1. SentenceAnalysis with legacy upos_prob (token 3 = 0.62 < 0.80)
    sa = _simple_sentence_analysis()
    svg_sa = render_dependency_svg(sa, highlight_uncertainty_below=0.80)
    root_sa = _parse_svg(svg_sa)
    uncertain = [
        el.attrib["data-token-index"]
        for el in root_sa.iter(f"{_SVG_NS}g")
        if el.attrib.get("data-uncertain") == "true"
    ]
    assert uncertain == ["3"]
    assert "conf 62%" in svg_sa

    # 2. Schema-2 TokenConfidence on SentenceAnalysis
    cal_id = "a" * 64
    low_res = ConfidenceResult(
        task="lemma",
        value=0.55,
        calibration_id=cal_id,
        scope="exact",
        model="grc-joint-v4",
        n=500,
        ece=0.02,
    )
    high_res = ConfidenceResult(
        task="upos",
        value=0.97,
        calibration_id=cal_id,
        scope="exact",
        model="grc-joint-v4",
        n=500,
        ece=0.01,
    )
    sa_v2 = SentenceAnalysis(
        tokens=("ὁ", "λόγος"),
        upos=("DET", "NOUN"),
        xpos=("l-s---mn-", "n-s---mn-"),
        feats=("Case=Nom|Gender=Masc|Number=Sing", "Case=Nom|Gender=Masc|Number=Sing"),
        head=(2, 0),
        deprel=("det", "root"),
        lemma=("ὁ", "λόγος"),
        token_confidences=(
            TokenConfidence(index=1, upos=high_res),
            TokenConfidence(index=2, upos=high_res, lemma=low_res),
        ),
    )
    svg_v2 = render_dependency_svg(sa_v2, highlight_uncertainty_below=0.75)
    root_v2 = _parse_svg(svg_v2)
    unc_v2 = [
        el.attrib["data-token-index"]
        for el in root_v2.iter(f"{_SVG_NS}g")
        if el.attrib.get("data-uncertain") == "true"
    ]
    assert unc_v2 == ["2"]
    assert "conf 55%" in svg_v2

    # 3. Browser token dicts with confidence_pos / uncertainty_score
    browser_toks = [
        {"text": "μῆνιν", "upos": "NOUN", "head_sent": 2, "relation": "obj", "confidence_pos": 0.96},
        {"text": "ἄειδε", "upos": "VERB", "head_sent": 0, "relation": "root", "uncertainty_score": 0.35},
    ]
    svg_b = render_dependency_svg(browser_toks, highlight_uncertainty_below=0.75)
    root_b = _parse_svg(svg_b)
    unc_b = [
        el.attrib["data-token-index"]
        for el in root_b.iter(f"{_SVG_NS}g")
        if el.attrib.get("data-uncertain") == "true"
    ]
    assert unc_b == ["2"]
    assert "conf 65%" in svg_b


def test_non_projective_crossing_arcs_do_not_overlap_labels() -> None:
    # Crossing arcs: 1 -> 3 (span 2) crosses 2 -> 4 (span 2), plus enclosing 5 -> 1 (span 4).
    crossing_sent = [
        {"text": "τῆς", "upos": "DET", "head": 3, "deprel": "det"},
        {"text": "πόλεως", "upos": "NOUN", "head": 4, "deprel": "nmod"},
        {"text": "σοφίας", "upos": "NOUN", "head": 5, "deprel": "obj"},
        {"text": "φύλαξ", "upos": "NOUN", "head": 5, "deprel": "nsubj"},
        {"text": "ἔστη", "upos": "VERB", "head": 0, "deprel": "root"},
    ]
    svg = render_dependency_svg(crossing_sent)
    root = _parse_svg(svg)

    # Extract relation pill bounding rects for crossing arcs (1->3) and (2->4).
    pill_y: dict[tuple[str, str], float] = {}
    for grp in root.iter(f"{_SVG_NS}g"):
        if "aegean-arc-label" in grp.attrib.get("class", "").split():
            key = (grp.attrib["data-dep-index"], grp.attrib["data-head-index"])
            rect = grp.find(f"{_SVG_NS}rect")
            assert rect is not None
            pill_y[key] = float(rect.attrib["y"])

    # Crossing arcs 1->3 and 2->4 must sit on different vertical lanes.
    assert pill_y[("1", "3")] != pill_y[("2", "4")]
    assert abs(pill_y[("1", "3")] - pill_y[("2", "4")]) >= 24.0
    # Enclosing arc 3->5 must clear inner arc 4->5 (smaller y = higher on screen).
    assert pill_y[("3", "5")] < pill_y[("4", "5")]


# ---------------------------------------------------------------------------
# 3. Clause-indentation hierarchy, depth, text outline, and .to_dict()
# ---------------------------------------------------------------------------


def test_complex_multi_clause_hierarchy_and_indentation() -> None:
    sent = _complex_sentence_dicts()
    constructions = [
        _DuckConstruction(
            label="Genitive Absolute",
            token_indices=(1, 2, 3),
            smyth_ref="Smyth §2070",
            bdf_ref="BDF §423",
            category="participle",
            head_index=3,
        ),
    ]
    roots = build_clause_tree(sent, constructions=constructions)

    # Top level has MAIN (`εἶπεν`) and coordinate `conj` (`ἔταξεν`) at depth 0.
    assert len(roots) == 2
    main_node, conj_node = roots

    assert isinstance(main_node, ClauseNode)
    assert main_node.relation == "MAIN"
    assert main_node.depth == 0
    assert main_node.head_index == 15
    assert main_node.head_form == "εἶπεν"
    assert main_node.head_lemma == "λέγω"
    assert main_node.head_upos == "VERB"
    assert main_node.token_indices == (9, 10, 15, 20)
    assert main_node.text == "ὁ στρατηγὸς εἶπεν."

    # Subordinate children of MAIN: advcl (depth 1) and acl:relcl (depth 1).
    assert len(main_node.children) == 2
    advcl_node, acl_node = main_node.children

    assert advcl_node.relation == "advcl"
    assert advcl_node.depth == 1
    assert advcl_node.head_index == 3
    assert advcl_node.token_indices == (1, 2, 3, 8)
    assert advcl_node.text == "τοῦ βασιλέως ἀκούσαντος,"
    assert advcl_node.constructions == ("Genitive Absolute · Smyth §2070 · BDF §423",)

    # Nested ccomp inside advcl at depth 2.
    assert len(advcl_node.children) == 1
    ccomp_node = advcl_node.children[0]
    assert ccomp_node.relation == "ccomp"
    assert ccomp_node.depth == 2
    assert ccomp_node.head_index == 7
    assert ccomp_node.token_indices == (4, 5, 6, 7)
    assert ccomp_node.text == "ὅτι οἱ πολέμιοι προσέρχονται"
    assert ccomp_node.children == ()

    # Relative clause attached to noun `στρατηγὸς` hangs under MAIN at depth 1.
    assert acl_node.relation == "acl:relcl"
    assert acl_node.depth == 1
    assert acl_node.head_index == 14
    assert acl_node.token_indices == (11, 12, 13, 14)
    assert acl_node.text == ", ὃν πάντες ἐπήνουν"

    # Coordinated main clause stays coordinate at depth 0.
    assert conj_node.relation == "conj"
    assert conj_node.depth == 0
    assert conj_node.head_index == 19
    assert conj_node.token_indices == (16, 17, 18, 19)
    assert conj_node.text == "καὶ τοὺς στρατιώτας ἔταξεν"

    # Every token 1..20 is owned by exactly one clause.
    def _collect_indices(nodes: tuple[ClauseNode, ...] | list[ClauseNode]) -> list[int]:
        acc: list[int] = []
        for nd in nodes:
            acc.extend(nd.token_indices)
            acc.extend(_collect_indices(nd.children))
        return acc

    assert sorted(_collect_indices(roots)) == list(range(1, 21))

    # to_dict() round-trips cleanly as JSON.
    payload = [r.to_dict() for r in roots]
    encoded = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded[0]["relation"] == "MAIN"
    assert decoded[0]["children"][0]["children"][0]["depth"] == 2

    # Text outline uses Unicode box-drawing connectors and includes badges.
    outline = render_clause_diagram_text(sent, constructions=constructions)
    lines = outline.splitlines()
    assert lines[0] == "[MAIN] ὁ στρατηγὸς εἶπεν."
    assert lines[1].startswith("├─ [advcl] τοῦ βασιλέως ἀκούσαντος,")
    assert "Genitive Absolute · Smyth §2070 · BDF §423" in lines[1]
    assert lines[2] == "│  └─ [ccomp] ὅτι οἱ πολέμιοι προσέρχονται"
    assert lines[3] == "└─ [acl:relcl] , ὃν πάντες ἐπήνουν"
    assert lines[4] == "[conj] καὶ τοὺς στρατιώτας ἔταξεν"

    outline_idx = render_clause_diagram_text(
        sent, constructions=constructions, include_indices=True
    )
    assert "[MAIN #15]" in outline_idx
    assert "[advcl #3]" in outline_idx
    assert "[4-7]" in outline_idx


def test_noun_coordination_does_not_create_spurious_clause() -> None:
    sent = [
        {"text": "ἄνδρες", "upos": "NOUN", "head": 4, "deprel": "nsubj"},
        {"text": "καὶ", "upos": "CCONJ", "head": 3, "deprel": "cc"},
        {"text": "γυναῖκες", "upos": "NOUN", "head": 1, "deprel": "conj"},
        {"text": "ἦλθον", "upos": "VERB", "head": 0, "deprel": "root"},
    ]
    roots = build_clause_tree(sent)
    assert len(roots) == 1
    assert roots[0].children == ()
    assert roots[0].token_indices == (1, 2, 3, 4)


def test_subordinate_clause_coordination_preserves_subordinate_depth() -> None:
    sent = [
        {"text": "ἐλθὼν", "upos": "VERB", "head": 4, "deprel": "advcl"},
        {"text": "καὶ", "upos": "CCONJ", "head": 3, "deprel": "cc"},
        {"text": "ἰδὼν", "upos": "VERB", "head": 1, "deprel": "conj"},
        {"text": "ἐνίκησεν", "upos": "VERB", "head": 0, "deprel": "root"},
    ]
    roots = build_clause_tree(sent)
    assert len(roots) == 1
    assert [c.relation for c in roots[0].children] == ["advcl", "conj"]
    assert [c.depth for c in roots[0].children] == [1, 1]


# ---------------------------------------------------------------------------
# 4. Hostile character XML-escaping & XSS safety
# ---------------------------------------------------------------------------


def test_xml_escaping_of_hostile_characters() -> None:
    hostile = "<script>alert(\"x&y\")</script>'test'\x00\x07"
    sent = [
        {
            "text": f"λόγος{hostile}",
            "lemma": f"λέγω&<{hostile}",
            "upos": "NOUN",
            "head": 2,
            "deprel": "nsubj<bad>&\"'",
            "gloss": hostile,
        },
        {
            "text": "εἶπεν",
            "lemma": "λέγω",
            "upos": "VERB",
            "head": 0,
            "deprel": "root",
            "gloss": "said & 'spoke'",
        },
    ]
    constructions = [
        {
            "label": f"Tag {hostile}",
            "token_indices": [1, 2],
            "smyth_ref": "§100 < & >",
        }
    ]
    dep_svg = render_dependency_svg(
        sent, constructions=constructions, show_glosses=True, title=f"Title {hostile}"
    )
    dep_root = _parse_svg(dep_svg)
    assert "<script>" not in dep_svg
    # Verify parsed text retains the escaped characters safely (minus XML-illegal control bytes).
    all_text = "".join(dep_root.itertext())
    assert "<script>alert(\"x&y\")</script>'test'" in all_text

    clause_svg = render_clause_diagram_svg(
        sent, constructions=constructions, title=f"Clause {hostile}"
    )
    _parse_svg(clause_svg)
    assert "<script>" not in clause_svg

    html_doc = render_sentence_html(
        sent, constructions=constructions, show_glosses=True, title=f"HTML {hostile}"
    )
    assert "<script>alert(" not in html_doc


# ---------------------------------------------------------------------------
# 5. Cycle-safety, self-loops, out-of-range heads, and multi-root sentences
# ---------------------------------------------------------------------------


def test_cycle_safety_and_malformed_head_guards() -> None:
    # Direct 2-cycle: 1 -> 2, 2 -> 1
    two_cycle = [
        {"text": "α", "upos": "VERB", "head": 2, "deprel": "advcl"},
        {"text": "β", "upos": "VERB", "head": 1, "deprel": "advcl"},
    ]
    roots = build_clause_tree(two_cycle)
    assert len(roots) >= 1
    seen: list[int] = []
    stack = list(roots)
    while stack:
        node = stack.pop()
        seen.extend(node.token_indices)
        stack.extend(node.children)
    assert sorted(seen) == [1, 2]
    _parse_svg(render_dependency_svg(two_cycle))
    _parse_svg(render_clause_diagram_svg(two_cycle))

    # 3-cycle + self-loop + out-of-range head
    pathological = [
        {"text": "α", "upos": "VERB", "head": 2, "deprel": "ccomp"},
        {"text": "β", "upos": "VERB", "head": 3, "deprel": "advcl"},
        {"text": "γ", "upos": "VERB", "head": 1, "deprel": "conj"},
        {"text": "δ", "upos": "NOUN", "head": 4, "deprel": "dep"},  # self-loop
        {"text": "ε", "upos": "NOUN", "head": 99, "deprel": "nmod"},  # out of range
    ]
    diag = diagram_sentence(pathological)
    _parse_svg(diag.dependency_svg)
    _parse_svg(diag.clause_svg)
    all_owned: list[int] = []
    stack = list(diag.clauses)
    while stack:
        nd = stack.pop()
        all_owned.extend(nd.token_indices)
        stack.extend(nd.children)
    assert sorted(all_owned) == [1, 2, 3, 4, 5]


def test_multi_root_and_single_token_sentences() -> None:
    single = [{"text": "εἰμί", "lemma": "εἰμί", "upos": "VERB", "head": 0, "deprel": "root"}]
    d1 = diagram_sentence(single)
    _parse_svg(d1.dependency_svg)
    _parse_svg(d1.clause_svg)
    assert d1.token_count == 1
    assert len(d1.clauses) == 1

    multi_root = [
        {"text": "ἦλθον", "upos": "VERB", "head": 0, "deprel": "root"},
        {"text": "εἶδον", "upos": "VERB", "head": 0, "deprel": "root"},
        {"text": "ἐνίκησα", "upos": "VERB", "head": 0, "deprel": "root"},
    ]
    d3 = diagram_sentence(multi_root)
    _parse_svg(d3.dependency_svg)
    _parse_svg(d3.clause_svg)
    assert [c.head_form for c in d3.clauses] == ["ἦλθον", "εἶδον", "ἐνίκησα"]
    assert all(c.depth == 0 and c.relation == "MAIN" for c in d3.clauses)


# ---------------------------------------------------------------------------
# 6. SentenceDiagram notebook hooks & standalone HTML structure
# ---------------------------------------------------------------------------


def test_sentence_diagram_repr_and_standalone_html() -> None:
    sent = _complex_sentence_dicts()
    constructions = [
        {
            "label": "Genitive Absolute",
            "token_indices": [1, 2, 3],
            "smyth_ref": "Smyth §2070",
            "category": "participle",
            "head_index": 3,
        }
    ]
    diag = diagram_sentence(
        sent,
        constructions=constructions,
        theme="light",
        show_glosses=True,
        title="Sample Period",
    )
    assert isinstance(diag, SentenceDiagram)
    assert diag.token_count == 20
    assert diag.has_dependencies is True
    assert diag._repr_svg_() == diag.dependency_svg
    _parse_svg(diag._repr_svg_())

    nb_html = diag._repr_html_()
    assert "Dependency Arcs" in nb_html
    assert "Clause Indentation" in nb_html
    assert "Text Outline" in nb_html
    assert "<svg " in nb_html
    assert "aegean-nb-widget" in nb_html

    doc = diag.html
    assert doc.startswith("<!DOCTYPE html>")
    assert "<title>Sample Period</title>" in doc
    assert "Dependency Arc Diagram" in doc
    assert "Clause-Indentation Diagram" in doc
    assert "Grammatical Constructions" in doc
    assert "Interlinear Analysis" in doc
    assert "<script>" in doc
    assert "highlightToken" in doc
    # Self-contained HTML must not load any external CDN scripts or stylesheets.
    assert not re.search(r"<(?:script|link)[^>]+https?://", doc, re.I)

    doc_no_interlinear = render_sentence_html(sent, include_interlinear=False)
    assert "Interlinear Analysis" not in doc_no_interlinear
    assert "Dependency Arc Diagram" in doc_no_interlinear


# ---------------------------------------------------------------------------
# 7. Empty and malformed inputs raise clean ValueError
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        "",
        "μῆνιν ἄειδε θεά",
        b"bytes",
        [],
        (),
        {},
        {"tokens": []},
        12345,
        SentenceAnalysis((), (), (), (), (), (), ()),
        SentenceAnalysis(("λόγος",), ("NOUN", "VERB"), (), (), (), (), ()),
        UDSentence(sent_id="empty", text="", tokens=()),
        DepTree(tokens=()),
        [{"upos": "NOUN"}],  # missing text/form
        [{"text": ""}],  # empty text
        [{"text": "λόγος", "head": "not-an-int"}],
        [{"text": "λόγος", "head": True}],
        ["not-a-mapping"],
    ],
)
def test_empty_and_malformed_inputs_raise_value_error(bad_input: Any) -> None:
    with pytest.raises(ValueError):
        render_dependency_svg(bad_input)
    with pytest.raises(ValueError):
        build_clause_tree(bad_input)


def test_invalid_options_raise_value_error() -> None:
    sent = _simple_sentence_analysis()
    with pytest.raises(ValueError, match="theme"):
        render_dependency_svg(sent, theme="neon")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="theme"):
        render_clause_diagram_svg(sent, theme="sepia")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="highlight_uncertainty_below"):
        render_dependency_svg(sent, highlight_uncertainty_below=1.5)
    with pytest.raises(ValueError, match="highlight_uncertainty_below"):
        render_dependency_svg(sent, highlight_uncertainty_below=float("nan"))
    with pytest.raises(ValueError, match="highlight_uncertainty_below"):
        render_dependency_svg(sent, highlight_uncertainty_below=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="constructions"):
        render_dependency_svg(sent, constructions="Genitive Absolute")  # type: ignore[arg-type]


def test_schema2_unavailable_confidence_never_leaks_and_none_fields_safe() -> None:
    """Unavailable Schema-2 TokenConfidence must not leak flat probs, and None fields must not crash."""
    unavail_upos = ConfidenceResult(task="upos", value=None, reason="missing_calibration")
    unavail_lemma = ConfidenceResult(task="lemma", value=None, reason="missing_calibration")
    sa_unavail = SentenceAnalysis(
        tokens=("ὁ", "λόγος"),
        upos=("DET", "NOUN"),
        xpos=("l-s---mn-", "n-s---mn-"),
        feats=("Case=Nom|Gender=Masc|Number=Sing", "Case=Nom|Gender=Masc|Number=Sing"),
        head=(2, 0),
        deprel=("det", "root"),
        lemma=("ὁ", "λόγος"),
        upos_prob=(0.41, 0.32),
        lemma_script_prob=(0.45, 0.28),
        token_confidences=(
            TokenConfidence(index=0, upos=unavail_upos, lemma=unavail_lemma),
            TokenConfidence(index=1, upos=unavail_upos, lemma=unavail_lemma),
        ),
    )
    svg = render_dependency_svg(sa_unavail, highlight_uncertainty_below=0.80)
    root = _parse_svg(svg)
    uncertain = [
        el.attrib["data-token-index"]
        for el in root.iter(f"{_SVG_NS}g")
        if el.attrib.get("data-uncertain") == "true"
    ]
    assert uncertain == []
    assert "conf 41%" not in svg
    assert "conf 32%" not in svg
    assert "conf 28%" not in svg

    # Runtime None on token_confidences / upos_prob / lemma_script_prob must never crash.
    sa_none = SentenceAnalysis(
        tokens=("ὁ", "λόγος"),
        upos=("DET", "NOUN"),
        xpos=("l-s---mn-", "n-s---mn-"),
        feats=("Case=Nom|Gender=Masc|Number=Sing", "Case=Nom|Gender=Masc|Number=Sing"),
        head=(2, 0),
        deprel=("det", "root"),
        lemma=("ὁ", "λόγος"),
        upos_prob=None,  # type: ignore[arg-type]
        lemma_script_prob=None,  # type: ignore[arg-type]
        token_confidences=None,  # type: ignore[arg-type]
    )
    svg_none = render_dependency_svg(sa_none, highlight_uncertainty_below=0.80)
    _parse_svg(svg_none)

    # TokenRecord with unavailable Schema-2 token_confidence must not leak flat confidence fields.
    recs = [
        TokenRecord(
            sentence=0,
            index=1,
            text="λόγος",
            upos="NOUN",
            lemma="λόγος",
            lemma_source=LemmaSource.NEURAL_LOOKUP,
            head=0,
            relation="root",
            upos_confidence=0.35,
            lemma_confidence=0.30,
            token_confidence=TokenConfidence(index=0, upos=unavail_upos, lemma=unavail_lemma),
        )
    ]
    svg_rec = render_dependency_svg(recs, highlight_uncertainty_below=0.80)
    assert "conf 35%" not in svg_rec
    assert "conf 30%" not in svg_rec


def test_xml_illegal_noncharacters_and_surrogates_sanitized() -> None:
    """NUL, U+FFFE, U+FFFF, and UTF-16 surrogates must be stripped across SVG, HTML, and text."""
    tricky = [
        {
            "text": "λόγος\x00\ufffe\uffff\ud800",
            "lemma": "λόγος\ud83d\ufffe",
            "upos": "NOUN",
            "head": 0,
            "deprel": "root",
            "gloss": "word\uffff\udfff",
        }
    ]
    diag = diagram_sentence(tricky, title="Title\x00\ufffe\uffff\ud800")
    _parse_svg(diag.dependency_svg)
    _parse_svg(diag.clause_svg)
    nb_html = diag._repr_html_()

    for payload in (diag.dependency_svg, diag.clause_svg, diag.html, nb_html, diag.clause_text):
        payload.encode("utf-8")
        for forbidden in ("\x00", "\ufffe", "\uffff", "\ud800", "\ud83d", "\udfff"):
            assert forbidden not in payload
        assert "λόγος" in payload

