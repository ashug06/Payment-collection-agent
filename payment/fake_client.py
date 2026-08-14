"""Stand-in for the live API so eval doesn't depend on the network."""
from __future__ import annotations

import calendar
from datetime import date

from payment.tools import ApiError
from payment.validate import cvv_ok, luhn_ok


ACCOUNTS = {
    "ACC1001": {
        "account_id": "ACC1001",
        "full_name": "Nithin Jain",
        "dob": "1990-05-14",
        "aadhaar_last4": "4321",
        "pincode": "400001",
        "balance": 1250.75,
    },
    "ACC1002": {
        "account_id": "ACC1002",
        "full_name": "Rajarajeswari Balasubramaniam",
        "dob": "1985-11-23",
        "aadhaar_last4": "9876",
        "pincode": "400002",
        "balance": 540.00,
    },
    "ACC1003": {
        "account_id": "ACC1003",
        "full_name": "Priya Agarwal",
        "dob": "1992-08-10",
        "aadhaar_last4": "2468",
        "pincode": "400003",
        "balance": 0.00,
    },
    "ACC1004": {
        "account_id": "ACC1004",
        "full_name": "Rahul Mehta",
        "dob": "1988-02-29",
        "aadhaar_last4": "1357",
        "pincode": "400004",
        "balance": 3200.50,
    },
}


class FakeClient:
    def __init__(self):
        self.lookups = []
        self.payments = []
        self._n = 0

    def lookup_account(self, account_id: str) -> dict:
        self.lookups.append(account_id)
        acct = ACCOUNTS.get(account_id)
        if not acct:
            raise ApiError(404, "account_not_found", {
                "error_code": "account_not_found",
                "message": "No account found with the provided account_id.",
            })
        return dict(acct)

    def process_payment(self, account_id, amount, cardholder_name, card_number, cvv, expiry_month, expiry_year):
        payload = {
            "account_id": account_id,
            "amount": amount,
            "cardholder_name": cardholder_name,
            "card_number": card_number,
            "cvv": cvv,
            "expiry_month": expiry_month,
            "expiry_year": expiry_year,
        }
        self.payments.append(payload)

        acct = ACCOUNTS.get(account_id)
        if not acct:
            raise ApiError(404, "account_not_found")

        if not isinstance(expiry_month, int) or not isinstance(expiry_year, int):
            raise ApiError(400, "invalid_args")
        if expiry_month < 1 or expiry_month > 12 or expiry_year < 2000:
            raise ApiError(400, "invalid_args")

        if not luhn_ok(card_number):
            raise ApiError(422, "invalid_card", {"success": False, "error_code": "invalid_card"})
        if not cvv_ok(card_number, cvv):
            raise ApiError(422, "invalid_cvv", {"success": False, "error_code": "invalid_cvv"})

        today = date.today()
        last = calendar.monthrange(expiry_year, expiry_month)[1]
        if date(expiry_year, expiry_month, last) < date(today.year, today.month, 1):
            raise ApiError(422, "invalid_expiry", {"success": False, "error_code": "invalid_expiry"})

        if amount <= 0:
            raise ApiError(422, "invalid_amount", {"success": False, "error_code": "invalid_amount"})
        cents = round(float(amount) * 100)
        if abs(float(amount) * 100 - cents) > 1e-6:
            raise ApiError(422, "invalid_amount", {"success": False, "error_code": "invalid_amount"})
        if amount > acct["balance"] + 1e-9:
            raise ApiError(422, "insufficient_balance", {"success": False, "error_code": "insufficient_balance"})

        self._n += 1
        return {"success": True, "transaction_id": f"txn_fake_{self._n}"}
