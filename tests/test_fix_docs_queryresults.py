"""The analysis layer accepts a query's results wherever it accepts a corpus.

`Corpus.query` returns `aegean.analysis.QueryResults`, so "query, then analyse" is the
documented way to measure a subset. Every coercer in the analysis layer therefore takes a
result set, a `Corpus`, a plain list of documents (and, where it always has, a single
`Document`) and yields the same answer for the same documents, while still refusing a
wrong argument with a ``TypeError`` that names what arrived.
"""

from __future__ import annotations

import pytest

from aegean.analysis import (
    FilterRow,
    dispersion,
    dispersions,
    keyness,
)
from aegean.core.corpus import Corpus
from aegean.core.model import Document, DocumentMeta, Token, TokenKind


def _doc(doc_id: str, words: list[str], *, site: str = "HT", period: str = "") -> Document:
    tokens = [
        Token(w, TokenKind.WORD, tuple(w.split("-")), None, 0, i) for i, w in enumerate(words)
    ]
    return Document(
        id=doc_id,
        script_id="lineara",
        tokens=tokens,
        lines=[list(range(len(tokens)))] if tokens else [],
        meta=DocumentMeta(site=site, period=period),
    )


# A corpus small enough to analyse exhaustively, with two sites so a query can
# subset it and the subset can be compared against the same documents by hand.
DOCS = [
    _doc("HT1", ["ku-ro", "pa-i-to", "da-ma-te"], site="Hagia Triada", period="15th c. BC"),
    _doc("HT2", ["ku-ro", "pa-i-to", "di-na"], site="Hagia Triada", period="15th c. BC"),
    _doc("HT3", ["ku-ro", "da-ma-te", "di-na"], site="Hagia Triada", period="LM IB"),
    _doc("ZA1", ["a-ta-i", "ku-ro", "pa-i-to"], site="Zakros", period="15th c. BC"),
]
CORPUS = Corpus(DOCS, None, None, "lineara")
HAGIA = [d for d in DOCS if d.meta.site == "Hagia Triada"]


def _hagia_results():
    """The Hagia Triada subset as `Corpus.query` returns it."""
    results = CORPUS.query([FilterRow("site-is", "Hagia Triada")])
    assert [d.id for d in results.inscriptions] == ["HT1", "HT2", "HT3"]
    return results


# ── each coercer takes a result set, and answers what the documents answer ────


def test_dispersions_over_query_results_match_the_matched_documents():
    results = _hagia_results()
    assert dispersions(results, min_frequency=1) == dispersions(HAGIA, min_frequency=1)
    # And the subset is genuinely the subset: dispersion spreads ku-ro over the three
    # queried documents, not over the whole corpus's four.
    assert dispersion(results, "ku-ro").parts == 3
    assert dispersion(CORPUS, "ku-ro").parts == 4


def test_keyness_takes_query_results_on_either_side():
    results = _hagia_results()
    expected = keyness(HAGIA, DOCS, min_target=1)
    assert keyness(results, CORPUS, min_target=1) == expected
    assert keyness(HAGIA, CORPUS, min_target=1) == expected
    assert keyness(results, DOCS, min_target=1) == expected


# ── the inputs that already worked keep working ──────────────────────────────


def test_corpus_and_document_list_are_unchanged():
    assert dispersions(CORPUS, min_frequency=1) == dispersions(DOCS, min_frequency=1)
    assert keyness(CORPUS, DOCS, min_target=1) == keyness(DOCS, CORPUS, min_target=1)


def test_words_only_results_behave_like_no_documents():
    # ``output="words"`` produces a result set with no matched inscriptions; it must
    # read as an empty document list, not as an unusable argument.
    words = CORPUS.query([FilterRow("word-contains", "ku")], output="words")
    assert words.words and not words.inscriptions
    # Where no documents is an error, it is the same error either way.
    for empty in (words, []):
        with pytest.raises(ValueError, match="no countable items"):
            dispersions(empty)


# ── a wrong argument still fails cleanly, naming what arrived ────────────────


@pytest.mark.parametrize(
    "call",
    [
        lambda arg: dispersions(arg),
        lambda arg: dispersion(arg, "ku-ro"),
        lambda arg: keyness(arg, CORPUS),
        lambda arg: keyness(CORPUS, arg),
    ],
)
def test_non_iterable_argument_raises_typeerror_naming_it(call):
    with pytest.raises(TypeError, match="corpus or documents, got int"):
        call(7)


@pytest.mark.parametrize(
    "call",
    [
        lambda arg: dispersions(arg),
        lambda arg: dispersion(arg, "ku-ro"),
        lambda arg: keyness(arg, CORPUS),
        lambda arg: keyness(CORPUS, arg),
    ],
)
def test_list_of_non_documents_raises_typeerror_naming_the_element(call):
    with pytest.raises(TypeError, match="corpus or documents, got str"):
        call(["not", "a", "document"])
