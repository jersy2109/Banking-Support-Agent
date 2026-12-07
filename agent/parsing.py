"""Small deterministic parsers for what customers type. No language model involved."""

import re

_YES = re.compile(
    r"\W*(?:yes|y|yeah|yep|yup|sure|ok|okay|confirm|confirmed|proceed|go\s+ahead|do\s+it|please\s+do|yes\s+please|yes\s+confirm|si|sí)\W*",
    re.IGNORECASE,
)
_NO = re.compile(
    r"\W*(?:no|n|nope|cancel|stop|never\s*mind|don'?t|do\s+not|no\s+thanks|no\s+thank\s+you|abort|not\s+now)\W*",
    re.IGNORECASE,
)


def is_yes(text: str) -> bool:
    """True only when the whole message is a clear yes, so "yes, but not that card" does not count."""
    return bool(_YES.fullmatch(text.strip()))


def is_no(text: str) -> bool:
    return bool(_NO.fullmatch(text.strip()))


# --- choosing from a numbered list ---

_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}


def _in_range(number, count):
    return number if 1 <= number <= count else None


def parse_choice(text: str, count: int):
    """Returns the 1-based choice the customer made from a list of `count` options, or None."""
    lower = text.lower().strip()
    match = re.fullmatch(r"\W*(?:(?:number|option|no\.?|#)\s*)?(\d{1,2})\W*", lower)
    if match:
        return _in_range(int(match.group(1)), count)
    match = re.search(r"(?:\bnumber|\boption|#)\s*(\d{1,2})\b", lower)
    if match:
        return _in_range(int(match.group(1)), count)
    for word, number in _ORDINALS.items():
        if re.search(rf"\b{word}\b", lower):
            return _in_range(number, count)
    if re.search(r"\blast\b", lower):
        return count
    return None


def parse_card_last4(text: str):
    """A single 4-digit number in the message, taken as a card's last four digits."""
    numbers = re.findall(r"(?<!\d)\d{4}(?!\d)", text)
    return numbers[0] if len(numbers) == 1 else None


def parse_card_choice(text: str, options: list):
    """Pick a card by its list number or its last four digits. Returns a 1-based index or None."""
    last4 = parse_card_last4(text)
    if last4:
        for index, option in enumerate(options, start=1):
            if option["card_last4"] == last4:
                return index
    return parse_choice(text, len(options))


# --- reading transaction and dispute requests ---

_CATEGORY_WORDS = {
    "groceries": ("grocer", "supermarket"),
    "dining": ("dining", "restaurant", "coffee", "takeout"),
    "atm_withdrawal": ("atm", "cash withdrawal"),
    "deposit": ("deposit", "paycheck", "salary"),
    "subscription": ("subscription",),
    "utilities": ("utilit", "electric", "water bill"),
    "online_shopping": ("online shopping", "online purchase", "online order"),
    "transfer": ("transfer",),
}


def parse_category(text: str):
    lower = text.lower()
    for category, words in _CATEGORY_WORDS.items():
        if any(word in lower for word in words):
            return category
    return None


def parse_days(text: str):
    lower = text.lower()
    match = re.search(r"\b(?:last|past|previous)\s+(\d{1,3})\s+days?\b", lower)
    if match:
        return int(match.group(1))
    if re.search(r"\b(?:this|last|past)\s+week\b", lower):
        return 7
    if re.search(r"\b(?:this|last|past)\s+month\b", lower):
        return 30
    if re.search(r"\btoday\b", lower):
        return 1
    return None


def parse_limit(text: str, default=5):
    match = re.search(
        r"\b(?:last|latest|recent|past|show(?:\s+me)?)\s+(\d{1,2})\s+(?:transactions?|purchases?|payments?|charges?|items?|movements?)\b",
        text.lower(),
    )
    if match:
        return max(1, min(int(match.group(1)), 10))
    return default


def parse_account_hint(text: str):
    """'checking' or 'savings' if the customer named an account type."""
    lower = text.lower()
    if re.search(r"\bsavings?\b", lower):
        return "savings"
    if re.search(r"\bchecking\b", lower):
        return "checking"
    return None


def parse_case_number(text: str):
    """The number in a dispute case reference such as D-000012, or None."""
    match = re.search(r"\bD-?(\d{1,6})\b", text, re.IGNORECASE)
    return int(match.group(1)) if match else None


def parse_amounts_cents(text: str) -> set:
    """Every number in the text read as an amount, in cents (so 45.20 -> 4520)."""
    amounts = set()
    for match in re.finditer(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?(?![\w])", text):
        whole = int(match.group(1).replace(",", ""))
        fraction = int(match.group(2).ljust(2, "0")) if match.group(2) else 0
        amounts.add(whole * 100 + fraction)
    return amounts


def has_currency_amount(text: str) -> bool:
    """The customer wrote an amount with a currency symbol, e.g. $45.20."""
    return bool(re.search(r"[$€£]\s?\d", text))


def norm_text(text: str) -> str:
    """Lowercase letters and digits only, so 'Shop Haven' and 'shophaven' compare equal."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


_CLOSING = re.compile(
    r"\b(?:thanks|thank\s+you|thx|bye|goodbye|see\s+you|that['’]?s\s+all|that\s+is\s+all|we['’]?re\s+done|i['’]?m\s+done|all\s+set)\b",
    re.IGNORECASE,
)


def is_closing(text: str) -> bool:
    """Thanks, goodbye, 'that's all': the customer is wrapping up."""
    return bool(_CLOSING.search(text))