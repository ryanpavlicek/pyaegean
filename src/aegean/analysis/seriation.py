"""Seriation and rough chronology for assemblage data (EXPLORATORY).

Two classic archaeological tools, ported to the corpus model:

- :func:`chronology` reads each document's free-text ``meta.period`` into a numeric
  ``(start, end)`` year span, **reusing** :func:`aegean.viz.parse_period` (the same
  best-effort origDate reader the timeline plot uses), and reports the fraction it
  could not parse. What is unparseable is counted and surfaced, never guessed.
- :func:`seriate` builds the Brainerd-Robinson similarity matrix over an abundance
  table (rows = assemblages / documents, columns = types) and orders the rows by a
  deterministic spectral ordering (the Fiedler vector of the similarity's Laplacian),
  the seriation ordering that puts similar assemblages next to each other. Rows sharing
  no type at all are related by no similarity evidence, so the similarity graph is
  seriated one connected block at a time and the blocks are then placed by a stated
  convention. The result is independent of the order the rows were supplied in (up to
  the inherent reversal); where the similarity leaves the sequence genuinely
  undetermined, :func:`seriate` says so instead of inventing an order.

**Exploratory.** Seriation orders assemblages by *compositional similarity*; it is a
hypothesis about relative sequence, not a date. It has no inherent direction (an
ordering and its exact reverse are equally good solutions) and no absolute anchor:
tying either end to a calendar year needs external evidence. On the undeciphered
Aegean material a "type" is a sign or word form, so a seriation reflects graphotactic
or scribal drift as readily as time. Treat the output as a lead for a specialist to
test against stratigraphy and palaeography, never as dating evidence in itself.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..core.model import Document, ReadingStatus, TokenKind

__all__ = [
    "DocumentSpan",
    "Chronology",
    "chronology",
    "brainerd_robinson",
    "SeriationResult",
    "seriate",
]


def _documents(corpus: Any) -> list[Document]:
    """Coerce a single Document, a corpus, a query's results, or an iterable to a list.

    `Corpus.query` returns `aegean.analysis.QueryResults`, whose matched documents are its
    ``inscriptions``, so a queried subset can be dated or seriated directly. Anything else
    that yields documents (a `Corpus`, a plain list) is taken as it comes; anything that
    does not raises a ``TypeError`` naming what arrived."""
    if isinstance(corpus, Document):
        return [corpus]
    docs = getattr(corpus, "inscriptions", None)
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


def _matched_documents(obj: Any) -> list[Document] | None:
    """A query's matched documents, or ``None`` for anything that is not a result set.

    `Corpus.query` returns `aegean.analysis.QueryResults`, which holds its matches in
    ``inscriptions``. Standing the matches in for the result set at the entry point lets
    every path below treat a query exactly as it treats the same list of documents."""
    docs = getattr(obj, "inscriptions", None)
    return None if docs is None else list(docs)


def _is_corpus_like(obj: Any) -> bool:
    """True if ``obj`` is a Document, a Corpus (has ``.documents``), a query's results
    (which carry their matches in ``inscriptions``), or an iterable whose first element is
    a Document. A bare 2-D number matrix is not corpus-like."""
    if isinstance(obj, Document):
        return True
    docs = _matched_documents(obj)
    if docs is None:
        docs = getattr(obj, "documents", None)
    if docs is not None:
        docs = list(docs)
        return bool(docs) and isinstance(docs[0], Document)
    # A plain list/tuple/iterable of Documents (but not a matrix of numbers).
    try:
        first = next(iter(obj), None)
    except TypeError:
        return False
    return isinstance(first, Document)


# --------------------------------------------------------------------------- #
# Chronology
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class DocumentSpan:
    """One document's parsed date span (EXPLORATORY, best-effort).

    ``start``/``end`` are years with BCE negative and CE positive (e.g. ``-480``);
    both are ``None`` when ``meta.period`` carried no readable century or era-qualified
    year. ``midpoint`` is ``(start + end) / 2`` when parsed, else ``None``. The span
    comes from :func:`aegean.viz.parse_period`, a heuristic for aggregate binning, not
    a dating authority."""

    doc_id: str
    period_text: str
    start: int | None
    end: int | None

    @property
    def parsed(self) -> bool:
        return self.start is not None and self.end is not None

    @property
    def midpoint(self) -> float | None:
        if self.start is None or self.end is None:
            return None
        return (self.start + self.end) / 2


@dataclass(frozen=True)
class Chronology:
    """Per-document parsed date spans for a corpus (EXPLORATORY).

    ``spans`` is one :class:`DocumentSpan` per document in corpus order (parseable or
    not, never dropped). ``parsed``/``unparsed`` count how many spans carry a readable
    date; ``unparsed_fraction`` is ``unparsed / total``. A high unparsed fraction means
    the corpus's date metadata is mostly free text this reader cannot resolve, and any
    downstream ordering rests on only the parsed remainder."""

    spans: tuple[DocumentSpan, ...]
    parsed: int
    unparsed: int
    total: int

    @property
    def unparsed_fraction(self) -> float:
        return self.unparsed / self.total if self.total else 0.0

    def parsed_spans(self) -> list[DocumentSpan]:
        """Only the spans with a readable date, in corpus order."""
        return [s for s in self.spans if s.parsed]


def chronology(corpus: Any) -> Chronology:
    """Parse every document's ``meta.period`` into a numeric year span (EXPLORATORY).

    Reuses :func:`aegean.viz.parse_period` (BCE negative, CE positive) on each
    document's free-text date, returning a :class:`Chronology` that pairs the parsed
    spans with an honest count of what could not be read.

    Parameters
    ----------
    corpus:
        A ``Corpus``, ``QueryResults``, or iterable of ``Document``.

    **Caveat (EXPLORATORY).** ``parse_period`` is a best-effort reader of origDate-style
    strings, not a dating authority; a returned span is a coarse century-level bin, and
    the unparsed fraction is reported precisely because a corpus's dates are often
    imprecise or unreadable. This is input for a chronological hypothesis, not a date."""
    # Imported here, not at module scope: aegean.viz imports this package, so a
    # top-level import makes ``import aegean.viz`` fail in a fresh interpreter.
    from ..viz import parse_period

    docs = _documents(corpus)
    spans: list[DocumentSpan] = []
    parsed = 0
    for d in docs:
        text = d.meta.period or ""
        rng = parse_period(text)
        if rng is None:
            spans.append(DocumentSpan(d.id, text, None, None))
        else:
            parsed += 1
            spans.append(DocumentSpan(d.id, text, rng[0], rng[1]))
    total = len(docs)
    return Chronology(
        spans=tuple(spans),
        parsed=parsed,
        unparsed=total - parsed,
        total=total,
    )


# --------------------------------------------------------------------------- #
# Brainerd-Robinson similarity + seriation ordering
# --------------------------------------------------------------------------- #


def _to_matrix(rows: Sequence[Sequence[float]]) -> list[list[float]]:
    mat = [[float(x) for x in row] for row in rows]
    if not mat:
        raise ValueError("matrix has no rows")
    width = len(mat[0])
    if width == 0:
        raise ValueError("matrix rows are empty")
    if any(len(row) != width for row in mat):
        raise ValueError("all matrix rows must have the same number of columns")
    if any(x < 0 for row in mat for x in row):
        raise ValueError("abundance counts must be non-negative")
    return mat


def _row_percentages(mat: Sequence[Sequence[float]]) -> list[list[float]]:
    """Each row rescaled to sum to 100 (relative abundance); an all-zero row stays zero."""
    out: list[list[float]] = []
    for row in mat:
        total = sum(row)
        if total <= 0:
            out.append([0.0] * len(row))
        else:
            out.append([100.0 * x / total for x in row])
    return out


def _dot_py(a: Sequence[float], b: Sequence[float]) -> float:
    return float(sum(map(_mul, a, b)))


import operator as _operator  # noqa: E402

_mul = _operator.mul
_sub = _operator.sub
_dot: Any = getattr(math, "sumprod", _dot_py)


def _brainerd_robinson_from_pct(pct: Sequence[Sequence[float]]) -> list[list[float]]:
    """Brainerd-Robinson similarity matrix from already-rescaled row percentages."""
    n = len(pct)
    sim = [[0.0] * n for _ in range(n)]
    _abs = abs
    for i in range(n):
        pi = pct[i]
        sim_i = sim[i]
        sim_i[i] = 200.0 if sum(pi) > 0 else 0.0
        for j in range(i + 1, n):
            s = 200.0 - sum(map(_abs, map(_sub, pi, pct[j])))
            sim_i[j] = s
            sim[j][i] = s
    return sim


def brainerd_robinson(matrix: Sequence[Sequence[float]]) -> list[list[float]]:
    """The Brainerd-Robinson similarity matrix of an abundance table.

    Each row of ``matrix`` (an assemblage's type counts) is first rescaled to sum to
    100, then the similarity of two rows ``p`` and ``q`` is
    ``BR = 200 - Σ_k |p_k - q_k|``: **200** for identical proportional profiles, **0**
    for no shared types. The result is a symmetric ``n × n`` matrix with 200 on the
    diagonal.

    Raises ``ValueError`` on an empty or ragged matrix or negative counts. This is a
    proportional-abundance similarity; on undeciphered material the "types" are signs
    or word forms, so read it as compositional similarity, not chronology (EXPLORATORY)."""
    return _brainerd_robinson_from_pct(_row_percentages(_to_matrix(matrix)))


def _argsort(values: Sequence[float]) -> tuple[int, ...]:
    """Indices that sort ``values`` ascending, ties broken by original index (stable)."""
    return tuple(sorted(range(len(values)), key=lambda i: (values[i], i)))


# Above this row count the dense Jacobi eigensolver (O(n^3) per sweep) is too slow; a
# constant-deflated, positive-shifted power iteration is used instead. Real assemblage tables
# are far smaller than this, so the exact solver covers every ordinary seriation.
_DENSE_SOLVER_MAX_N = 160

# Power-iteration steps allowed per row of a block when the caller names no budget. The shift that
# keeps the powered operator positive definite is set above the block's row sums, and those grow
# with the block, so each step contracts the error less the larger the block is and the steps a
# block needs to settle rise with its size. A budget fixed independently of the block therefore
# settles a small block and stops short on a larger one, leaving an axis that is wherever the
# unsettled vector happened to be. Measured on planted tables and on real sign-abundance blocks,
# settling costs up to about a hundred steps per row.
_ITERATIONS_PER_ROW = 120

# A step costs work proportional to the block's row count squared, so a budget purely proportional
# to the block would let one large block run for an unbounded time before reporting that it never
# settled. The derived budget is therefore also held under a total-work allowance (steps times the
# squared row count), which keeps the longest a block can spend roughly flat in its size. Above the
# row count where this binds, an unsettled block is reported unsettled sooner rather than run
# longer; a caller who wants the longer run asks for it with an explicit ``max_iter``.
_DERIVED_WORK_ALLOWANCE = 2_000_000_000

# The derived budget never falls below the fixed budget it replaced. A larger cap can only let an
# iteration run further, and one that stopped because it had settled stops at the same step either
# way, so every block that settled under the old fixed budget keeps exactly the axis it had.
_MIN_DERIVED_MAX_ITER = 200

# Cyclic Jacobi sweeps allowed per row of a block when the caller names no budget. One sweep rotates
# away every off-diagonal once, and separating a block's eigenvalues takes more sweeps the larger
# the block is: measured over planted, dense, chain and singleton tables it costs up to about a
# third of a sweep per row, and on the slowest family found, blocks whose rows are identical or
# differ in the fourth decimal, about one sweep per row. A budget fixed independently of the matrix
# therefore finishes a small block and stops short on a larger one, leaving a half-rotated matrix
# whose diagonal is not yet the spectrum: on a forty-row chain cut off at three sweeps, the entry
# offered as the Fiedler eigenvalue is four times the block's real one and the vector beside it
# points elsewhere. Three sweeps per row leaves the measured worst case a factor of three of
# headroom.
_SWEEPS_PER_ROW = 3

# The derived sweep budget never falls below the fixed budget it replaced. A larger budget can only
# let the rotations run further, and a block that stopped because its off-diagonal had already gone
# to zero stops at the same sweep either way, so every block that finished under the old fixed
# budget keeps exactly the eigenvectors, and so exactly the axis, that it had.
_MIN_DERIVED_MAX_SWEEPS = 100

# Off-diagonal norm at or below which the rotations have separated the eigenvalues: what is left on
# the diagonal is the spectrum, and the accumulated rotations are its eigenvectors.
_JACOBI_OFF_TOLERANCE = 1e-13

# Two rows with no type in common score exactly 0 in exact arithmetic; rescaling the rows to
# percentages leaves a few ulps of the 0..200 scale behind, so a similarity at or below this
# is arithmetic residue, not a shared type. Genuine overlap is orders of magnitude larger:
# one shared occurrence in a million tokens still scores about 1e-4.
_EDGE_TOLERANCE = 1e-9

# The seriation axis is a unit vector, so rows whose components differ by no more than this
# sit at the same position on it. Real structure separates rows by far more; solver residue
# is around 1e-15.
_TIE_TOLERANCE = 1e-9

# Relative separation between the Fiedler eigenvalue and the next one. At or below this the
# eigenvalue is repeated, its eigenspace has more than one dimension, and no single vector is
# *the* seriation axis.
_DEGENERACY_TOLERANCE = 1e-9

# Squared distance below which two power-iteration runs from different starting vectors have
# converged on the same axis (up to sign). The iteration stops at a step-to-step change of
# 1e-14, so converged runs agree far more closely than this; a repeated eigenvalue leaves them
# order-1 apart.
_AXIS_AGREEMENT = 1e-8

# One row's identity for ordering purposes: either the counts as supplied or, where the
# similarity's own notion of sameness is what matters, the row rescaled to percentages.
Key = tuple[float, ...]


def _components(sim: list[list[float]]) -> list[tuple[int, ...]]:
    """The connected components of the similarity graph, each sorted ascending.

    Two rows are linked when their Brainerd-Robinson similarity clears
    :data:`_EDGE_TOLERANCE`, that is when they share at least one type. Rows in different
    components share nothing, so no similarity evidence relates them at all. Which rows form
    a component is a property of the counts, not of the order the rows were supplied in."""
    n = len(sim)
    seen = [False] * n
    out: list[tuple[int, ...]] = []
    for start in range(n):
        if seen[start]:
            continue
        seen[start] = True
        stack = [start]
        members: list[int] = []
        while stack:
            i = stack.pop()
            members.append(i)
            for j in range(n):
                if j != i and not seen[j] and sim[i][j] > _EDGE_TOLERANCE:
                    seen[j] = True
                    stack.append(j)
        out.append(tuple(sorted(members)))
    return out


def _default_max_sweeps(n: int) -> int:
    """The Jacobi sweep budget for an ``n`` by ``n`` block when the caller names none.

    The floor decides up to 33 rows and the per-row allowance above it, so the budget rises with
    the block wherever the block is large enough for the rise to clear the fixed budget this
    default replaced. Nothing holds it under a total-work allowance the way the power iteration's
    budget is held, because this solver runs only on blocks of at most :data:`_DENSE_SOLVER_MAX_N`
    rows: that row limit is already what bounds the work one block can cost."""
    return max(_MIN_DERIVED_MAX_SWEEPS, _SWEEPS_PER_ROW * n)


def _off_diagonal_norm(a: list[list[float]]) -> float:
    """The norm of what the rotations have still to remove, over the strict upper triangle."""
    dot = _dot
    total = 0.0
    for i, row in enumerate(a):
        tail = row[i + 1 :]
        if tail:
            total += dot(tail, tail)
    return math.sqrt(total)


def _jacobi_eigh(
    matrix: list[list[float]], *, max_sweeps: int | None = None
) -> tuple[list[float], list[list[float]], int, bool]:
    """Eigenvalues and eigenvectors of a small symmetric matrix (cyclic Jacobi rotation).

    Returns ``(eigenvalues, eigenvectors, sweeps, separated)`` where ``eigenvectors[k]`` is the
    unit eigenvector for ``eigenvalues[k]``. Deterministic and basis-independent: the result does
    not depend on the order the rows and columns were supplied in, which is what makes the
    seriation ordering permutation-invariant.

    ``separated`` reports whether the rotations drove the off-diagonal to zero inside the sweep
    budget. They are what turns the matrix into its spectrum, so until they have, the diagonal is
    not the eigenvalues and the accumulated rotations are not the eigenvectors: an exhausted run
    returns the half-rotated matrix, which is an answer to nothing, and says so here.

    ``max_sweeps`` caps the rotations; ``None`` derives the cap from the matrix's own row count,
    since how many sweeps separating a block takes scales with its size."""
    n = len(matrix)
    budget = _default_max_sweeps(n) if max_sweeps is None else max_sweeps
    a = [row[:] for row in matrix]
    # Store eigenvector columns as contiguous rows in vt so each Jacobi rotation
    # transforms two flat lists instead of striding across n rows.
    vt = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    sweeps = 0
    separated = False
    _sqrt = math.sqrt
    for sweep in range(1, budget + 1):
        sweeps = sweep
        if _off_diagonal_norm(a) <= _JACOBI_OFF_TOLERANCE:
            separated = True
            break
        for p in range(n - 1):
            ap = a[p]
            vp = vt[p]
            for q in range(p + 1, n):
                apq = ap[q]
                if apq == 0.0:
                    continue
                aq = a[q]
                theta = (aq[q] - ap[p]) / (2.0 * apq)
                t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + _sqrt(theta * theta + 1.0))
                cos = 1.0 / _sqrt(t * t + 1.0)
                sin = t * cos
                for row in a:
                    akp = row[p]
                    akq = row[q]
                    row[p] = cos * akp - sin * akq
                    row[q] = sin * akp + cos * akq
                for k in range(n):
                    apk = ap[k]
                    aqk = aq[k]
                    ap[k] = cos * apk - sin * aqk
                    aq[k] = sin * apk + cos * aqk
                vq = vt[q]
                for k in range(n):
                    vpk = vp[k]
                    vqk = vq[k]
                    vp[k] = cos * vpk - sin * vqk
                    vq[k] = sin * vpk + cos * vqk
    else:
        # The budget ran out with the last sweep's rotations never checked, and those may have
        # been the ones that finished the job.
        separated = _off_diagonal_norm(a) <= _JACOBI_OFF_TOLERANCE
    eigvals = [a[i][i] for i in range(n)]
    return eigvals, vt, sweeps, separated


def _fiedler_power(
    sim: list[list[float]], row_sum: list[float], max_iter: int, *, phase: float = 1.0
) -> tuple[list[float], int, bool]:
    """The Fiedler vector by constant-deflated, positive-shifted power iteration (large-n path).

    Powers ``M = cI - L`` (``L = D - S`` the Laplacian, ``c`` above ``L``'s spectral radius so
    ``M`` is positive definite and cannot sign-flip between steps); each step removes the
    constant component (the trivial eigenvector) and renormalizes, converging on the vector
    itself rather than on its ``argsort``. So the limit is the seriation axis regardless of the
    input row order, avoiding the order-dependence and sign-flip oscillation of the naive
    reciprocal-averaging iteration.

    ``phase`` shifts the starting vector. A simple eigenvalue draws every start to the same
    limit, so re-running with a different phase and comparing is how the large-matrix path
    detects a repeated eigenvalue, which has no single limit to converge on.

    The third return value reports whether the iteration settled inside ``max_iter`` steps. An
    unsettled run still depends on its starting vector, so its axis is not an answer the data
    determines on its own."""
    n = len(sim)
    shift = 2.0 * max(row_sum) + 1.0
    diag = [shift - s for s in row_sum]
    dot = _dot
    inv_n = 1.0 / n
    x = [math.sin(phase + i) for i in range(n)]
    mean = sum(x) * inv_n
    x = [xi - mean for xi in x]
    norm = math.sqrt(dot(x, x)) or 1.0
    inv_norm = 1.0 / norm
    x = [xi * inv_norm for xi in x]
    used = 0
    converged = False
    for used in range(1, max_iter + 1):
        y = [d * xi + dot(row, x) for d, xi, row in zip(diag, x, sim)]
        mean = sum(y) * inv_n
        y = [yi - mean for yi in y]
        norm = math.sqrt(dot(y, y))
        if norm < 1e-14:
            converged = True
            break
        inv_norm = 1.0 / norm
        y = [yi * inv_norm for yi in y]
        # Converge on the vector direction (sign-agnostic), not on the argsort.
        diff_sub = [a - b for a, b in zip(x, y)]
        diff_add = [a + b for a, b in zip(x, y)]
        conv = min(dot(diff_sub, diff_sub), dot(diff_add, diff_add))
        x = y
        if conv < 1e-14:
            converged = True
            break
    return x, used, converged


def _default_max_iter(n: int) -> int:
    """The power-iteration budget for a block of ``n`` rows when the caller names none.

    The budget does not simply grow with the block; it has three regimes. From two rows it rises
    with the block to a peak of 30,600 steps at 255 rows, because up to there a larger block needs
    more steps to settle and the work a step costs is still small. Past 255 rows the total-work
    allowance decides instead and the budget falls, a step costing work proportional to the squared
    row count: a block that large is reported unsettled sooner rather than run longer. From 3,155
    rows the allowance has dropped below the floor, so every block from there up gets exactly the
    fixed budget this default replaced, 200 steps, and no more. A caller who wants a block past the
    peak run further names its own ``max_iter``, which is then used as given."""
    return max(_MIN_DERIVED_MAX_ITER, min(_ITERATIONS_PER_ROW * n, _DERIVED_WORK_ALLOWANCE // n**2))


@dataclass(frozen=True)
class _BlockAxis:
    """One block's seriation axis and what the solver could not settle about it.

    ``undetermined`` means no single axis follows from the similarity, so the block's ordering is
    one of several equally good ones. The two flags below narrow that to the cause, since each
    solver runs out of a different budget and only one of them is a budget the caller sets:
    ``unsettled`` is the power iteration still moving when its step budget ran out, which
    ``max_iter`` raises, and ``unfinished`` is the direct solver's rotations not done when its
    sweep budget ran out, a budget derived from the block that no caller argument reaches."""

    values: list[float]
    iterations: int
    undetermined: bool
    unsettled: bool
    unfinished: bool


def _block_axis(sub: list[list[float]], max_iter: int | None) -> _BlockAxis:
    """The seriation axis of one connected block, plus whether the axis is undetermined.

    The axis is the eigenvector of the second-smallest eigenvalue of the graph Laplacian
    ``L = D - S`` (spectral seriation): sorting rows by its components puts compositionally
    similar rows next to each other. A direct symmetric eigensolver handles ordinary (small)
    blocks, so the axis does not depend on the order the rows were given in; a constant-
    deflated power iteration is the fallback when the block is too large for it.

    ``undetermined`` is ``True`` when the similarity does not single out one axis, so no ordering
    of that block follows from it. The dense path reads that off the eigenvalue gap: a repeated
    Fiedler eigenvalue spans an eigenspace in which every vector is an equally good axis. That
    reading presupposes the rotations finished, since an exhausted solve leaves a diagonal that is
    not yet the spectrum and a gap between two of its entries says nothing about the block, so a
    solve stopped by its sweep budget is undetermined outright and the gap is not consulted. The
    large-matrix path cannot see the spectrum, so it asks the equivalent question directly, does
    the answer depend on where the iteration started: an unsettled iteration fails that on its own
    (and is not solved twice, which keeps the slowest case from paying for the diagnostic), and a
    settled one is re-run from a different start and compared.

    ``max_iter`` caps the large-block iteration; ``None`` derives the cap from the block's own row
    count, since how many steps a block needs to settle scales with its size. The dense path takes
    no cap from the caller: its own budget is derived from the block the same way."""
    n = len(sub)
    row_sum = [sum(row) for row in sub]
    if n <= _DENSE_SOLVER_MAX_N:
        laplacian = [
            [(row_sum[i] if i == j else 0.0) - sub[i][j] for j in range(n)] for i in range(n)
        ]
        eigvals, eigvecs, used, separated = _jacobi_eigh(laplacian)
        # L is a PSD graph Laplacian: on a connected block the smallest eigenvalue is 0 (the
        # constant vector) and the second-smallest is the Fiedler / seriation axis.
        by_value = sorted(range(n), key=lambda k: eigvals[k])
        if not separated:
            return _BlockAxis(eigvecs[by_value[1]], used, True, False, True)
        second, third = eigvals[by_value[1]], eigvals[by_value[2]]
        scale = max(abs(third), abs(second), 1.0)
        return _BlockAxis(
            eigvecs[by_value[1]],
            used,
            (third - second) <= _DEGENERACY_TOLERANCE * scale,
            False,
            False,
        )
    budget = _default_max_iter(n) if max_iter is None else max_iter
    axis, used, converged = _fiedler_power(sub, row_sum, budget, phase=1.0)
    if not converged:
        return _BlockAxis(axis, used, True, True, False)
    check, used_check, _ = _fiedler_power(sub, row_sum, budget, phase=0.5)
    agreement = min(
        sum((a - b) ** 2 for a, b in zip(axis, check, strict=True)),
        sum((a + b) ** 2 for a, b in zip(axis, check, strict=True)),
    )
    return _BlockAxis(axis, max(used, used_check), agreement > _AXIS_AGREEMENT, False, False)


def _axis_places(axis: list[float], profiles: Sequence[Key]) -> tuple[list[list[int]], int]:
    """Group a block's rows into the places they occupy along its axis.

    Rows whose axis components differ by no more than :data:`_TIE_TOLERANCE` share one place:
    the axis does not separate them, so the seriation has nothing to say about their relative
    order. Also returns how many rows share a place with a row of a *different proportional
    profile*, the rows whose order is therefore left to a convention. Rows of the same profile
    share a place too, but Brainerd-Robinson compares proportions, so it holds them to be the
    same assemblage and any arrangement of them is the same seriation: no ambiguity to report."""
    places: list[list[int]] = []
    for idx in _argsort(axis):
        if places and axis[idx] - axis[places[-1][-1]] <= _TIE_TOLERANCE:
            places[-1].append(idx)
        else:
            places.append([idx])
    unseparated = sum(
        len(p) for p in places if len(p) > 1 and len({profiles[i] for i in p}) > 1
    )
    return places, unseparated


def _canonical_direction(places: list[list[int]], keys: Sequence[Key]) -> list[list[int]]:
    """Face a block the way its composition sequence sorts first.

    A seriation has no direction, so the two readings are equally valid; fixing one from the
    compositions (never from the row indices, which a permutation changes) is what lets blocks
    be concatenated into an ordering that survives permuting the input. Each place is compared
    by the *set* of compositions standing at it, so the choice cannot depend on how rows
    sharing a place happen to be arranged."""
    forward = [tuple(sorted(keys[i] for i in place)) for place in places]
    if list(reversed(forward)) < forward:
        return list(reversed(places))
    return places


def _flatten_places(places: list[list[int]], keys: Sequence[Key]) -> tuple[int, ...]:
    """Read the places out in order, arranging rows that share one by their supplied counts.

    Rows sharing a place are arranged by the counts the caller supplied rather than by the
    proportions the similarity compares, because two rows can be identical to Brainerd-Robinson
    (a tablet with one sign and a tablet with three of that same sign are both 100% of one type)
    while the caller can plainly tell them apart. Ordering on what the caller supplied is what
    makes the returned sequence reproducible for them.

    Applied only once the direction is settled: arranging shared places before that would let
    the direction rule compare sequences that differ inside a place, which is precisely the
    detail the seriation does not determine."""
    order: list[int] = []
    for place in places:
        order.extend(sorted(place, key=lambda i: (keys[i], i)) if len(place) > 1 else place)
    return tuple(order)


@dataclass(frozen=True)
class _Solution:
    """One solved seriation: the blocks in final sequence, plus what stayed undetermined."""

    blocks: tuple[tuple[int, ...], ...]
    iterations: int
    undetermined: int
    unseparated: int
    unsettled: int
    unfinished: int

    @property
    def order(self) -> tuple[int, ...]:
        return tuple(i for block in self.blocks for i in block)


def _seriation_order(
    sim: list[list[float]], keys: Sequence[Key], profiles: Sequence[Key], max_iter: int | None
) -> _Solution:
    """Seriate each connected block of the similarity graph, then place the blocks.

    Rows in different blocks share no type, so the similarity says nothing about their relative
    order and the spectral axis of the whole matrix is not even well defined (its Laplacian has
    one zero eigenvalue per block). Each block is therefore seriated on its own and faced by
    :func:`_canonical_direction`; the blocks are then laid out largest at one end, ties broken by
    composition, so that the main sequence leads and the reading is reproducible. Finally the
    whole ordering is faced by the smaller row index, the documented canonical direction.

    Every step is decided by the counts rather than by row positions, so permuting the input
    returns the same ordering or its exact reverse. ``max_iter`` bounds the large-block iteration;
    ``None`` bounds each block by a budget derived from that block's own size."""
    iterations = 0
    undetermined = 0
    unseparated = 0
    unsettled = 0
    unfinished = 0
    blocks: list[tuple[int, ...]] = []
    for members in _components(sim):
        if len(members) <= 2:
            # One row has nothing to order; two rows are adjacent either way round, so they
            # are two places with no axis needed to tell them apart.
            places = [[i] for i in members]
        else:
            sub = [[sim[i][j] for j in members] for i in members]
            axis = _block_axis(sub, max_iter)
            iterations = max(iterations, axis.iterations)
            if axis.undetermined:
                undetermined += len(members)
            if axis.unsettled:
                unsettled += len(members)
            if axis.unfinished:
                unfinished += len(members)
            local, unpicked = _axis_places(axis.values, [profiles[i] for i in members])
            unseparated += unpicked
            places = [[members[p] for p in place] for place in local]
        blocks.append(_flatten_places(_canonical_direction(places, keys), keys))
    blocks.sort(key=lambda block: (-len(block), tuple(keys[i] for i in block)))
    if blocks and blocks[0][0] > blocks[-1][-1]:
        # Canonicalize direction; the exact reverse is an equally valid seriation.
        blocks = [tuple(reversed(block)) for block in reversed(blocks)]
    return _Solution(
        blocks=tuple(blocks),
        iterations=iterations,
        undetermined=undetermined,
        unseparated=unseparated,
        unsettled=unsettled,
        unfinished=unfinished,
    )


def _abundance_from_corpus(
    corpus: Any,
) -> tuple[list[list[float]], list[str], list[str]]:
    """A document × sign-type count matrix from a corpus.

    Rows are documents (kept only if they carry at least one sign token), columns are
    the sign labels that occur **in sorted label order**, cells are per-document counts.
    Sign labels come from each preserved WORD/LOGOGRAM token's ``signs`` (excluding
    ``ReadingStatus.LOST`` lacuna placeholders and empty hyphen fragments). Sorting the
    columns keeps the table itself independent of the order the documents arrived in;
    first-seen column order would make otherwise identical corpora produce differently
    shaped rows."""
    docs = _documents(corpus)
    type_index: dict[str, int] = {}
    rows: list[dict[int, float]] = []
    doc_labels: list[str] = []
    for d in docs:
        counts: dict[int, float] = {}
        for t in d.tokens:
            if t.kind not in (TokenKind.WORD, TokenKind.LOGOGRAM):
                continue
            if t.status == ReadingStatus.LOST:
                continue
            raw_signs = t.signs or (
                t.text.split("-") if "-" in t.text else [t.text]
            )
            for s in raw_signs:
                if not s:
                    continue
                idx = type_index.setdefault(s, len(type_index))
                counts[idx] = counts.get(idx, 0.0) + 1.0
        if counts:
            rows.append(counts)
            doc_labels.append(d.id)
    if not rows:
        raise ValueError("corpus has no sign-bearing documents to seriate")
    type_labels = sorted(type_index)
    column = {type_index[label]: c for c, label in enumerate(type_labels)}
    dense = [[0.0] * len(type_labels) for _ in rows]
    for r, counts in enumerate(rows):
        for seen_at, value in counts.items():
            dense[r][column[seen_at]] = value
    return dense, doc_labels, type_labels


@dataclass(frozen=True)
class SeriationResult:
    """A seriation ordering plus the similarity it was built from (EXPLORATORY).

    ``order`` is the row indices of the input in seriated sequence (apply it to the
    original rows to read them in order). ``similarity`` is the Brainerd-Robinson matrix
    in the *original* row order. ``labels`` names the rows when the input was a corpus
    (document ids), else ``None``. ``iterations`` is how many solver passes ran for the
    hardest block (Jacobi sweeps for the dense eigensolver, power-iteration steps for the
    large-matrix fallback).

    ``components`` splits ``order`` into the connected blocks of the similarity graph, in
    the sequence they appear. More than one block means some rows share no type with the
    rest: **the order between blocks is a convention** (largest block at one end, then by
    composition) and carries no similarity evidence, so read a sequence only within a block.
    ``ambiguous`` is ``True`` when part of the sequence is undetermined even inside a block,
    either because the similarity singles out no axis there or because the solver ran out of
    the budget it needed to find one. :func:`seriate` warns in each case, and the warning says
    which of the two it was, since only one of them is something a caller can act on.

    The largest block is at one END, not necessarily at ``components[0]``: the global
    direction flip that makes the ordering reproducible reverses the block sequence
    with everything else, so reading ``components[0]`` as "the main sequence" is wrong
    about half the time. Read the largest block by size, not by position.

    The ordering is deterministic and independent of the input row order, but it has no
    inherent direction: ``order`` and its exact reverse are equally valid seriation
    solutions. It is a compositional-sequence hypothesis, not a date."""

    order: tuple[int, ...]
    similarity: tuple[tuple[float, ...], ...]
    iterations: int
    labels: tuple[str, ...] | None
    components: tuple[tuple[int, ...], ...]
    ambiguous: bool

    def ordered_labels(self) -> tuple[str, ...] | None:
        """The row labels in seriated order, or ``None`` if the input was a bare matrix."""
        if self.labels is None:
            return None
        return tuple(self.labels[i] for i in self.order)


def seriate(
    matrix_or_corpus: Any,
    *,
    labels: Sequence[str] | None = None,
    max_iter: int | None = None,
) -> SeriationResult:
    """Seriate an abundance table (or a corpus) by Brainerd-Robinson similarity (EXPLORATORY).

    Builds the Brainerd-Robinson similarity matrix (see :func:`brainerd_robinson`) and
    orders the rows so that compositionally similar assemblages sit next to each other,
    using a deterministic spectral ordering (the Fiedler vector of the similarity's
    Laplacian). The ordering does not depend on the order the rows were supplied in, up to
    the inherent reversal.

    Assemblages that share no type at all are related by no similarity evidence, so the
    similarity graph is seriated one connected block at a time and the blocks are laid out
    largest at one end (ties broken by composition). ``result.components`` reports that split:
    when it holds more than one block, a sequence is meaningful only *within* a block. Where
    the similarity leaves rows undetermined even inside a block, the result is flagged
    ``ambiguous`` and a ``UserWarning`` says which rows and why.

    Parameters
    ----------
    matrix_or_corpus:
        Either a 2-D abundance table (rows = assemblages, columns = type counts) or a
        ``Corpus``, the ``QueryResults`` of a ``Corpus.query``, or a ``Document``
        iterable, in which case a document × sign-type count matrix is built
        automatically (rows are the sign-bearing documents, columns the signs that
        occur).
    labels:
        Optional row labels for a matrix input (must match the row count). Ignored for a
        corpus input, where document ids are used.
    max_iter:
        Cap on iterations for the large-matrix power-iteration fallback (the dense
        eigensolver used for ordinary tables ignores it). ``None``, the default, derives
        the cap from each block's own row count, because how many steps a block needs to
        settle grows with its size and one fixed cap cannot serve both a small and a large
        block. Pass a positive integer to set the cap yourself; that number is then used
        as given, for every block. A block still unsettled at its cap is reported
        ``ambiguous`` and warned about, naming the budget as the reason.

    Returns a :class:`SeriationResult`. Raises ``ValueError`` on an empty/ragged matrix,
    a labels-length mismatch, a non-positive ``max_iter``, or a corpus with no sign-bearing
    documents, and ``TypeError`` on a ``max_iter`` that is not an integer.

    **Caveat (EXPLORATORY).** The ordering is a hypothesis about relative sequence from
    compositional similarity, with no direction and no calendar anchor; on undeciphered
    scripts a "type" is a sign, so the axis may track scribal or graphotactic drift, not
    time. Corroborate against external evidence before reading chronology into it."""
    if max_iter is not None:
        # bool is an int, and ``max_iter=True`` is a step budget of one, which is a typo rather
        # than a budget; a float is not a step count however round it looks.
        if isinstance(max_iter, bool) or not isinstance(max_iter, int):
            raise TypeError(
                f"max_iter must be a positive int or None, got {type(max_iter).__name__}"
            )
        if max_iter <= 0:
            raise ValueError("max_iter must be positive")
    row_labels: tuple[str, ...] | None
    # A query's results stand in for their matched documents from here on, so seriating
    # a subset behaves exactly like seriating the same list of documents (including the
    # empty case, which is a table with no rows).
    matched = _matched_documents(matrix_or_corpus)
    if matched is not None:
        matrix_or_corpus = matched
    # Classifying the input peeks at its first element, which consumes a one-shot
    # iterator. ``seriate(d for d in corpus if ...)`` is the natural filtering idiom,
    # so materialize once and classify the list.
    if not isinstance(matrix_or_corpus, Document) and not hasattr(
        matrix_or_corpus, "documents"
    ):
        try:
            matrix_or_corpus = list(matrix_or_corpus)
        except TypeError:
            pass
    if _is_corpus_like(matrix_or_corpus):
        matrix, doc_labels, _types = _abundance_from_corpus(matrix_or_corpus)
        row_labels = tuple(doc_labels)
    else:
        matrix = _to_matrix(matrix_or_corpus)
        if labels is not None:
            if len(labels) != len(matrix):
                raise ValueError(
                    f"labels has {len(labels)} entries but the matrix has {len(matrix)} rows"
                )
            row_labels = tuple(labels)
        else:
            row_labels = None
    pct = _row_percentages(matrix)
    sim = _brainerd_robinson_from_pct(pct)
    # Two identities per row: what the caller supplied, which orders anything they can tell
    # apart, and the proportional profile, which is all the similarity itself compares.
    keys: list[Key] = [tuple(row) for row in matrix]
    profiles: list[Key] = [tuple(row) for row in pct]
    solved = _seriation_order(sim, keys, profiles, max_iter)
    total = len(keys)
    if solved.undetermined:
        warnings.warn(
            f"seriation axis undetermined for {solved.undetermined} of {total} rows: the"
            " similarity does not single out one axis for their block, so the sequence returned"
            " is one of several equally good solutions and may change with the input row order",
            stacklevel=2,
        )
    if solved.unsettled:
        warnings.warn(
            f"the seriation axis for {solved.unsettled} of {total} rows was still moving when the"
            " power iteration reached its step budget, which is why their block is undetermined:"
            " raising max_iter gives it the steps it needs",
            stacklevel=2,
        )
    if solved.unfinished:
        warnings.warn(
            "the direct eigensolver had not finished separating the eigenvalues for"
            f" {solved.unfinished} of {total} rows when it reached its sweep budget, which is why"
            " their block is undetermined: that budget follows from the block's own size, so"
            " max_iter, which reaches only blocks too large for this solver, is not the lever",
            stacklevel=2,
        )
    if solved.unseparated:
        warnings.warn(
            f"{solved.unseparated} of {total} rows of differing composition sit at the same"
            " position on the seriation axis: their relative order follows a fixed convention,"
            " not the similarity",
            stacklevel=2,
        )
    return SeriationResult(
        order=solved.order,
        similarity=tuple(tuple(row) for row in sim),
        iterations=solved.iterations,
        labels=row_labels,
        components=solved.blocks,
        ambiguous=bool(solved.undetermined or solved.unseparated),
    )
