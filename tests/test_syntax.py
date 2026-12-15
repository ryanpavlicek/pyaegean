"""Greek dependency tree data model, AGDT gold loader, and neural parse() guard."""

from __future__ import annotations

import pathlib

import pytest

from aegean import greek
from aegean.greek.syntax import DepTree, ParserNotLoadedError, load_gold_trees

FIXTURE_DIR = pathlib.Path(__file__).parent / "fixtures" / "agdt-dep"


@pytest.fixture(autouse=True)
def _restore_default() -> None:
    yield
    greek.disable_neural_pipeline()


def _gold_trees() -> list[DepTree]:
    return load_gold_trees(source_dir=FIXTURE_DIR)


def test_load_gold_trees_and_model() -> None:
    trees = _gold_trees()
    assert len(trees) == 2
    t = trees[0]
    assert [tok.form for tok in t.tokens] == ["ὁ", "ἄνθρωπος", "λόγον", "γράφει"]
    root = t.root()
    assert root is not None and root.form == "γράφει" and root.relation == "PRED"
    assert t.tokens[1].upos == "NOUN"          # postag decoded via the treebank
    assert {c.form for c in t.children(4)} == {"ἄνθρωπος", "λόγον"}
    assert t.head_of(2) is root                 # ἄνθρωπος → γράφει
    assert t.is_projective()


def test_parse_requires_neural_pipeline() -> None:
    greek.disable_neural_pipeline()
    with pytest.raises(ParserNotLoadedError):
        greek.parse("ὁ λόγος")
