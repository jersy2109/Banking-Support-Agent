"""Reading identity details out of what the customer typed. Deterministic on purpose: no model sees these."""

import re
from datetime import date

_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_LAST4 = re.compile(r"(?:last\s*(?:4|four)|ssn|social)[^\d]{0,30}(\d{4})(?!\d)", re.IGNORECASE)
_CUSTOMER = re.compile(
    r"(?:\bcustomer|\bclient|\bid\b|#)\s*(?:id|number|no\.?)?\s*(?:is\s*|:|=|#)?\s*(\d{1,9})(?!\d)",
    re.IGNORECASE,
)

FIELD_LABELS = {
    "customer_id": "customer ID",
    "date_of_birth": "date of birth (YYYY-MM-DD)",
    "last4_ssn": "last 4 digits of your SSN",
}


def _cut(text, match):
    return text[: match.start()] + " " + text[match.end():]


def parse_details(text: str, draft=None) -> dict:
    """Merge any identity details found in `text` into `draft` and return the result."""
    found = dict(draft or {})
    remaining = text

    match = _DATE.search(remaining)
    if match:
        try:
            found["date_of_birth"] = date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            pass  # not a real date, ignore it
        remaining = _cut(remaining, match)

    match = _LAST4.search(remaining)
    if match:
        found["last4_ssn"] = match.group(1)
        remaining = _cut(remaining, match)

    match = _CUSTOMER.search(remaining)
    if match:
        found["customer_id"] = int(match.group(1))
        remaining = _cut(remaining, match)

    # Bare numbers with no labels: use them only when there is no ambiguity.
    numbers = re.findall(r"(?<!\d)\d+(?!\d)", remaining)
    if "customer_id" not in found and "last4_ssn" not in found:
        four = [n for n in numbers if len(n) == 4]
        other = [n for n in numbers if len(n) != 4 and len(n) <= 9]
        if len(numbers) == 2 and len(four) == 1 and len(other) == 1:
            found["last4_ssn"] = four[0]
            found["customer_id"] = int(other[0])
    elif "customer_id" not in found:
        if len(numbers) == 1 and len(numbers[0]) <= 9:
            found["customer_id"] = int(numbers[0])
    elif "last4_ssn" not in found:
        if len(numbers) == 1 and len(numbers[0]) == 4:
            found["last4_ssn"] = numbers[0]
    return found


def missing_fields(draft: dict) -> list:
    """Human-readable names of the details still needed, in the order they are asked for."""
    return [label for key, label in FIELD_LABELS.items() if key not in draft]
