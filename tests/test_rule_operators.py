"""Spec edge cases that are hard to distinguish in a full decision response."""

import importlib.util

import pytest


@pytest.fixture
def evaluator():
    name = "app.rules.evaluate"
    if importlib.util.find_spec(name) is None:
        pytest.skip("production evaluator is absent from this checkout")
    return importlib.import_module(name)


@pytest.mark.parametrize("op,value", [("neq", "cash"), ("not_in", ["cash"])])
def test_missing_leaves_are_false_before_negation(evaluator, op, value):
    condition = {"fact": "event.memo", "op": op, "value": value}
    for missing in (None, evaluator.MISSING):
        def get_fact(name):
            return missing

        assert evaluator.eval_condition(condition, get_fact) is False
        assert evaluator.eval_condition({"not": condition}, get_fact) is True


@pytest.mark.parametrize("fact", ["unknown.risk_score", "f.out_count_45m"])
def test_undefined_fact_is_missing(evaluator, fact):
    from app.features import compute_fact

    def get_fact(name):
        return compute_fact(name, {}, None)

    assert get_fact(fact) is evaluator.MISSING
    assert evaluator.eval_condition({"fact": fact, "op": "gte", "value": 0}, get_fact) is False
    assert evaluator.eval_condition({"fact": fact, "op": "is_missing", "value": None}, get_fact) is True
