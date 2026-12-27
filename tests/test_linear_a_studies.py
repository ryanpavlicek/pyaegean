"""Regression checks for the independent research tools."""
from fractions import Fraction as F

import pytest

from aegean.research import shared_fractions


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
