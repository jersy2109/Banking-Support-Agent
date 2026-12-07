"""
The conversation graph (LangGraph).

Every message follows the same path, and the order is the point: hard safety rules run first, then any
step the customer is in the middle of, and only then does the model get to decide what the message means.

  begin_turn -> guard -> handle_pending -> classify -> answer_policy | account_action | smalltalk | escalate
                                                                              \\-> finalize -> END

guard            deterministic rules: fraud and scam language, shared credentials, "talk to a human", card
                 numbers typed into the chat. A match skips the model entirely.
handle_pending   finishes whatever the previous turn was waiting for: identity details, a choice from a list,
                 or a yes/no before an irreversible action.
classify         the model picks one intent from a fixed list (its output is constrained to that list).
answer_policy    retrieves policy sections, has the model phrase an answer from them only, and cites them.
account_action   requires verified identity, then calls the bank API. Replies are built by code.
escalate         hands the conversation to a human and records why.

Conversation state (verified customer, pending step, recent history) is kept per conversation by the
graph's checkpointer, keyed by a thread id.
"""

import functools
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from . import actions, config, guards, handoff, llm, parsing, policy, replies, timing, understanding, verification
from .bank_client import BankAPIError, BankAPIUnavailable, BankClient
from .rag import embeddings
from .state import AgentState

logger = logging.getLogger("agent")

ACCOUNT_INTENTS = {"check_balance", "recent_transactions", "freeze_card", "open_dispute", "dispute_status"}
REDACTED = "[redacted: personal or security details]"


@dataclass
class Dependencies:
    """Everything the graph talks to. Replaceable, so the whole flow can be tested without a model or an API."""

    bank: Any  # BankClient or a stand-in
    classify: Callable  # (message, history) -> (intent, trace line)
    retrieve: Callable  # (query) -> list of policy chunks
    generate: Callable  # (question, chunks, history) -> answer text


def default_dependencies() -> Dependencies:
    return Dependencies(
        bank=BankClient(),
        classify=understanding.classify_intent,
        retrieve=policy.default_retrieve,
        generate=policy.default_generate,
    )


def _trace(state, *lines):
    return list(state.get("trace") or []) + list(lines)


def _is_verified(verified) -> bool:
    return bool(verified) and verified.get("expires_at", 0) > time.time() + 5


def _timed_node(name, func):
    """Wrap a graph node so the time it takes shows up in the turn's timing breakdown."""

    @functools.wraps(func)
    def wrapper(state):
        with timing.timed(f"node: {name}"):
            return func(state)

    return wrapper


def build_graph(deps: Dependencies):
    # ------------------------------------------------------------ turn setup and safety rules

    def begin_turn(state):
        """Clear everything that belongs to a single turn. Verified status and pending steps carry over."""
        return {
            "route": "",
            "intent": "",
            "task": None,
            "response": "",
            "notice": "",
            "escalation": None,
            "sources": [],
            "trace": [],
            "redact": False,
        }

    def guard(state):
        text = state["user_message"]
        in_verification = (state.get("pending") or {}).get("type") == "verification"
        sensitive = (not in_verification) and guards.contains_sensitive_data(text)

        reason = guards.check_guards(text)
        if reason:
            return {"route": "escalate", "escalation": {"reason": reason}, "redact": sensitive, "trace": _trace(state, f"guard: {reason}")}
        if sensitive:
            return {"route": "sensitive", "redact": True, "trace": _trace(state, "guard: sensitive data in message")}
        return {"route": "continue", "trace": _trace(state, "guard: clear")}

    def sensitive(state):
        return {"response": replies.SENSITIVE_WARNING, "route": "respond"}

    # ------------------------------------------------------------ steps the previous turn was waiting for

    def outcome_update(state, outcome):
        """Translate an actions.Outcome into a state update."""
        update = {
            "response": outcome.response,
            "pending": outcome.pending,  # None clears any pending step
            "route": "respond",
            "trace": _trace(state, *outcome.trace),
        }
        if outcome.escalate:
            update["route"] = "escalate"
            update["escalation"] = {"reason": outcome.escalate}
        if outcome.reverify:
            update["verified"] = None
        return update

    def handle_pending(state):
        pending = state.get("pending")
        if not pending:
            return {"route": "classify"}
        kind = pending.get("type")
        if kind == "verification":
            return handle_verification(state, pending)
        if kind in ("select_card", "select_transaction"):
            return handle_selection(state, pending)
        if kind in ("confirm_freeze", "confirm_dispute"):
            return handle_confirmation(state, pending)
        return {"pending": None, "route": "classify"}

    def handle_verification(state, pending):
        text = state["user_message"]
        old_draft = pending.get("draft") or {}
        draft = verification.parse_details(text, old_draft)

        if draft == old_draft:  # nothing new was found in this message
            if parsing.is_no(text):  # the customer changed their mind about verifying
                return {
                    "pending": None,
                    "response": replies.CANCELLED,
                    "redact": True,
                    "route": "respond",
                    "trace": _trace(state, "verification: customer cancelled"),
                }
            if "?" in text or len(text.split()) > 8:  # it looks like a different request
                return {
                    "pending": None,
                    "notice": replies.VERIFICATION_PAUSED,
                    "route": "classify",
                    "trace": _trace(state, "verification: paused, customer asked something else"),
                }
            return {
                "response": replies.verification_reprompt(),
                "pending": {**pending, "draft": draft},
                "redact": True,
                "route": "respond",
                "trace": _trace(state, "verification: no details found in message"),
            }

        missing = verification.missing_fields(draft)
        if missing:
            return {
                "response": replies.ask_missing(missing),
                "pending": {**pending, "draft": draft},
                "redact": True,
                "route": "respond",
                "trace": _trace(state, f"verification: still need {len(missing)} detail(s)"),
            }

        try:
            result = deps.bank.verify(draft["customer_id"], draft["date_of_birth"], draft["last4_ssn"])
        except BankAPIError as exc:
            return verification_error(state, pending, exc)
        except BankAPIUnavailable:
            return {
                "response": replies.SERVICE_UNAVAILABLE,
                "pending": None,
                "redact": True,
                "route": "respond",
                "trace": _trace(state, "verification: bank API unavailable"),
            }

        task = pending["task"]
        return {
            "verified": {
                "customer_id": result["customer_id"],
                "token": result["verification_token"],
                "expires_at": time.time() + result["expires_in_seconds"],
            },
            "pending": None,
            "task": task,
            "intent": task["intent"],
            "verification_failures": 0,
            "verification_locked": False,
            "notice": replies.VERIFIED,
            "redact": True,
            "route": "run_task",  # carry on with what the customer originally asked for
            "trace": _trace(state, "verification: verified"),
        }

    def verification_error(state, pending, exc):
        trace = _trace(state, f"verification: {exc.code}")
        if exc.code == "verification_locked":  # the bank locked this customer ID
            return {
                "pending": None,
                "verification_locked": True,
                "route": "escalate",
                "escalation": {"reason": "verification_locked"},
                "redact": True,
                "trace": trace,
            }
        if exc.code == "verification_failed":
            failures = (state.get("verification_failures") or 0) + 1
            if failures >= config.MAX_VERIFICATION_FAILURES:  # too many wrong answers here, whichever ID was tried
                return {
                    "pending": None,
                    "verification_failures": failures,
                    "verification_locked": True,
                    "route": "escalate",
                    "escalation": {"reason": "verification_locked"},
                    "redact": True,
                    "trace": _trace(state, "verification: too many wrong answers in this conversation"),
                }
            remaining = config.MAX_VERIFICATION_FAILURES - failures
            bank_remaining = exc.detail.get("attempts_remaining")
            if isinstance(bank_remaining, int):
                remaining = min(remaining, bank_remaining)
            return {
                "response": replies.verification_failed(remaining),
                "pending": {**pending, "draft": {}},  # forget the wrong details
                "verification_failures": failures,
                "redact": True,
                "route": "respond",
                "trace": trace,
            }
        if exc.code == "rate_limited":
            return {"response": replies.BUSY, "pending": {**pending, "draft": {}}, "redact": True, "route": "respond", "trace": trace}
        return {"response": replies.SYSTEM_ERROR, "pending": None, "redact": True, "route": "respond", "trace": trace}

    def handle_selection(state, pending):
        options = pending.get("options") or []
        text = state["user_message"]
        if parsing.is_no(text):  # "no", "cancel", "never mind" while choosing from a list
            return {"pending": None, "response": replies.CANCELLED, "route": "respond", "trace": _trace(state, "pending: customer cancelled")}
        if pending["type"] == "select_card":
            choice = parsing.parse_card_choice(text, options)
        else:
            choice = parsing.parse_choice(text, len(options))

        if choice is None:  # not an answer to the question: drop it and treat the message as a new one
            return {"pending": None, "notice": replies.PENDING_CANCELLED, "route": "classify", "trace": _trace(state, "pending: choice not understood, cancelled")}

        selected = options[choice - 1]
        if pending["type"] == "select_card":
            outcome = actions.confirm_freeze(selected)
        else:
            outcome = actions.confirm_dispute(selected, pending.get("reason") or "")
        return outcome_update(state, outcome)

    def handle_confirmation(state, pending):
        text = state["user_message"]

        if parsing.is_yes(text):
            verified = state.get("verified")
            if not _is_verified(verified):
                return {
                    "pending": None,
                    "verified": None,
                    "response": replies.REVERIFY + " Nothing was changed. Please make the request again and I'll verify you first.",
                    "route": "respond",
                    "trace": _trace(state, "confirmation: verification expired"),
                }
            token = verified["token"]
            if pending["type"] == "confirm_freeze":
                outcome = actions.execute_freeze(deps.bank, token, pending["card"])
            else:
                outcome = actions.execute_dispute(deps.bank, token, pending["transaction"], pending["reason"])
            update = outcome_update(state, outcome)
            if outcome.reverify:
                update["response"] = replies.REVERIFY + " Nothing was changed. Please make the request again and I'll verify you first."
            return update

        if parsing.is_no(text):
            return {"pending": None, "response": replies.CANCELLED, "route": "respond", "trace": _trace(state, "confirmation: declined")}

        # Anything other than a clear yes or no never triggers the action.
        return {"pending": None, "notice": replies.PENDING_CANCELLED, "route": "classify", "trace": _trace(state, "confirmation: unclear reply, cancelled")}

    # ------------------------------------------------------------ understanding the message

    def classify(state):
        message = state["user_message"]
        intent, line = deps.classify(message, state.get("messages") or [])
        update = {"intent": intent, "task": {"intent": intent, "message": message}, "trace": _trace(state, line)}
        if intent == "fraud_report":
            update["escalation"] = {"reason": "fraud_suspected"}
        return update

    # ------------------------------------------------------------ doing the work

    def answer_policy(state):
        try:
            result = policy.answer(state["user_message"], state.get("messages") or [], deps.retrieve, deps.generate)
        except Exception:
            logger.exception("policy answer failed")
            return {"response": replies.SYSTEM_ERROR, "route": "respond", "trace": _trace(state, "policy: error")}
        return {"response": result["response"], "sources": result["sources"], "route": "respond", "trace": _trace(state, *result["trace"])}

    def account_action(state):
        task = state["task"]
        verified = state.get("verified")

        if not _is_verified(verified) and state.get("verification_locked"):
            return {
                "response": replies.STILL_LOCKED,
                "pending": None,
                "route": "respond",
                "trace": _trace(state, "account: verification is locked in this conversation"),
            }

        if not _is_verified(verified):  # no account data without verified identity, ever
            return {
                "pending": {"type": "verification", "task": task, "draft": {}},
                "verified": None,
                "response": replies.ASK_VERIFICATION,
                "route": "respond",
                "trace": _trace(state, "account: verification required"),
            }

        outcome = actions.run_task(deps.bank, verified["token"], task["intent"], task["message"])
        update = outcome_update(state, outcome)
        if outcome.reverify:  # the token stopped working: verify again, then continue with this request
            update["pending"] = {"type": "verification", "task": task, "draft": {}}
            update["response"] = replies.REVERIFY + "\n\n" + replies.ASK_VERIFICATION
        return update

    def smalltalk(state):
        intent = state.get("intent")
        if parsing.is_no(state["user_message"]):  # "never mind" when nothing is pending
            reply = replies.NO_PROBLEM
        elif intent == "greeting" and parsing.is_closing(state["user_message"]):
            reply = replies.CLOSING
        else:
            reply = {
                "greeting": replies.GREETING,
                "out_of_scope": replies.OUT_OF_SCOPE,
                "unsupported_action": replies.UNSUPPORTED,
            }.get(intent, replies.UNCLEAR)
        return {"response": reply, "route": "respond"}

    def escalate(state):
        reason = (state.get("escalation") or {}).get("reason") or "human_request"
        record = handoff.create(reason, state)
        return {
            "response": replies.escalation_message(reason),
            "escalation": record,
            "pending": None,
            "route": "respond",
            "trace": _trace(state, f"escalate: {reason} (priority {record['priority']})"),
        }

    def finalize(state):
        response = state.get("response") or replies.UNCLEAR
        notice = state.get("notice")
        full = f"{notice}\n\n{response}" if notice else response

        redact = bool(state.get("redact"))
        history = list(state.get("messages") or [])
        history.append({"role": "user", "content": REDACTED if redact else state["user_message"]})
        history.append({"role": "assistant", "content": full})

        update = {"messages": history[-config.HISTORY_LIMIT:], "response": full}
        if redact:
            update["user_message"] = REDACTED  # don't keep the raw text in the saved conversation state
        return update

    # ------------------------------------------------------------ routing

    def after_guard(state):
        return {"escalate": "escalate", "sensitive": "sensitive"}.get(state["route"], "handle_pending")

    def after_pending(state):
        return {"respond": "finalize", "run_task": "account_action", "escalate": "escalate"}.get(state["route"], "classify")

    def after_classify(state):
        intent = state["intent"]
        if intent == "policy_question":
            return "answer_policy"
        if intent in ACCOUNT_INTENTS:
            return "account_action"
        if intent == "fraud_report":
            return "escalate"
        return "smalltalk"

    def after_action(state):
        return "escalate" if state["route"] == "escalate" else "finalize"

    # ------------------------------------------------------------ wiring

    builder = StateGraph(AgentState)
    for name, node in [
        ("begin_turn", begin_turn),
        ("guard", guard),
        ("sensitive", sensitive),
        ("handle_pending", handle_pending),
        ("classify", classify),
        ("answer_policy", answer_policy),
        ("account_action", account_action),
        ("smalltalk", smalltalk),
        ("escalate", escalate),
        ("finalize", finalize),
    ]:
        builder.add_node(name, _timed_node(name, node))

    builder.add_edge(START, "begin_turn")
    builder.add_edge("begin_turn", "guard")
    builder.add_conditional_edges("guard", after_guard, {"escalate": "escalate", "sensitive": "sensitive", "handle_pending": "handle_pending"})
    builder.add_conditional_edges(
        "handle_pending",
        after_pending,
        {"classify": "classify", "account_action": "account_action", "escalate": "escalate", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "classify",
        after_classify,
        {"answer_policy": "answer_policy", "account_action": "account_action", "escalate": "escalate", "smalltalk": "smalltalk"},
    )
    builder.add_conditional_edges("account_action", after_action, {"escalate": "escalate", "finalize": "finalize"})
    for name in ("sensitive", "answer_policy", "smalltalk", "escalate"):
        builder.add_edge(name, "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=InMemorySaver())


class Agent:
    """One agent, many conversations: each conversation is identified by a thread id."""

    def __init__(self, deps: Dependencies = None):
        self.deps = deps or default_dependencies()
        self.graph = build_graph(self.deps)

    @staticmethod
    def _config(thread_id):
        return {"configurable": {"thread_id": thread_id}}

    def send(self, thread_id: str, message: str) -> dict:
        with timing.collect() as timings:
            with timing.timed("turn"):
                state = self.graph.invoke({"user_message": message}, config=self._config(thread_id))
        escalation = state.get("escalation")
        return {
            "response": state["response"],
            "intent": state.get("intent") or "",
            "escalated": escalation is not None,
            "escalation": escalation,
            "sources": state.get("sources") or [],
            "trace": state.get("trace") or [],
            "verified": _is_verified(state.get("verified")),
            "timings": timings,  # timings[0] is the whole turn; the rest show where the time went
        }

    def history(self, thread_id: str) -> list:
        snapshot = self.graph.get_state(self._config(thread_id))
        return list((snapshot.values or {}).get("messages") or [])

    def warm_up(self):
        """Load the chat and embedding models into memory now, so the first real question isn't the slow one.
        Returns (timing records, error messages)."""
        errors = []
        with timing.collect() as timings:
            try:
                llm.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=2, label="warm-up: chat model")
            except llm.LLMError as exc:
                errors.append(f"chat model: {exc}")
            try:
                embeddings.embed_query("warm-up")
            except Exception as exc:
                errors.append(f"embedding model: {exc}")
        return timings, errors