# Third-party integration: adapter, outage behavior, reconciliation, dead letter, version change
- Risk: high
- Keywords: adapter, anti-corruption-layer, timeout, retry, jitter, breaker, degradation, reconciliation, dlq, dead-letter, webhook, api-version
- Sources (all read 2026-12-26):
  1. Microsoft Azure Architecture Center, "Anti-Corruption Layer pattern", https://learn.microsoft.com/en-us/azure/architecture/patterns/anti-corruption-layer (date on the page not noted; the pattern goes back to Eric Evans). Read in full.
  2. Uber Engineering, "Building Reliable Reprocessing and Dead Letter Queues with Apache Kafka" (Ning Xia, 2018-02-16), https://www.uber.com/blog/reliable-reprocessing/ . Read in full.
  3. Amazon Builders' Library, "Avoiding fallback in distributed systems", https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/ (date not noted). Beginning and end read, middle part (Amazon example with a cache outage) only skimmed.
  4. Stripe Engineering, blog post on API versioning (title and author not checked), https://stripe.com/blog/api-versioning (date not noted; middle and beginning read, end incomplete).
  5. Stripe docs "Webhooks", https://docs.stripe.com/webhooks (as of reading; may change).
  Timeout choice, retry amplification and breaker parameters are already covered in `timeouts-retries-and-breaker-math.md` and `circuit-breaker-configuration.md`; here only the connection to the third party.
- Problem: Your own code depends on an external API you do not control. It is slow, returns 500, changes fields or loses events. Without protection, its outage drags your own app down, and jobs are lost silently.
- Core idea (own words):
  - Adapter / anti-corruption layer (source 1): Your own translator sits between your own model and the external API. The rest of the app knows only your own model; only the adapter knows the provider's fields, error codes and quirks. Costs according to the source: additional latency, one more component to operate, consistency must be monitored. Inputs should be checked at the edge of the layer (different trust level).
  - Isolate failures (source 2): Uber did not let failed messages block the main stream. After a limited number of attempts they move to separate retry topics with growing delay, and finally to a dead letter queue (DLQ). A DLQ needs listing, purging and replaying (merge), so that all affected cases run again once the cause is fixed. Immediate retry without a delay would only multiply the load. Precondition: consumers must be idempotent (at-least-once delivery), see `idempotency.md`. Limitation of the source: ordering is not guaranteed.
  - Degradation with caution (source 3): Amazon mostly advises against rarely used fallback paths, because they are hard to test, can fail themselves and can make things worse (example in the source: a cache fallback turned a partial outage into a total outage). Preferred: make the main path more reliable, let the caller handle errors, or keep the fallback running permanently (then it is failover). Consequence for third parties: degradation only with a simple, regularly practiced substitute (e.g. last known value, clearly marked as stale) and with limited waiting (see the timeout entry).
  - Reconciliation instead of trust (source 5): In live mode, Stripe redelivers webhook events for up to three days with exponential backoff, but guarantees neither ordering nor exactly-once delivery. Recommended: store event IDs (duplicates), answer quickly with 2xx and do expensive work afterwards, fetch missing objects through the API. That is the basis of a reconciliation: your own state against a query to the provider. A scheduled reconciliation run (list from the provider against your own database) is **not** a statement of the sources here, but a conclusion; company evidence for it was not read (unverified).
  - Version change (source 4): Stripe keeps accounts on a fixed version (date, e.g. 2017-05-24) and allows overriding per request with the `Stripe-Version` header. Anyone using external APIs should therefore pin the version themselves, not use "latest", and test upgrades deliberately. According to the docs, webhook events keep the version from the time they were created (source 5).
- Decision rule: Every external API gets (1) an adapter with your own model, (2) a timeout and limited retries with backoff and jitter, only for idempotent calls, (3) a decided answer for an outage (error message or stale value, never hanging), (4) a place for undeliverable jobs including resumption, (5) a pinned API version, (6) a reconciliation for payments and anything else that moves money.
- When not to use: An adapter with its own service boundary is not worth it for a one-off, non-critical query. For payments, show the error clearly rather than inventing a fallback. A DLQ is unnecessary if the caller (user, client) can retry and nothing is lost.
- Unverified: concrete values for timeout, retry count or reconciliation interval (depend on the counterpart); numbers from the sources were not transferred to your own systems.

## Verify
### (a) Static (project: TypeScript/Node, Prisma, Next.js, Python)
Adjust the paths. "ok" without measurement means "only read".
```
# Find all outgoing calls (TS/Node, Next.js)
rg -n "fetch\(|axios|got\(|undici|ky\(|new Stripe\(|https?\.request" --glob '!node_modules' --glob '*.{ts,tsx,js,mjs}' .
# Python
rg -n "requests\.(get|post|put|delete|request)|httpx\.|aiohttp|urllib\.request|stripe\." --glob '*.py' .
# Timeout present?
rg -n "AbortSignal\.timeout|signal:|timeout:|timeout=|maxNetworkRetries" --glob '!node_modules' .
# Retry with backoff and jitter, limit
rg -ni "retry|backoff|jitter|attempts|p-retry|tenacity" --glob '!node_modules' .
# Breaker / degradation
rg -ni "opossum|cockatiel|circuit|breaker|stale|degrad|fallback" --glob '!node_modules' .
# Adapter layer: are external types used directly in routes/UI?
rg -n 'from ["\x27]stripe["\x27]|import stripe|@sendgrid|twilio|shopify' -g '*.{ts,tsx,js,jsx,py}' -g '!**/node_modules/**' .
# Dead letter / resumption / reconciliation
rg -ni "dead.?letter|dlq|failed_jobs|outbox|reconcil|processedEvent|event\.id" --glob '!node_modules' .
# Prisma: are there tables for event IDs / failed jobs?
rg -n 'model .*(Event|Webhook|Outbox|Job|Failed)' -g '*.prisma' .
# API version pinned?
rg -n "apiVersion|Stripe-Version|api_version|X-Shopify-Api-Version" --glob '!node_modules' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| 1 Every outgoing call has a timeout | | file:line per call | add `AbortSignal.timeout(ms)` or `timeout=`, value from the measured latency of the counterpart |
| 2 Retries only if idempotent, with backoff, jitter, a maximum count, in one layer only | | file:line | limit the loop (e.g. 2 attempts), add randomness, send an idempotency key |
| 3 External types/fields stay in the adapter | | Matches outside the adapter folder | create an adapter module, move the translation there |
| 4 There is a defined answer on outage (error or marked old value), no hanging | | Measurement from (b) | try/catch with a clear answer; substitute only if practiced regularly |
| 5 Jobs are not lost during an outage (outbox, queue, DLQ with resumption) | | Table/queue and replay code | persist failed jobs and replay them by job/command |
| 6 Event IDs stored, webhooks answer quickly | | file:line | table `processed_events` with a unique key |
| 7 Reconciliation of your own state against the provider exists (payment, subscriptions) | | Job/script or "unclear" | daily job: provider list against your own data, report deviations |
| 8 API version pinned and upgrade tested | | `apiVersion` match | set the version explicitly, upgrade in staging with tests |

### (b) Dynamic (local only)
- Fixture: `tests/fixtures/integration_server.py` (app on PORT, fake external API on PORT+1; `bad` = without protection, `good` = control check).
- Test: `tests/integration-outage.sh APP_URL STUB_URL`. It switches the external API to "hangs" (6 s), then to "500" and measures: (1) response time <= 3 s without 5xx, (2) at most 3 calls per request, (3) a job submitted during the outage reaches the third-party system after recovery and `/drain`. Output: `RESULT: ok` or `RESULT: gap (...)`.
- Trial run 2026-12-26: `bad` gave a gap in all three (200 after 6.0 s; 5 calls and 502; job lost), `good` gave ok (2.2 s; 2 calls; arrived).
- For your own project: point the external base URL (env variable) to a stub that knows `/mode?set=`, `/reset`, `/stats` (see the fixture), and adjust the paths `/rates`, `/sync`, `/drain` in the script. Never run it against real providers.
- Not verified dynamically: breaker opening/closing, reconciliation run, version change.
