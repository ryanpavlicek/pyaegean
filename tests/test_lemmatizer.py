"""Chrupała-style edit-tree codec unit tests (shared by grc-joint neural lemmatization)."""

from __future__ import annotations

from aegean.greek.lemmatizer import _norm, apply_tree, build_tree


# --- edit-tree core ---------------------------------------------------------


def test_edit_tree_round_trips() -> None:
    tree = build_tree(_norm("λόγου"), _norm("λόγος"))
    assert apply_tree(tree, _norm("λόγου")) == _norm("λόγος")


def test_edit_tree_generalizes_to_unseen_forms() -> None:
    # the -ου → -ος rule learned from one o-stem applies to forms never seen
    tree = build_tree(_norm("λόγου"), _norm("λόγος"))
    assert apply_tree(tree, _norm("νόμου")) == _norm("νόμος")
    assert apply_tree(tree, _norm("δούλου")) == _norm("δούλος")


def test_edit_tree_handles_accent_shift() -> None:
    # grave → acute is a prefix/suffix rewrite the tree captures
    tree = build_tree(_norm("θεὸς"), _norm("θεός"))
    assert apply_tree(tree, _norm("θεὸς")) == _norm("θεός")


def test_apply_returns_none_when_tree_does_not_fit() -> None:
    tree = build_tree(_norm("λόγου"), _norm("λόγος"))  # needs >= 1 trailing char
    assert apply_tree(tree, "") is None


def test_norm_preserves_case() -> None:
    # case must NOT be folded — proper-noun lemmas are capitalized
    assert _norm("Ἀθηναῖος") == "Ἀθηναῖος"


def test_edit_tree_preserves_capitalization() -> None:
    # a capitalized form lemmatizes to a capitalized lemma (no lowercasing)
    tree = build_tree(_norm("Ἀθηναίων"), _norm("Ἀθηναῖος"))
    out = apply_tree(tree, _norm("Ἀθηναίων"))
    assert out == _norm("Ἀθηναῖος")
    assert out is not None and out[0] == "Ἀ"
