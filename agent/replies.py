"""
Fixed wording. Anything involving account data, escalation or security is written here, by code,
so the language model never improvises it.
"""

from .verification import FIELD_LABELS

CAPABILITIES = (
    "I can answer questions about JBank's accounts, fees, cards, disputes, fraud protection and interest rates. "
    "After verifying your identity, I can also check your balance and recent transactions, freeze a card, "
    "and open or check a dispute."
)
GREETING = "Hello! I'm JBank's virtual assistant. " + CAPABILITIES
OUT_OF_SCOPE = "I'm sorry, I can only help with JBank banking questions. " + CAPABILITIES
UNCLEAR = "I'm not sure what you need yet. Could you tell me a little more? " + CAPABILITIES

NOT_FOUND = (
    "I couldn't find that in our policy documents, and I don't want to guess. "
    "I can connect you with a human representative if you'd like; just ask."
)
SYSTEM_ERROR = "Sorry, something went wrong on my side. Please try again, or ask me to connect you with a human representative."
SERVICE_UNAVAILABLE = (
    "I can't reach our banking systems right now. Please try again in a few minutes, "
    "or ask me to connect you with a human representative."
)
BUSY = "I'm handling a lot of requests right now. Please try again in a few seconds."

VERIFIED = "Thanks, you're verified."
REVERIFY = "For your security, your verification has expired."
CANCELLED = "Okay, I've cancelled that. Nothing was changed."
PENDING_CANCELLED = "(I've cancelled the previous request.)"
VERIFICATION_PAUSED = "(I've paused identity verification.)"

SENSITIVE_WARNING = (
    "For your security, please don't share full card numbers, PINs, CVV codes or passwords in this chat. "
    "I never need them, and I can't use them. I've removed that message from this conversation. "
    "How else can I help?"
)

ASK_VERIFICATION = (
    "To access your account information I first need to verify your identity. Please send:\n"
    "- your customer ID\n"
    "- your date of birth (YYYY-MM-DD)\n"
    "- the last 4 digits of your SSN\n\n"
    "For example: customer ID 12, born 1988-03-25, SSN last four 4421"
)


def ask_missing(missing: list) -> str:
    return "Thanks. I still need your " + _join(missing) + "."


def verification_reprompt() -> str:
    return (
        "I didn't catch any identity details. Please send your customer ID, date of birth (YYYY-MM-DD) "
        "and the last 4 digits of your SSN.\n\nFor example: customer ID 12, born 1988-03-25, SSN last four 4421"
    )


def verification_failed(attempts_remaining) -> str:
    left = ""
    if isinstance(attempts_remaining, int):
        left = f" You have {attempts_remaining} attempt{'s' if attempts_remaining != 1 else ''} left."
    return (
        "I couldn't verify your identity with those details." + left +
        " Please check your customer ID, date of birth (YYYY-MM-DD) and the last 4 digits of your SSN, and send them again."
    )


def _join(items: list) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


ESCALATION = {
    "human_request": (
        "Of course. I'm connecting you with a member of our team, who will be able to see this conversation. "
        "Thank you for your patience."
    ),
    "fraud_suspected": (
        "This sounds like possible fraud, so I'm handing you to a fraud specialist right away; you should hear "
        "from them within 1 business day. In the meantime, please don't share your PIN, passwords or card number "
        "with anyone. If you'd like me to freeze your card now to stop any further use, say so and I'll verify "
        "your identity first."
    ),
    "credentials_shared": (
        "Thank you for telling me. Because security details may have been shared, I'm escalating this to a fraud "
        "specialist immediately; expect contact within 1 business day. Please don't share any more details with "
        "anyone, even if they say they are from the bank. If you'd like, I can freeze your card right now after "
        "verifying your identity."
    ),
    "scam_in_progress": (
        "Please stop and don't move any money. This sounds like a scam in progress: the bank will never ask you "
        "to move your money to a \"safe account\". I'm escalating this to a fraud specialist right now. Don't share "
        "any codes or passwords, and hang up on anyone pressuring you."
    ),
    "verification_locked": (
        "For your security, too many identity checks have failed, so verification is locked for a while. "
        "I'm handing you to a human representative who can help you another way."
    ),
    "large_dispute": (
        "Disputes of this size need review by a specialist, so I'm handing this to a human representative "
        "with the details you've given me."
    ),
    "legal_complaint": (
        "I'm sorry for the trouble. Because this involves a complaint, I'm connecting you with a human "
        "representative who can handle it properly."
    ),
    "upset_customer": "I'm sorry for the frustration. I'm connecting you with a human representative who can take a closer look.",
}


def escalation_message(reason: str) -> str:
    return ESCALATION.get(reason, ESCALATION["human_request"])


# Friendly wording for errors from the bank API, keyed by the API's error code.
API_ERRORS = {
    "account_not_found": "I couldn't find that account.",
    "card_not_found": "I couldn't find that card.",
    "card_not_freezable": "That card has already been replaced or has expired, so it can't be frozen.",
    "transaction_not_found": "I couldn't find that transaction.",
    "not_disputable": "Only charges and withdrawals can be disputed, not deposits.",
    "already_disputed": "That transaction already has a dispute case. I can check its status for you.",
    "outside_dispute_window": (
        "That charge is older than the 60-day dispute window, so I can't open a dispute for it. "
        "I can connect you with a human representative if you'd like."
    ),
    "dispute_not_found": "I couldn't find that dispute case.",
}

# keep the field labels importable from one place for the UI later
VERIFY_FIELD_LABELS = FIELD_LABELS

CLOSING = "You're welcome! If you need anything else, just ask. Have a great day."
UNSUPPORTED = "I can't do that myself. I can connect you with a human representative who can help; just ask."
NO_PROBLEM = "No problem! If you need anything else, just ask."
STILL_LOCKED = (
    "For your security, identity verification is locked for this conversation, and a human representative "
    "has been notified. I can still answer general questions about JBank's policies."
)