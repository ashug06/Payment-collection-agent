from __future__ import annotations

import json
import os
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE = (
    "https://se-payment-verification-api.service.external.usea2.aws.prodigaltech.com"
)


class ApiError(Exception):
    def __init__(self, status: int, error_code: str, body: Optional[dict] = None):
        self.status = status
        self.error_code = error_code
        self.body = body or {}
        super().__init__(error_code)


class PaymentClient:
    """Thin wrapper. Callers must already have validated the payload."""

    def __init__(self, base_url: Optional[str] = None, timeout: int = 12):
        self.base_url = (base_url or os.getenv("PAYMENT_API_BASE") or DEFAULT_BASE).rstrip("/")
        self.timeout = timeout

    def lookup_account(self, account_id: str) -> dict:
        return self._post("/api/lookup-account", {"account_id": account_id})

    def process_payment(
        self,
        account_id: str,
        amount: float,
        cardholder_name: str,
        card_number: str,
        cvv: str,
        expiry_month: int,
        expiry_year: int,
    ) -> dict:
        payload = {
            "account_id": account_id,
            "amount": round(float(amount), 2),
            "payment_method": {
                "type": "card",
                "card": {
                    "cardholder_name": cardholder_name,
                    "card_number": card_number,
                    "cvv": cvv,
                    "expiry_month": int(expiry_month),
                    "expiry_year": int(expiry_year),
                },
            },
        }
        return self._post("/api/process-payment", payload)

    def _post(self, path: str, payload: dict) -> dict:
        raw = json.dumps(payload).encode()
        req = Request(
            self.base_url + path,
            data=raw,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode()
                return json.loads(body) if body else {}
        except HTTPError as e:
            body = e.read().decode() if e.fp else ""
            parsed: dict[str, Any] = {}
            if body:
                try:
                    parsed = json.loads(body)
                except json.JSONDecodeError:
                    parsed = {"raw": body}
            code = parsed.get("error_code") or f"http_{e.code}"
            raise ApiError(e.code, code, parsed) from e
        except URLError as e:
            raise ApiError(0, "network_error", {"message": str(e.reason)}) from e
