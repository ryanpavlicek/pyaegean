"""Greek dependency tree data model, AGDT gold loader, and neural parsing facade.

``parse()`` returns a :class:`DepTree` using the active joint neural pipeline
(:func:`aegean.greek.use_neural_pipeline`), producing Universal Dependencies
(UD) relations alongside predicted lemmas, UPOS, and morphology. Call
``aegean.greek.use_neural_pipeline()`` before calling ``parse()``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from . import treebank

__all__ = [
    "DepToken",
    "DepTree",
    "ParserNotLoadedError",
    "load_gold_trees",
    "parse",
]

_ROOT = 0  # the artificial root token id


class ParserNotLoadedError(RuntimeError):
    """Raised when ``parse`` is called before ``aegean.greek.use_neural_pipeline()``."""


# --- data model --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DepToken:
    """One token in a dependency tree (1-based ``id``; ``head=0`` is the root)."""

    id: int
    form: str
    lemma: str
    upos: str
    head: int
    relation: str
    postag: str = ""  # raw Perseus 9-char tag (morphology features via treebank.decode_postag)


@dataclass(frozen=True, slots=True)
class DepTree:
    """A dependency tree over a sentence's tokens."""

    tokens: tuple[DepToken, ...]

    def root(self) -> DepToken | None:
        """The token whose head is the artificial root (0)."""
        return next((t for t in self.tokens if t.head == _ROOT), None)

    def head_of(self, token_id: int) -> DepToken | None:
        head = next((t.head for t in self.tokens if t.id == token_id), None)
        if head is None or head == _ROOT:
            return None
        return next((t for t in self.tokens if t.id == head), None)

    def children(self, token_id: int) -> list[DepToken]:
        return [t for t in self.tokens if t.head == token_id]

    def is_projective(self) -> bool:
        """Whether the tree has no crossing arcs."""
        arcs = [(min(t.id, t.head), max(t.id, t.head)) for t in self.tokens if t.head != _ROOT]
        for i, (a1, a2) in enumerate(arcs):
            for a3, a4 in arcs[i + 1 :]:
                if a1 < a3 < a2 < a4 or a3 < a1 < a4 < a2:
                    return False
        return True

    def __str__(self) -> str:
        by_id = {t.id: t for t in self.tokens}
        lines = []
        for t in self.tokens:
            head_form = "ROOT" if t.head == _ROOT else by_id[t.head].form
            lines.append(f"{t.id}\t{t.form}\t{t.upos}\t{t.relation}\t->{t.head}({head_form})")
        return "\n".join(lines)

    def _repr_html_(self) -> str:
        import html

        rows = "".join(
            f"<tr><td>{t.id}</td><td><b>{html.escape(t.form)}</b></td>"
            f"<td>{t.upos}</td><td>{html.escape(t.relation)}</td>"
            f"<td>{'ROOT' if t.head == _ROOT else t.head}</td></tr>"
            for t in self.tokens
        )
        return (
            "<table><tr><th>#</th><th>form</th><th>pos</th><th>rel</th><th>head</th></tr>"
            f"{rows}</table>"
        )


# --- AGDT gold-tree loading --------------------------------------------------


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def load_gold_trees(*, source_dir: Path | str | None = None) -> list[DepTree]:
    """Load AGDT sentences as gold ``DepTree`` objects (fetching the treebank on
    first use, unless ``source_dir`` is given)."""
    if source_dir is not None:
        files = sorted(Path(source_dir).glob("*.xml"))
    else:
        files = sorted(treebank.agdt_dir(download=True).glob("*.tb.xml"))

    trees: list[DepTree] = []
    for fp in files:
        if not fp.exists():
            continue
        for _event, elem in ET.iterparse(str(fp), events=("end",)):
            if _local(elem.tag) != "sentence":
                continue
            toks: list[DepToken] = []
            ok = True
            for w in elem:
                if _local(w.tag) != "word":
                    continue
                form, rel = w.get("form"), w.get("relation")
                if form is None or rel is None:
                    ok = False
                    break
                try:
                    tid, thead = int(w.get("id") or ""), int(w.get("head") or "")
                except ValueError:
                    ok = False
                    break
                feats = treebank.decode_postag(w.get("postag") or "")
                toks.append(
                    DepToken(
                        id=tid,
                        form=form,
                        lemma=w.get("lemma") or form,
                        upos=feats.get("pos", "X"),
                        head=thead,
                        relation=rel,
                        postag=w.get("postag") or "",
                    )
                )
            elem.clear()
            if ok and toks and [t.id for t in toks] == list(range(1, len(toks) + 1)):
                if all(0 <= t.head <= len(toks) for t in toks):
                    trees.append(DepTree(tokens=tuple(toks)))
    return trees


def active() -> Any:
    """Return the active parser backend (delegates to the joint neural pipeline)."""
    from . import joint

    return joint.active()


def parse(sentence: str | list[str]) -> DepTree:
    """Parse a Greek sentence (a string or a list of tokens) into a ``DepTree``.

    Uses the joint neural pipeline (``aegean.greek.use_neural_pipeline()``),
    producing Universal Dependencies (UD) relations and predicted morphology.
    """
    from . import joint
    from .tokenize import tokenize

    if joint.active() is None:
        raise ParserNotLoadedError(
            "dependency parser not loaded — call aegean.greek.use_neural_pipeline() first"
        )
    words = (
        [t.text for t in tokenize(sentence)]
        if isinstance(sentence, str)
        else list(sentence)
    )
    ana = joint.analyze_sentence(words)
    return DepTree(
        tuple(
            DepToken(
                id=i + 1,
                form=f,
                lemma=ana.lemma[i],
                upos=ana.upos[i],
                head=ana.head[i],
                relation=ana.deprel[i],
                postag=ana.xpos[i],
            )
            for i, f in enumerate(ana.tokens)
        )
    )
