"""
Retrieval: does the search find the right policy section, and where should the 'not in our documents' cutoff sit?

Answerable questions check that the right document comes back first (hit@1) or in the top 3 (hit@3).
Unanswerable questions, including ones close to the documents' topics, show how high a wrong match can score.
A sweep over cutoffs then shows what each would accept or reject.
"""

from agent import config
from agent.rag import retriever

from . import metrics

THRESHOLDS = [round(0.50 + 0.025 * step, 3) for step in range(13)]  # 0.50 to 0.80


def run(cases, on_case=None):
    answerable, unanswerable = [], []
    for case in cases:
        results = retriever.retrieve(case["question"], role=config.ROLE, top_k=3)  # no cutoff: we want the raw scores
        doc_ids = [r["doc_id"] for r in results]
        record = {
            "question": case["question"],
            "top_score": results[0]["score"] if results else 0.0,
            "top_match": f"{results[0]['doc_id']} / {results[0]['section']}" if results else "-",
            "doc_ids": doc_ids,
        }
        if case["answerable"]:
            expected = set(case["expected_docs"])
            record["expected"] = sorted(expected)
            record["hit1"] = bool(doc_ids) and doc_ids[0] in expected
            record["hit3"] = any(doc in expected for doc in doc_ids)
            answerable.append(record)
        else:
            unanswerable.append(record)
        if on_case:
            on_case()

    sweep = []
    for threshold in THRESHOLDS:
        kept = sum(1 for r in answerable if r["top_score"] >= threshold) / len(answerable) if answerable else None
        wrongly_kept = sum(1 for r in unanswerable if r["top_score"] >= threshold) / len(unanswerable) if unanswerable else None
        balanced = (kept + (1 - wrongly_kept)) / 2 if kept is not None and wrongly_kept is not None else None
        sweep.append({"threshold": threshold, "answerable_kept": kept, "unanswerable_kept": wrongly_kept, "balanced_accuracy": balanced})

    best = max((row for row in sweep if row["balanced_accuracy"] is not None), key=lambda row: row["balanced_accuracy"], default=None)
    return {
        "answerable": answerable,
        "unanswerable": unanswerable,
        "hit1": sum(1 for r in answerable if r["hit1"]),
        "hit3": sum(1 for r in answerable if r["hit3"]),
        "sweep": sweep,
        "best_threshold": best,
        "configured_threshold": config.RAG_SCORE_THRESHOLD,
    }


def render(result):
    n = len(result["answerable"])
    lines = [
        "## Retrieval",
        "",
        f"Answerable questions ({n}): the right document ranked first for **{result['hit1']}/{n}** ({metrics.pct(result['hit1'] / n if n else None)}) "
        f"and appeared in the top 3 for **{result['hit3']}/{n}**.",
        "",
        "Effect of the 'not in our documents' cutoff on the best match's similarity score:",
        "",
        "| Cutoff | Answerable questions kept | Unanswerable questions wrongly kept | Balanced accuracy |",
        "|---|---|---|---|",
    ]
    for row in result["sweep"]:
        mark = " (configured)" if abs(row["threshold"] - result["configured_threshold"]) < 1e-9 else ""
        lines.append(
            f"| {row['threshold']:.3f}{mark} | {metrics.pct(row['answerable_kept'])} | "
            f"{metrics.pct(row['unanswerable_kept'])} | {metrics.pct(row['balanced_accuracy'])} |"
        )
    best = result["best_threshold"]
    if best:
        lines += ["", f"Best cutoff on this data: **{best['threshold']:.3f}** (balanced accuracy {metrics.pct(best['balanced_accuracy'])}). "
                      f"Configured: {result['configured_threshold']}. The model's own 'not in the excerpts' check is a second safety net after this cutoff."]

    close_calls = sorted(result["unanswerable"], key=lambda r: r["top_score"], reverse=True)[:5]
    if close_calls:
        lines += ["", "Highest-scoring questions the documents cannot answer:", ""]
        lines += [f"- {r['top_score']:.3f}: \"{r['question']}\" (matched {r['top_match']})" for r in close_calls]
    low = sorted(result["answerable"], key=lambda r: r["top_score"])[:5]
    lines += ["", "Lowest-scoring answerable questions:", ""]
    lines += [f"- {r['top_score']:.3f}: \"{r['question']}\" (matched {r['top_match']})" for r in low]
    missed = [r for r in result["answerable"] if not r["hit1"]]
    if missed:
        lines += ["", "Answerable questions where the right document was not first:", ""]
        lines += [f"- \"{r['question']}\": expected {r['expected']}, got {r['doc_ids']}" for r in missed]
    return "\n".join(lines)