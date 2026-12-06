"""Tests for the pluggable lexicon registry (``greek.lexica``)."""

from __future__ import annotations

import pytest

from aegean import greek
from aegean.greek import koine
from aegean.greek import lexicons as lexmod


@pytest.fixture(autouse=True)
def _reset_lexica():
    """Each test starts and ends with no lexicon active."""
    lexmod._ACTIVE.clear()
    greek.disable_lsj()
    koine.disable_dodson()
    yield
    lexmod._ACTIVE.clear()
    greek.disable_lsj()
    koine.disable_dodson()


def test_lexica_lists_hosted_and_deeplink():
    ids = {i.id: i.hosted for i in greek.lexica()}
    assert ids["lsj"] is True
    assert ids["dodson"] is True
    assert ids["autenrieth"] is True  # hosted (prebuilt Homeric index)
    assert ids["slater"] is False  # deep-link only
    assert ids["montanari"] is False


def test_lexicon_link_logeion_and_perseus():
    assert (
        greek.lexicon_link("λόγος", lemmatize=False)
        == "https://logeion.uchicago.edu/%CE%BB%CF%8C%CE%B3%CE%BF%CF%82"
    )
    assert greek.lexicon_link("λόγος", service="perseus", lemmatize=False).startswith(
        "https://www.perseus.tufts.edu/hopper/morph?l="
    )
    with pytest.raises(KeyError):
        greek.lexicon_link("λόγος", service="nope")


def test_deeplink_only_lexicon_guard():
    with pytest.raises(ValueError, match="deep-link only"):
        greek.use_lexicon("slater")


def test_unknown_lexicon_raises():
    with pytest.raises(KeyError):
        greek.use_lexicon("does-not-exist")
    with pytest.raises(KeyError):
        greek.gloss("λόγος", dictionary="does-not-exist")


def test_gloss_requires_active_lexicon():
    with pytest.raises(greek.LexiconNotLoadedError):
        greek.gloss("λόγος")
    with pytest.raises(greek.LexiconNotLoadedError):
        greek.gloss("λόγος", dictionary="dodson")  # registered but not loaded


def test_dodson_through_registry():
    greek.use_dodson()
    g = greek.gloss("λόγος", dictionary="dodson")
    assert g and "word" in g
    assert greek.gloss("λόγος") == g  # an unspecified dictionary uses the active one
    e = greek.entry("λόγος", dictionary="dodson")
    assert e is not None
    assert e.lexicon == "dodson"
    assert e.headword
    assert "dodson" in greek.active_lexica()


def test_lexentry_str():
    greek.use_dodson()
    e = greek.entry("λόγος", dictionary="dodson")
    assert e is not None
    assert str(e).startswith(e.headword)
    assert "dodson" in str(e)


def test_multi_lexicon_direct_probe_and_single_lemmatize(monkeypatch):
    """Multi-lexicon lookup probes LSJ/Dodson/IndexLexicon directly before calling lemmatize() once."""
    import importlib

    lem_mod = importlib.import_module("aegean.greek.lemmatize")
    lsj_mod = importlib.import_module("aegean.greek.lexicon")
    from aegean.greek.lexindex import IndexLexicon

    # Build lightweight in-memory LSJ + IndexLexicon alongside Dodson
    lsj_data = {
        "μῆνις": {
            "hw": "μῆνις",
            "key": "mh=nis",
            "lead": "ιος, ἡ",
            "senses": [{"n": "A", "l": 1, "t": "wrath, especially of the gods"}],
            "short": "wrath, especially of the gods",
        }
    }
    monkeypatch.setattr(lsj_mod, "_ACTIVE", lsj_mod.LSJLexicon(lsj_data))
    greek.use_dodson()
    idx_lex = IndexLexicon(
        lexmod.LexiconInfo(
            id="autenrieth",
            name="Autenrieth",
            scope="Homeric",
            license="CC-BY-SA-3.0",
            source="Perseus",
            hosted=True,
        ),
        {"θεά": {"hw": "θεά", "def": "goddess"}},
    )
    lexmod._ACTIVE["autenrieth"] = idx_lex

    calls: list[str] = []
    real_lemmatize = lem_mod.lemmatize

    def _counting_lemmatize(word: str) -> str:
        calls.append(word)
        return real_lemmatize(word)

    monkeypatch.setattr(lem_mod, "lemmatize", _counting_lemmatize)

    # Direct hit in LSJ (dict -> LSJEntry conversion) invokes zero lemmatize calls
    e_lsj = greek.entry("μῆνις")
    assert e_lsj is not None
    assert e_lsj.lexicon == "lsj"
    assert e_lsj.headword == "μῆνις"
    assert "wrath" in e_lsj.gloss
    assert calls == []

    # Direct hit in Dodson / IndexLexicon invokes zero lemmatize calls
    e_dod = greek.entry("λόγος")
    assert e_dod is not None and e_dod.lexicon == "dodson"
    e_aut = greek.entry("θεά")
    assert e_aut is not None and e_aut.lexicon == "autenrieth" and "goddess" in e_aut.gloss
    assert calls == []

    # Unknown word across 3 active lexica invokes lemmatize() AT MOST ONCE (never 3x)
    assert greek.entry("ἀνύπαρκτοςλέξις") is None
    assert len(calls) == 1

