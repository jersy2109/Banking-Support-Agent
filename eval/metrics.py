"""Small metric helpers shared by the evaluation suites."""


def pct(value):
    return "n/a" if value is None else f"{value:.0%}"


def per_label(y_true, y_pred, labels):
    """Precision, recall and F1 for each label. A value is None when it can't be computed (no cases)."""
    rows = {}
    for label in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == label and p == label)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != label and p == label)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == label and p != label)
        precision = tp / (tp + fp) if (tp + fp) else None
        recall = tp / (tp + fn) if (tp + fn) else None
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else (0.0 if precision == 0 or recall == 0 else None)
        rows[label] = {"precision": precision, "recall": recall, "f1": f1, "support": tp + fn}
    return rows


def percentile(values, p):
    """Nearest-rank percentile (p from 0 to 100) of a list of numbers."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1))))
    return ordered[index]


def binary(expected, actual):
    """Precision and recall for yes/no outcomes, e.g. 'was this conversation escalated?'"""
    tp = sum(1 for e, a in zip(expected, actual) if e and a)
    fp = sum(1 for e, a in zip(expected, actual) if not e and a)
    fn = sum(1 for e, a in zip(expected, actual) if e and not a)
    tn = sum(1 for e, a in zip(expected, actual) if not e and not a)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": tp / (tp + fp) if (tp + fp) else None,
        "recall": tp / (tp + fn) if (tp + fn) else None,
    }