"""Client for the mock bank API. The agent's only way to touch customer data."""

import httpx

from . import config, timing


class BankAPIError(Exception):
    """The API answered with an error. `code` is the machine-readable error code."""

    def __init__(self, status_code, code, message, detail=None):
        super().__init__(f"{status_code} {code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.detail = detail or {}


class BankAPIUnavailable(Exception):
    """The API could not be reached at all."""


class BankClient:
    def __init__(self, base_url=None, api_key=None, timeout=10.0):
        self._http = httpx.Client(
            base_url=base_url or config.BANK_API_URL,
            headers={"X-API-Key": api_key or config.BANK_API_KEY},
            timeout=timeout,
        )

    def _request(self, method, path, token=None, **kwargs):
        headers = {"X-Verification-Token": token} if token else None
        with timing.timed(f"api {method} {path}") as entry:
            try:
                response = self._http.request(method, path, headers=headers, **kwargs)
            except httpx.HTTPError as exc:
                entry["status"] = "unreachable"
                raise BankAPIUnavailable(str(exc)) from exc
            entry["status"] = response.status_code
        if response.status_code >= 400:
            raise self._error(response)
        return response.json()

    @staticmethod
    def _error(response):
        detail = {}
        try:
            body = response.json()
            raw = body.get("detail") if isinstance(body, dict) else None
            if isinstance(raw, dict):
                detail = raw
            elif raw is not None:  # e.g. request validation errors, which are a list
                detail = {"code": "invalid_request", "message": str(raw)[:200]}
        except ValueError:
            pass
        return BankAPIError(
            response.status_code,
            detail.get("code", "http_error"),
            detail.get("message", f"HTTP {response.status_code}"),
            detail,
        )

    # --- identity ---
    def verify(self, customer_id, date_of_birth, last4_ssn):
        return self._request(
            "POST",
            "/v1/identity/verify",
            json={"customer_id": customer_id, "date_of_birth": date_of_birth, "last4_ssn": last4_ssn},
        )

    # --- accounts ---
    def accounts(self, token):
        return self._request("GET", "/v1/customers/me/accounts", token)

    def balance(self, token, account_id):
        return self._request("GET", f"/v1/accounts/{account_id}/balance", token)

    def transactions(self, token, account_id, limit=5, days=None, category=None):
        params = {"limit": limit}
        if days:
            params["days"] = days
        if category:
            params["category"] = category
        return self._request("GET", f"/v1/accounts/{account_id}/transactions", token, params=params)

    def cards(self, token, account_id):
        return self._request("GET", f"/v1/accounts/{account_id}/cards", token)

    # --- actions ---
    def freeze_card(self, token, card_id):
        return self._request("POST", f"/v1/cards/{card_id}/freeze", token)

    def open_dispute(self, token, transaction_id, reason):
        return self._request("POST", "/v1/disputes", token, json={"transaction_id": transaction_id, "reason": reason})

    def disputes(self, token):
        return self._request("GET", "/v1/disputes", token)