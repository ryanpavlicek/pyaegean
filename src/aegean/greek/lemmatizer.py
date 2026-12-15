"""Chrupała-style edit-tree codec shared by ``grc-joint`` neural lemmatization.

An edit tree is a compact JSON-native recursive transform mapping a surface Greek
word form to its lemma:

- ``["keep"]``: emit the segment unchanged
- ``["sub", replacement]``: replace the segment with ``replacement``
- ``["node", prefix_len, suffix_len, left_tree, right_tree]``: keep the shared
  stem and recursively edit prefix and suffix
"""

from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from typing import Any

__all__ = [
    "EditTree",
    "apply_tree",
    "build_tree",
]

EditTree = Any


@lru_cache(maxsize=200_000)
def _norm(form: str) -> str:
    """NFC-normalize preserving case so proper nouns and sentence-initial capitals stay distinct."""
    return unicodedata.normalize("NFC", form)


def _lcs(a: str, b: str) -> tuple[int, int, int]:
    """Longest common contiguous substring: ``(start_in_a, start_in_b, length)``."""
    if not a or not b:
        return (0, 0, 0)
    best = end_a = end_b = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, end_a, end_b = cur[j], i, j
        prev = cur
    if best == 0:
        return (0, 0, 0)
    return (end_a - best, end_b - best, best)


def build_tree(w: str, lemma: str) -> EditTree:
    """Build the edit tree transforming form segment ``w`` into lemma segment ``lemma``."""
    if w == lemma:
        return ["keep"]
    sa, sb, ln = _lcs(w, lemma)
    if ln == 0:
        return ["sub", lemma]
    left = build_tree(w[:sa], lemma[:sb])
    right = build_tree(w[sa + ln :], lemma[sb + ln :])
    return ["node", sa, len(w) - (sa + ln), left, right]


def apply_tree(tree: EditTree, w: str) -> str | None:
    """Apply an edit tree to a form; returns ``None`` if it structurally does not fit ``w``."""
    kind = tree[0]
    if kind == "keep":
        return w
    if kind == "sub":
        return tree[1]  # type: ignore[no-any-return]
    _, plen, slen, left, right = tree
    if plen + slen > len(w):
        return None
    pref = apply_tree(left, w[:plen])
    suf = apply_tree(right, w[len(w) - slen :] if slen else "")
    if pref is None or suf is None:
        return None
    mid = w[plen : len(w) - slen] if slen else w[plen:]
    return pref + mid + suf


def _key(tree: EditTree) -> str:
    return json.dumps(tree, ensure_ascii=False, separators=(",", ":"))


_IDENTITY = ["keep"]
_IDENTITY_KEY = _key(_IDENTITY)
