"""Intent classification: the one place the model decides what the customer wants."""

from . import llm, prompts

INTENTS = [
    "policy_question",
    "check_balance",
    "recent_transactions",
    "freeze_card",
    "open_dispute",
    "dispute_status",
    "fraud_report",
    "unsupported_action",
    "greeting",
    "out_of_scope",
    "unclear",
]

# The model's output is constrained to this schema, so it can only ever return one of the intents above.
_SCHEMA = {
    "type": "object",
    "properties": {"intent": {"type": "string", "enum": INTENTS}},
    "required": ["intent"],
}


def classify_intent(message, history):
    """Returns (intent, trace line). If the model fails, the safe answer is 'unclear', which just asks the customer to clarify."""
    messages = [
        {"role": "system", "content": prompts.CLASSIFIER_SYSTEM},
        {"role": "user", "content": prompts.classifier_user(message, history)},
    ]
    try:
        result = llm.chat(messages, schema=_SCHEMA, max_tokens=40, label="llm: classify intent")
    except llm.LLMError as exc:
        return "unclear", f"classify: model error ({exc})"
    intent = result.get("intent") if isinstance(result, dict) else None
    if intent not in INTENTS:
        return "unclear", f"classify: unusable output {result!r}"
    return intent, f"classify: {intent}"