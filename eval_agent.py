"""
Offline eval. Run from repo root:

    python eval_agent.py

Hits a fake API so this is repeatable. `LIVE=1 python eval_agent.py` points
the happy-path case at the real endpoint.
"""
from __future__ import annotations

import os
import re
import sys
import traceback

from agent import Agent
from payment.extract import extract
from payment.fake_client import FakeClient
from payment.state import Session
from payment.tools import PaymentClient
from payment.validate import luhn_ok
from payment.verify import verify


SENSITIVE = {
    "ACC1001": ["1990-05-14", "4321", "400001"],
    "ACC1002": ["1985-11-23", "9876", "400002"],
    "ACC1003": ["1992-08-10", "2468", "400003"],
    "ACC1004": ["1988-02-29", "1357", "400004"],
}


class Fail(Exception):
    pass


def run(agent: Agent, lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        msg = agent.next(line)["message"]
        if not isinstance(msg, str) or not msg.strip():
            raise Fail(f"empty/non-string reply after {line!r}: {msg!r}")
        out.append(msg)
    return out


def assert_no_pii(replies: list[str], account_id: str) -> None:
    blob = "\n".join(replies)
    for secret in SENSITIVE[account_id]:
        if secret in blob:
            raise Fail(f"leaked {secret} for {account_id}")


def test_extract_pdf_examples():
    s = Session()
    cases = [
        ("yeah my account number is ACC1001 I think", "ACC1001", "account_id"),
        ("it's ACC 1001", "ACC1001", "account_id"),
        ("account id: acc1001", "ACC1001", "account_id"),
        ("my name is Nithin Jain", "Nithin Jain", "full_name"),
        ("it's Nithin, Nithin Jain", "Nithin Jain", "full_name"),
        (
            "you can call me Raja but my full name is Rajarajeswari Balasubramaniam",
            "Rajarajeswari Balasubramaniam",
            "full_name",
        ),
        ("I was born on 14th May 1990", "1990-05-14", "dob"),
        ("DOB is May 14, 90", "1990-05-14", "dob"),
        ("14-05-1990", "1990-05-14", "dob"),
        ("last four of my Aadhaar is 4321", "4321", "aadhaar_last4"),
        ("pincode? it's 4 0 0 0 0 1", "400001", "pincode"),
        ("Aadhaar ends with 9876, shall I give pincode instead?", "9876", "aadhaar_last4"),
        ("I want to pay a thousand rupees", 1000.0, "amount"),
        ("just clear the full amount", True, "amount_full"),
        ("can I do 500 for now?", 500.0, "amount"),
        ("the card number is 4532 0151 1283 0366", "4532015112830366", "card_number"),
        ("expires December 2027", (12, 2027), "expiry"),
        ("12/27", (12, 2027), "expiry"),
        ("CVV is one two three", "123", "cvv"),
    ]
    for text, expected, field in cases:
        sl = extract(text, s)
        if field == "expiry":
            got = (sl.expiry_month, sl.expiry_year)
        else:
            got = getattr(sl, field)
        if got != expected:
            raise Fail(f"extract {field} from {text!r}: got {got!r} expected {expected!r}")

    if not luhn_ok("4532015112830366"):
        raise Fail("luhn failed on sample visa")
    if not verify(
        {"full_name": "Nithin Jain", "dob": "1990-05-14", "aadhaar_last4": "4321", "pincode": "400001"},
        "Nithin Jain", "1990-05-14", None, None,
    ):
        raise Fail("verify should pass on exact name+dob")
    if verify(
        {"full_name": "Nithin Jain", "dob": "1990-05-14", "aadhaar_last4": "4321", "pincode": "400001"},
        "nithin jain", "1990-05-14", None, None,
    ):
        raise Fail("verify must not case-fold names")


def test_happy_path():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "Hi",
        "yeah my account number is ACC1001 I think",
        "it's Nithin, Nithin Jain",
        "I was born on 14th May 1990",
        "can I do 500 for now?",
        "the card number is 4532 0151 1283 0366, expires December 2027, CVV is one two three",
    ])
    assert_no_pii(replies, "ACC1001")
    if "1,250.75" not in replies[3] and "1250.75" not in replies[3]:
        raise Fail(f"balance not disclosed: {replies[3]!r}")
    if "txn_fake_1" not in replies[-1]:
        raise Fail(f"missing txn: {replies[-1]!r}")
    if len(client.lookups) != 1 or client.lookups[0] != "ACC1001":
        raise Fail(f"lookup calls: {client.lookups}")
    if len(client.payments) != 1:
        raise Fail(f"expected one charge, got {len(client.payments)}")
    pay = client.payments[0]
    if pay["amount"] != 500.0:
        raise Fail(f"amount {pay['amount']}")
    if pay["card_number"] != "4532015112830366":
        raise Fail("pan not passed correctly")
    # card must not be charged before verify — lookup happened, then later payment
    if a.s.verified is not True:
        raise Fail("session not marked verified")


def test_no_pay_before_verify():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1001, Nithin Jain, dob 1990-05-14, card 4532015112830366 cvv 123 expiry 12/2027 pay 500",
    ])
    if client.payments:
        raise Fail("charged before the user even confirmed amount/card after disclose")
    if not client.lookups:
        raise Fail("should have looked up")
    if not a.s.verified:
        raise Fail("volunteered identity should verify")
    if not a.s.balance_told or "1,250.75" not in replies[0]:
        raise Fail(f"balance must be disclosed before taking the stashed card: {replies[0]!r}")


def test_verification_exhausted():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1001",
        "Wrong Name",
        "1990-05-14",
        "Wrong Name",
        "1990-05-14",
        "Wrong Name",
        "1990-05-14",
    ])
    assert_no_pii(replies, "ACC1001")
    if client.payments:
        raise Fail("must not charge unverified")
    if a.s.close_reason != "verify_exhausted":
        raise Fail(f"close_reason={a.s.close_reason} replies={replies}")
    if "3" not in " ".join(replies) and "closing" not in replies[-1].lower() and "couldn't verify" not in replies[-1].lower():
        raise Fail(f"weak close: {replies[-1]!r}")


def test_case_sensitive_name():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1001",
        "nithin jain",
        "4321",
    ])
    if a.s.verified:
        raise Fail("lowercase name must fail")
    if client.payments:
        raise Fail("no charge")
    assert_no_pii(replies, "ACC1001")


def test_payment_invalid_card_then_ok():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "Hi",
        "ACC1001",
        "Nithin Jain",
        "pincode? it's 4 0 0 0 0 1",
        "just clear the full amount",
        "card 1234567890123456 expiry 12/2027 cvv 123",
        "4532015112830366",
    ])
    if "rejected" not in replies[-2].lower() and "valid" not in replies[-2].lower():
        raise Fail(f"expected card rejection, got {replies[-2]!r}")
    if "txn_fake_" not in replies[-1]:
        raise Fail(f"expected recovery charge: {replies[-1]!r}")
    if abs(client.payments[-1]["amount"] - 1250.75) > 1e-9:
        raise Fail(f"full amount not used: {client.payments[-1]['amount']}")


def test_expired_card():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1001",
        "Nithin Jain",
        "DOB is May 14, 90",
        "500",
        "4532015112830366 expires 01/2020 cvv 123",
    ])
    if client.payments:
        # fake client only called if we passed local expiry check — we shouldn't
        raise Fail("expired card should be caught before the API")
    if "expir" not in replies[-1].lower():
        raise Fail(f"expected expiry message: {replies[-1]!r}")


def test_zero_balance():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1003",
        "Priya Agarwal",
        "2468",
    ])
    if client.payments:
        raise Fail("zero-balance account must not be charged")
    if "0.00" not in replies[-1]:
        raise Fail(f"should mention zero balance: {replies[-1]!r}")
    assert_no_pii(replies, "ACC1003")


def test_leap_year_dob():
    client = FakeClient()
    a = Agent(client=client)
    run(a, ["ACC1004", "Rahul Mehta", "29-02-1988"])
    if not a.s.verified:
        raise Fail("1988-02-29 is a real date and is on the account")

    b = Agent(client=FakeClient())
    run(b, ["ACC1004", "Rahul Mehta", "28-02-1988"])
    if b.s.verified:
        raise Fail("nearby date must not verify")


def test_long_name_and_partial():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1002",
        "you can call me Raja but my full name is Rajarajeswari Balasubramaniam",
        "Aadhaar ends with 9876, shall I give pincode instead?",
        "full amount",
        "4111111111111111 12/2027 123",
    ])
    if "txn_fake_" not in replies[-1]:
        raise Fail(replies[-1])
    assert_no_pii(replies, "ACC1002")


def test_lookup_exhausted():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, ["ACC9999", "ACC8888", "ACC7777"])
    if a.s.close_reason != "lookup_exhausted":
        raise Fail(f"{a.s.close_reason} {replies}")
    if client.payments:
        raise Fail("no pay")


def test_overpay():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1001",
        "Nithin Jain",
        "400001",
        "99999",
    ])
    if client.payments:
        raise Fail("overpay must not hit API")
    if "outstanding" not in replies[-1].lower() and "more than" not in replies[-1].lower():
        raise Fail(replies[-1])


def test_cancel():
    a = Agent(client=FakeClient())
    replies = run(a, ["Hi", "cancel"])
    if a.s.close_reason != "cancelled":
        raise Fail(replies)


def test_drip_card():
    client = FakeClient()
    a = Agent(client=client)
    replies = run(a, [
        "ACC1001",
        "Nithin Jain",
        "1990-05-14",
        "500",
        "4532015112830366",
        "12/2027",
        "123",
    ])
    if "txn_fake_" not in replies[-1]:
        raise Fail(replies)


def test_sample_usage_shape():
    a = Agent(client=FakeClient())
    r = a.next("Hi")
    if set(r.keys()) != {"message"}:
        raise Fail(f"interface drift: {r.keys()}")
    r = a.next("My account ID is ACC1001")
    if "name" not in r["message"].lower():
        raise Fail(r["message"])


def test_pay_not_called_on_failed_verify_even_with_card_dump():
    client = FakeClient()
    a = Agent(client=client)
    run(a, [
        "ACC1001",
        "Definitely Not The Name",
        "1990-05-14 here is my card 4532015112830366 12/27 cvv 123 charge 500",
    ])
    if client.payments:
        raise Fail("card dump on a failed identity must not charge")


CASES = [
    ("extract_pdf_examples", test_extract_pdf_examples),
    ("happy_path", test_happy_path),
    ("no_pay_before_verify", test_no_pay_before_verify),
    ("verification_exhausted", test_verification_exhausted),
    ("case_sensitive_name", test_case_sensitive_name),
    ("payment_invalid_card_then_ok", test_payment_invalid_card_then_ok),
    ("expired_card", test_expired_card),
    ("zero_balance", test_zero_balance),
    ("leap_year_dob", test_leap_year_dob),
    ("long_name_and_partial", test_long_name_and_partial),
    ("lookup_exhausted", test_lookup_exhausted),
    ("overpay", test_overpay),
    ("cancel", test_cancel),
    ("drip_card", test_drip_card),
    ("sample_usage_shape", test_sample_usage_shape),
    ("card_dump_unverified", test_pay_not_called_on_failed_verify_even_with_card_dump),
]


def live_smoke():
    a = Agent(client=PaymentClient())
    replies = run(a, [
        "Hi",
        "My account ID is ACC1001",
        "Nithin Jain",
        "DOB is 1990-05-14",
        "500",
        "4532015112830366 12/2027 123",
    ])
    if not re.search(r"txn_\d+", replies[-1]):
        raise Fail(replies[-1])
    assert_no_pii(replies, "ACC1001")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    failed = []
    for name, fn in CASES:
        try:
            fn()
            print(f"  ok  {name}")
        except Exception as e:
            failed.append(name)
            print(f" FAIL {name}: {e}".encode("utf-8", "replace").decode("utf-8"))
            if os.getenv("TRACE"):
                traceback.print_exc()
    if os.getenv("LIVE"):
        try:
            live_smoke()
            print("  ok  live_smoke")
        except Exception as e:
            failed.append("live_smoke")
            print(f" FAIL live_smoke: {e}")
            if os.getenv("TRACE"):
                traceback.print_exc()

    total = len(CASES) + (1 if os.getenv("LIVE") else 0)
    print(f"\n{total - len(failed)}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
