"""Regression checks for the independent research tools."""
from fractions import Fraction as F

import pytest

from aegean.research import comparative_forms, unpaired
from aegean.research import agreement, context_paths, index_evidence, reading_posterior, shared_fractions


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


def test_abstentions_and_adjudication() -> None:
    def report(name: str, votes: str) -> dict[str, object]:
        return dict(reviewer=name, batch="trial",
                    answers=[dict(code=i, reading=v) for i, v in enumerate(votes)])
    pack = dict(reviews=[report("one", "XYX?"), report("two", "XYYZ")], batch="trial",
                coordinates=[dict(code=i) for i in range(4)], adjudicator="editor",
                decisions={i: {"reading": "?"} for i in range(4)}, proposals=[])
    assert agreement(pack) == dict(kappa=.4, eligible=3, matches=2, abstained=1)
    with pytest.raises(ValueError):
        agreement(dict(pack, adjudicator="ONE"))


def test_control_parity_and_independent_forms() -> None:
    for script, shared, separate, positions in (("linearb", 94, 9, 98), ("cypriot", 32, 5, 40)):
        a = unpaired(script, disjoint=False)
        b = unpaired(script)
        assert a["test"] == b["test"]
        assert not set(b["training"]) & set(b["referenceWords"])
        assert (a["correct"], b["correct"], b["positions"]) == (shared, separate, positions)
        assert b["exact"] == 0
    assert len(comparative_forms("173", include_flagged=True)) == 47
    assert all(not f["flags"] and f["doi"] for f in comparative_forms("80"))
