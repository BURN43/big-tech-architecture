# Platform API like Stripe: version per account, webhooks/events, sandbox
- Topic: Developer API as a product (versioning per account, backward compatibility, events, test mode). Risk: medium (high for paying integrators). Keywords: api version, pinned version, Stripe-Version, breaking change, webhook, event id, retry, sandbox, test mode, changelog.
- Sources (read 2026-12-26):
  - Stripe, "APIs as infrastructure: future-proofing Stripe with versioning" (Brandur Leach, 2017-08-05), https://stripe.com/blog/api-versioning (OLD, 2017)
  - Stripe docs, "Webhooks" (sections on retries, event ordering, API versioning, duplicates), https://docs.stripe.com/webhooks (current on the read date)
  - Stripe docs, "Sandboxes", https://docs.stripe.com/sandboxes (current on the read date)
  - Another source on API design: repo entry `api-versioning.md` (not reread). No second company was read: the evidence is one-sided, Stripe only.
- Problem: Integrators build on your API. Any change can break their code. Events (webhooks) arrive twice, out of order or in an old shape.
- Summary:
  - Stripe uses date versions (e.g. `2017-05-24`), not v1/v2. On its first request, the account is "pinned" to the current version. It can be overridden per request with the `Stripe-Version` header, and upgraded in the dashboard. According to the source, compatibility has been kept with every version since 2011, with about a hundred backward-incompatible upgrades in six years.
  - Technique: Responses are always generated in the newest shape and then translated backward to the target version by "version change modules". Changes are described declaratively, and the API changelog is generated from that automatically; the docs warn users who are on an old version. New fields/endpoints are backward compatible; renaming a field or changing its type is not.
  - Cost: More versions = more code. Countermeasures: a lightweight API review before release, and avoiding changes.
  - Events: Stripe retries delivery for up to 3 days with exponential backoff (live). Order is not guaranteed; do not use `created` for ordering/duplicate detection, store the event ID instead. Verify the signature, use the raw body, respond quickly with 2xx, then do the work. The account's API version at creation time determines the shape of the event; events are not changed afterwards.
  - Sandbox: an isolated test environment, no real payments; separate sandboxes for development and CI. In sandbox mode there are only three retries within a few hours.
- Decision: Contracts are infrastructure: better to translate versions in-house than to force customers to rebuild.
- Rule: If third parties use your API: record the version on the account/key, make only additive changes without a version, put breaking changes behind a new version; give events a stable ID, version and signature; build webhook receivers to be idempotent (see `payment-webhook-forgery.md`, `idempotency.md`).
- When not to use: An internal API with one client that you roll out at the same time: a joint deploy is enough. Rolling date versions only pay off with many external integrators.

## Verify
(a) Static (two sides: your own public API and your own webhook receivers):
```
rg -n -i "api[-_ ]?version|Stripe-Version|X-API-Version|Accept:.*version|/v[0-9]+/" --glob '!node_modules' --glob '!*.lock' .
rg -n -i "deprecat|sunset|changelog|breaking" --glob '!node_modules' .
rg -n -i "constructEvent|verifySignature|Stripe-Signature|hmac|timingSafeEqual" --glob '!node_modules' .   # Does the receiver verify the signature?
rg -n -i "event\.id|processed_events|webhookEvent|eventId" --glob '!node_modules' .                          # Duplicates detected?
rg -n "model (WebhookEvent|ProcessedEvent|ApiKey)" prisma/schema.prisma                                      # Prisma
rg -n -i "express\.raw|bodyParser\.raw|request\.body\(\)|req\.text\(\)" --glob '!node_modules' .             # Raw body for the signature (Next.js: req.text())
rg -n -i "test_mode|sandbox|livemode|is_live" --glob '!node_modules' .
rg -n -i "hmac\.compare_digest|stripe\.Webhook" --type py .
```
| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Does the public API have a version recorded on the account/key? | | | `api_version` column on the account |
| Are responses for old versions translated deterministically (test per version)? | | | Test with stored sample responses per version |
| Do existing fields and types stay unchanged (schema diff in CI)? | | | OpenAPI diff check |
| Do events contain a stable ID, type, version and time, and are they signed? | | | Add ID and signature |
| Receiver: signature on the raw body, duplicates detected by event ID, no assumed order? | | | `processed_events` table with UNIQUE |
| Are there retries with backoff and visibility into failed deliveries? | | | Retry job with backoff, delivery log |
| Is there a test mode/sandbox without real effect, with separate keys? | | | Test keys + `livemode` flag |

(b) Dynamic (local fixture server, accounts `acct_old` pinned to 2014 and `acct_new` to 2017):
```
python3 tests/fixtures/apiversion_server.py bad 19451 &  python3 tests/saas-apiversion.py http://127.0.0.1:19451   # RESULT: gap
python3 tests/fixtures/apiversion_server.py good 19452 & python3 tests/saas-apiversion.py http://127.0.0.1:19452   # RESULT: ok
```
The test simulates a deploy of the new response shape and checks: does the old account's response stay the same, does the new account get the new shape, does the version header work, does an old event have a stable ID and stay in the version it was created in. It does not check retry timing or signatures (use `tests/webhook-forgery.sh` for that).
Not verified: real version translation chains, sandbox isolation, delivery times.

## Addition 2026-12-27: Sending webhooks yourself (sender side)
- Sources (read 2026-12-27, in part): Standard Webhooks, specification https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md ; Svix, retries https://docs.svix.com/retries ; GitHub, failed deliveries https://docs.github.com/en/webhooks/using-webhooks/handling-failed-webhook-deliveries ; Shopify https://shopify.dev/docs/apps/build/webhooks/troubleshooting-webhooks
- Problem: The customer's server is slow, broken or points into your own network. Sending must not hold up the app, lose events or become an attack path.
- Core idea:
  - **Send from the outbox through a queue,** never in the user request. One delivery per endpoint, so that one broken customer does not slow down others (own conclusion).
  - **Three fields per delivery** (Standard Webhooks): an ID, the same on every retry. A timestamp, new for each attempt. A signature over ID, timestamp and content. Several signatures at once allow a key change without downtime.
  - **How others retry:**

| Provider | Timeout per attempt | Retries | Afterwards |
|---|---|---|---|
| Standard Webhooks (recommendation) | 15 to 30 s | over several days, growing intervals, with jitter | notify the customer, disable the endpoint |
| Svix | not read | immediately, 5 s, 5 min, 30 min, 2 h, 5 h, 10 h, 10 h | disabled after 5 days of continuous failure |
| Shopify | 5 s | 8 attempts in 4 hours | subscription is removed |
| GitHub | 10 s | none automatic | the customer triggers redelivery |

  - **Interpreting responses:** 2xx is success, redirects (3xx) are errors, 410 means disable, respect `Retry-After`.
  - **The target address is user input:** send through an egress proxy in its own subnet. For rules and a test see [security-ssrf-and-egress-control](security-ssrf-and-egress-control.md).
- Decision rule: At least one day of retries (own trade-off between 4 hours and several days), a delivery log and a "Resend" button for the customer, plus a query API for catching up. Keep the content small: under 20 kB is recommended.
- When not to use: Few customers and none with developers: a query API or an export is enough. Before building your own, look at a ready-made service (costs not compared here).
- Check in your own code:
```zsh
print -- '# 1 Where do you send to customer addresses, in the request or in a job?'
rg -n -i '(fetch|axios|requests|httpx|http)\S*\(.*(webhook|callback|endpoint)[._]?url' -g '!node_modules' .
print -- '# 2 Signature, ID and timestamp when sending'
rg -n -i 'webhook-(id|timestamp|signature)|createHmac|hmac\.new' -g '!node_modules' .
print -- '# 3 Timeout, redirects, disabling'
rg -n -i 'redirect *[:=]|follow_redirects|allow_redirects|disabled_at|Retry-After' -g '!node_modules' .
```
  1. Does an event survive a crash between saving and sending? 2. Does the ID stay the same on retry? 3. Does a customer with a 30-second response time hold up others? 4. Can the customer see failed attempts?
- Not verified: No dedicated test was run for the sender side. `tests/sec-ssrf.py` checks target addresses, `tests/webhook-delivery.py` checks the receiver side.

Self-assessment, only the part before the addition: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 0 (Stripe only; the 2017 blog is old, the docs are current; no second company read in the old part) = 8/10.
