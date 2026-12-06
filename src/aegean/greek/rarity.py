"""Terminology rarity: a corpus-relative vocabulary-rarity score for Greek text.

How rare is a text's vocabulary, measured against a reference corpus? Rare, technical, or
documentary terms are where a translator (human or model) is most likely to stumble, so this
is a cheap, offline, deterministic *translation-difficulty* estimator and a guide for when
lexical grounding is worth applying.

Rarity is always **relative to the corpus you pass**: score against the Greek NT and a word's
rarity reflects how unusual it is in Koine; score against a tragedy and it reflects that
register. Each content word is scored by its lemma's frequency in the reference corpus on a
log scale (0 = as common as the corpus's most frequent lemma, 1 = absent from it); the overall
score is the mean over the text's words. Lemmas come from a token's gold annotation when the
corpus carries one (e.g. the NT), otherwise from the active lemmatizer.

Heuristic and exploratory: a rarity score is a difficulty *signal*, not a measured accuracy.
"""

from __future__ import annotations

import math
import unicodedata
from collections import Counter, OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Any

from ..core.model import Document, TokenKind

__all__ = ["RarityResult", "WordRarity", "terminology_rarity"]

_FREQ_CACHE_MAXSIZE = 8
_FREQ_CACHE_LOCK = Lock()
_FREQ_CACHE: OrderedDict[
    tuple[tuple[tuple[int, str, int], ...], tuple[int, int, int, int, int]],
    tuple[tuple[Document, ...], Counter[str]],
] = OrderedDict()


@dataclass(frozen=True, slots=True)
class WordRarity:
    """One word's rarity against the reference corpus."""

    word: str
    lemma: str
    count: int      # the lemma's frequency in the reference corpus
    rarity: float   # 0 (common) .. 1 (absent)
    label: str      # absent / hapax / rare / uncommon / common


@dataclass(frozen=True, slots=True)
class RarityResult:
    """A text's terminology rarity against a reference corpus."""

    overall: float            # mean word rarity, 0 (easy) .. 1 (all-rare)
    words: tuple[WordRarity, ...]
    corpus_lemmas: int        # distinct lemmas in the reference corpus
    corpus_tokens: int        # total word tokens in the reference corpus

    def hardest(self, n: int = 5) -> tuple[WordRarity, ...]:
        """The ``n`` rarest words, most rare first."""
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError(f"n must be a non-negative integer, got {n!r}")
        if n == 0:
            return ()
        return tuple(sorted(self.words, key=lambda w: -w.rarity)[:n])


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).strip().lower()


def _label(count: int) -> str:
    if count == 0:
        return "absent"
    if count == 1:
        return "hapax"
    if count <= 5:
        return "rare"
    if count <= 20:
        return "uncommon"
    return "common"


def _reference_documents(corpus: object) -> list[Document]:
    """Coerce a corpus, a query's results, or an iterable of Documents to a list.

    `Corpus.query` returns `aegean.analysis.QueryResults`, whose matched documents are
    its ``inscriptions``, so a queried subset is a reference corpus in its own right and
    rarity is scored against that subset's register. Anything else that yields documents
    (a `Corpus`, a plain list) is taken as it comes; anything that does not raises a
    ``TypeError`` naming what arrived."""
    docs: Any = getattr(corpus, "inscriptions", None)
    if docs is None:
        docs = getattr(corpus, "documents", corpus)
    try:
        out = list(docs)
    except TypeError:
        raise TypeError(
            f"expected a corpus or documents, got {type(corpus).__name__}"
        ) from None
    if out and not isinstance(out[0], Document):
        raise TypeError(f"expected a corpus or documents, got {type(out[0]).__name__}")
    return out


def _backend_signature() -> tuple[int, int, int, int, int]:
    from . import joint, lemmatizer, neural_lemmatizer, paradigms, treebank

    return (
        id(joint.active()),
        id(treebank.active()),
        id(neural_lemmatizer.active()),
        id(lemmatizer.active()),
        id(paradigms.active()),
    )


def _compute_corpus_lemma_freqs(docs: list[Document]) -> Counter[str]:
    from . import joint
    from .lemmatize import lemmatize

    neural_active = joint.active() is not None
    freqs: Counter[str] = Counter()
    for doc in docs:
        if neural_active:
            missing_indices: list[int] = []
            for idx, tok in enumerate(doc.tokens):
                if tok.kind is not TokenKind.WORD:
                    continue
                ann = getattr(tok, "annotations", None) or {}
                gold = ann.get("lemma")
                if gold:
                    freqs[_norm(gold)] += 1
                else:
                    missing_indices.append(idx)
            if missing_indices:
                forms = [t.text for t in doc.tokens]
                try:
                    ana = joint.analyze_sentence(forms)
                except joint.NeuralInputTooLongError:
                    ana = joint.analyze_sentence(forms, long_input="windowed")
                for idx in missing_indices:
                    lemma = ana.lemma[idx] or doc.tokens[idx].text
                    if lemma:
                        freqs[_norm(lemma)] += 1
        else:
            for tok in doc.tokens:
                if tok.kind is not TokenKind.WORD:
                    continue
                ann = getattr(tok, "annotations", None) or {}
                lemma = ann.get("lemma") or lemmatize(tok.text)
                if lemma:
                    freqs[_norm(lemma)] += 1
    return freqs


def _cached_corpus_lemma_freqs(corpus: object) -> Counter[str]:
    docs = _reference_documents(corpus)
    doc_sig = tuple((id(d), d.id, len(d.tokens)) for d in docs)
    key = (doc_sig, _backend_signature())
    with _FREQ_CACHE_LOCK:
        hit = _FREQ_CACHE.get(key)
        if hit is not None:
            _FREQ_CACHE.move_to_end(key)
            return hit[1]
    freqs = _compute_corpus_lemma_freqs(docs)
    with _FREQ_CACHE_LOCK:
        _FREQ_CACHE[key] = (tuple(docs), freqs)
        _FREQ_CACHE.move_to_end(key)
        while len(_FREQ_CACHE) > _FREQ_CACHE_MAXSIZE:
            _FREQ_CACHE.popitem(last=False)
    return freqs


def _corpus_lemma_freqs(corpus: object) -> Counter[str]:
    """Lemma frequencies of a reference corpus: gold lemma from a token's annotation when
    present, else the active lemmatizer."""
    return Counter(_cached_corpus_lemma_freqs(corpus))


def _rarity_from_freqs(text: str, freqs: Counter[str]) -> RarityResult:
    """Score the terminology rarity of ``text`` from precomputed lemma frequencies."""
    from . import joint
    from .lemmatize import lemmatize
    from .tokenize import tokenize, tokenize_words

    total = sum(freqs.values())
    max_count = max(freqs.values(), default=0)
    denom = math.log1p(max_count) or 1.0

    word_lemmas: list[tuple[str, str]] = []
    if joint.active() is not None:
        if text.strip():
            from .pipeline import pipeline

            toks = tokenize(text)
            recs = pipeline(text, parse=False, long_input="windowed")
            if len(recs) == len(toks):
                word_lemmas = [
                    (tok.text, rec.lemma or tok.text)
                    for tok, rec in zip(toks, recs)
                    if tok.kind is TokenKind.WORD
                ]
            else:
                word_lemmas = [
                    (rec.text, rec.lemma or rec.text)
                    for rec in recs
                    if rec.upos != "PUNCT"
                ]
    else:
        word_lemmas = [(w, lemmatize(w) or w) for w in tokenize_words(text)]

    out: list[WordRarity] = []
    for w, lemma in word_lemmas:
        count = freqs.get(_norm(lemma), 0)
        rarity = 1.0 - math.log1p(count) / denom  # count==0 -> 1.0, max_count -> 0.0
        out.append(WordRarity(word=w, lemma=lemma, count=count, rarity=rarity, label=_label(count)))

    overall = sum(w.rarity for w in out) / len(out) if out else 0.0
    return RarityResult(
        overall=overall, words=tuple(out), corpus_lemmas=len(freqs), corpus_tokens=total
    )


def terminology_rarity(text: str, corpus: object) -> RarityResult:
    """Score the terminology rarity of ``text`` against a reference ``corpus``.

    ``corpus`` is any `aegean.Corpus`, the results of a `Corpus.query`, or a list of
    documents; its word tokens define the frequency basis, so the score is relative to
    that material's register and a queried subset scores against the subset. Returns the
    overall score plus a per-word breakdown (use ``.hardest()`` to surface the rare terms).
    """
    return _rarity_from_freqs(text, _cached_corpus_lemma_freqs(corpus))
