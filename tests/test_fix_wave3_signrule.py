"""One sign rule for sign-level counts, and the Linear B apparatus it excludes.

``analysis.stats._bears_signs`` decides whether a token contributes signs, keeping a
Mycenaean edition's apparatus (Leiden brackets, ``mut.``, ``vest.``, ``vac.``) out of
sign-level frequency, dispersion, and keyness counts. These tests pin that sign stream
and the Linear B loader's apparatus classification that the rule keys on.
"""

from __future__ import annotations

import pytest

from aegean.analysis import stats
from aegean.analysis.stats import _items_of
from aegean.core.model import (
    Document,
    DocumentMeta,
    ReadingStatus,
    Token,
    TokenKind,
)
from aegean.scripts.linearb import loader


def _doc(doc_id: str, tokens: list[Token]) -> Document:
    return Document(
        id=doc_id,
        script_id="linearb",
        tokens=tokens,
        lines=[list(range(len(tokens)))] if tokens else [],
        meta=DocumentMeta(),
    )


def _stats_stream(docs: list[Document]) -> list[str]:
    """The signs ``kind="signs"`` counts (frequency, dispersion, keyness), in order."""
    return [s for d in docs for s in _items_of(d, "signs")]


def _mixed_corpus() -> list[Document]:
    """A document carrying one token of every kind the sign rule must judge."""
    return [
        _doc(
            "MIXED",
            [
                Token("pa-i-to", TokenKind.WORD, ("pa", "i", "to"), None, 0, 0),
                Token("OVIS", TokenKind.LOGOGRAM, ("OVIS",), None, 0, 1),
                # apparatus: destroyed or unread, so not an attested reading
                Token(
                    "mut.", TokenKind.UNKNOWN, (), None, 0, 2,
                    status=ReadingStatus.LOST,
                    annotations={"apparatus": "mutila - mutilated"},
                ),
                # apparatus: notation about the object, between stretches of text
                Token(
                    "vac.", TokenKind.SEPARATOR, (), None, 0, 3,
                    status=ReadingStatus.CERTAIN,
                    annotations={"apparatus": "vacat - space left blank"},
                ),
                # a WORD whose reading is not preserved
                Token(
                    "ke-ro", TokenKind.WORD, ("ke", "ro"), None, 0, 4,
                    status=ReadingStatus.LOST,
                ),
                # a restored reading is kept: the editor is confident of it
                Token(
                    "[KO]", TokenKind.WORD, ("KO",), None, 0, 5,
                    status=ReadingStatus.RESTORED,
                ),
                Token("30", TokenKind.NUMERAL, ("30",), None, 0, 6),
                Token(".", TokenKind.PUNCT, (".",), None, 0, 7),
                # an empty label a decomposition left behind
                Token("wa-na-ka", TokenKind.WORD, ("wa", "", "ka"), None, 0, 8),
            ],
        )
    ]


# -- the shared sign stream --------------------------------------------------


def test_the_shared_stream_is_exactly_the_attested_signs():
    # Stated independently of implementation: the signs a scribe wrote,
    # in order, with the lacuna reading, the apparatus, the numeral, the
    # punctuation and the empty label left out.
    assert _stats_stream(_mixed_corpus()) == [
        "pa", "i", "to", "OVIS", "KO", "wa", "ka",
    ]


def test_apparatus_never_reaches_the_sign_stream():
    stream = _stats_stream(_mixed_corpus())
    for marker in ("mut.", "vac.", "[KO]", "ke", "ro", "30", ".", ""):
        assert marker not in stream


# -- the Linear B loader the rule keys on ------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "status"),
    [
        # destroyed or unread: nothing is preserved there
        ("mut.", TokenKind.UNKNOWN, ReadingStatus.LOST),
        ("vest.", TokenKind.UNKNOWN, ReadingStatus.LOST),
        ("]vest.[", TokenKind.UNKNOWN, ReadingStatus.LOST),
        ("deest", TokenKind.UNKNOWN, ReadingStatus.LOST),
        ("[", TokenKind.UNKNOWN, ReadingStatus.LOST),
        ("]", TokenKind.UNKNOWN, ReadingStatus.LOST),
        # notation about the object: text stands on either side of it
        ("vac.", TokenKind.SEPARATOR, ReadingStatus.CERTAIN),
        ("v.", TokenKind.SEPARATOR, ReadingStatus.CERTAIN),
        ("lat. dex.".split()[1], TokenKind.SEPARATOR, ReadingStatus.CERTAIN),
        ("⟦⟧", TokenKind.SEPARATOR, ReadingStatus.CERTAIN),
    ],
)
def test_apparatus_token_carries_no_signs(text, kind, status):
    t = loader.classify(text, 0, 0)
    assert (t.kind, t.status) == (kind, status)
    assert t.signs == ()
    assert "apparatus" in t.annotations
    assert not stats._bears_signs(t)


@pytest.mark.parametrize(
    ("text", "kind", "signs", "status"),
    [
        ("pa-i-to", TokenKind.WORD, ("pa", "i", "to"), ReadingStatus.CERTAIN),
        # a restored reading is classified on the text inside its brackets
        ("[ko-no]", TokenKind.WORD, ("ko", "no"), ReadingStatus.RESTORED),
        ("[KO]", TokenKind.LOGOGRAM, ("KO",), ReadingStatus.RESTORED),
        ("OVIS", TokenKind.LOGOGRAM, ("OVIS",), ReadingStatus.CERTAIN),
        ("VIR+[?]", TokenKind.LOGOGRAM, ("VIR+[?]",), ReadingStatus.UNCLEAR),
        ("𐄁", TokenKind.SEPARATOR, ("𐄁",), ReadingStatus.CERTAIN),
        ("30", TokenKind.NUMERAL, ("30",), ReadingStatus.CERTAIN),
    ],
)
def test_reading_keeps_its_signs_and_status(text, kind, signs, status):
    t = loader.classify(text, 0, 0)
    assert (t.kind, t.signs, t.status) == (kind, signs, status)
    assert "apparatus" not in t.annotations


def test_bracket_status_is_the_only_reader_of_the_brackets():
    # A reading and an apparatus token bracketed the same way get the same status,
    # because both ask `_bracket_status`. A second inline copy of the rule would
    # let the two drift.
    for text in ("[KO]", "VIR+[?]", "pa-i-to", "]ke", "ki[", "a-?"):
        assert loader.classify(text, 0, 0).status == loader._bracket_status(text)
    assert loader._bracket_status("[KO]") is ReadingStatus.RESTORED
    assert loader._bracket_status("VIR+[?]") is ReadingStatus.UNCLEAR
    assert loader._bracket_status("]ke") is ReadingStatus.UNCLEAR
    assert loader._bracket_status("pa-i-to") is ReadingStatus.CERTAIN


def test_apparatus_marker_is_module_private():
    # Nothing outside the loader consumes it; the expansion travels in
    # `annotations["apparatus"]`.
    assert "apparatus_marker" not in vars(loader)
    assert callable(loader._apparatus_marker)
    assert loader._apparatus_marker("mut.") == ("mut.", "mutila — mutilated")
    assert loader._apparatus_marker("pa-i-to") is None


def test_loader_built_document_excludes_its_apparatus_from_the_sign_stream():
    # The real classification path, over a transliteration line as an edition
    # prints it.
    line = ["pa-i-to", "]vest.[", "OVIS", "mut.", "30", "vac.", "ka-ne"]
    docs = [_doc("PY-Ln", [loader.classify(w, 0, i) for i, w in enumerate(line)])]
    assert _stats_stream(docs) == ["pa", "i", "to", "OVIS", "ka", "ne"]
