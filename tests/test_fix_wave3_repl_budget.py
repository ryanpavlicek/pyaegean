"""REPL inline-JSON probes with UTF-8 BOM payloads.

The REPL decides twice whether a token is a corpus — once to validate ``use``, once to decide
whether a corpus-first line names its own corpus. Both probes must agree with what
:func:`aegean.core.resolve.read_corpus` actually loads, or the shell rewrites a line to read a
corpus the user did not name. A UTF-8 BOM is the case that separates them: it decodes to a
character, it is not whitespace, and the readers accept it.
"""

from __future__ import annotations

from aegean.cli._repl import (
    _looks_like_corpus,
    _opens_json,
    _session_corpus_error,
    _with_session_corpus,
)
from aegean.core.corpus import _BOM, Corpus
from aegean.core.model import Document, Token, TokenKind
from aegean.core.resolve import read_corpus


def _tiny_corpus() -> Corpus:
    """A two-document corpus with ids that no registered corpus uses."""
    docs = [
        Document(
            id=doc_id,
            script_id="lineara",
            tokens=[Token(text=text, kind=TokenKind.WORD, line_no=1, position=0)],
            lines=[[0]],
        )
        for doc_id, text in (("WAVE3-A", "alpha"), ("WAVE3-B", "beta"))
    ]
    return Corpus(script_id="lineara", documents=docs)


class TestReplJsonProbeBom:
    """The BOM'd payload is a corpus the resolver loads, so both probes must call it one."""

    def test_resolver_loads_the_bom_payload_as_json(self) -> None:
        # The premise the probes have to agree with: this spec is a loadable corpus.
        payload = _tiny_corpus().to_json()
        assert [d.id for d in read_corpus(_BOM + payload)] == ["WAVE3-A", "WAVE3-B"]

    def test_opens_json_matches_the_resolver_on_a_bom(self) -> None:
        payload = _tiny_corpus().to_json()
        assert _opens_json(payload) is True
        assert _opens_json(_BOM + payload) is True
        assert _opens_json(_BOM + "\n  " + payload) is True
        assert _opens_json("lineara") is False
        assert _opens_json(_BOM + "lineara") is False

    def test_session_corpus_rejects_bom_json_as_unreloadable(self) -> None:
        payload = _tiny_corpus().to_json()
        plain = _session_corpus_error(payload)
        bom = _session_corpus_error(_BOM + payload)
        assert plain is not None and "re-loadable" in plain
        # The BOM must not turn "this is inline JSON" into "I have never heard of this corpus".
        assert bom == plain
        assert "unknown corpus" not in bom

    def test_looks_like_corpus_sees_bom_json(self) -> None:
        payload = _tiny_corpus().to_json()
        assert _looks_like_corpus(payload) is True
        assert _looks_like_corpus(_BOM + payload) is True


class TestReplSessionCorpusSubstitution:
    """The consequence of a missed probe: the line is rewritten onto the wrong corpus."""

    def test_bom_json_keeps_its_own_corpus_in_the_corpus_position(self) -> None:
        payload = _tiny_corpus().to_json()
        for spec in (payload, _BOM + payload):
            rewritten = _with_session_corpus(["stats", spec], "lineara")
            assert rewritten == ["stats", spec], "the line names its own corpus; nothing is injected"

    def test_the_analysed_corpus_is_the_one_the_line_named(self) -> None:
        # What the rewrite decides is which documents get analysed. Resolve the corpus the
        # rewritten line actually points at and check it is the user's, not the session default.
        payload = _tiny_corpus().to_json()
        rewritten = _with_session_corpus(["stats", _BOM + payload], "lineara")
        analysed = read_corpus(rewritten[1])
        assert [d.id for d in analysed] == ["WAVE3-A", "WAVE3-B"]
        # And it is genuinely a different corpus from the session default it could have become.
        session = read_corpus("lineara")
        assert [d.id for d in analysed] != [d.id for d in session]
        assert len(analysed) < len(session)

    def test_a_non_corpus_token_still_receives_the_session_corpus(self) -> None:
        # The injection itself must keep working; the fix narrows nothing but the JSON probe.
        assert _with_session_corpus(["stats"], "lineara") == ["stats", "lineara"]
        assert _with_session_corpus(["show", "HT13"], "lineara") == ["show", "lineara", "HT13"]
        assert _with_session_corpus(["show", "linearb", "HT13"], "lineara") == [
            "show",
            "linearb",
            "HT13",
        ]
