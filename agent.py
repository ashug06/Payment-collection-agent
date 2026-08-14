from __future__ import annotations

from typing import Optional

from payment.extract import Slots, extract
from payment.state import Phase, Session
from payment.tools import ApiError, PaymentClient
from payment.validate import amount_ok, cvv_ok, expiry_ok, inr, luhn_ok, mask_pan
from payment.verify import verify


class Agent:
    def __init__(self, client: Optional[PaymentClient] = None):
        self.client = client or PaymentClient()
        self.s = Session()

    def next(self, user_input: str) -> dict:
        self.s.turns += 1
        text = (user_input or "").strip()

        if self.s.phase in (Phase.DONE, Phase.DEAD):
            return {"message": self._closed_line()}

        if not text:
            return {"message": self._prompt()}

        slots = extract(text, self.s)

        if slots.intent == "cancel":
            return {"message": self._die(
                "cancelled",
                "Stopping here. Come back whenever you're ready to pay.",
            )}

        if slots.intent == "question":
            return {"message": self._faq(text) + " " + self._prompt()}

        self._merge(slots)

        for _ in range(8):
            msg = self._advance()
            if msg is not None:
                return {"message": msg}
        return {"message": self._prompt()}

    def _merge(self, slots: Slots) -> None:
        if slots.account_id and not self.s.account:
            self.s.account_id = slots.account_id
        if slots.full_name and not self.s.verified:
            self.s.name = slots.full_name
        if slots.dob and not self.s.verified:
            self.s.dob = slots.dob
        if slots.aadhaar_last4 and not self.s.verified:
            self.s.aadhaar_last4 = slots.aadhaar_last4
        if slots.pincode and not self.s.verified:
            self.s.pincode = slots.pincode

        # Keep payment fields even if they showed up before verify. We
        # still won't charge until the amount/card phases run.
        if slots.amount_full:
            self.s.want_full = True
        elif slots.amount is not None:
            self.s.amount = slots.amount
        if self.s.want_full and self.s.account:
            self.s.amount = round(float(self.s.account["balance"]), 2)
        if slots.card_number:
            self.s.card.number = slots.card_number
        if slots.cvv:
            self.s.card.cvv = slots.cvv
        if slots.expiry_month is not None:
            self.s.card.expiry_month = slots.expiry_month
        if slots.expiry_year is not None:
            self.s.card.expiry_year = slots.expiry_year
        if slots.cardholder_name:
            self.s.card.holder = slots.cardholder_name
        if slots.intent == "same_holder" and self.s.name:
            self.s.card.holder = self.s.name

    def _advance(self) -> Optional[str]:
        p = self.s.phase
        if p == Phase.ACCOUNT:
            return self._do_account()
        if p == Phase.NAME:
            return self._do_name()
        if p == Phase.FACTOR:
            return self._do_factor()
        if p == Phase.AMOUNT:
            return self._do_amount()
        if p == Phase.CARD:
            return self._do_card()
        return self._closed_line()

    def _do_account(self) -> Optional[str]:
        if not self.s.account_id:
            return self._prompt()
        try:
            acct = self.client.lookup_account(self.s.account_id)
        except ApiError as e:
            if e.error_code == "account_not_found" or e.status == 404:
                self.s.lookup_fails += 1
                self.s.account_id = None
                if self.s.lookup_fails >= Session.LOOKUP_LIMIT:
                    return self._die(
                        "lookup_exhausted",
                        "I couldn't find an account after a few tries. Check the ID with support and come back.",
                    )
                left = Session.LOOKUP_LIMIT - self.s.lookup_fails
                tries = "try" if left == 1 else "tries"
                return f"No account on file for that ID. {left} {tries} left — what's the account ID?"
            if e.error_code == "network_error":
                self.s.account_id = None
                return "Account lookup didn't go through (network). Send the account ID again."
            self.s.account_id = None
            return "Couldn't look that account up. Send the account ID again?"

        self.s.account = acct
        if self.s.want_full:
            self.s.amount = round(float(acct["balance"]), 2)
        self.s.phase = Phase.NAME
        return None

    def _do_name(self) -> Optional[str]:
        if not self.s.name:
            return self._prompt()
        self.s.phase = Phase.FACTOR
        return None

    def _do_factor(self) -> Optional[str]:
        if not self.s.has_factor():
            return self._prompt()

        ok = verify(
            self.s.account, self.s.name, self.s.dob,
            self.s.aadhaar_last4, self.s.pincode,
        )
        if ok:
            self.s.verified = True
            self.s.phase = Phase.AMOUNT
            return None

        self.s.verify_fails += 1
        self.s.reset_identity()
        if self.s.verify_fails >= Session.VERIFY_LIMIT:
            return self._die(
                "verify_exhausted",
                "Couldn't verify this account after 3 attempts, so I'm closing the session. "
                "Start over, or talk to support if this really is your account.",
            )
        left = Session.VERIFY_LIMIT - self.s.verify_fails
        self.s.phase = Phase.NAME
        att = "attempt" if left == 1 else "attempts"
        return (
            f"That didn't match the account. {left} {att} left. "
            "Name has to match exactly (case included), plus DOB, last 4 of Aadhaar, or pincode. "
            "What's the full name on the account?"
        )

    def _do_amount(self) -> Optional[str]:
        bal = float(self.s.account["balance"])
        if not self.s.balance_told:
            self.s.balance_told = True
            if bal <= 0:
                return self._die(
                    "zero_balance",
                    "Identity checks out. Outstanding balance is ₹0.00 — nothing to collect. That's all from me.",
                )
            if self.s.amount is None:
                return (
                    f"Identity checks out. Outstanding balance is {inr(bal)}. "
                    "How much do you want to pay? Full amount is fine, or a smaller amount."
                )
            err = amount_ok(self.s.amount, bal)
            if err:
                self.s.amount = None
                return f"Identity checks out. Outstanding balance is {inr(bal)}. {err} How much do you want to pay?"
            self.s.amount = round(self.s.amount, 2)
            self.s.phase = Phase.CARD
            return (
                f"Identity checks out. Outstanding balance is {inr(bal)}. "
                f"Taking {inr(self.s.amount)}. Send card number, expiry, and CVV."
            )

        if self.s.amount is None:
            return "How much should I take? A number, or 'full amount'."

        err = amount_ok(self.s.amount, bal)
        if err:
            self.s.amount = None
            return err + " How much do you want to pay?"

        self.s.amount = round(self.s.amount, 2)
        self.s.phase = Phase.CARD
        return None

    def _do_card(self) -> Optional[str]:
        if not self.s.card.holder and self.s.name:
            self.s.card.holder = self.s.name

        missing = self.s.card.missing()
        if missing:
            return self._card_prompt(missing)

        number = self.s.card.number or ""
        if not luhn_ok(number):
            self.s.card.number = None
            return "That card number doesn't look valid. Recheck it and send it again?"
        if not cvv_ok(number, self.s.card.cvv or ""):
            expect = "4 digits (Amex)" if number.startswith(("34", "37")) else "3 digits"
            self.s.card.cvv = None
            return f"CVV should be {expect}. What's the CVV?"
        if not expiry_ok(self.s.card.expiry_month or 0, self.s.card.expiry_year or 0):
            self.s.card.expiry_month = None
            self.s.card.expiry_year = None
            return "That expiry is invalid or the card is already expired. Month and year?"

        return self._charge()

    def _charge(self) -> str:
        try:
            result = self.client.process_payment(
                account_id=self.s.account_id,
                amount=self.s.amount,
                cardholder_name=self.s.card.holder,
                card_number=self.s.card.number,
                cvv=self.s.card.cvv,
                expiry_month=self.s.card.expiry_month,
                expiry_year=self.s.card.expiry_year,
            )
        except ApiError as e:
            return self._payment_error(e)

        txn = result.get("transaction_id")
        if result.get("success") and txn:
            self.s.txn_id = txn
            last4 = mask_pan(self.s.card.number)
            self.s.card.number = None
            self.s.card.cvv = None
            self.s.phase = Phase.DONE
            self.s.close_reason = "paid"
            return (
                f"Payment of {inr(self.s.amount)} went through. Transaction ID {txn}, card {last4}. "
                "That's it — session closed."
            )
        return self._payment_error(ApiError(422, result.get("error_code") or "unknown", result))

    def _payment_error(self, e: ApiError) -> str:
        code = e.error_code
        if code == "network_error":
            return self._die(
                "pay_network",
                "The payment request didn't come back cleanly, so I didn't retry it. "
                "Don't send the card again until you confirm with support whether it posted.",
            )

        self.s.pay_fails += 1
        if self.s.pay_fails >= Session.PAY_LIMIT:
            return self._die(
                "pay_exhausted",
                "Payment failed a few times in a row, so I'm stopping. Try later or use another method.",
            )

        if code == "invalid_card":
            self.s.card.number = None
            return "The card number was rejected. Send a different card number?"
        if code == "invalid_cvv":
            self.s.card.cvv = None
            return "CVV was rejected. What's the CVV?"
        if code == "invalid_expiry":
            self.s.card.expiry_month = None
            self.s.card.expiry_year = None
            return "Expiry was rejected. Month and year on the card?"
        if code in ("insufficient_balance", "invalid_amount"):
            self.s.amount = None
            self.s.phase = Phase.AMOUNT
            bal = float(self.s.account["balance"])
            return (
                f"Amount didn't go through ({code.replace('_', ' ')}). "
                f"Outstanding is {inr(bal)} — what amount should I try?"
            )
        if code == "invalid_args":
            self.s.card.cvv = None
            self.s.card.expiry_month = None
            self.s.card.expiry_year = None
            return "Card details didn't validate. Send expiry (MM/YYYY) and CVV again?"

        return self._die(
            "pay_terminal",
            "Payment failed on the processor side. Closing this session — try later.",
        )

    def _prompt(self) -> str:
        p = self.s.phase
        if p == Phase.ACCOUNT:
            if self.s.turns <= 1:
                return "Hi. I can take a payment on your account — what's the account ID?"
            return "What's the account ID? It looks like ACC followed by four digits."
        if p == Phase.NAME:
            return "Got the account. What's the full name on file?"
        if p == Phase.FACTOR:
            return "Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode."
        if p == Phase.AMOUNT:
            bal = float(self.s.account["balance"])
            return f"How much do you want to pay? Outstanding is {inr(bal)}."
        if p == Phase.CARD:
            return self._card_prompt(self.s.card.missing() or ["card details"])
        return self._closed_line()

    def _card_prompt(self, missing: list[str]) -> str:
        if len(missing) >= 3:
            return (
                f"Taking {inr(self.s.amount)}. Send card number, expiry, and CVV. "
                "I'll put the account name on the card unless you give a different cardholder name."
            )
        if len(missing) == 1:
            return f"Still need the {missing[0]}."
        return "Still need " + ", ".join(missing[:-1]) + f", and {missing[-1]}."

    def _faq(self, text: str) -> str:
        t = text.lower()
        if any(k in t for k in ("aadhaar", "adhaar", "pincode", "dob", "why")):
            return (
                "I use name plus one of DOB / Aadhaar last 4 / pincode to match the account. "
                "I won't read those values back."
            )
        if "safe" in t or "secure" in t:
            return "Card details are used for this charge only and aren't kept after the attempt."
        return "I can look up the account, verify it's you, and take a card payment."

    def _closed_line(self) -> str:
        if self.s.txn_id:
            return f"Already wrapped up — transaction ID {self.s.txn_id}."
        if self.s.close_reason == "zero_balance":
            return "Nothing outstanding on this account. Session's closed."
        if self.s.close_reason == "cancelled":
            return "Session was cancelled. Start a new one if you want to retry."
        return "This session is closed. Start a new one if you still need to pay."

    def _die(self, reason: str, message: str) -> str:
        self.s.close_reason = reason
        self.s.phase = Phase.DONE if reason in ("zero_balance", "paid") else Phase.DEAD
        self.s.card.number = None
        self.s.card.cvv = None
        return message
