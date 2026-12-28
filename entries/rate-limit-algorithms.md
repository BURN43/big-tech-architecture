# How do you count requests accurately and cheaply? (rate limit algorithms)
- Sources:
  1. Cloudflare, "How we built rate limiting capable of scaling to millions of domains" (2017-06-07), https://blog.cloudflare.com/counting-things-a-lot-of-different-things/, read on 2026-12-28. Older source, the calculation still holds.
  2. Redis docs on `INCR` (section "Pattern: Rate limiter"), https://redis.io/docs/latest/commands/incr/, read on 2026-12-28
  3. AWS Well-Architected, REL05-BP02 (token bucket; marked as a historical reference), https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_mitigate_interaction_failure_throttle_requests.html, read on 2026-12-28
- Problem: Counters must be correct across many servers, be fast and must not become the bottleneck themselves during attacks.

| Method | Accurate? | Cost | Suits |
|---|---|---|---|
| Fixed window (counter per minute) | up to double possible at the boundary | 1 counter | small systems |
| Timestamp per request | exact | storage per request | few, expensive actions |
| Sliding window from two counters | almost exact | 2 counters | default for public APIs |
| Token bucket (bucket refills) | exact, allows short bursts | counter plus time, must be atomic | APIs with permitted bursts |

- Core idea of the sliding window: rate = previous period × remaining share + current period. Example from the article: 42 × 0.75 + 18 = 49.5. Measured on 400 million requests from 270,000 sources, 0.003% were handled wrongly, and the calculated rate deviated by 6% on average. Three sources just above the limit slipped through, none was blocked wrongly.
- The most common trap (Redis docs): first `INCR`, then `EXPIRE`. If the process aborts in between, the counter never expires and the user stays blocked. Put both in a Lua script or in `MULTI`/`EXEC`.
- Second trap: read, calculate, write back. Two servers at the same time then count only once. Always let the store itself increment.
- Under attack: Cloudflare counts on the side instead of in the request path and remembers a block locally in memory. Blocked requests then cost almost nothing.
- Rule: Start with a sliding window from two counters in Redis, increment and expiry atomic. Token bucket if short bursts should be allowed. A ready-made library before building your own.
- When not to use: With one instance and little risk, a fixed counter is enough. For money quotas and billing an approximation is wrong, count exactly in the database there, see `saas-noisy-neighbor-tenant-quotas`.

**Check in your own code**
```zsh
print -- '# 1 Which library, or built in-house?'
rg -n -i '@upstash/ratelimit|rate-limiter-flexible|express-rate-limit|slowapi|slidingWindow|tokenBucket|fixedWindow' -g '!*.lock' -g '!package-lock.json' .
print -- '# 2 Increment and expiry separate? Both calls without multi/eval next to them are a gap'
rg -n -i -A 4 '\bh?incr(by)?["\x27(]' . | rg -i 'incr|expire|multi|pipeline|eval'
print -- '# 3 Counter in the process instead of in the shared store?'
rg -n -i '(hits|attempts|counter|limit|requests|buckets)\w*\b.*= *new Map\b' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Counting and expiry atomic | | search 2 | Lua script or `MULTI`/`EXEC` |
| Shared counter with several instances | | search 3 | Redis |
| Counter outage decided deliberately (login rather block, reads rather let through) | | read the error path | define per route |
| Key matches the route (account, email, IP) | | read the code | see `rate-limiting` |

In the test Redis: `redis-cli --scan --pattern '*limit*' | while read -r k; do print -r -- "$(redis-cli ttl "$k") $k"; done`. The value `-1` means: never expires, so a gap.
- Dynamic: `tests/ratelimit.sh` measures whether blocking happens, not how accurately it counts.
