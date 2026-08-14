# Payment collection agent

Take-home for the Agent Engineer role. Conversational agent that looks up an account, verifies the caller, and takes a card payment.

Python 3.10+. No third-party packages — `urllib` for the HTTP calls.

## Run

```
python cli.py
```

Then type like a person, not like a form. `cancel` bails out.

Programmatic interface (this is what eval uses):

```python
from agent import Agent

agent = Agent()
agent.next("Hi")
# {'message': "Hi. I can take a payment on your account — what's the account ID?"}
```

`Agent.next(user_input: str) -> {"message": str}`. State lives on the instance. Don't construct a new `Agent` between turns.

Optional: `PAYMENT_API_BASE` if you need to point the client somewhere other than the assignment endpoint.

## Layout

```
agent.py              # Agent.next
cli.py
eval_agent.py
payment/
  extract.py          # messy-NL → slots
  state.py            # phase + session
  verify.py           # strict identity check
  validate.py         # PAN/Luhn, expiry, amount
  tools.py            # lookup + charge
  fake_client.py      # offline stand-in for eval
```

## Eval

```
python eval_agent.py
```

Runs against `FakeClient` (no network). `LIVE=1 python eval_agent.py` adds one smoke test on the real API.

What "correct" means for each step is in DESIGN.md. Sample transcripts are in conversations.md.

## Assumptions

- Name match is exact, including case. Trimming whitespace is extraction, not fuzzy matching.
- Dates are day-first when ambiguous (`14-05-1990`). `1988-02-29` is accepted because 1988 is a leap year.
- Partial payments allowed. Zero-balance accounts verify, then we close — no card collection.
- Cardholder name defaults to the verified account name. The API doesn't check it anyway.
- A failed `process-payment` network call is not retried. There's no idempotency key.
