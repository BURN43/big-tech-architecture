# Example report

What the skill delivers, shown on the bundled example server [`tests/fixtures/server.py`](../tests/fixtures/server.py) in `bad` mode. This server has known flaws on purpose, so you can compare the report with the code. Measured on 2026-12-28 on macOS.

- `read` = seen in the code. `measured` = a test sent real requests to the local server.
- `unclear` is not ok: there was nothing to measure or nothing to read.

## At a glance

This example is a tiny shop server where customers can place orders and read invoices. The largest risk is that anyone can send fake payment messages and get an order booked as paid without paying; the second is that any logged-in customer can read another customer's invoice. First fix the missing webhook signature check, then enforce the tenant check on invoices. This is a format example on a test fixture; a real review also gives a score from 1 to 10.

**Result: 4 entries, 22 checks: 8 gaps, 6 already met, 8 unclear.**

### Top fixes

1. Reject webhook messages without a valid signature.
2. Check on the server that an invoice belongs to the logged-in tenant.
3. Enforce the idempotency key so a retry does not create a second order.

## Architecture (seen in the code)

```mermaid
flowchart LR
  C[Client] -->|POST /webhook| WH[Webhook handler]
  C -->|GET /api/invoices/:id| INV[Invoice handler]
  C -->|POST /order| ORD[Order handler]
  C -->|POST /login| LOG[Login handler]
  WH --> MEM[(In-memory events and bookings)]
  INV --> MEM
  ORD --> MEM
  LOG --> HITS[(In-memory login counter)]
```

All four routes live in one local HTTP server ([server.py](../tests/fixtures/server.py)); there is no database or queue in the example. The diagram shows the bad mode, where the webhook, invoice and order checks are incomplete.

## Risk table

| Severity | What can happen? | Finding | Evidence | Smallest fix | Entry |
|---|---|---|---|---|---|
| Critical | Anyone on the internet can fake a payment message and get an order booked as paid without paying. | A webhook without a signature is accepted | [server.py:34](../tests/fixtures/server.py#L34) | Reject a missing signature with 401 | [payment-webhook-forgery](../entries/payment-webhook-forgery.md) |
| Critical | Any customer who is logged in can open another customer's invoice and read their data. | Any logged-in tenant can read a foreign invoice | [server.py:21](../tests/fixtures/server.py#L21) | Filter by the tenant from the token and answer 404 | [idor-and-tenant-isolation](../entries/idor-and-tenant-isolation.md) |
| High | When the payment provider sends the same message twice, the customer is charged or booked twice. | A repeated webhook event books twice | [server.py:37](../tests/fixtures/server.py#L37) | Store event IDs and skip duplicates | [payment-webhook-forgery](../entries/payment-webhook-forgery.md) |
| High | When the shop retries an order, the customer gets two different orders for one click. | The same idempotency key creates two different orders | [server.py:42](../tests/fixtures/server.py#L42) | Store key and response in one step | [idempotency](../entries/idempotency.md) |
| High | Someone can try thousands of passwords without being slowed down or blocked. | Login has no rate limit | [server.py:51](../tests/fixtures/server.py#L51) | Limit attempts and return 429 with `Retry-After` | [rate-limiting](../entries/rate-limiting.md) |
| Medium | Anyone who sees the source code can forge payment messages, because the shared secret is written in the code. | The webhook secret is hard-coded | [server.py:5](../tests/fixtures/server.py#L5) | Load it from the environment or a secret manager | [payment-webhook-forgery](../entries/payment-webhook-forgery.md) |

## What already works

- The webhook handler checks the signature over the raw body before parsing JSON ([server.py:30-33](../tests/fixtures/server.py#L30-L33)).
- The tenant comes from the login token, not from a request parameter ([server.py:18-19](../tests/fixtures/server.py#L18-L19)).
- The login rate limit answers 429 with `Retry-After` when enabled ([server.py:50-52](../tests/fixtures/server.py#L50-L52)).

## 1. Forged payment webhooks

Entry: [payment-webhook-forgery](../entries/payment-webhook-forgery.md). Source: [Stripe webhooks](https://docs.stripe.com/webhooks)

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| 1 Signature over the raw text, before business logic | ok (read) | [server.py:33](../tests/fixtures/server.py#L33) | |
| 2 No body parser before the check | ok (read) | [server.py:30](../tests/fixtures/server.py#L30) reads the raw bytes, JSON is parsed after the check | |
| 3 Event ID stored and checked | **gap** (measured) | Repeat booked twice, 2 bookings instead of 1. [server.py:37](../tests/fixtures/server.py#L37) checks it only in `good` mode | Skip known event IDs, unique index in the database |
| 4 2xx before long tasks | unclear | The example has no long task | |
| 5 Secret only in the secret store | **gap** (read) | [server.py:5](../tests/fixtures/server.py#L5), a test value in the code | Load it from the environment or secret manager |
| 6 Missing signature is rejected | **gap** (measured) | No header: HTTP 200. [server.py:34](../tests/fixtures/server.py#L34) | Answer 401 if the header is missing |
| 7 No second path without a check | ok (read) | Only one webhook route, [server.py:31](../tests/fixtures/server.py#L31) | |

## 2. Duplicate orders

Entry: [idempotency](../entries/idempotency.md). Source: [Stripe on idempotency](https://stripe.com/blog/idempotency)

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| 1 `Idempotency-Key` is read | ok (read) | [server.py:40](../tests/fixtures/server.py#L40) | |
| 2 Second call returns the same response | **gap** (measured) | Two different order numbers for the same key. [server.py:42](../tests/fixtures/server.py#L42) checks it only in `good` mode | Store key and response together, unique constraint on the key |
| 3 Key passed on to the payment provider | unclear | The example calls no provider | |
| 4 Retries use the same key | unclear | The example has no retry loop | |
| 5 Webhook event ID stored | **gap** (measured) | Same finding as webhook check 3 | See there |

## 3. Other people's data

Entry: [idor-and-tenant-isolation](../entries/idor-and-tenant-isolation.md). Source: [OWASP on IDOR](https://cheatsheetseries.owasp.org/cheatsheets/Insecure_Direct_Object_Reference_Prevention_Cheat_Sheet.html)

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| 1 Owner checked on every ID | **gap** (measured) | Tenant A reads the invoice of tenant B: HTTP 200, and the other way round. [server.py:21](../tests/fixtures/server.py#L21) checks it only in `good` mode | Put the tenant in the query, answer 404 |
| 2 Tenant comes from the session, not the request | ok (read) | [server.py:19](../tests/fixtures/server.py#L19) derives it from the token | |
| 3 Raw SQL with a tenant condition | unclear | No database in the example | |
| 4 Database role and policies | unclear | No database in the example | |
| 5 Tenant in cache keys | unclear | No cache in the example | |
| 6 Test with two tenants exists | ok (read) | [basic-selftest.py](../tests/basic-selftest.py) runs it against the only route with an ID | |

## 4. Rate limits

Entry: [rate-limiting](../entries/rate-limiting.md). Source: [Stripe on rate limiters](https://stripe.com/blog/rate-limiters)

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| 1 Login has a limit | **gap** (measured) | 60 of 60 requests let through. [server.py:51](../tests/fixtures/server.py#L51) limits only in `good` mode | Limit login attempts |
| 2 Limit per account and per IP | unclear | No limit is active in this mode, so there is nothing to compare | |
| 3 429 with `Retry-After` | **gap** (measured) | No 429 in 60 requests | Answer 429 with `Retry-After` |
| 4 Expensive endpoints limited | unclear | The example has no export, PDF or search | |

## Control run

The same tests against the same server in `good` mode. If a test reported a gap here, the test would be wrong.

| Test | `bad` | `good` |
|---|---|---|
| Webhook forgery | gap: missing signature accepted, repeat booked twice | ok: forgeries get 401, repeat booked once |
| Idempotency | gap: different order for the same key | ok: same order for the same key |
| Tenant isolation | gap: foreign invoice readable | ok: HTTP 404 |
| Rate limit | gap: no limit in 60 requests | ok: blocked from request 21, `Retry-After` present |

## Not checked

- Rate limits under heavy load (`ratelimit.k6.js`).
- Changing, deleting and listing foreign invoices. The example offers only reading.
- Entries that do not apply to the example, such as database scaling, billing and AI features.

## Raw output

<details>
<summary>Output of the four tests in <code>bad</code> mode</summary>

```text
$ WAIT=1 bash tests/webhook-forgery.sh http://127.0.0.1:19200/webhook test_secret http://127.0.0.1:19200/stats
no header: 200
  GAP: accepted
wrong signature: 401
empty header: 401
real signature, last character changed: 401
real signature, but different content: 401
real signature: 200 | repeat: 200 (expected 2xx)
Bookings before: 1 | after: 3 (expected: +1)
  GAP: repeat booked twice
RESULT: gap
exit 1

$ bash tests/idempotency.sh http://127.0.0.1:19200/order
1: HTTP 200 {"order": 66054}
2: HTTP 200 {"order": 66076}
3: HTTP 200 {"order": 66096}
Comparison via field order: 66054 66076 66096
RESULT: gap (second call with the same key returns a different value in field order; if that does not identify the record, set FIELD=name)
exit 1

$ bash tests/tenant-isolation.sh http://127.0.0.1:19200/api/invoices tokA 2 tokB 1
A reads own object: 200 (expected 2xx)
A reads object of B: 200
  GAP: object readable
B reads own object: 200 (expected 2xx)
B reads object of A: 200
  GAP: object readable
without token: 401
RESULT: gap
exit 1

$ bash tests/ratelimit.sh http://127.0.0.1:19200/login
first request: HTTP 200
429s: 0 of 60 requests (first at no. 0), of these without Retry-After: 0, server errors: 0
RESULT: gap (no limit in 60 requests; if the limit is higher, set COUNT)
exit 1
```

</details>

## Repeat it

```sh
python3 tests/fixtures/server.py bad 19200    # terminal 1, or: good
bash tests/tenant-isolation.sh http://127.0.0.1:19200/api/invoices tokA 2 tokB 1    # terminal 2
```

The other three commands are in the raw output above. Order numbers differ on every run. All tests of this repository and their results: [TEST-RESULTS.md](../TEST-RESULTS.md).
