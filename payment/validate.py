from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Optional


ACCOUNT_RE = re.compile(r"\bACC\s*[-]?\s*(\d{4})\b", re.I)


def inr(amount: float) -> str:
    return f"₹{amount:,.2f}"


def normalize_account_id(text: str) -> Optional[str]:
    m = ACCOUNT_RE.search(text or "")
    if not m:
        return None
    return f"ACC{m.group(1)}"


def luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    checksum = 0
    alt = False
    for d in reversed(digits):
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
        alt = not alt
    return checksum % 10 == 0


def is_amex(number: str) -> bool:
    return number.startswith(("34", "37"))


def cvv_ok(number: str, cvv: str) -> bool:
    if not cvv.isdigit():
        return False
    return len(cvv) == (4 if is_amex(number) else 3)


def expiry_ok(month: int, year: int, today: Optional[date] = None) -> bool:
    if month < 1 or month > 12:
        return False
    if year < 100:
        year += 2000
    if year < 2000 or year > 2100:
        return False
    today = today or date.today()
    last = calendar.monthrange(year, month)[1]
    return date(year, month, last) >= date(today.year, today.month, 1)


def amount_ok(amount: float, balance: float) -> Optional[str]:
    if amount <= 0:
        return "Amount has to be greater than zero."
    quantized = round(amount, 2)
    if abs(amount - quantized) > 1e-8:
        return "Amount can only have two decimal places."
    if quantized > balance + 1e-9:
        return f"That's more than the outstanding balance of {inr(balance)}."
    return None


def mask_pan(number: str) -> str:
    digits = re.sub(r"\D", "", number)
    if len(digits) < 4:
        return "****"
    return f"ending {digits[-4:]}"
