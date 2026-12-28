# Limiting overload and abuse (rate limits, load shedding)
- Sources:
  1. Stripe, "Scaling your API with rate limiters" (Paul Tarjan, 2017-03-30), https://stripe.com/blog/rate-limiters, read 2026-12-26. An older source, but the principle still holds.
  2. AWS Well-Architected, REL05-BP02 "Throttle requests" (marked as a historical reference), https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_mitigate_interaction_failure_throttle_requests.html, read 2026-12-28.
  3. Cloudflare, "Rate limiting best practices", https://developers.cloudflare.com/waf/rate-limiting-rules/best-practices/, read 2026-12-28.
- Problem: One user, a faulty script or an attacker takes the service down for everyone.
- Core idea: Four layers. (1) Request rate limiter: N requests per second per user, with a short burst for spikes. Test and live mode behave the same. (2) Concurrent limiter: only K requests at the same time, which protects compute-heavy endpoints. (3) Fleet usage load shedder: part of the capacity stays reserved for critical requests (e.g. creating a payment), and non-critical ones (e.g. a list) are rejected first. (4) Worker utilization shedder: under high load, drop low-priority requests first.
- How high? AWS: derive the limit from a load test and test the limit itself, limit per customer and per IP, respond with 429. Cloudflare example for the login, in steps: 4 attempts per minute, 10 in ten minutes, 20 in one hour (then blocked for a day). Only failed logins (401/403) are counted there.
- Count by what? Cloudflare shows IP, session cookie, API key and browser fingerprint. Counting by IP alone hits whole offices and misses distributed attacks (own conclusion).
- Rule: Start with the request rate limiter. Use the concurrent limiter for expensive endpoints. Add load shedding only once there is real traffic with spikes.
- When not to use: Real-time events that cannot be spread out over time. Add capacity instead.
- Check in your own code:
  1. Do all public and login endpoints have a limit? Compare the list of routes with the routes that have `rateLimit`.
  2. Does it apply per user/email AND per IP? What happens when the counter store fails (fail closed or open)?
  3. A 429 response with a clear message and `Retry-After`?
  4. Expensive endpoints (PDF, export, search) with a concurrency limit?

## Verify (pilot, tested against tests/fixtures/server.py)
- Static: `rg -n -i 'rate.?limit|(token|leaky)_?bucket|throttl|slidingWindow|limiter\.limit|\b429\b|retry-after' .`; compare the route list with the routes that have a limit (checks 1, 3). Read the error path for a counter store failure (check 2).
- Dynamic (local test server only): `tests/ratelimit.sh <login-url>` (429, `Retry-After`, bypass via a forged `X-Forwarded-For`; for more requests, put `COUNT=200` in front) and `k6 run -e URL=<url> tests/ratelimit.k6.js` (under load).
- Limitation: The script measures one address and one account over a short time. If it cannot reach the endpoint, or the very first request is already blocked, it reports `unclear`.
- Done when every check is reported as ok / gap / unclear with file:line or a measured value; "ok" without a measurement means "read only".
