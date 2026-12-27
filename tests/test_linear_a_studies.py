"""Regression checks for the independent research tools."""
from fractions import Fraction as F

import pytest

from aegean.research import context_paths, index_evidence, reading_posterior, shared_fractions


def test_joint_evidence_is_per_object() -> None:
    a = ({"x": 2}, F(1, 2))
    groups = {"A": [a], "B": [({"x": 1, "y": 1}, F(1, 2))]}
    domains = {k: [F(1, 4), F(1, 3)] for k in "xy"}
    result = shared_fractions(groups, domains)
    assert result["cases"][0]["assignment"] == {"x": "1/4", "y": "1/4"}
    assert result["held"]["A"] < 1
    assert result == shared_fractions(dict(groups, A=[a, a]), domains)
    with pytest.raises(ValueError):
        shared_fractions(groups, {"x": [F(1, 4)]})


def test_witness_and_context() -> None:
    result = reading_posterior({"a": .5, "b": .5}, {
        "copy": {"a": .6, "b": .4}, "trace": {"a": .75, "b": .25}
    })
    assert result["posterior"]["a"] == pytest.approx(9/11)
    assert result["without"]["trace"]["a"] == pytest.approx(.6)
    with pytest.raises(ValueError):
        reading_posterior({"a": 1., "b": 1.}, {"copy": {"a": 0., "b": 0.}})
    db = index_evidence(":memory:")
    try:
        edition = db.execute("SELECT id FROM edition").fetchone()[0]
        paths = context_paths(db, edition, "KU-NI-SU")
        assert len({p["object"] for p in paths}) == 3
        assert not context_paths(db, "other", "KU-NI-SU")
    finally:
        db.close()
