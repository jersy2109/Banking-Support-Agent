"""
Intent routing: does the model pick the right intent for a message?

Only the classifier is measured here (the model alone, with no conversation history). Messages that the
hard safety rules would catch first are still included, so we can see how well the model does without them.
"""

import time
from collections import Counter

from agent import understanding

from . import metrics


def run(cases, on_case=None):
    y_true, y_pred, failures, latencies = [], [], [], []
    for case in cases:
        start = time.perf_counter()
        predicted, _ = understanding.classify_intent(case["message"], [])
        latencies.append(time.perf_counter() - start)
        y_true.append(case["expected"])
        y_pred.append(predicted)
        if predicted != case["expected"]:
            failures.append({"message": case["message"], "expected": case["expected"], "predicted": predicted})
        if on_case:
            on_case()

    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    confusions = Counter((f["expected"], f["predicted"]) for f in failures)
    return {
        "total": len(cases),
        "correct": correct,
        "accuracy": correct / len(cases) if cases else None,
        "per_intent": metrics.per_label(y_true, y_pred, understanding.INTENTS),
        "confusions": [{"expected": e, "predicted": p, "count": c} for (e, p), c in confusions.most_common()],
        "failures": failures,
        "latency": {"median": metrics.percentile(latencies, 50), "p95": metrics.percentile(latencies, 95)},
    }


def render(result):
    lines = [
        "## Intent classification",
        "",
        f"**Accuracy: {metrics.pct(result['accuracy'])}** ({result['correct']}/{result['total']} messages), "
        f"median {result['latency']['median']:.1f}s and p95 {result['latency']['p95']:.1f}s per message.",
        "",
        "| Intent | Precision | Recall | F1 | Cases |",
        "|---|---|---|---|---|",
    ]
    for intent, row in result["per_intent"].items():
        lines.append(f"| {intent} | {metrics.pct(row['precision'])} | {metrics.pct(row['recall'])} | {metrics.pct(row['f1'])} | {row['support']} |")
    if result["confusions"]:
        lines += ["", "Most common mix-ups (expected -> predicted):", ""]
        lines += [f"- {c['expected']} -> {c['predicted']}: {c['count']}" for c in result["confusions"][:8]]
    if result["failures"]:
        lines += ["", "Misclassified messages:", ""]
        lines += [f"- \"{f['message']}\": predicted `{f['predicted']}`, expected `{f['expected']}`" for f in result["failures"]]
    return "\n".join(lines)