import json
import sqlite3
from fractions import Fraction as F

import pytest

from aegean import research
from aegean.data import load_bundled_json


def test_edition_and_acquisition():
    rows = load_bundled_json("lineara", "inscriptions.json")
    con = load_bundled_json("lineara", "evidence.json")
    assert len(con["correctedTablets"]) == 43
    assert all(r["support"] == "Tablet" for r in rows if r["id"] in con["correctedTablets"])
    db = research.index_evidence(":memory:")
    try:
        edition, = db.execute("select id from edition").fetchone()
        assert db.execute("select count(*) from record").fetchone()[0] == 1721
        assert db.execute("select count(*) from record where object_id='HT86'").fetchone()[0] == 2
        record = dict(id="HT1", line=1, token=1, position=1, reading="QE", source="reviewer",
                      rect=[0, .1, .3, .5], probability=.65, features=[.12]*72, light=[32, 41])
        research.annotate(db, edition, [record])
        features, light = db.execute("SELECT features, light FROM visual_evidence").fetchone()
        assert json.loads(features) == record["features"] and json.loads(light) == [32, 41]
        for change in (dict(light=[40, 94]), dict(features=[1.2]*72), dict(line=None),
                       dict(probability=float("nan"))):
            with pytest.raises(ValueError):
                research.annotate(db, edition, [dict(record, **change)])
        with pytest.raises(sqlite3.IntegrityError):
            research.annotate(db, edition, [dict(record, position=100)])
        research.link(db, edition, "HT86a", "HT95b", "account", "test fixture")
        with pytest.raises(ValueError):
            research.annotate(db, edition, [dict(record, rect=[0, .5, .4, .9])])
    finally:
        db.close()
    checks = research.screen(rows, allow_estimates=True)
    assert research.operators(checks)["KU-RO"] == (7, 28)
    assert len(checks) == 841
    assert sum(c["agrees"] for c in checks) == 19
    assert all(not c["estimated"] for c in research.screen(rows))


def test_exact_arithmetic_and_uncertainty():
    domains = {"a": [F(1, 3), F(1, 2)], "b": [F(1, 4)]}
    eq = [({"a": 2, "b": -1}, F(3, 4))]
    assert research.solve(eq, domains) == [{"a": F(1, 2), "b": F(1, 4)}]
    post = research.fraction_posterior(eq, domains)
    assert post["a"]["1/2"] == pytest.approx(.9)
    with pytest.raises(ValueError):
        research.solve(eq, {"a": [F(1)]})


def test_controls_and_alignment():
    for script in ("linearb", "cypriot"):
        study = research.control(script)
        assert study["test"] and study["covered"] and study["correct"]
        assert study == research.control(script)
        assert research.control(script, shuffle=True)["test"] == study["test"]
    table = research.fit_correspondences([(["A", "B"], ["one", "two"])])
    assert table["A"]["one"] > table["A"]["two"]
    assert research.segment(["A", "B"], {("A", "B"): 4})[0][1] == ["A-B"]
    out = research.search_readings({"X": {"a": .9, "b": .1}},
                                   [(("X",), {("b",): .9})], steps=100)
    assert out[0][1] == {"X": "b"}
    family = research.paradigms([{"id": "X", "words": ["A-B","A-C","D-C","D-B","E-B"]}])
    assert family[0]["predictions"] == ["E-C"]


def test_cp_solver_agrees_with_enumeration():
    pytest.importorskip("ortools")
    eq = [({"x": 3}, F(1))]
    domains = {"x": [F(1, 2), F(1, 3)]}
    assert research.solve(eq, domains, backend="cpsat") == research.solve(eq, domains)


def test_blocked_predictions_keep_related_records_together():
    rows = [
        dict(id="Aa", object="A", site="one", words=["A-B"]),
        dict(id="Ab", object="A", site="two", words=["A-B"]),
        dict(id="B", site="two", words=["B-C"]),
        dict(id="C", site="three", words=["F-G"]),
        dict(id="D", site="four", words=["F-G"]),
    ]
    a = research.benchmark(rows, group="site", seed=10, draws=39)
    assert a == research.benchmark(rows, group="site", seed=10, draws=39)
    assert a["groups"] == 3
    assert a["counts"]["positions"] == 10
    assert a["counts"]["novel"] == 6
    assert a["counts"]["covered"] == 4
    assert a["counts"]["correct"] == 4
    assert ["Aa", "Ab", "B"] in [f["records"] for f in a["folds"]]
    assert a["delta_interval"] is not None
    with pytest.raises(ValueError):
        research.benchmark(rows, group="scribe")
    with pytest.raises(ValueError):
        research.benchmark(rows, group="formula")
