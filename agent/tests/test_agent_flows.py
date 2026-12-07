"""
Whole-conversation tests for the agent graph, using stand-ins for the model, the policy search and the
bank API. They check the logic around the model: verification, confirmations, escalation, redaction.
Nothing here needs Ollama, Qdrant, Postgres or the API:

    python -m pytest agent/tests -q        (from the project root)
"""

import pytest

from agent import replies
from agent.bank_client import BankAPIError
from agent.graph import Agent, Dependencies
from agent.fakes import FakeBank

CUSTOMER_DETAILS = "customer ID 7, born 1988-03-25, SSN last four 4421"

POLICY_HIT = {
    "score": 0.8,
    "text": "Account Types & Fees - Common Fees\n\nWire transfer (international, outgoing): $45.00",
    "doc_id": "account_types_and_fees",
    "source_file": "account_types_and_fees.md",
    "title": "Account Types & Fees",
    "section": "Common Fees",
    "country": "US",
    "doc_type": "customer_facing",
    "version": "1.0",
    "effective_date": "2026-01-01",
}


class FakeClassifier:
    """Stands in for the model's intent choice: returns whatever intent the test sets."""

    def __init__(self):
        self.intent = "unclear"
        self.calls = []

    def __call__(self, message, history):
        self.calls.append(message)
        return self.intent, f"classify: {self.intent}"


class Rig:
    def __init__(self):
        self.bank = FakeBank()
        self.classifier = FakeClassifier()
        self.retrieved = [POLICY_HIT]
        self.generated = "An outgoing international wire costs $45.00."
        self.generate_calls = 0
        self.thread = "thread-1"
        self.agent = Agent(Dependencies(bank=self.bank, classify=self.classifier, retrieve=self._retrieve, generate=self._generate))

    def _retrieve(self, query):
        return list(self.retrieved)

    def _generate(self, question, results, history):
        self.generate_calls += 1
        return self.generated

    def say(self, text, intent=None):
        if intent:
            self.classifier.intent = intent
        return self.agent.send(self.thread, text)

    def verify_customer(self):
        self.say("what is my balance", intent="check_balance")
        result = self.say(CUSTOMER_DETAILS)
        assert result["verified"]
        return result


@pytest.fixture
def rig():
    return Rig()


# ------------------------------------------------------------------ policy questions


def test_policy_answer_cites_its_sources(rig):
    result = rig.say("What is the fee for an international wire transfer?", intent="policy_question")
    assert "$45.00" in result["response"]
    assert "Sources: Account Types & Fees - Common Fees (v1.0)" in result["response"]
    assert result["sources"][0]["section"] == "Common Fees"


def test_no_relevant_documents_means_not_found(rig):
    rig.retrieved = []
    result = rig.say("What is the mortgage rate?", intent="policy_question")
    assert result["response"] == replies.NOT_FOUND
    assert rig.generate_calls == 0  # the model is not asked to improvise


def test_model_reporting_not_in_docs_means_not_found(rig):
    rig.generated = "NOT_IN_DOCS"
    result = rig.say("What is the mortgage rate?", intent="policy_question")
    assert result["response"] == replies.NOT_FOUND


def test_general_question_about_fraud_is_answered_not_escalated(rig):
    result = rig.say("What is your fraud policy?", intent="policy_question")
    assert not result["escalated"]


# ------------------------------------------------------------------ identity verification


def test_account_request_asks_for_verification_first(rig):
    result = rig.say("What's my balance?", intent="check_balance")
    assert "verify your identity" in result["response"]
    assert not result["verified"]
    assert rig.bank.calls == []  # no data was fetched


def test_verification_then_the_original_request_is_completed(rig):
    rig.say("What's my balance?", intent="check_balance")
    result = rig.say(CUSTOMER_DETAILS)
    assert result["verified"]
    assert "you're verified" in result["response"].lower()
    assert "1,234.56 MXN" in result["response"]
    assert "5,000.00 MXN" in result["response"]
    assert len(rig.classifier.calls) == 1  # the identity details never went to the model


def test_missing_details_are_asked_for(rig):
    rig.say("What's my balance?", intent="check_balance")
    result = rig.say("my customer ID is 7")
    assert "date of birth" in result["response"] and "SSN" in result["response"]
    assert not result["verified"]


def test_wrong_details_then_lockout_hands_over_to_a_human(rig):
    rig.say("What's my balance?", intent="check_balance")
    wrong = "customer ID 7, born 1990-01-01, SSN last four 0000"
    first = rig.say(wrong)
    assert "2 attempts left" in first["response"] and not first["escalated"]
    second = rig.say(wrong)
    assert "1 attempt left" in second["response"] and not second["escalated"]
    third = rig.say(wrong)
    assert third["escalated"] and third["escalation"]["reason"] == "verification_locked"


def test_asking_something_else_during_verification_pauses_it(rig):
    rig.say("What's my balance?", intent="check_balance")
    result = rig.say("Actually, what is the fee for a wire transfer?", intent="policy_question")
    assert "paused" in result["response"].lower() and "$45.00" in result["response"]


def test_identity_details_are_not_kept_in_history(rig):
    rig.say("What's my balance?", intent="check_balance")
    rig.say(CUSTOMER_DETAILS)
    history = rig.agent.history(rig.thread)
    # Only what the customer typed is checked: the assistant's own prompt shows an example with the same digits.
    typed_by_customer = [m["content"] for m in history if m["role"] == "user"]
    assert all("4421" not in text and "1988" not in text for text in typed_by_customer)
    assert typed_by_customer[-1].startswith("[redacted")


def test_expired_verification_asks_to_verify_again(rig):
    rig.verify_customer()
    rig.bank.expired = True
    result = rig.say("what's my balance now?", intent="check_balance")
    assert "expired" in result["response"].lower() and "verify your identity" in result["response"]
    assert not result["verified"]


# ------------------------------------------------------------------ escalation and safety


def test_fraud_report_escalates_without_asking_the_model(rig):
    result = rig.say("Someone used my card without my permission")
    assert result["escalated"] and result["escalation"]["reason"] == "fraud_suspected"
    assert result["escalation"]["priority"] == "high"
    assert "fraud specialist" in result["response"]
    assert rig.classifier.calls == []


def test_model_detected_fraud_report_also_escalates(rig):
    result = rig.say("There are some strange charges on my account", intent="fraud_report")
    assert result["escalated"] and result["escalation"]["reason"] == "fraud_suspected"


def test_human_request_escalates(rig):
    result = rig.say("I want to talk to a human")
    assert result["escalated"] and result["escalation"]["reason"] == "human_request"
    assert rig.classifier.calls == []


def test_card_number_is_refused_and_not_kept(rig):
    result = rig.say("my card number is 4111 1111 1111 1111")
    assert "removed that message" in result["response"]
    assert rig.classifier.calls == []
    history = rig.agent.history(rig.thread)
    assert all("4111" not in m["content"] for m in history)
    assert history[0]["content"].startswith("[redacted")


def test_greeting_and_out_of_scope(rig):
    assert "JBank" in rig.say("hello", intent="greeting")["response"]
    assert "only help with JBank" in rig.say("who won the world cup", intent="out_of_scope")["response"]


# ------------------------------------------------------------------ freezing a card


def test_freeze_asks_for_confirmation_then_freezes(rig):
    rig.verify_customer()
    asked = rig.say("freeze my card ending 3344", intent="freeze_card")
    assert "Reply YES" in asked["response"] and "3344" in asked["response"]
    assert ("freeze", 101) not in rig.bank.calls  # nothing happens before the customer confirms
    done = rig.say("yes")
    assert ("freeze", 101) in rig.bank.calls
    assert "now frozen" in done["response"]


def test_freeze_can_be_cancelled(rig):
    rig.verify_customer()
    rig.say("freeze my card ending 3344", intent="freeze_card")
    result = rig.say("no")
    assert "cancelled" in result["response"].lower()
    assert not any(call[0] == "freeze" for call in rig.bank.calls)


def test_unclear_reply_to_a_confirmation_cancels_it_and_is_handled_as_a_new_message(rig):
    rig.verify_customer()
    rig.say("freeze my card ending 3344", intent="freeze_card")
    result = rig.say("Actually, what is the fee for a wire transfer?", intent="policy_question")
    assert "cancelled" in result["response"].lower()
    assert "$45.00" in result["response"]
    assert not any(call[0] == "freeze" for call in rig.bank.calls)


def test_freeze_asks_which_card_when_there_are_several(rig):
    rig.verify_customer()
    asked = rig.say("please freeze my card", intent="freeze_card")
    assert "Which card" in asked["response"]
    confirm = rig.say("7788")
    assert "7788" in confirm["response"] and "Reply YES" in confirm["response"]
    rig.say("yes")
    assert ("freeze", 102) in rig.bank.calls


# ------------------------------------------------------------------ disputes


def test_dispute_with_a_named_merchant_is_confirmed_then_opened(rig):
    rig.verify_customer()
    asked = rig.say("I was charged twice at ShopHaven", intent="open_dispute")
    assert "ShopHaven" in asked["response"] and "Reply YES" in asked["response"]
    done = rig.say("yes")
    assert ("dispute", 11, "I was charged twice at ShopHaven") in rig.bank.calls
    assert "D-000005" in done["response"]


def test_dispute_without_details_lists_charges_to_choose_from(rig):
    rig.verify_customer()
    asked = rig.say("I want to dispute a charge", intent="open_dispute")
    assert "Which charge" in asked["response"]
    assert "ShopHaven" in asked["response"] and "StreamBox" in asked["response"]
    confirm = rig.say("2")
    assert "StreamBox" in confirm["response"]
    rig.say("yes")
    assert rig.bank.calls[-1][:2] == ("dispute", 12)


def test_a_very_large_dispute_goes_to_a_human(rig):
    rig.bank.txns[1].append(
        {"transaction_id": 14, "occurred_at": "2026-10-21T10:00:00", "amount_cents": -750000, "currency": "USD",
         "merchant_name": "BigStore", "category": "online_shopping", "description": "Online Shopping - BigStore", "status": "posted"}
    )
    rig.verify_customer()
    rig.say("I want to dispute the BigStore charge", intent="open_dispute")
    result = rig.say("yes")
    assert result["escalated"] and result["escalation"]["reason"] == "large_dispute"
    assert not any(call[0] == "dispute" for call in rig.bank.calls)


def test_dispute_status_lists_cases(rig):
    rig.verify_customer()
    result = rig.say("any update on my dispute?", intent="dispute_status")
    assert "D-000005" in result["response"]
    assert "A specialist is investigating" in result["response"]


# ------------------------------------------------------------------ account views


def test_recent_transactions_are_listed_newest_first(rig):
    rig.verify_customer()
    result = rig.say("show my last 2 transactions", intent="recent_transactions")
    text = result["response"]
    assert "ShopHaven" in text and "StreamBox" in text
    assert text.index("ShopHaven") < text.index("StreamBox")
    assert "-45.20 MXN" in text


# ------------------------------------------------------------------ cancelling, closing, timing


def test_never_mind_cancels_a_choice_from_a_list(rig):
    rig.verify_customer()
    rig.say("please freeze my card", intent="freeze_card")  # two cards, so the agent asks which
    calls_before = len(rig.classifier.calls)
    result = rig.say("nevermind")
    assert "cancelled" in result["response"].lower()
    assert len(rig.classifier.calls) == calls_before  # it was understood as a cancel, not sent to the model


def test_cancelling_during_verification(rig):
    rig.say("What's my balance?", intent="check_balance")
    result = rig.say("cancel")
    assert "cancelled" in result["response"].lower()
    assert not result["verified"]


def test_thanks_gets_a_closing_reply_not_a_greeting(rig):
    result = rig.say("thanks, that's all", intent="greeting")
    assert "welcome" in result["response"].lower()
    assert "Hello" not in result["response"]


def test_each_turn_reports_where_the_time_went(rig):
    result = rig.say("hello", intent="greeting")
    labels = [t["label"] for t in result["timings"]]
    assert labels[0] == "turn"
    assert "node: guard" in labels and "node: smalltalk" in labels
    assert result["timings"][0]["seconds"] >= 0


def test_requests_the_assistant_cannot_do_get_a_clear_answer(rig):
    result = rig.say("Close my account", intent="unsupported_action")
    assert "can't do that" in result["response"]
    assert not result["escalated"]


def test_wrong_answers_across_different_customer_ids_lock_verification_for_the_conversation(rig):
    rig.bank.lock_after = 99  # the bank's own lockout never triggers, so only the conversation limit can
    rig.say("What's my balance?", intent="check_balance")
    first = rig.say("customer ID 7, born 1990-01-01, SSN last four 0000")
    assert "2 attempts left" in first["response"]
    rig.say("customer ID 8, born 1990-01-01, SSN last four 0000")
    third = rig.say("customer ID 9, born 1990-01-01, SSN last four 0000")
    assert third["escalated"] and third["escalation"]["reason"] == "verification_locked"
    later = rig.say("What's my balance?", intent="check_balance")
    assert "locked" in later["response"].lower()
    assert not later["escalated"] and not later["verified"]


def test_never_mind_with_nothing_pending_gets_a_friendly_reply(rig):
    result = rig.say("nevermind", intent="greeting")
    assert "No problem" in result["response"] and "Hello" not in result["response"]