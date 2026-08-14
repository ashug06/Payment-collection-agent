from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Phase(str, Enum):
    ACCOUNT = "account"
    NAME = "name"
    FACTOR = "factor"
    AMOUNT = "amount"
    CARD = "card"
    DONE = "done"
    DEAD = "dead"


@dataclass
class CardSlots:
    number: Optional[str] = None
    cvv: Optional[str] = None
    expiry_month: Optional[int] = None
    expiry_year: Optional[int] = None
    holder: Optional[str] = None

    def missing(self) -> list[str]:
        gaps = []
        if not self.number:
            gaps.append("card number")
        if self.expiry_month is None or self.expiry_year is None:
            gaps.append("expiry")
        if not self.cvv:
            gaps.append("CVV")
        if not self.holder:
            gaps.append("name on card")
        return gaps


@dataclass
class Session:
    phase: Phase = Phase.ACCOUNT
    account_id: Optional[str] = None
    account: Optional[dict] = None

    name: Optional[str] = None
    dob: Optional[str] = None
    aadhaar_last4: Optional[str] = None
    pincode: Optional[str] = None

    amount: Optional[float] = None
    want_full: bool = False
    card: CardSlots = field(default_factory=CardSlots)

    verified: bool = False
    balance_told: bool = False
    txn_id: Optional[str] = None
    close_reason: Optional[str] = None

    lookup_fails: int = 0
    verify_fails: int = 0
    pay_fails: int = 0
    turns: int = 0

    LOOKUP_LIMIT = 3
    VERIFY_LIMIT = 3
    PAY_LIMIT = 3

    def reset_identity(self) -> None:
        self.name = None
        self.dob = None
        self.aadhaar_last4 = None
        self.pincode = None

    def has_factor(self) -> bool:
        return bool(self.dob or self.aadhaar_last4 or self.pincode)
