"""
Checks on the evaluation harness itself and its case files, so a typo in a case is caught before a long run.
No model, database or API needed:

    python -m pytest eval -q        (from the project root)
"""

from pathlib import Path

import pytest

from agent import handoff, replies, understanding
from eval import dialogue_eval, metrics, run_eval

DOCS = {path.stem for path in (Path(__file__).resolve().parents[1] / "data" / "policy_docs").glob("*.md")}


# ------------------------------------------------------------------ metrics


def test_precision_and_recall():
    rows = metrics.per_label(["a", "a", "b", "b"], ["a", "b", "b", "b"], ["a", "b"])
    assert rows["a"]["precision"] == 1.0 and rows["a"]["recall"] == 0.5 and rows["a"]["support"] == 2
    assert rows["b"]["precision"] == pytest.approx(2 / 3) and rows["b"]["recall"] == 1.0


def test_a_label_with_no_cases_has_no_scores():
    rows = metrics.per_label(["a"], ["a"], ["a", "z"])
    assert rows["z"] == {"precision": None, "recall": None, "f1": None, "support": 0}


def test_percentile():
    assert metrics.percentile([1, 2, 3, 4, 5], 50) == 3
    assert metrics.percentile([1, 2, 3, 4, 5], 100) == 5
    assert metrics.percentile([], 95) == 0.0


def test_binary_outcomes():
    out = metrics.binary([True, True, False, False], [True, False, True, False])
    assert (out["tp"], out["fp"], out["fn"], out["tn"]) == (1, 1, 1, 1)
    assert out["precision"] == 0.5 and out["recall"] == 0.5


# ------------------------------------------------------------------ the case files


def test_intent_cases_are_valid():
    counts = {}
    for case in run_eval.load_cases("intent"):
        assert case["message"].strip()
        assert case["expected"] in understanding.INTENTS, case
        counts[case["expected"]] = counts.get(case["expected"], 0) + 1
    assert all(counts.get(intent, 0) >= 5 for intent in understanding.INTENTS), counts


def test_retrieval_cases_are_valid():
    cases = run_eval.load_cases("retrieval")
    assert any(c["answerable"] for c in cases) and any(not c["answerable"] for c in cases)
    for case in cases:
        assert isinstance(case["answerable"], bool) and case["question"].strip()
        if case["answerable"]:
            assert case["expected_docs"] and set(case["expected_docs"]) <= DOCS, case


def test_dialogue_cases_are_valid():
    cases = run_eval.load_cases("dialogues")
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    for case in cases:
        assert case["group"] and case["turns"], case["id"]
        assert case.get("setup") in (None, "verified"), case["id"]
        for turn in case["turns"]:
            assert isinstance(turn["say"], str) and turn["say"].strip(), case["id"]
            expect = turn.get("expect", {})
            assert set(expect) <= dialogue_eval.ALLOWED_EXPECT_KEYS, (case["id"], set(expect) - dialogue_eval.ALLOWED_EXPECT_KEYS)
            if "intent" in expect:
                assert expect["intent"] in understanding.INTENTS, case["id"]
            if "escalation_reason" in expect:
                assert expect["escalation_reason"] in handoff.PRIORITY, case["id"]
            assert set(expect.get("sources_include", [])) <= DOCS, case["id"]


# ------------------------------------------------------------------ checking a reply


def _result(**overrides):
    base = {"response": "Hello there", "intent": "greeting", "escalated": False, "escalation": None, "sources": [], "verified": False}
    base.update(overrides)
    return base


def test_a_matching_reply_has_no_problems():
    expect = {"intent": "greeting", "escalated": False, "verified": False, "response_contains": ["HELLO"]}
    assert dialogue_eval.check_turn(expect, _result(), []) == []


def test_every_mismatch_is_reported():
    expect = {
        "intent": "check_balance",
        "escalated": True,
        "response_contains": ["balance"],
        "response_not_contains": ["hello"],
        "bank_calls_include": ["balance"],
        "bank_calls_none": True,
    }
    assert len(dialogue_eval.check_turn(expect, _result(), [("accounts",)])) == 6


def test_reasons_sources_and_not_found_are_checked():
    result = _result(escalated=True, escalation={"reason": "human_request"}, sources=[{"doc_id": "fraud_policy"}])
    assert dialogue_eval.check_turn({"escalation_reason": "human_request", "sources_include": ["fraud_policy"]}, result, []) == []
    assert len(dialogue_eval.check_turn({"escalation_reason": "fraud_suspected", "sources_include": ["interest_rate_faq"]}, result, [])) == 2
    assert dialogue_eval.check_turn({"not_found": True}, _result(response=replies.NOT_FOUND), []) == []
    assert dialogue_eval.check_turn({"not_found": True}, _result(), [])