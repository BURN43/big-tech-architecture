# Limiting timeouts, retries and retry storms (Amazon, complemented by Shopify's calculation)
- Note: The pure circuit breaker part (states, fallback) is already in `circuit-breaker-configuration.md` (different author); this entry adds timeout choice, retry amplification and the utilization calculation.
- Sources:
  1. Shopify Engineering, "Your Circuit Breaker is Misconfigured" (Damian Polan, 2020-02-18; the reviewer confirmed author and date on the page), https://shopify.engineering/circuit-breaker-misconfigured, read 2026-12-26 (complete).
  2. Amazon Builders' Library, "Timeouts, retries, and backoff with jitter" (Marc Brooker, 2019-12-05), https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/, read 2026-12-26 (up to the sections on retries in multi-layer systems; end not read).
- Problem: If a service (e.g. Redis) fails and every connection runs into a timeout, the workers block and the whole operation stands still, although the rest would be healthy. A circuit breaker alone only helps if its parameters fit the situation.
- Core idea (own words):
  - Shopify example (source 1): With a timeout of 2 s per call, the throughput of a worker drops from 5 to 0.5 requests per second (factor 10), because it only waits. After errors, the breaker marks the resource as dead and throws an error immediately, until after a pause a trial request goes through ("half open").
  - Shopify part (five parameters, calculation of 263% versus 4%, Hystrix note): deliberately not repeated here, see `circuit-breaker-configuration.md`. New in this entry are only: timeout choice and retry amplification (Amazon), and the combination of a timeout from measured data, retries in one layer only and a breaker per target.
  - Amazon (source 2): Every remote call needs a connection timeout and a request timeout. Value: choose an acceptable rate of false timeouts (e.g. 0.1%) and take the matching latency percentile of the counterpart (p99.9). Retries are "selfish" and prolong overload; therefore backoff plus jitter, limit the number of attempts, and with multi-layer calls retry in one place only (example: five layers with three attempts each put 243 times the load on the database). The AWS SDK has limited retries with a token bucket since 2016.
- Decision rule: for every dependency (database, cache, payment provider, email) a separate breaker and a deliberately set timeout from the measured latency of the counterpart; define a fallback (session switched off instead of an error page). Retries in one layer only, with backoff, jitter and an upper limit, and only for idempotent calls (see `idempotency.md`).
- When not to use: A breaker without a fallback only brings faster errors. With a single dependency with very short latency, a strict timeout is often enough. The numbers 263% and 4% apply only to Shopify's example (Rails, 2 threads, 42 instances).
- Check in your own code:
  1. Do all outgoing HTTP/DB/Redis calls have a timeout? (`rg -n 'fetch\(|axios|got\(|\bky\b|requests\.(get|post|put|patch|delete|request)|httpx' .` and check for `signal`/`timeout`) ok / gap / unclear
  2. Does the timeout come from measured data (p99/p99.9), or is it the default/infinite?
  3. Is there a breaker or health flag per dependency? (`rg -n -i 'circuit|breaker|opossum|cockatiel' .`)
  4. What does the user see when cache/session/search fails: error page or fallback?
  5. Does more than one layer (client, server, job queue) retry the same call? Backoff+jitter and maximum count present? (`rg -n -i 'retry|attempts|backoff|jitter' .`)
- Dynamic (local test server only): slow a dependency down artificially (e.g. toxiproxy), then `tests/timeout.sh <url> [max-seconds]`. The test does not see whether the dependency really hung.
