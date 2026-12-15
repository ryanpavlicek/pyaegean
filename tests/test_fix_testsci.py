"""Coverage backfill for previously untested public surface (the correctness-test rule).

- ``greek.bootstrap_ud`` on the bundled 2-sentence UD fixture (the evaluator is fetched
  once and cached; the test skips only if it is unavailable offline, the test_ud pattern).
"""

from __future__ import annotations

from pathlib import Path

import pytest

CONLLU = Path(__file__).parent / "fixtures" / "ud" / "sample-ud-test.conllu"


# --- bootstrap_ud on the bundled fixture ------------------------------------------


def _require_evaluator() -> None:
    """Fetch the official conll18 evaluator once; skip if offline (the test_ud pattern)."""
    from aegean.data import cache_dir
    from aegean.greek.ud import _CACHE_SUBDIR

    if not (cache_dir() / _CACHE_SUBDIR / "conll18_ud_eval.py").exists():
        try:
            from aegean.greek.ud import _eval_module

            _eval_module()
        except Exception as exc:
            pytest.skip(f"official evaluator unavailable offline: {exc}")


def test_bootstrap_ud_brackets_point_estimate_and_is_seeded() -> None:
    _require_evaluator()
    from aegean.greek.ud import bootstrap_ud, evaluate_on_ud

    res = bootstrap_ud(source=CONLLU, parse=False, n_resamples=60, seed=7)
    # without a parser, uas/las are dropped from the default metric set
    assert set(res) == {"upos", "xpos", "ufeats", "lemma"}
    point = evaluate_on_ud("perseus", "test", source=CONLLU, parse=False)
    for metric, ci in res.items():
        assert ci.n_resamples == 60 and ci.level == 0.95, metric
        # the band brackets the full-fold statistic (a token-weighted mean of the
        # per-sentence accuracies, so it lies within the resample extremes)
        assert 0.0 <= ci.low <= ci.estimate <= ci.high <= 1.0, metric
        # ``estimate`` is the full-fold score itself, not a resample mean
        assert ci.estimate == pytest.approx(point[metric]), metric
    # deterministic under a fixed seed
    assert bootstrap_ud(source=CONLLU, parse=False, n_resamples=60, seed=7) == res
