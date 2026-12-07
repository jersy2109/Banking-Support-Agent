"""
Account actions for a verified customer.

Every number, date and case reference shown to the customer is formatted here, by code, from what the
bank API returned. The language model never writes or rephrases account data.

Each function returns an Outcome: the reply, plus what should happen next (wait for a choice, wait for a
yes/no, hand to a human, or ask the customer to verify again).
"""

from dataclasses import dataclass, field
from typing import Optional

from . import config, parsing, replies
from .bank_client import BankAPIError, BankAPIUnavailable


@dataclass
class Outcome:
    response: str = ""
    pending: Optional[dict] = None  # the step waiting for the customer's next message; None means nothing is pending
    escalate: Optional[str] = None  # reason code if a human must take over
    reverify: bool = False  # the customer's verification is no longer valid
    trace: list = field(default_factory=list)


# ---------------------------------------------------------------- formatting


def money(cents: int, currency: str) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) / 100:,.2f} {currency}"


def _pretty(text: str) -> str:
    return text.replace("_", " ").title()


def _account_label(account: dict) -> str:
    return f"{_pretty(account['account_type'])} {account['account_number_masked']}"


def _day(timestamp) -> str:
    return str(timestamp)[:10]


def _txn_name(txn: dict) -> str:
    return txn.get("merchant_name") or txn.get("description") or "Transaction"


# ---------------------------------------------------------------- errors


def error_outcome(exc: Exception) -> Outcome:
    """Turn an API failure into a customer-friendly Outcome."""
    if isinstance(exc, BankAPIUnavailable):
        return Outcome(response=replies.SERVICE_UNAVAILABLE, trace=["api: unavailable"])
    trace = [f"api: error {exc.status_code} {exc.code}"]
    if exc.code in ("verification_expired", "verification_invalid", "verification_required"):
        return Outcome(reverify=True, trace=trace)
    if exc.code == "rate_limited":
        return Outcome(response=replies.BUSY, trace=trace)
    return Outcome(response=replies.API_ERRORS.get(exc.code, replies.SYSTEM_ERROR), trace=trace)


def run_task(bank, token: str, intent: str, message: str) -> Outcome:
    """Run one account request for a verified customer."""
    try:
        if intent == "check_balance":
            return check_balance(bank, token, message)
        if intent == "recent_transactions":
            return recent_transactions(bank, token, message)
        if intent == "freeze_card":
            return start_freeze(bank, token, message)
        if intent == "open_dispute":
            return start_dispute(bank, token, message)
        if intent == "dispute_status":
            return dispute_status(bank, token, message)
    except (BankAPIError, BankAPIUnavailable) as exc:
        return error_outcome(exc)
    return Outcome(response=replies.UNCLEAR)


# ---------------------------------------------------------------- balance and transactions


def _filter_accounts(accounts: list, message: str) -> list:
    hint = parsing.parse_account_hint(message)
    if not hint:
        return accounts
    return [a for a in accounts if hint in a["account_type"]] or accounts


def check_balance(bank, token, message) -> Outcome:
    accounts = bank.accounts(token)
    if not accounts:
        return Outcome(response="I couldn't find any accounts for you.")
    accounts = _filter_accounts(accounts, message)
    lines = []
    for account in accounts:
        balance = bank.balance(token, account["account_id"])
        lines.append(f"- {_account_label(account)}: {money(balance['balance_cents'], balance['currency'])}")
    return Outcome(
        response="Here's your current balance:\n" + "\n".join(lines),
        trace=[f"api: balance for {len(accounts)} account(s)"],
    )


def recent_transactions(bank, token, message) -> Outcome:
    accounts = bank.accounts(token)
    if not accounts:
        return Outcome(response="I couldn't find any accounts for you.")
    accounts = _filter_accounts(accounts, message)
    days = parsing.parse_days(message)
    category = parsing.parse_category(message)
    limit = parsing.parse_limit(message)

    sections = []
    for account in accounts:
        rows = bank.transactions(token, account["account_id"], limit=limit, days=days, category=category)
        header = _account_label(account)
        if not rows:
            sections.append(f"{header}: no matching transactions.")
            continue
        lines = []
        for txn in rows:
            note = "" if txn["status"] == "posted" else f" ({txn['status']})"
            lines.append(f"- {_day(txn['occurred_at'])}  {_txn_name(txn)}  {money(txn['amount_cents'], txn['currency'])}{note}")
        sections.append(f"{header}:\n" + "\n".join(lines))
    return Outcome(
        response="Here's your recent activity:\n\n" + "\n\n".join(sections),
        trace=[f"api: transactions for {len(accounts)} account(s)"],
    )


# ---------------------------------------------------------------- freezing a card


def _all_cards(bank, token) -> list:
    cards = []
    for account in bank.accounts(token):
        for card in bank.cards(token, account["account_id"]):
            cards.append(
                {
                    "card_id": card["card_id"],
                    "card_last4": card["card_last4"],
                    "status": card["status"],
                    "label": _account_label(account),
                }
            )
    return cards


def _card_lines(cards: list) -> str:
    lines = []
    for number, card in enumerate(cards, start=1):
        note = "" if card["status"] == "active" else f" ({card['status']})"
        lines.append(f"{number}. {card['label']} - debit card ending {card['card_last4']}{note}")
    return "\n".join(lines)


def start_freeze(bank, token, message) -> Outcome:
    cards = _all_cards(bank, token)
    if not cards:
        return Outcome(response="I couldn't find any cards on your accounts.")

    last4 = parsing.parse_card_last4(message)
    if last4:
        matching = [c for c in cards if c["card_last4"] == last4]
        if not matching:
            return Outcome(response=f"I couldn't find a card ending in {last4}. Your cards:\n{_card_lines(cards)}")
        cards = matching

    if len(cards) == 1:
        return confirm_freeze(cards[0])
    return Outcome(
        response="Which card would you like to freeze? Reply with its number or its last 4 digits:\n" + _card_lines(cards),
        pending={"type": "select_card", "options": cards},
        trace=["freeze: asking which card"],
    )


def confirm_freeze(card: dict) -> Outcome:
    if card["status"] == "frozen":
        return Outcome(response=f"The card ending {card['card_last4']} is already frozen.")
    if card["status"] in ("replaced", "expired"):
        return Outcome(response=f"The card ending {card['card_last4']} is {card['status']}, so it can't be frozen.")
    return Outcome(
        response=(
            f"I'll freeze the card ending {card['card_last4']} ({card['label']}). This blocks new transactions "
            "right away, and I can't undo it: to use a card again you'd need a replacement.\n\n"
            "Reply YES to confirm or NO to cancel."
        ),
        pending={"type": "confirm_freeze", "card": card},
        trace=["freeze: waiting for confirmation"],
    )


def execute_freeze(bank, token, card: dict) -> Outcome:
    try:
        result = bank.freeze_card(token, card["card_id"])
    except (BankAPIError, BankAPIUnavailable) as exc:
        return error_outcome(exc)
    if result["changed"]:
        text = (
            f"Done. The card ending {card['card_last4']} is now frozen, so no new transactions can be made with it. "
            "If you need a replacement card, just ask me how that works."
        )
    else:
        text = f"The card ending {card['card_last4']} was already frozen, so nothing changed."
    return Outcome(response=text, trace=["api: card frozen" if result["changed"] else "api: card already frozen"])


# ---------------------------------------------------------------- disputes


def _recent_debits(bank, token) -> list:
    """Posted charges and withdrawals inside the dispute window, newest first."""
    txns = []
    for account in bank.accounts(token):
        rows = bank.transactions(token, account["account_id"], limit=50, days=config.DISPUTE_WINDOW_DAYS)
        for txn in rows:
            if txn["amount_cents"] < 0 and txn["status"] == "posted":
                txns.append(
                    {
                        "transaction_id": txn["transaction_id"],
                        "occurred_at": txn["occurred_at"],
                        "name": _txn_name(txn),
                        "amount_cents": txn["amount_cents"],
                        "currency": txn["currency"],
                        "account_label": _account_label(account),
                    }
                )
    txns.sort(key=lambda t: (t["occurred_at"], t["transaction_id"]), reverse=True)
    return txns


def _match_transactions(txns: list, message: str):
    """The charges the message points at. [] means it points at something we can't find; None means it names nothing."""
    normalized = parsing.norm_text(message)
    by_name = [t for t in txns if parsing.norm_text(t["name"]) and parsing.norm_text(t["name"]) in normalized]
    amounts = parsing.parse_amounts_cents(message)
    by_amount = [t for t in txns if abs(t["amount_cents"]) in amounts]

    if by_name and by_amount:
        both = [t for t in by_name if t in by_amount]
        return both or by_name
    if by_name or by_amount:
        return by_name or by_amount
    if parsing.has_currency_amount(message):
        return []
    return None


def _reason_from(message: str) -> str:
    text = " ".join(message.split())
    return text[:255] if len(text) >= 5 else "Customer reported a problem with this charge"


def _txn_line(txn: dict) -> str:
    return f"{_day(txn['occurred_at'])} - {txn['name']} - {money(txn['amount_cents'], txn['currency'])}"


def start_dispute(bank, token, message) -> Outcome:
    txns = _recent_debits(bank, token)
    if not txns:
        return Outcome(response=f"I don't see any charges from the last {config.DISPUTE_WINDOW_DAYS} days that can be disputed.")

    matches = _match_transactions(txns, message)
    reason = _reason_from(message)
    if matches and len(matches) == 1:
        return confirm_dispute(matches[0], reason)

    prefix = "I couldn't find a charge matching that. " if matches == [] else ""
    options = (matches or txns)[: config.MAX_LIST_ITEMS]
    lines = "\n".join(f"{number}. {_txn_line(txn)}" for number, txn in enumerate(options, start=1))
    return Outcome(
        response=prefix + "Which charge would you like to dispute? Reply with its number:\n" + lines,
        pending={"type": "select_transaction", "options": options, "reason": reason},
        trace=["dispute: asking which charge"],
    )


def confirm_dispute(txn: dict, reason: str) -> Outcome:
    return Outcome(
        response=(
            f"I found this charge:\n{_txn_line(txn)}\n\n"
            f"I'll open a dispute for it with this reason: \"{reason}\". "
            "A specialist reviews the case and decides the outcome, not me.\n\n"
            "Reply YES to confirm or NO to cancel."
        ),
        pending={"type": "confirm_dispute", "transaction": txn, "reason": reason},
        trace=["dispute: waiting for confirmation"],
    )


def execute_dispute(bank, token, txn: dict, reason: str) -> Outcome:
    # The fraud policy requires a human for disputes over 5,000 (USD).
    if txn["currency"] == "USD" and abs(txn["amount_cents"]) > config.DISPUTE_ESCALATION_CENTS:
        return Outcome(escalate="large_dispute", trace=["dispute: amount above the human-review limit"])
    try:
        dispute = bank.open_dispute(token, txn["transaction_id"], reason)
    except (BankAPIError, BankAPIUnavailable) as exc:
        return error_outcome(exc)
    return Outcome(
        response=(
            f"Your dispute is open. Case number: {dispute['case_number']}\n"
            f"Charge: {_txn_line(txn)}\n"
            f"Status: {dispute['status_description']}\n\n"
            f"A specialist will review it and decide the outcome. Ask me for the status of {dispute['case_number']} any time."
        ),
        trace=[f"api: dispute opened ({dispute['case_number']})"],
    )


def dispute_status(bank, token, message) -> Outcome:
    cases = bank.disputes(token)
    number = parsing.parse_case_number(message)
    if number is not None:
        cases = [c for c in cases if c["dispute_id"] == number]
        if not cases:
            return Outcome(response=f"I couldn't find case D-{number:06d} on your account.")
    if not cases:
        return Outcome(response="You don't have any dispute cases.")
    lines = []
    for case in cases:
        name = case.get("merchant_name") or "charge"
        lines.append(f"- {case['case_number']}: {name}, {money(case['amount_cents'], case['currency'])}. {case['status_description']}")
    return Outcome(
        response="Here are your dispute cases:\n" + "\n".join(lines),
        trace=[f"api: {len(cases)} dispute case(s)"],
    )
