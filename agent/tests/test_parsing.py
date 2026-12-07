"""
Tests for the deterministic parts of the agent: safety rules and input parsing.
No model, database or API needed:

    python -m pytest agent/tests -q        (from the project root)
"""

import pytest

from agent import guards, llm, parsing, verification
from agent.actions import money


# ------------------------------------------------------------------ safety rules


@pytest.mark.parametrize(
    "text, reason",
    [
        ("Someone used my card without my permission", "fraud_suspected"),
        ("I did not make this purchase", "fraud_suspected"),
        ("I didn't make this purchase", "fraud_suspected"),
        ("I don't recognize this charge", "fraud_suspected"),
        ("My account was hacked", "fraud_suspected"),
        ("I think I'm a victim of fraud", "fraud_suspected"),
        ("There are unauthorized charges on my account", "fraud_suspected"),
        ("I gave my password to a caller", "credentials_shared"),
        ("I shared my PIN with someone", "credentials_shared"),
        ("A caller is telling me to move my savings to a safe account", "scam_in_progress"),
        ("I want to talk to a human", "human_request"),
        ("Can I speak to a representative?", "human_request"),
        ("Let me speak with someone", "human_request"),
        ("I'm going to call my lawyer", "legal_complaint"),
        ("I am furious about this", "upset_customer"),
    ],
)
def test_guard_escalates(text, reason):
    assert guards.check_guards(text) == reason


@pytest.mark.parametrize(
    "text",
    [
        "What is your fraud policy?",
        "Would the bank ever tell me to move my money to a safe account?",
        "What is the fee for an international wire transfer?",
        "How do I freeze my card?",
        "What happens if my card is stolen?",
        "My card was stolen, please block it",
        "I want to dispute a charge",
        "What's my balance?",
    ],
)
def test_guard_leaves_ordinary_messages_alone(text):
    assert guards.check_guards(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("my card number is 4111 1111 1111 1111", True),
        ("4111-1111-1111-1111", True),
        ("my PIN is 4821", True),
        ("the cvv is 123", True),
        ("my password is hunter2", True),
        ("1234 5678 1234 5678", True),  # fails the Luhn check, but 16 digits is treated as a card number anyway
        ("my phone is 999 435 6367", False),
        ("customer ID 12, born 1988-03-25, SSN last four 4421", False),
        ("What is the fee for a wire transfer?", False),
    ],
)
def test_sensitive_data_detection(text, expected):
    assert guards.contains_sensitive_data(text) is expected


# ------------------------------------------------------------------ yes / no / choices


@pytest.mark.parametrize("text", ["yes", "Yes", "Yes please", "yep", "ok", "confirm", "Go ahead!"])
def test_clear_yes(text):
    assert parsing.is_yes(text) and not parsing.is_no(text)


@pytest.mark.parametrize("text", ["no", "No thanks", "cancel", "never mind", "nope"])
def test_clear_no(text):
    assert parsing.is_no(text) and not parsing.is_yes(text)


@pytest.mark.parametrize("text", ["yes, but not that card", "maybe", "what about the other one?", ""])
def test_anything_else_is_neither_yes_nor_no(text):
    assert not parsing.is_yes(text) and not parsing.is_no(text)


@pytest.mark.parametrize(
    "text, count, expected",
    [
        ("2", 3, 2),
        ("number 3", 3, 3),
        ("#1", 3, 1),
        ("the second one", 3, 2),
        ("last one", 4, 4),
        ("5", 3, None),
        ("what about fees?", 3, None),
    ],
)
def test_parse_choice(text, count, expected):
    assert parsing.parse_choice(text, count) == expected


def test_parse_card_choice_by_number_or_last_four():
    options = [{"card_last4": "3344"}, {"card_last4": "7788"}]
    assert parsing.parse_card_choice("7788", options) == 2
    assert parsing.parse_card_choice("the first one", options) == 1
    assert parsing.parse_card_choice("9999", options) is None


# ------------------------------------------------------------------ reading requests


def test_amounts():
    assert parsing.parse_amounts_cents("I was charged $45.20 and 12 times") == {4520, 1200}
    assert parsing.parse_amounts_cents("charged $1,234.50") == {123450}
    assert parsing.has_currency_amount("charged $45") is True
    assert parsing.has_currency_amount("charged 45") is False


def test_days_limit_category_and_account_hint():
    assert parsing.parse_days("show the last 30 days") == 30
    assert parsing.parse_days("this week") == 7
    assert parsing.parse_days("show my transactions") is None
    assert parsing.parse_limit("show me the last 3 transactions") == 3
    assert parsing.parse_limit("last 50 purchases") == 10  # capped
    assert parsing.parse_limit("show my transactions") == 5
    assert parsing.parse_category("how much did I spend on groceries") == "groceries"
    assert parsing.parse_category("any ATM withdrawals?") == "atm_withdrawal"
    assert parsing.parse_category("show my transactions") is None
    assert parsing.parse_account_hint("my savings balance") == "savings"
    assert parsing.parse_account_hint("my checking account") == "checking"
    assert parsing.parse_account_hint("check my balance") is None  # "check" is a verb here


def test_case_numbers_and_name_normalising():
    assert parsing.parse_case_number("status of case D-000012") == 12
    assert parsing.parse_case_number("my dispute") is None
    assert parsing.norm_text("Shop Haven!") == "shophaven"
    assert parsing.parse_card_last4("my card ending 3344") == "3344"
    assert parsing.parse_card_last4("my card") is None


def test_money_formatting():
    assert money(123456, "USD") == "1,234.56 USD"
    assert money(-4520, "MXN") == "-45.20 MXN"


# ------------------------------------------------------------------ identity details


def test_all_details_in_one_message():
    found = verification.parse_details("customer ID 12, born 1988-03-25, SSN last four 4421")
    assert found == {"customer_id": 12, "date_of_birth": "1988-03-25", "last4_ssn": "4421"}


def test_unlabelled_numbers_are_read_when_unambiguous():
    found = verification.parse_details("12 1988-03-25 4421")
    assert found == {"customer_id": 12, "date_of_birth": "1988-03-25", "last4_ssn": "4421"}


def test_details_can_arrive_over_several_messages():
    draft = verification.parse_details("my id is 7")
    assert draft == {"customer_id": 7}
    draft = verification.parse_details("1988-03-25", draft)
    assert draft == {"customer_id": 7, "date_of_birth": "1988-03-25"}
    draft = verification.parse_details("4421", draft)
    assert draft == {"customer_id": 7, "date_of_birth": "1988-03-25", "last4_ssn": "4421"}
    assert verification.missing_fields(draft) == []


def test_impossible_date_is_ignored():
    assert verification.parse_details("born 1988-13-45") == {}


def test_missing_fields_are_named_in_order():
    assert verification.missing_fields({"customer_id": 1}) == [
        "date of birth (YYYY-MM-DD)",
        "last 4 digits of your SSN",
    ]


def test_closing_phrases():
    for text in ("thanks!", "Thank you", "that's all", "We're done", "bye", "goodbye"):
        assert parsing.is_closing(text), text
    for text in ("hello", "what is the wire fee?", "I need help"):
        assert not parsing.is_closing(text), text


def test_a_cut_off_answer_is_trimmed_to_its_last_full_sentence():
    assert llm._trim_to_sentence("First sentence. Second sentence. Third is cut off mid") == "First sentence. Second sentence."
    assert llm._trim_to_sentence("1. Do this thing now.\n2. Then") == "1. Do this thing now."
    assert llm._trim_to_sentence("No punctuation here at all") == "No punctuation here at all"