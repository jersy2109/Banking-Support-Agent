"""
A stand-in for the bank API, with one customer (id 7, born 1988-03-25, SSN ending 4421).
Used by the tests and by the end-to-end evaluation, so neither touches the real database.
Every call is recorded in `calls`, as a tuple starting with the method name.
"""

from .bank_client import BankAPIError


class FakeBank:
    """Stands in for the bank API, with one customer (id 7, born 1988-03-25, SSN ending 4421)."""

    def __init__(self):
        self.calls = []
        self.failures = 0
        self.lock_after = 3  # wrong answers before the bank itself locks the customer
        self.expired = False
        self.account_rows = [
            {"account_id": 1, "account_type": "essential_checking", "account_number_masked": "****1822", "currency": "MXN", "status": "active"},
            {"account_id": 2, "account_type": "high_yield_savings", "account_number_masked": "****3465", "currency": "MXN", "status": "active"},
        ]
        self.balances = {1: 123456, 2: 500000}
        self.txns = {
            1: [
                {"transaction_id": 11, "occurred_at": "2026-10-20T10:00:00", "amount_cents": -4520, "currency": "MXN",
                 "merchant_name": "ShopHaven", "category": "online_shopping", "description": "Online Shopping - ShopHaven", "status": "posted"},
                {"transaction_id": 12, "occurred_at": "2026-10-19T09:00:00", "amount_cents": -1599, "currency": "MXN",
                 "merchant_name": "StreamBox", "category": "subscription", "description": "Subscription - StreamBox", "status": "posted"},
                {"transaction_id": 13, "occurred_at": "2026-10-18T08:00:00", "amount_cents": 50000, "currency": "MXN",
                 "merchant_name": None, "category": "deposit", "description": "Deposit", "status": "posted"},
            ],
            2: [],
        }
        self.card_rows = {
            1: [{"card_id": 101, "card_last4": "3344", "card_type": "debit", "status": "active", "expires_at": "2028-01-01"}],
            2: [{"card_id": 102, "card_last4": "7788", "card_type": "debit", "status": "active", "expires_at": "2028-01-01"}],
        }

    def verify(self, customer_id, date_of_birth, last4_ssn):
        self.calls.append(("verify", customer_id))
        if (customer_id, date_of_birth, last4_ssn) == (7, "1988-03-25", "4421"):
            return {"verified": True, "customer_id": 7, "verification_token": "tok", "expires_in_seconds": 900}
        self.failures += 1
        if self.failures >= self.lock_after:
            raise BankAPIError(423, "verification_locked", "locked", {"escalate": True})
        raise BankAPIError(401, "verification_failed", "no", {"attempts_remaining": self.lock_after - self.failures})

    def accounts(self, token):
        self.calls.append(("accounts",))
        if self.expired:
            raise BankAPIError(401, "verification_expired", "expired")
        return self.account_rows

    def balance(self, token, account_id):
        self.calls.append(("balance", account_id))
        return {"account_id": account_id, "balance_cents": self.balances[account_id], "currency": "MXN"}

    def transactions(self, token, account_id, limit=5, days=None, category=None):
        self.calls.append(("transactions", account_id))
        rows = self.txns[account_id]
        if category:
            rows = [r for r in rows if r["category"] == category]
        return rows[:limit]

    def cards(self, token, account_id):
        self.calls.append(("cards", account_id))
        return self.card_rows[account_id]

    def freeze_card(self, token, card_id):
        self.calls.append(("freeze", card_id))
        return {"card_id": card_id, "status": "frozen", "changed": True, "message": "ok"}

    def open_dispute(self, token, transaction_id, reason):
        self.calls.append(("dispute", transaction_id, reason))
        return {
            "dispute_id": 5, "case_number": "D-000005", "transaction_id": transaction_id, "status": "open",
            "status_description": "The case has been opened and has not been reviewed yet.", "reason": reason,
            "amount_cents": -4520, "currency": "MXN", "merchant_name": "ShopHaven",
        }

    def disputes(self, token):
        self.calls.append(("disputes",))
        return [{
            "dispute_id": 5, "case_number": "D-000005", "status": "under_review",
            "status_description": "A specialist is investigating the transaction.",
            "amount_cents": -4520, "currency": "MXN", "merchant_name": "ShopHaven",
        }]