# Sample conversations

Captured from `Agent` + `FakeClient`. Live API smoke is in `eval_agent.py` (`LIVE=1`).

## 1. Successful payment (messy input)

```
user:  Hi
agent: Hi. I can take a payment on your account — what's the account ID?

user:  yeah my account number is ACC1001 I think
agent: Got the account. What's the full name on file?

user:  it's Nithin, Nithin Jain
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  I was born on 14th May 1990
agent: Identity checks out. Outstanding balance is ₹1,250.75. How much do you want to pay? Full amount is fine, or a smaller amount.

user:  can I do 500 for now?
agent: Taking ₹500.00. Send card number, expiry, and CVV. I'll put the account name on the card unless you give a different cardholder name.

user:  the card number is 4532 0151 1283 0366, expires December 2027, CVV is one two three
agent: Payment of ₹500.00 went through. Transaction ID txn_fake_1, card ending 0366. That's it — session closed.
```

Partial payment, spoken CVV, spaced PAN, nickname + full name. Balance is only shown after verify.

## 2. Verification failure (retries exhausted)

Name is case-sensitive. `nithin jain` is a miss even with a matching DOB. After three full attempts (name + a factor) the session closes and nothing is charged.

```
user:  Hi
agent: Hi. I can take a payment on your account — what's the account ID?

user:  ACC1001
agent: Got the account. What's the full name on file?

user:  nithin jain
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  1990-05-14
agent: That didn't match the account. 2 attempts left. Name has to match exactly (case included), plus DOB, last 4 of Aadhaar, or pincode. What's the full name on the account?

user:  Nithin J
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  4321
agent: That didn't match the account. 1 attempt left. Name has to match exactly (case included), plus DOB, last 4 of Aadhaar, or pincode. What's the full name on the account?

user:  Definitely Someone Else
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  400001
agent: Couldn't verify this account after 3 attempts, so I'm closing the session. Start over, or talk to support if this really is your account.
```

DOB / Aadhaar / pincode never appear in the agent lines.

## 3. Payment failure (invalid card, then expired) then recovery

Local Luhn and expiry checks fire before `process-payment`. A later valid card goes through; we don't abandon the amount.

```
user:  ACC1001
agent: Got the account. What's the full name on file?

user:  Nithin Jain
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  DOB is May 14, 90
agent: Identity checks out. Outstanding balance is ₹1,250.75. How much do you want to pay? Full amount is fine, or a smaller amount.

user:  just clear the full amount
agent: Taking ₹1,250.75. Send card number, expiry, and CVV. I'll put the account name on the card unless you give a different cardholder name.

user:  card 1234567890123456 expiry 12/2027 cvv 123
agent: That card number doesn't look valid. Recheck it and send it again?

user:  4532015112830366 expires 01/2020 cvv 123
agent: That expiry is invalid or the card is already expired. Month and year?

user:  4532015112830366 12/2027 123
agent: Payment of ₹1,250.75 went through. Transaction ID txn_fake_1, card ending 0366. That's it — session closed.
```

## 4. Edge: leap-year DOB (ACC1004)

`28-02-1988` is a valid date and a verification miss. `29-02-1988` matches the account (1988 is a leap year). Spoken amount "a thousand rupees".

```
user:  ACC1004
agent: Got the account. What's the full name on file?

user:  Rahul Mehta
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  28-02-1988
agent: That didn't match the account. 2 attempts left. Name has to match exactly (case included), plus DOB, last 4 of Aadhaar, or pincode. What's the full name on the account?

user:  Rahul Mehta
agent: Thanks. I also need one of: date of birth, last 4 of Aadhaar, or pincode.

user:  29-02-1988
agent: Identity checks out. Outstanding balance is ₹3,200.50. How much do you want to pay? Full amount is fine, or a smaller amount.

user:  I want to pay a thousand rupees
agent: Taking ₹1,000.00. Send card number, expiry, and CVV. I'll put the account name on the card unless you give a different cardholder name.

user:  4111111111111111 12/2027 123
agent: Payment of ₹1,000.00 went through. Transaction ID txn_fake_1, card ending 1111. That's it — session closed.
```

Zero-balance (ACC1003) after a clean verify: `Identity checks out. Outstanding balance is ₹0.00 — nothing to collect. That's all from me.` No charge is attempted.
