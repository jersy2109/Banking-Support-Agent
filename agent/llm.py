"""Thin wrapper around the local language model (Ollama)."""

import json
import re

import ollama

from . import config, timing


class LLMError(Exception):
    """The model could not be reached, or did not return usable output."""


_client = None


def _get_client():
    global _client
    if _client is None:
        _client = ollama.Client(host=config.LLM_BASE_URL, timeout=config.LLM_TIMEOUT_SECONDS)
    return _client


def _seconds(response, field):
    """Ollama reports durations in nanoseconds."""
    value = getattr(response, field, None)
    return round(value / 1e9, 2) if value else 0.0


def _trim_to_sentence(text):
    """If the model was cut off by the token limit, drop the unfinished last sentence."""
    match = re.match(r"(.*[.!?])(?:\s|$)", text, re.DOTALL)
    if not match or len(match.group(1)) < 20:
        return text
    return re.sub(r"\n\s*\d+\.$", "", match.group(1)).rstrip()  # also drop a dangling list number


def chat(messages, schema=None, max_tokens=400, label="llm"):
    """Ask the model. With a JSON schema, the output is constrained to it and returned as a dict;
    without one, returns the reply text. Temperature is 0 so the same input gives the same output.
    `label` names this call in the timing breakdown."""
    with timing.timed(label) as entry:
        try:
            response = _get_client().chat(
                model=config.LLM_MODEL,
                messages=messages,
                format=schema,
                options={"temperature": 0, "num_predict": max_tokens},
                keep_alive=config.LLM_KEEP_ALIVE,  # keep the model loaded between turns
            )
            content = response["message"]["content"]
        except Exception as exc:
            raise LLMError(f"{type(exc).__name__}: {exc}") from exc
        entry.update(
            load_s=_seconds(response, "load_duration"),  # time spent loading the model into memory
            prompt_tokens=getattr(response, "prompt_eval_count", 0) or 0,
            prompt_s=_seconds(response, "prompt_eval_duration"),  # time spent reading the prompt
            output_tokens=getattr(response, "eval_count", 0) or 0,
            output_s=_seconds(response, "eval_duration"),  # time spent writing the answer
        )
        cut_off = getattr(response, "done_reason", None) == "length"

    if schema is None:
        text = content.strip()
        return _trim_to_sentence(text) if cut_off else text
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMError(f"model returned invalid JSON: {content[:100]!r}") from exc