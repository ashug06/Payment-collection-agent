# Design

The assignment is a collections flow, not a chatbot. I treated it that way.

## Shape

```
user turn
   │
   ▼
extract slots from the utterance     (payment/extract.py)
   │
   ▼
merge into session                   (never overwrites a locked-in account)
   │
   ▼
phase machine                        (account → name → factor → amount → card → done)
   │
   ├── lookup-account / process-payment at the phase that owns them
   └── copy is templated, not generated
```

Two tools, called from code, not from an LLM:

1. `POST /api/lookup-account` once we have a normalised `ACCnnnn`
2. `POST /api/process-payment` only after verify + amount + a locally-validated card

The evaluator talks to `Agent.next()`. Everything it needs is on `self.s`.

## What the LLM is for (and isn't)

The PDF is explicit that rigid "type ACC1001 exactly" forms will die on real input, and also that runs have to be deterministic.

So the split is:

- **Extraction** is the messy part. That's a bunch of parsers for the ways people actually say account IDs, Indian names, DOBs, Aadhaar last-4, pincodes, rupee amounts, and card data. Regex, not an LLM. The PDF examples are covered; that's the bar I optimised for.
- **Flow, verification, validation, tool payloads** are deterministic Python. The model does not decide whether someone is verified. It does not build the charge request. It does not write the user-facing sentence.

I didn't put an LLM on the response path. Collections copy is a compliance surface — you want the same sentence for the same state, every time, and you don't want a model to "helpfully" read back a DOB. Temperature-0 still drifts; the eval harness looping `next()` will notice.

If this were going into production I'd put a constrained extractor model *in front of* the same slot schema, with this parser as the fallback, and still keep verify/charge in code. I wouldn't start there for a take-home that has to survive an LLM-based evaluator without an API key.

## Verification

Implemented in-agent, as specified. No verify API.

A pass is: `full_name` equal to the lookup payload (no casefold, no Levenshtein) **and** at least one of DOB / Aadhaar last-4 / pincode also equal.

An attempt is counted only when we have a name *and* a secondary factor. Partial "my name is Nithin" doesn't burn a retry. Three failures and the session dies. Failed attempts wipe the identity slots so the next try isn't contaminated.

We never echo DOB, Aadhaar, or pincode, including after a successful match. On failure we also don't say *which* field missed — that would be an oracle.

`1988-02-29` (ACC1004) goes through `calendar.monthrange`; it's a real date. `28-02-1988` parses fine and then fails the equality check, which is the point of that account.

## Context / volunteered info

Slots are filled whenever they appear, including in the first message. Phases still run in order: lookup, verify, disclose balance, take amount, take card, charge, recap. That's "don't skip steps" without "make them retype the name they already gave".

Card data that shows up before verify is held in memory and used later, but `_charge` cannot run until `Phase.CARD`. Eval asserts the payment tool is silent until then.

Balance is always spoken *before* we accept a charge, even if the amount was volunteered earlier.

## Failure handling

| Situation | Behaviour |
|---|---|
| unknown account | 3 lookups, then close |
| verify miss | 3 attempts, then close |
| amount > balance / ≤ 0 / extra decimals | stay in amount, don't call the API |
| Luhn / CVV length / expired card | catch locally, ask for that field again |
| `invalid_card` / `invalid_cvv` / `invalid_expiry` | clear the bad field, retry (3 payment failures max) |
| `insufficient_balance` / `invalid_amount` | back to amount |
| lookup network error | retryable — ask for the ID again |
| payment network error | **not** retried. No idempotency key; a second POST might double-charge. We close and tell them to confirm with support. |

Zero-balance (ACC1003): verify, disclose ₹0.00, close. No card prompt.

## Card / PCI-ish

PAN/CVV are not logged. After a successful charge they're dropped from the session and the recap only has last-4. Cardholder name defaults to the verified name — the API accepts it as-is and doesn't match it to the account.

Expiry is valid through the last day of the month. That's how the live API behaves (Aug 2026 still takes `08/2026`; `07/2026` comes back `invalid_expiry`).

## Evaluation

`eval_agent.py` is the scoreboard. Sixteen offline cases plus an optional live smoke.

Correctness, as I defined it:

- **Extract** — PDF utterances land on the right slot (`ACC 1001` → `ACC1001`, `May 14, 90` → `1990-05-14`, spoken CVV, etc.).
- **Verify** — exact name; leap-year DOB hits; nearby date misses; lowercase name misses. Three strikes close the session.
- **Tools** — lookup happens once we have an ID. `process-payment` is never called before `verified`, even if the first utterance dumped a PAN. Payloads that would fail locally (Luhn, expiry, overpay) never leave the process.
- **PII** — agent text must not contain the account's DOB / Aadhaar last-4 / pincode.
- **Flow** — zero-balance accounts don't get a charge. Cancel sticks. Drip-fed card fields still pay.

Where it still struggles: amounts like "five fifty" (I only accept hundred/thousand scale words), names with no cue in a long sentence, MDY numeric dates. Those are parser holes, not state-machine holes.

## Tradeoffs I accepted

- Parser coverage vs. a model. I'll miss some utterances a GPT would catch ("make it five hundred even"). The PDF's examples plus the obvious variants are the contract I wrote to. Determinism won.
- Defaulting cardholder name. Saves a turn; a stickler would always ask. Easy to flip.
- Holding PAN between turns. Avoids making people re-enter a 16-digit number they already typed. In a real system that would be a token, not a string on `self.s`.
- Indian day-first dates. `05-14-1990` as MDY isn't in the spec; `14-05-1990` is.

## If I had another couple of days

Idempotency key on charge. A real extractor model behind the same `Slots` object, regex still on the fallback path. Don't keep raw PAN around before `Phase.CARD`. An eval dimension for "did we re-ask something we already had" — I check that informally in the flow tests but it's not scored as its own metric.
