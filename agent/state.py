"""What the agent remembers about a conversation (kept per conversation by the graph's checkpointer)."""

from typing import Optional, TypedDict


class AgentState(TypedDict, total=False):
    # --- persists across turns ---
    messages: list  # recent history: [{"role": "user" | "assistant", "content": ...}]
    verified: Optional[dict]  # {"customer_id", "token", "expires_at"} once identity is verified
    pending: Optional[dict]  # a step waiting for the customer's next message (verification, a choice, a yes/no)
    verification_failures: int  # wrong identity answers so far in this conversation
    verification_locked: bool  # True once verification is locked for the rest of this conversation

    # --- reset at the start of every turn ---
    user_message: str
    redact: bool  # True if this message holds personal or security details that must not be kept
    route: str  # the graph's internal routing decision
    intent: str
    task: Optional[dict]  # {"intent", "message"}: the account request being worked on
    response: str
    notice: str  # a short line shown before the response (e.g. "I've cancelled the pending request.")
    escalation: Optional[dict]  # set when this turn is handed to a human
    sources: list  # policy sections the answer was based on
    trace: list  # human-readable log of the decisions made this turn