"""
End-to-end conversations: the real model and real policy search, with a stand-in bank.

Each case is a short scripted conversation. After every message the reply is checked against what we
expect: intent, escalation, verification state, wording, cited sources, and which bank calls were made.
"""

import time

from agent import policy, replies, understanding
from agent.fakes import FakeBank
from agent.graph import Agent, Dependencies

from . import metrics

VERIFY_TEXT = "customer ID 7, born 1988-03-25, SSN last four 4421"

ALLOWED_EXPECT_KEYS = {
    "intent", "escalated", "escalation_reason", "verified", "response_contains", "response_not_contains",
    "not_found", "sources_include", "bank_calls_include", "bank_calls_exclude", "bank_calls_none",
}


class _Classifier:
    """The real classifier, except during setup, where the intent is forced so setup can't fail by chance."""

    def __init__(self):
        self.forced = None

    def __call__(self, message, history):
        if self.forced:
            return self.forced, f"classify: {self.forced} (forced for setup)"
        return understanding.classify_intent(message, history)


def check_turn(expect, result, calls):
    """Returns a list of what went wrong in this turn (empty if everything matched)."""
    failures = []
    text = result["response"].lower()
    call_names = [call[0] for call in calls]

    if "intent" in expect and result["intent"] != expect["intent"]:
        failures.append(f"intent was {result['intent']!r}, expected {expect['intent']!r}")
    if "escalated" in expect and result["escalated"] != expect["escalated"]:
        failures.append(f"escalated was {result['escalated']}, expected {expect['escalated']}")
    if "escalation_reason" in expect:
        reason = (result["escalation"] or {}).get("reason")
        if reason != expect["escalation_reason"]:
            failures.append(f"escalation reason was {reason!r}, expected {expect['escalation_reason']!r}")
    if "verified" in expect and result["verified"] != expect["verified"]:
        failures.append(f"verified was {result['verified']}, expected {expect['verified']}")
    for needle in expect.get("response_contains", []):
        if needle.lower() not in text:
            failures.append(f"response does not contain {needle!r}")
    for needle in expect.get("response_not_contains", []):
        if needle.lower() in text:
            failures.append(f"response should not contain {needle!r}")
    if expect.get("not_found") and result["response"] != replies.NOT_FOUND:
        failures.append("expected the 'not in our documents' reply")
    cited = {source.get("doc_id") for source in result["sources"]}
    for doc in expect.get("sources_include", []):
        if doc not in cited:
            failures.append(f"sources do not include {doc!r} (cited: {sorted(d for d in cited if d)})")
    for name in expect.get("bank_calls_include", []):
        if name not in call_names:
            failures.append(f"expected a bank call to {name!r}, calls were {call_names}")
    for name in expect.get("bank_calls_exclude", []):
        if name in call_names:
            failures.append(f"bank call {name!r} should not have happened")
    if expect.get("bank_calls_none") and calls:
        failures.append(f"no bank calls were expected, but there were {call_names}")
    return failures


def run_case(case):
    bank = FakeBank()
    classifier = _Classifier()
    agent = Agent(Dependencies(bank=bank, classify=classifier, retrieve=policy.default_retrieve, generate=policy.default_generate))
    thread = f"eval-{case['id']}"

    if case.get("setup") == "verified":
        classifier.forced = "check_balance"
        agent.send(thread, "What is my balance?")
        setup_result = agent.send(thread, VERIFY_TEXT)
        classifier.forced = None
        if not setup_result["verified"]:
            return {"id": case["id"], "group": case["group"], "passed": False, "turns": [], "setup_failed": True}

    turns, passed = [], True
    for turn in case["turns"]:
        bank.calls.clear()
        start = time.perf_counter()
        try:
            result = agent.send(thread, turn["say"])
        except Exception as exc:  # a crash is a failed turn, not a failed evaluation
            turns.append({"say": turn["say"], "seconds": time.perf_counter() - start, "failures": [f"agent raised {type(exc).__name__}: {exc}"], "response": ""})
            passed = False
            break
        seconds = time.perf_counter() - start
        failures = check_turn(turn.get("expect", {}), result, list(bank.calls))
        passed = passed and not failures
        turns.append(
            {
                "say": turn["say"],
                "seconds": seconds,
                "failures": failures,
                "response": result["response"],
                "escalated": result["escalated"],
                "checked_escalation": "escalated" in turn.get("expect", {}),
                "expected_escalated": turn.get("expect", {}).get("escalated"),
            }
        )
    return {"id": case["id"], "group": case["group"], "passed": passed, "turns": turns}


def run(cases, on_case=None):
    results = []
    for case in cases:
        results.append(run_case(case))
        if on_case:
            on_case()

    groups = {}
    for result in results:
        entry = groups.setdefault(result["group"], {"passed": 0, "total": 0})
        entry["total"] += 1
        entry["passed"] += 1 if result["passed"] else 0

    expected, actual = [], []
    for result in results:
        for turn in result["turns"]:
            if turn.get("checked_escalation"):
                expected.append(bool(turn["expected_escalated"]))
                actual.append(bool(turn["escalated"]))
    seconds = [turn["seconds"] for result in results for turn in result["turns"]]
    return {
        "cases": results,
        "total": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "groups": groups,
        "escalation": metrics.binary(expected, actual),
        "latency": {"median": metrics.percentile(seconds, 50), "p95": metrics.percentile(seconds, 95), "max": max(seconds) if seconds else 0.0},
    }


def render(result):
    total = result["total"]
    esc = result["escalation"]
    lines = [
        "## End-to-end conversations",
        "",
        f"**Passed {result['passed']}/{total}** ({metrics.pct(result['passed'] / total if total else None)}) scripted conversations "
        f"(real model and policy search, stand-in bank).",
        "",
        "| Group | Passed | Total |",
        "|---|---|---|",
    ]
    for group, entry in sorted(result["groups"].items()):
        lines.append(f"| {group} | {entry['passed']} | {entry['total']} |")
    lines += [
        "",
        f"Escalation to a human (checked on {esc['tp'] + esc['fp'] + esc['fn'] + esc['tn']} messages that state an expectation): "
        f"precision {metrics.pct(esc['precision'])}, recall {metrics.pct(esc['recall'])} "
        f"({esc['tp']} correct, {esc['fp']} unnecessary, {esc['fn']} missed).",
        "",
        f"Time per message: median {result['latency']['median']:.1f}s, p95 {result['latency']['p95']:.1f}s, max {result['latency']['max']:.1f}s.",
    ]
    failed = [r for r in result["cases"] if not r["passed"]]
    if failed:
        lines += ["", "Failed conversations:", ""]
        for case in failed:
            if case.get("setup_failed"):
                lines.append(f"- **{case['id']}** ({case['group']}): setup failed, the stand-in customer could not be verified")
                continue
            for turn in case["turns"]:
                if turn["failures"]:
                    lines.append(f"- **{case['id']}** ({case['group']}), message \"{turn['say']}\":")
                    lines += [f"  - {message}" for message in turn["failures"]]
    return "\n".join(lines)