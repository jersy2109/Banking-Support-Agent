"""
Run the evaluation suites. From the project root, with the Docker services running:

    python -m eval.run_eval                  all three suites (takes several minutes)
    python -m eval.run_eval --suite intent   one suite: intent, retrieval or dialogue
    python -m eval.run_eval --limit 10       only the first 10 cases of each suite (a quick check)

Raw results are saved to eval/runs/ (not tracked by git). A full run also writes the readable summary to
eval/results/latest.md, which is what gets committed and quoted in the README.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import yaml

from agent import config

from . import dialogue_eval, intent_eval, retrieval_eval

ROOT = Path(__file__).resolve().parent
SUITES = {
    "intent": (intent_eval, "intent"),
    "retrieval": (retrieval_eval, "retrieval"),
    "dialogue": (dialogue_eval, "dialogues"),
}


def load_cases(file_name):
    return yaml.safe_load((ROOT / "cases" / f"{file_name}.yaml").read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Evaluate the JBank support agent.")
    parser.add_argument("--suite", choices=["all", *SUITES], default="all")
    parser.add_argument("--limit", type=int, default=0, help="only run the first N cases of each suite")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    chosen = list(SUITES) if args.suite == "all" else [args.suite]
    started = datetime.now()
    raw, sections = {}, []

    for name in chosen:
        module, file_name = SUITES[name]
        cases = load_cases(file_name)
        if args.limit:
            cases = cases[: args.limit]
        print(f"Running {name}: {len(cases)} cases ", end="", flush=True)
        result = module.run(cases, on_case=lambda: print(".", end="", flush=True))
        print(" done")
        raw[name] = result
        sections.append(module.render(result))

    header = [
        "# Evaluation results",
        "",
        f"Run on {started:%Y-%m-%d %H:%M}. Chat model: `{config.LLM_MODEL}`. "
        f"Policy-search cutoff: {config.RAG_SCORE_THRESHOLD}. Synthetic data only.",
        "",
    ]
    report = "\n".join(header) + "\n" + "\n\n".join(sections) + "\n"
    print("\n" + report)

    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    raw_path = runs / f"run_{started:%Y%m%d_%H%M%S}.json"
    raw_path.write_text(json.dumps(raw, indent=2, default=str), encoding="utf-8")
    print(f"Raw results: {raw_path}")

    if args.suite == "all" and not args.limit:  # only a complete run replaces the committed summary
        results_dir = ROOT / "results"
        results_dir.mkdir(exist_ok=True)
        (results_dir / "latest.md").write_text(report, encoding="utf-8")
        print(f"Summary written to {results_dir / 'latest.md'}")


if __name__ == "__main__":
    main()