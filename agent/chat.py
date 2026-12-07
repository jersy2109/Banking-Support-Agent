"""
Chat with the agent in your terminal.

Run from the project root, with the Docker services and the bank API running:
    python -m agent.chat            normal chat; each reply shows how long it took
    python -m agent.chat --debug    also show the intent, each decision, the sources, and a timing breakdown
"""

import argparse
import logging
import sys
import uuid

from .graph import Agent


def describe(record):
    """The extra details of one timing record, as short text."""
    parts = []
    if "prompt_tokens" in record:  # a language model call
        if record.get("load_s", 0) >= 0.05:
            parts.append(f"model load {record['load_s']:.1f}s")
        prompt = f"prompt {record['prompt_tokens']} tokens in {record['prompt_s']:.1f}s"
        if record["prompt_s"] > 0 and record["prompt_tokens"]:
            prompt += f" ({record['prompt_tokens'] / record['prompt_s']:.0f} tokens/s)"
        parts.append(prompt)
        output = f"output {record['output_tokens']} tokens in {record['output_s']:.1f}s"
        if record["output_s"] > 0 and record["output_tokens"]:
            output += f" ({record['output_tokens'] / record['output_s']:.1f} tokens/s)"
        parts.append(output)
    elif record.get("load_s", 0) >= 0.05:  # an embedding call that had to load its model
        parts.append(f"model load {record['load_s']:.1f}s")
    if "status" in record:
        parts.append(f"status {record['status']}")
    return f"  [{' | '.join(parts)}]" if parts else ""


def print_timings(records, indent):
    for record in records:
        pad = "  " * record.get("depth", 0)
        print(f"{indent}{pad}{record['label']}: {record['seconds']:.1f}s{describe(record)}")


def main():
    parser = argparse.ArgumentParser(description="Chat with the JBank support agent (synthetic data).")
    parser.add_argument("--debug", action="store_true", help="show the intent, decisions, sources and a timing breakdown")
    parser.add_argument("--no-warmup", action="store_true", help="skip loading the models at startup")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    logging.basicConfig(level=logging.INFO if args.debug else logging.WARNING, format="%(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    agent = Agent()

    if not args.no_warmup:
        print("Loading the models (the first start can take a while)...")
        records, errors = agent.warm_up()
        print_timings(records, indent="  ")
        for error in errors:
            print(f"  [warning] {error}")
        print()

    thread = str(uuid.uuid4())
    print("JBank virtual assistant (synthetic data only). Type /new for a new conversation, /quit to exit.\n")

    while True:
        try:
            text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text.lower() in ("/quit", "/exit"):
            break
        if text.lower() == "/new":
            thread = str(uuid.uuid4())
            print("(new conversation)\n")
            continue

        try:
            result = agent.send(thread, text)
        except Exception as exc:  # keep the chat alive; show what went wrong
            print(f"[error] {type(exc).__name__}: {exc}\n")
            continue

        print(f"\nbot> {result['response']}\n")
        if result["escalated"]:
            record = result["escalation"]
            print(f"     [handed off to a human: {record['reason']}, priority {record['priority']}]\n")

        timings = result["timings"]
        if args.debug:
            print(f"     [intent: {result['intent'] or '-'} | verified: {result['verified']}]")
            for line in result["trace"]:
                print(f"       - {line}")
            for source in result["sources"]:
                print(f"       * source: {source['label']} (score {source['score']})")
            print("     timing:")
            print_timings(timings, indent="       ")
        else:
            print(f"     [took {timings[0]['seconds']:.1f}s]")
        print()


if __name__ == "__main__":
    main()