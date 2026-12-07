"""
Hard rules that run before the language model sees a message.

They implement the mandatory escalation triggers and security rules from the fraud policy. They are
deliberately narrow: they fire when a customer describes something that happened to *them*, not on a
general question about fraud ("What is your fraud policy?" must still be answered from the documents).
Looser phrasings are caught by the model's `fraud_report` intent.
"""

import re
from typing import Optional


def _rx(*patterns):
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


# Checked in this order; the first match decides the reason code.
_RULES = [
    (
        "scam_in_progress",
        _rx(
            r"\b(?:caller|someone|person|scammer)\s+(?:is\s+|are\s+|was\s+|keeps\s+)?(?:telling|asking|told|asked|instructing|instructed|pressuring|pressured|forcing)\s+me\s+to\s+(?:move|transfer|send|wire|withdraw)\b",
            r"\b(?:told|asked|telling|asking|instructed)\s+me\s+to\s+(?:move|transfer|send|wire)\b[^.?!]{0,80}\b(?:safe|secure|protected)\s+account\b",
        ),
    ),
    (
        "credentials_shared",
        _rx(
            r"\b(?:gave|shared|told|sent|texted|emailed|typed|entered|revealed|read\s+out)\b[^.?!]{0,40}\b(?:password|pin|otp|one[- ]time\s+(?:code|password)|verification\s+code|cvv|card\s+number|credentials|login\s+details)\b",
        ),
    ),
    (
        "fraud_suspected",
        _rx(
            r"\bsomeone\s+(?:else\s+)?(?:used|has\s+used|is\s+using|got\s+into|stole|took|accessed|logged\s+in\s+to|made)\b[^.?!]{0,40}\b(?:my|our)\b",
            r"\bwithout\s+my\s+(?:permission|knowledge|consent|authori[sz]ation)\b",
            r"\b(?:i|we)\s+(?:did\s*n['’]?t|did\s+not|never)\s+(?:make|made|authori[sz]e|approve|order|place)\b",
            r"\b(?:i|we)\s+(?:do\s*n['’]?t|do\s+not)\s+recogni[sz]e\b",
            r"\bmy\s+(?:bank\s+)?(?:account|card|identity|online\s+banking|phone)\s+(?:was|has\s+been|is|got|were)\s+(?:compromised|hacked|taken\s+over|cloned)\b",
            r"\bi\s*(?:am|was|['’]m)\s+(?:a\s+victim|being\s+scammed|scammed|defrauded|hacked)\b",
            r"\bi\s+(?:think|believe|suspect)\b[^.?!]{0,30}\b(?:fraud|scam|hack|victim)\w*",
            r"\b(?:unauthori[sz]ed|fraudulent)\s+(?:charges?|transactions?|purchases?|withdrawals?|activity)\s+(?:on|in|from)\s+my\b",
        ),
    ),
    (
        "legal_complaint",
        _rx(r"\b(?:lawyer|attorney|sue|suing|lawsuit|legal\s+action|regulator|ombudsman|cfpb|condusef|formal\s+complaint)\b"),
    ),
    (
        "upset_customer",
        _rx(
            r"\b(?:furious|outraged|livid|enraged|fed\s+up|unacceptable|ridiculous|disgusting)\b",
            r"\b(?:worst|terrible|awful)\s+(?:bank|service)\b",
        ),
    ),
    (
        "human_request",
        _rx(
            r"\b(?:human|real\s+person|live\s+(?:agent|person)|representative|supervisor|manager|operator)\b",
            r"\b(?:talk|speak|chat)\s+(?:to|with)\s+(?:a|an|the|someone|somebody)?\s*(?:person|agent|someone|somebody|human)\b",
        ),
    ),
]


def check_guards(text: str) -> Optional[str]:
    """Returns an escalation reason code if the message must go to a human, else None."""
    for reason, pattern in _RULES:
        if pattern.search(text):
            return reason
    return None


# --- sensitive data the customer must not type into a chat ---

_CARD_NUMBER_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PIN_OR_CVV = re.compile(r"\b(?:pin|cvv2?|cvc|security\s+code)\b[^\d\n]{0,12}\d{3,6}(?!\d)", re.IGNORECASE)
_PASSWORD = re.compile(r"\bpassword\s*(?:is|:|=)\s*\S+", re.IGNORECASE)


def _luhn_ok(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def contains_sensitive_data(text: str) -> bool:
    """A full card number (valid under the Luhn check), a PIN/CVV with digits, or a stated password."""
    for match in _CARD_NUMBER_CANDIDATE.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and (_luhn_ok(digits) or len(digits) in (15, 16)):  # a typo'd card number still counts
            return True
    return bool(_PIN_OR_CVV.search(text) or _PASSWORD.search(text))