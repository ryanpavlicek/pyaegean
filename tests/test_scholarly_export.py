"""Tests for zero-dependency scholarly handout and critical commentary exports."""

from __future__ import annotations

import ast
import io
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

import aegean
from aegean.core.corpus import Corpus
from aegean.core.model import (
    Document,
    DocumentMeta,
    FormSegment,
    ReadingStatus,
    Token,
    TokenFormState,
    TokenKind,
)
from aegean.core.provenance import Provenance
from aegean.io.scholarly_export import (
    SCHOLARLY_FORMATS,
    SCHOLARLY_TEMPLATES,
    HandoutConstruction,
    HandoutPassage,
    escape_bibtex,
    escape_latex,
    export_bibtex,
    export_docx,
    export_latex,
    export_markdown,
    export_scholarly_handout,
    normalize_passage,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_T = f"{{{W_NS}}}t"
W_TBL = f"{{{W_NS}}}tbl"
W_TC = f"{{{W_NS}}}tc"
W_P = f"{{{W_NS}}}p"
W_SHD = f"{{{W_NS}}}shd"
W_TBL_BORDERS = f"{{{W_NS}}}tblBorders"
W_TBL_HEADER = f"{{{W_NS}}}tblHeader"
W_SECT_PR = f"{{{W_NS}}}sectPr"
W_STYLE = f"{{{W_NS}}}style"


# ── Shared Fixtures ──────────────────────────────────────────────────────────


def _sample_document() -> Document:
    """Build a richly annotated PyAegean Document (John 1:1 + Iliad 1.1 fragment)."""
    tokens = [
        Token(
            text="Ἐν",
            kind=TokenKind.WORD,
            line_no=1,
            position=0,
            annotations={
                "ref": "John 1:1",
                "lemma": "ἐν",
                "upos": "ADP",
                "xpos": "r--------",
                "feats": "",
                "head": "2",
                "deprel": "case",
                "gloss": "in",
                "strongs": "G1722",
            },
        ),
        Token(
            text="ἀρχῇ",
            kind=TokenKind.WORD,
            line_no=1,
            position=1,
            annotations={
                "ref": "John 1:1",
                "lemma": "ἀρχή",
                "upos": "NOUN",
                "xpos": "n-s---fd-",
                "feats": "Case=Dat|Gender=Fem|Number=Sing",
                "head": "3",
                "deprel": "obl",
                "gloss": "beginning",
                "strongs": "G0746",
                "scholar_note": "Anarthrous temporal dative echoing Gen 1:1 LXX.",
                "reviewer": "Dr. M. Vance",
                "reviewed_at": "2026-11-30T14:20:00Z",
            },
        ),
        Token(
            text="ἦν",
            kind=TokenKind.WORD,
            line_no=1,
            position=2,
            annotations={
                "ref": "John 1:1",
                "lemma": "εἰμί",
                "upos": "VERB",
                "xpos": "v3siia---",
                "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Imp|Voice=Act",
                "head": "0",
                "deprel": "root",
                "gloss": "was",
                "strongs": "G1510",
            },
        ),
        Token(
            text="ὁ",
            kind=TokenKind.WORD,
            line_no=1,
            position=3,
            annotations={
                "ref": "John 1:1",
                "lemma": "ὁ",
                "upos": "DET",
                "xpos": "l-s---mn-",
                "feats": "Case=Nom|Definite=Def|Gender=Masc|Number=Sing",
                "head": "5",
                "deprel": "det",
                "gloss": "the",
                "strongs": "G3588",
            },
        ),
        Token(
            text="λόγος",
            kind=TokenKind.WORD,
            line_no=1,
            position=4,
            status=ReadingStatus.UNCLEAR,
            alt=("λόγου",),
            form_state=TokenFormState(
                diplomatic="λόγος",
                regularized="λόγος",
                segments=(
                    FormSegment("λόγ", ReadingStatus.CERTAIN),
                    FormSegment("ος", ReadingStatus.UNCLEAR),
                ),
            ),
            annotations={
                "ref": "John 1:1",
                "lemma": "λόγος",
                "upos": "NOUN",
                "xpos": "n-s---mn-",
                "feats": "Case=Nom|Gender=Masc|Number=Sing",
                "head": "3",
                "deprel": "nsubj",
                "gloss": "word, reason",
                "strongs": "G3056",
                "confidence_pos": "0.62",
                "reviewer_note": "Subject of existential imperfect.",
                "reviewer": "Dr. M. Vance",
                "reviewed_at": "2026-11-30T14:25:00Z",
            },
        ),
        Token(
            text="Πηληϊάδεω",
            kind=TokenKind.WORD,
            line_no=2,
            position=5,
            annotations={
                "ref": "Il. 1.1",
                "lemma": "Πηληϊάδης",
                "upos": "PROPN",
                "xpos": "n-s---mg-",
                "feats": "Case=Gen|Gender=Masc|Number=Sing",
                "head": "0",
                "deprel": "nmod",
                "gloss": "son of Peleus",
                "review_recommended": "true",
            },
        ),
    ]
    return Document(
        id="john-1-1",
        script_id="greek",
        tokens=tokens,
        lines=[[0, 1, 2, 3, 4], [5]],
        translations=[
            "In the beginning was the Word.",
            "of Peleus' son",
        ],
        meta=DocumentMeta(
            name="Gospel of John 1:1",
            period="Koine (1st c. CE)",
            site="Ephesus",
            notes=("Collated against Nestle 1904 and P66.",),
        ),
    )


def _sample_corpus() -> Corpus:
    doc = _sample_document()
    return Corpus(
        script_id="greek",
        documents=[doc],
        provenance=Provenance(
            source="Nestle 1904 Greek New Testament",
            license="CC BY-SA 4.0",
            citation="Nestle, Eberhard (1904). Novum Testamentum Graece.",
            url="https://example.org/nestle_1904?part=john&v=1",
            data_version="nt-corpus-v1",
            notes=("Subset: John 1:1",),
            edition_fidelity="apparatus-preserved",
        ),
    )


def _sample_constructions() -> list[dict[str, Any]]:
    return [
        {
            "name": "Anarthrous Prepositional Temporal Phrase",
            "smyth": "§1128",
            "bdf": "§255",
            "category": "Article",
            "greek_span": "Ἐν ἀρχῇ",
            "ref": "John 1:1",
            "description": "Prepositional phrases denoting time regularly omit the article.",
        },
        {
            "name": "Existential Imperfect",
            "reference": "Smyth §1895; BDF §325",
            "greek_span": "ἦν ὁ λόγος",
            "ref": "John 1:1",
            "description": "Imperfect of εἰμί expressing continuous past existence.",
        },
        {
            "name": "Epic Ionic Genitive in -εω",
            "reference": "Smyth §214D",
            "greek_span": "Πηληϊάδεω",
            "ref": "Il. 1.1",
            "description": "Synizesis scans -εω as one long syllable in hexameter.",
        },
    ]


def _sample_browser_payload() -> dict[str, Any]:
    """Build a browser-shaped reader payload mirroring browser._service._build_reader_payload."""
    toks = [
        {
            "id": 10,
            "text": "ἐν",
            "lemma": "ἐν",
            "upos": "ADP",
            "xpos": "r--------",
            "feats": "",
            "robinson": "PREP",
            "robinson_decoded": {"POS": "Preposition"},
            "head_sent": 2,
            "relation": "case",
            "gloss": "in",
            "strongs": "G1722",
            "ref": "John 1:1",
            "sentence_index": 0,
            "sentence_token_index": 0,
        },
        {
            "id": 11,
            "text": "ἀρχῇ",
            "lemma": "ἀρχή",
            "upos": "NOUN",
            "xpos": "n-s---fd-",
            "feats": "Case=Dat|Gender=Fem|Number=Sing",
            "robinson": "N-DSF",
            "robinson_decoded": {"POS": "Noun", "Case": "Dative", "Number": "Singular", "Gender": "Feminine"},
            "head_sent": 3,
            "relation": "obl",
            "gloss": "beginning",
            "strongs": "G0746",
            "ref": "John 1:1",
            "sentence_index": 0,
            "sentence_token_index": 1,
            "scholar_note": "Echoes Gen 1:1 LXX opening phrase.",
            "reviewer": "Prof. E. K. Lind",
            "reviewed_at": "2026-11-30T18:00:00Z",
        },
        {
            "id": 12,
            "text": "ἦν",
            "lemma": "εἰμί",
            "upos": "VERB",
            "xpos": "v3siia---",
            "feats": "Mood=Ind|Number=Sing|Person=3|Tense=Imp|Voice=Act",
            "head_sent": 0,
            "relation": "root",
            "gloss": "was",
            "strongs": "G1510",
            "ref": "John 1:1",
            "sentence_index": 0,
            "sentence_token_index": 2,
        },
        {
            "id": 13,
            "text": "ὁ",
            "lemma": "ὁ",
            "upos": "DET",
            "xpos": "l-s---mn-",
            "feats": "Case=Nom|Definite=Def|Gender=Masc|Number=Sing",
            "head_sent": 5,
            "relation": "det",
            "gloss": "the",
            "strongs": "G3588",
            "ref": "John 1:1",
            "sentence_index": 0,
            "sentence_token_index": 3,
        },
        {
            "id": 14,
            "text": "λόγος",
            "lemma": "λόγος",
            "upos": "NOUN",
            "xpos": "n-s---mn-",
            "feats": "Case=Nom|Gender=Masc|Number=Sing",
            "head_sent": 3,
            "relation": "nsubj",
            "gloss": "word",
            "strongs": "G3056",
            "ref": "John 1:1",
            "sentence_index": 0,
            "sentence_token_index": 4,
            "confidence_pos": 0.64,
            "status": "unclear",
            "alt": ["λόγου"],
        },
    ]
    return {
        "title": "John 1:1",
        "subtitle": "Greek New Testament (nestle1904)",
        "doc_id": "John",
        "citation": "Nestle 1904 Greek New Testament, John 1:1",
        "blocks": [
            {
                "kind": "verse",
                "ref": "John 1:1",
                "mt_ref": "",
                "translation": "In the beginning was the Word.",
                "tokens": toks,
            }
        ],
        "sentences": [
            {
                "index": 0,
                "ref": "John 1:1",
                "text": "ἐν ἀρχῇ ἦν ὁ λόγος",
                "token_ids": [10, 11, 12, 13, 14],
                "tokens": [
                    {"id": t["id"], "index": i, "text": t["text"], "lemma": t["lemma"], "upos": t["upos"], "head": t["head_sent"], "relation": t["relation"]}
                    for i, t in enumerate(toks, start=1)
                ],
                "constructions": [
                    {
                        "name": "Predicate Subject Distinction",
                        "smyth": "§1150",
                        "bdf": "§273",
                        "greek_span": "ὁ λόγος",
                        "token_ids": [13, 14],
                        "description": "Articular nominative identifies the subject.",
                    }
                ],
            }
        ],
        "constructions": _sample_constructions()[:2],
        "translation": {
            "available": True,
            "source": "World English Bible (Public Domain)",
            "license": "Public Domain",
            "document_text": "In the beginning was the Word.",
            "by_ref": {"John 1:1": "In the beginning was the Word."},
        },
        "provenance": {
            "source": "Nestle 1904 Greek New Testament",
            "license": "CC BY-SA 4.0",
            "url": "https://example.org/nestle1904",
            "version": "1904-v1",
            "notes": ["Morphologically tagged Koine edition"],
        },
    }


def _extract_docx_text(docx_bytes: bytes) -> str:
    """Extract all text from word/document.xml inside an OOXML archive."""
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    return "\n".join(elem.text for elem in root.iter(W_T) if elem.text)


# ── Unified Normalization Tests ──────────────────────────────────────────────


def test_normalize_preserves_zero_root_head_and_sentence_index() -> None:
    payload = _sample_browser_payload()
    passage = normalize_passage(payload)
    assert isinstance(passage, HandoutPassage)
    assert len(passage.blocks) == 1
    tokens = passage.blocks[0].tokens
    verb = tokens[2]
    assert verb.text == "ἦν"
    assert verb.head == 0
    assert verb.deprel == "root"
    assert verb.sentence_index == 0
    assert tokens[1].scholar_note == "Echoes Gen 1:1 LXX opening phrase."
    assert tokens[1].reviewer == "Prof. E. K. Lind"
    assert tokens[1].reviewed_at == "2026-11-30T18:00:00Z"
    assert tokens[4].uncertain is True
    assert any("low confidence" in r for r in tokens[4].uncertainty_reasons)
    assert any("editorial status: unclear" in r for r in tokens[4].uncertainty_reasons)
    assert any("alternate readings: λόγου" in r for r in tokens[4].uncertainty_reasons)


def test_normalize_accepts_sentences_only_flat_tokens_and_dataclass_constructions() -> None:
    @dataclass
    class CustomConstruction:
        name: str
        smyth: str
        bdf: str
        greek_span: str
        description: str

    sentences_only = {
        "title": "Sentences Only",
        "sentences": [
            {
                "index": 0,
                "ref": "S1",
                "text": "ἐν ἀρχῇ",
                "tokens": [
                    {"text": "ἐν", "lemma": "ἐν", "upos": "ADP", "head": 2, "relation": "case"},
                    {"text": "ἀρχῇ", "lemma": "ἀρχή", "upos": "NOUN", "head": 0, "relation": "root"},
                ],
            }
        ],
    }
    p1 = normalize_passage(
        sentences_only,
        constructions=[
            CustomConstruction(
                name="Temporal Dative",
                smyth="§1539",
                bdf="§200",
                greek_span="ἐν ἀρχῇ",
                description="Locative-temporal dative.",
            )
        ],
    )
    assert len(p1.blocks) == 1
    assert p1.blocks[0].tokens[1].head == 0
    assert len(p1.constructions) == 1
    assert p1.constructions[0].reference == "Smyth §1539; BDF §200"

    flat_tokens = {
        "title": "Flat Passage",
        "tokens": [{"text": "λόγος", "lemma": "λόγος", "upos": "NOUN", "gloss": "word"}],
    }
    p2 = normalize_passage(flat_tokens)
    assert len(p2.blocks) == 1
    assert p2.blocks[0].tokens[0].text == "λόγος"


def test_normalize_multi_document_corpus_preserves_provenance_and_meta() -> None:
    doc1 = _sample_document()
    doc2 = Document(
        id="heraclitus-b1",
        script_id="greek",
        tokens=[
            Token("τοῦ", TokenKind.WORD, line_no=1, position=0, annotations={"lemma": "ὁ", "upos": "DET"}),
            Token("λόγου", TokenKind.WORD, line_no=1, position=1, annotations={"lemma": "λόγος", "upos": "NOUN", "gloss": "account"}),
        ],
        lines=[[0, 1]],
        meta=DocumentMeta(name="Heraclitus Fr. B1", period="Archaic"),
    )
    corpus = Corpus(
        script_id="greek",
        documents=[doc1, doc2],
        provenance=Provenance(source="Selected Greek Readings", license="CC BY 4.0"),
    )
    passage = normalize_passage(corpus)
    assert len(passage.blocks) == 3
    assert passage.provenance.source == "Selected Greek Readings"
    assert passage.provenance.license == "CC BY 4.0"
    assert any(b.doc_id == "heraclitus-b1" for b in passage.blocks)


# ── Cross-Matrix Tests (4 Formats x 2 Templates x Corpus/Document/Browser) ───


@pytest.mark.parametrize("source_kind", ["corpus", "document", "browser"])
@pytest.mark.parametrize("template", SCHOLARLY_TEMPLATES)
def test_all_four_formats_and_both_templates_on_all_sources(
    source_kind: str,
    template: str,
) -> None:
    constructions = _sample_constructions()
    if source_kind == "corpus":
        source: Any = _sample_corpus()
    elif source_kind == "document":
        source = _sample_document()
    else:
        source = _sample_browser_payload()

    # 1. BibTeX
    bib = export_bibtex(source)
    assert isinstance(bib, str)
    assert "@software{pyaegean," in bib
    assert f"version = {{{aegean.__version__}}}" in bib
    assert "url = {https://github.com/ryanpavlicek/pyaegean}" in bib
    assert re.search(r"@(?:misc|book|incollection)\{[A-Za-z0-9_:-]+,", bib)

    # 2. LaTeX
    tex = export_latex(
        source,
        template=template,  # type: ignore[arg-type]
        constructions=constructions,
    )
    assert isinstance(tex, str)
    assert r"\documentclass[11pt]{article}" in tex
    assert r"\usepackage{fontspec}" in tex
    assert r"\usepackage{booktabs}" in tex
    assert r"\usepackage{longtable}" in tex
    assert r"\usepackage{polyglossia}" in tex
    assert r"\setmainfont{Gentium Plus}" in tex
    assert r"\begin{document}" in tex
    assert r"\end{document}" in tex
    assert "ἀρχῇ" in tex
    assert "λόγος" in tex
    assert "Smyth" in tex
    assert "BDF" in tex
    assert "Scholar Notes and Editorial Provenance" in tex
    assert "@software{pyaegean," in tex
    if template == "interlinear":
        assert r"\begin{longtable}" in tex
        assert r"\textbf{Token}" in tex
        assert r"\textbf{Morphology}" in tex
    else:
        assert "Morphological and Lexical Commentary" in tex
        assert "Apparatus and Uncertain Readings" in tex

    # 3. Markdown
    md = export_markdown(
        source,
        template=template,  # type: ignore[arg-type]
        constructions=constructions,
    )
    assert isinstance(md, str)
    assert "—" not in md  # Zero prose em-dashes
    assert "ἀρχῇ" in md
    assert "λόγος" in md
    assert "Smyth" in md
    assert "BDF" in md
    assert "```bibtex" in md
    assert "@software{pyaegean," in md
    if template == "interlinear":
        assert "| Token | Lemma | UPOS | Morphology | Syntax | Gloss |" in md
    else:
        assert "### Token Commentary" in md
        assert "### Apparatus and Uncertain Readings" in md

    # 4. OOXML DOCX
    docx_bytes = export_docx(
        source,
        template=template,  # type: ignore[arg-type]
        constructions=constructions,
    )
    assert isinstance(docx_bytes, bytes)
    extracted = _extract_docx_text(docx_bytes)
    assert "ἀρχῇ" in extracted
    assert "λόγος" in extracted
    assert "beginning" in extracted
    assert "Smyth" in extracted
    assert "BDF" in extracted
    assert "@software{pyaegean," in extracted
    if source_kind == "browser":
        assert "Prof. E. K. Lind" in extracted
        assert "2026-11-30T18:00:00Z" in extracted
    else:
        assert "Dr. M. Vance" in extracted
        assert "2026-11-30T14:20:00Z" in extracted
        assert "Πηληϊάδεω" in extracted


# ── Escaping, BibTeX & Option Toggle Tests ───────────────────────────────────


def test_latex_escaping_handles_all_special_chars_and_preserves_polytonic_greek() -> None:
    raw = r"100% & $a_1$ #2 {x} \cmd ^ ~ ἐν ἀρχῇ ἦν ὁ λόγος Πηληϊάδεω"
    escaped = escape_latex(raw)
    assert escaped == (
        r"100\% \& \$a\_1\$ \#2 \{x\} \textbackslash{}cmd "
        r"\textasciicircum{} \textasciitilde{} ἐν ἀρχῇ ἦν ὁ λόγος Πηληϊάδεω"
    )
    # Single-pass guarantee: backslashes introduced by escaping must not be double-escaped.
    assert r"\textbackslash{}textbackslash" not in escaped
    assert r"\\{" not in escaped

    # End-to-end LaTeX export with special characters across title, gloss, notes, URL.
    tricky = {
        "title": "John 1:1 (100% & $cost_1 #2 {braces})",
        "subtitle": "Draft ~1 ^2",
        "citation": "Ed. A & B_2026 #1",
        "blocks": [
            {
                "ref": "John_1:1",
                "tokens": [
                    {
                        "text": "ἐν",
                        "lemma": "ἐν",
                        "upos": "ADP",
                        "gloss": "in & among (50% #1 $x_0)",
                        "scholar_note": r"Check {variant} \note ~ ^ % & # _ $",
                        "reviewer": "A_B & C",
                    },
                    {
                        "text": "Πηληϊάδεω",
                        "lemma": "Πηληϊάδης",
                        "upos": "PROPN",
                        "gloss": "son of Peleus",
                    },
                ],
            }
        ],
        "provenance": {
            "source": "Test & Source_1",
            "url": "https://example.org/a_b?x=1&y=2%20#top",
        },
    }
    tex = export_latex(tricky, template="interlinear")
    assert "ἐν" in tex
    assert "Πηληϊάδεω" in tex
    assert r"100\% \& \$cost\_1 \#2 \{braces\}" in tex
    assert r"in \& among (50\% \#1 \$x\_0)" in tex
    assert r"\textbackslash{}note" in tex
    assert r"https://example.org/a\_b?x=1\&y=2\%20\#top" in tex

    # Verify BibTeX escaping preserves polytonic Greek and escapes specials cleanly.
    bib = export_bibtex(tricky)
    assert "Πηληϊάδεω" not in bib  # title doesn't contain it, but Greek title does:
    bib_greek = export_bibtex(tricky, title="Ἰλιάς & 100% #1_a")
    assert "Ἰλιάς" in bib_greek
    assert r"100\% \#1\_a" in bib_greek


def test_bibtex_entry_types_cite_keys_and_include_pyaegean_flag() -> None:
    doc = _sample_document()

    # @book when publisher/editor present
    book_bib = export_bibtex(
        doc,
        cite_key="smyth1920",
        include_pyaegean=False,
        provenance={
            "author": "Smyth, Herbert Weir",
            "publisher": "Harvard University Press",
            "year": "1920",
            "source": "Greek Grammar",
        },
    )
    assert book_bib.startswith("@book{smyth1920,")
    assert "author = {Smyth, Herbert Weir}," in book_bib
    assert "publisher = {Harvard University Press}," in book_bib
    assert "year = {1920}," in book_bib
    assert "@software{pyaegean" not in book_bib

    # @incollection when booktitle/collection present
    incoll_bib = export_bibtex(
        doc,
        provenance={
            "author": "Homer",
            "booktitle": "Opera Omnia",
            "year": "1920",
            "source": "OCT Homer",
        },
    )
    assert "@incollection{" in incoll_bib
    assert "booktitle = {Opera Omnia}," in incoll_bib
    assert "@software{pyaegean," in incoll_bib

    # Auto-derived cite key from Greek-only title transliterates to ASCII
    greek_only = {
        "title": "Ἰλιάς",
        "tokens": [{"text": "Μῆνιν", "lemma": "μῆνις"}],
    }
    g_bib = export_bibtex(greek_only, include_pyaegean=False)
    assert "@misc{ilias," in g_bib

    # Escape BibTeX helper directly
    assert escape_bibtex("a_b & c%\nline2") == r"a\_b \& c\% line2"


def test_option_toggles_exclude_bibtex_morphology_and_notes() -> None:
    corpus = _sample_corpus()

    tex = export_latex(
        corpus,
        template="interlinear",
        include_bibtex=False,
        include_morphology=False,
        include_notes=False,
    )
    assert "@software{pyaegean" not in tex
    assert r"\begin{thebibliography}" not in tex
    assert r"\textbf{Morphology}" not in tex
    assert "Case=Dat" not in tex
    assert "Scholar Notes and Editorial Provenance" not in tex
    assert "Dr. M. Vance" not in tex

    md = export_markdown(
        corpus,
        template="interlinear",
        include_bibtex=False,
        include_morphology=False,
        include_notes=False,
    )
    assert "```bibtex" not in md
    assert "| Token | Lemma | UPOS | Syntax | Gloss |" in md
    assert "| Morphology |" not in md
    assert "Scholar Notes" not in md
    assert "Dr. M. Vance" not in md

    docx_bytes = export_docx(
        corpus,
        template="interlinear",
        include_bibtex=False,
        include_morphology=False,
        include_notes=False,
    )
    extracted = _extract_docx_text(docx_bytes)
    assert "@software{pyaegean" not in extracted
    assert "Morphology" not in extracted
    assert "Scholar Notes" not in extracted
    assert "Dr. M. Vance" not in extracted


def test_markdown_table_escapes_pipes_and_newlines_cleanly() -> None:
    payload = {
        "title": "Pipe Escaping Test",
        "blocks": [
            {
                "ref": "L1",
                "tokens": [
                    {
                        "text": "λόγος",
                        "lemma": "λόγος",
                        "upos": "NOUN",
                        "feats": "Case=Nom|Number=Sing",
                        "gloss": "word | speech\naccount",
                    }
                ],
            }
        ],
    }
    md = export_markdown(payload, template="interlinear")
    table_rows = [ln for ln in md.splitlines() if ln.startswith("| λόγος ")]
    assert len(table_rows) == 1
    row = table_rows[0]
    assert r"word \| speech account" in row
    # Exactly 6 cells => 7 unescaped pipe delimiters.
    unescaped_pipes = re.findall(r"(?<!\\)\|", row)
    assert len(unescaped_pipes) == 7


# ── OOXML .docx Structural, XML Safety & Determinism Tests ───────────────────


def test_docx_ooxml_structure_xml_validity_styles_tables_and_determinism() -> None:
    corpus = _sample_corpus()
    constructions = _sample_constructions()

    docx_a = export_docx(corpus, template="interlinear", constructions=constructions)
    docx_b = export_docx(corpus, template="interlinear", constructions=constructions)

    # Byte-for-byte reproducibility (deterministic timestamps & member ordering).
    assert docx_a == docx_b

    with zipfile.ZipFile(io.BytesIO(docx_a), "r") as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert names == [
            "[Content_Types].xml",
            "_rels/.rels",
            "word/_rels/document.xml.rels",
            "word/styles.xml",
            "word/document.xml",
        ]
        for info in zf.infolist():
            assert info.date_time == (2026, 1, 1, 0, 0, 0)
            # Every XML member parses strictly with stdlib ElementTree.
            ET.fromstring(zf.read(info.filename))

        styles_root = ET.fromstring(zf.read("word/styles.xml"))
        style_ids = {el.attrib.get(f"{{{W_NS}}}styleId") for el in styles_root.iter(W_STYLE)}
        assert {"Normal", "Heading1", "Heading2", "GreekText", "TableHeader"}.issubset(style_ids)
        styles_xml_text = zf.read("word/styles.xml").decode("utf-8")
        assert "Gentium Plus" in styles_xml_text
        assert "Georgia" in styles_xml_text

        doc_root = ET.fromstring(zf.read("word/document.xml"))
        tables = list(doc_root.iter(W_TBL))
        assert len(tables) == 2  # Two verse/ref blocks: John 1:1 and Il. 1.1
        assert list(doc_root.iter(W_TBL_BORDERS))
        assert list(doc_root.iter(W_TBL_HEADER))
        assert list(doc_root.iter(W_SHD))
        assert list(doc_root.iter(W_SECT_PR))

        # OOXML spec requires every <w:tc> to end with a <w:p>.
        for tc in doc_root.iter(W_TC):
            assert len(tc) > 0
            assert tc[-1].tag == W_P

    # Verify commentary template DOCX parses cleanly and includes apparatus callout.
    docx_comm = export_docx(corpus, template="commentary", constructions=constructions)
    with zipfile.ZipFile(io.BytesIO(docx_comm), "r") as zf:
        assert zf.testzip() is None
        for name in zf.namelist():
            ET.fromstring(zf.read(name))
    comm_text = _extract_docx_text(docx_comm)
    assert "Critical Commentary Draft" in comm_text
    assert "Apparatus and Uncertain Readings" in comm_text
    assert "editorial status: unclear" in comm_text
    assert "alternate readings: λόγου" in comm_text
    assert "low confidence (0.62)" in comm_text
    assert "flagged for review" in comm_text


def test_docx_escapes_xml_injection_and_strips_illegal_control_chars() -> None:
    hostile = {
        "title": "XML <Injection> & \"Quotes\" 'Test'",
        "blocks": [
            {
                "ref": "T1",
                "tokens": [
                    {
                        "text": "λόγος",
                        "lemma": "λόγος",
                        "gloss": "</w:t><w:t>INJECTED & <tag>\x00\x0b\x1f",
                        "scholar_note": "Check <app> & \"rdg\"\x00 here.",
                    }
                ],
            }
        ],
    }
    docx_bytes = export_docx(hostile)
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        assert zf.testzip() is None
        raw_doc = zf.read("word/document.xml")
        root = ET.fromstring(raw_doc)
    text = "\n".join(el.text for el in root.iter(W_T) if el.text)
    assert "</w:t><w:t>INJECTED & <tag>" in text
    assert 'Check <app> & "rdg" here.' in text
    assert "\x00" not in text


# ── Unified Dispatcher & Atomic File Output Tests ────────────────────────────


def test_export_scholarly_handout_atomic_file_writes_all_formats(tmp_path: Path) -> None:
    corpus = _sample_corpus()
    constructions = _sample_constructions()

    docx_path = tmp_path / "subdir" / "handout.docx"
    docx_res = export_scholarly_handout(
        corpus,
        fmt="docx",
        template="interlinear",
        output=docx_path,
        constructions=constructions,
    )
    assert isinstance(docx_res, bytes)
    assert docx_path.exists()
    assert docx_path.read_bytes() == docx_res
    assert not list(docx_path.parent.glob("*.tmp"))

    tex_path = tmp_path / "handout.tex"
    tex_res = export_scholarly_handout(
        corpus,
        fmt="latex",
        template="commentary",
        output=tex_path,
        constructions=constructions,
    )
    assert isinstance(tex_res, str)
    assert tex_path.read_text(encoding="utf-8") == tex_res

    md_path = tmp_path / "handout.md"
    md_res = export_scholarly_handout(
        corpus,
        fmt="markdown",
        template="interlinear",
        output=md_path,
        constructions=constructions,
    )
    assert isinstance(md_res, str)
    assert md_path.read_text(encoding="utf-8") == md_res

    bib_path = tmp_path / "handout.bib"
    bib_res = export_scholarly_handout(
        corpus,
        fmt="bibtex",
        output=bib_path,
        cite_key="john1904",
    )
    assert isinstance(bib_res, str)
    assert bib_path.read_text(encoding="utf-8") == bib_res
    assert "@misc{john1904," in bib_res


def test_live_browser_analyze_text_payload_exports_cleanly() -> None:
    from aegean.browser._service import analyze_text_payload

    payload = analyze_text_payload(
        "ἐν ἀρχῇ ἦν ὁ λόγος.",
        translation="In the beginning was the Word.",
        title="John 1:1 Scratchpad",
    )
    tex = export_latex(payload, template="interlinear")
    md = export_markdown(payload, template="commentary")
    docx_bytes = export_docx(payload, template="interlinear")
    bib = export_bibtex(payload)

    assert "ἀρχῇ" in tex
    assert "ἀρχῇ" in md
    assert "ἀρχῇ" in _extract_docx_text(docx_bytes)
    assert "@software{pyaegean," in bib


# ── Hostile Inputs & Architectural Invariants ────────────────────────────────


@pytest.mark.parametrize("bad_fmt", ["pdf", "html", "", "   ", 123, None])
def test_hostile_invalid_format_raises_value_error(bad_fmt: Any) -> None:
    corpus = _sample_corpus()
    with pytest.raises(ValueError, match="fmt must be one of"):
        export_scholarly_handout(corpus, fmt=bad_fmt)


@pytest.mark.parametrize("bad_template", ["slides", "essay", "", "  ", 42, None])
def test_hostile_invalid_template_raises_value_error(bad_template: Any) -> None:
    corpus = _sample_corpus()
    for fn in (export_latex, export_markdown, export_docx):
        with pytest.raises(ValueError, match="template must be one of"):
            fn(corpus, template=bad_template)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="template must be one of"):
        export_scholarly_handout(corpus, fmt="latex", template=bad_template)


def test_hostile_empty_corpus_document_and_passage_raise_value_error() -> None:
    empty_corpus = Corpus(script_id="greek", documents=[], provenance=Provenance(source="empty"))
    empty_doc = Document(id="empty", script_id="greek", tokens=[], lines=[])
    corpus_with_empty_doc = Corpus(
        script_id="greek", documents=[empty_doc], provenance=Provenance(source="empty-doc")
    )
    empty_handout = HandoutPassage(title="Empty", blocks=())

    hostile_sources: list[Any] = [
        empty_corpus,
        empty_doc,
        corpus_with_empty_doc,
        empty_handout,
        {},
        {"blocks": [], "sentences": []},
        {"blocks": [{"ref": "1", "tokens": []}]},
        {"blocks": "not-a-sequence"},
        {"sentences": "not-a-sequence"},
        {"blocks": [{"ref": "1", "tokens": [{"lemma": "missing-text"}]}]},
        12345,
        None,
    ]
    for src in hostile_sources:
        with pytest.raises(ValueError):
            normalize_passage(src)
        with pytest.raises(ValueError):
            export_latex(src)
        with pytest.raises(ValueError):
            export_markdown(src)
        with pytest.raises(ValueError):
            export_docx(src)
        with pytest.raises(ValueError):
            export_bibtex(src)


def test_hostile_invalid_cite_key_raises_value_error() -> None:
    corpus = _sample_corpus()
    for bad_key in ("", "   ", "!!!", "{ }"):
        with pytest.raises(ValueError, match="cite_key"):
            export_bibtex(corpus, cite_key=bad_key)


def test_unmatched_constructions_preserved_in_commentary_template() -> None:
    corpus = _sample_corpus()
    extra = [
        HandoutConstruction(
            name="Chiasmus",
            reference="Smyth §3020",
            description="Passage-wide rhetorical framing.",
        )
    ]
    tex = export_latex(corpus, template="commentary", constructions=extra)
    md = export_markdown(corpus, template="commentary", constructions=extra)
    docx_text = _extract_docx_text(export_docx(corpus, template="commentary", constructions=extra))
    for out in (tex, md, docx_text):
        assert "Chiasmus" in out
        assert "Smyth §3020" in out


def test_construction_match_smyth_ref_bdf_ref_and_token_indices_compat() -> None:
    corpus = _sample_corpus()
    match_dict = {
        "kind": "genitive_absolute",
        "label": "Genitive Absolute",
        "category": "participle",
        "smyth_ref": "Smyth §2070",
        "bdf_ref": "BDF §423",
        "head_index": 2,
        "token_indices": [1, 2],
        "span_text": "ἀρχῇ ἦν",
        "explanation": "Independent participial clause framing the action.",
    }
    passage = normalize_passage(corpus, constructions=[match_dict])
    assert len(passage.constructions) == 1
    c = passage.constructions[0]
    assert c.name == "Genitive Absolute"
    assert c.reference == "Smyth §2070; BDF §423"
    assert c.category == "participle"
    assert c.greek_span == "ἀρχῇ ἦν"
    assert c.token_ids == (1, 2)
    md = export_markdown(passage, template="commentary")
    assert "Genitive Absolute" in md
    assert "Smyth §2070; BDF §423" in md


def test_scholarly_export_uses_stdlib_only() -> None:
    """Guard zero third-party dependency invariant statically via AST."""
    src_path = Path(__file__).resolve().parents[1] / "src" / "aegean" / "io" / "scholarly_export.py"
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    stdlib = sys.stdlib_module_names
    third_party: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top != "aegean" and top not in stdlib:
                    third_party.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                continue  # relative import within aegean
            if node.module:
                top = node.module.split(".")[0]
                if top != "aegean" and top not in stdlib:
                    third_party.append(node.module)
    assert not third_party, f"non-stdlib imports found: {third_party}"
    assert set(SCHOLARLY_FORMATS) == {"latex", "markdown", "docx", "bibtex"}
    assert set(SCHOLARLY_TEMPLATES) == {"interlinear", "commentary"}


def test_latex_author_collapses_newlines_wraps_greek_and_braces_item_brackets() -> None:
    """LaTeX author/title must collapse newlines, wrap Greek, and brace bracketed commentary items."""
    payload = {
        "title": "Πλάτωνος\n\nἈπολογία",
        "subtitle": "Seminar Handout\n\nΠλάτωνος Ἀπολογία",
        "blocks": [
            {
                "ref": "17a",
                "tokens": [
                    {
                        "text": "[lacuna]foo",
                        "lemma": "λόγος",
                        "upos": "NOUN",
                        "gloss": "restored fragment",
                    },
                    {
                        "text": "[ἀρ]χή",
                        "lemma": "ἀρχή",
                        "upos": "NOUN",
                        "gloss": "beginning",
                    },
                ],
            }
        ],
    }
    tex = export_latex(payload, template="commentary")
    assert r"\title{\textgreek{Πλάτωνος Ἀπολογία}}" in tex
    assert r"\author{\textgreek{Seminar Handout Πλάτωνος Ἀπολογία}}" in tex
    assert r"\item[{{[lacuna]foo}}]" in tex
    assert r"\item[[lacuna]foo]" not in tex
    assert r"\item[{{\textgreek{[ἀρ]χή}}}]" in tex


def test_all_exporters_sanitize_nul_noncharacters_and_surrogates(tmp_path: Path) -> None:
    """NUL, U+FFFE, U+FFFF, and UTF-16 surrogates must be sanitized across all export formats."""
    dirty = {
        "title": "Λόγος\x00\ufffe\uffff\ud800",
        "subtitle": "Note\x00\ud83d\n\nΠλάτων\ufffe",
        "citation": "Ed.\x00 2026\uffff",
        "blocks": [
            {
                "ref": "1.1\ufffe",
                "mt_ref": "1.1\x00",
                "translation": "In the beginning\ud800\uffff.",
                "tokens": [
                    {
                        "text": "[lacuna]λόγος\x00\ud800\ufffe",
                        "lemma": "λόγος\uffff\udfff",
                        "upos": "NOUN",
                        "gloss": "word\x00\ud800",
                        "scholar_note": "Check\ufffe reading\ud800",
                        "reviewer": "Dr.\x00 A\uffff",
                        "status": "unclear",
                    }
                ],
            }
        ],
        "provenance": {
            "source": "Test\x00 Source\ud800",
            "license": "CC BY 4.0\ufffe",
            "url": "https://example.org/x\x00\uffff",
        },
    }
    forbidden = ("\x00", "\ufffe", "\uffff", "\ud800", "\ud83d", "\udfff")
    for fmt in SCHOLARLY_FORMATS:
        for tpl in SCHOLARLY_TEMPLATES:
            out_path = tmp_path / f"sanitized_{fmt}_{tpl}.{fmt}"
            payload = export_scholarly_handout(dirty, fmt=fmt, template=tpl, output=out_path)
            assert out_path.is_file()
            if fmt == "docx":
                assert isinstance(payload, bytes)
                extracted = _extract_docx_text(payload)
                for ch in forbidden:
                    assert ch not in extracted
            else:
                assert isinstance(payload, str)
                written = out_path.read_text(encoding="utf-8")
                assert written == payload
                for ch in forbidden:
                    assert ch not in payload

