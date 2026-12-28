# Capacity planning and load tests: how much can the system take, and what breaks first?

- Topic: operations / scaling | Risk: medium | Keywords: capacity planning, Little's law, headroom, N+1, N+2, saturation, load test, stress test, soak test, breakpoint test, open model, coordinated omission, connection limit, max_connections, pool size, peak season
- Sources (all read 2026-12-28, own summary):
  1. Shopify, "How we prepare Shopify for BFCM" (2025-11-20): https://shopify.engineering/bfcm-readiness-2025
  2. Shopify, "Performance Testing At Scale" (2023-01-27): https://shopify.engineering/scale-performance-testing
  3. Google SRE book, cascading failures: https://sre.google/sre-book/addressing-cascading-failures/ and handling overload: https://sre.google/sre-book/handling-overload/
  4. Grafana k6, load test types: https://grafana.com/docs/k6/latest/testing-guides/test-types/ and open versus closed model: https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/
  5. PostgreSQL, connection settings: https://www.postgresql.org/docs/current/runtime-config-connection.html
  6. HikariCP, about pool sizing: https://github.com/brettwooldridge/HikariCP/wiki/About-Pool-Sizing
  7. Little's law and the M/M/1 queue (Wikipedia, used only for the formulas): https://en.wikipedia.org/wiki/Little%27s_law, https://en.wikipedia.org/wiki/M/M/1_queue

## Summary

- **Little's law:** requests in the system = arrival rate × mean time in the system (`L = λ × W`). 600 requests per second at 0.1 s are 60 requests in parallel. If the database gets slow and each one takes 1 s, it is 600 with the same traffic. That is why slowness turns into an outage. The law applies to long-term averages of a stable system, not to a single second.
- **Saturation is a curve, not a wall:** In the simplest queue model (M/M/1) the time grows with `1 / (1 - load)`: twice the service time at 50 percent load, five times at 80, ten times at 90. Real systems differ, but the shape stays: the last 20 percent are the expensive ones.
- **Headroom counts after the failure:** Google's example: a cluster breaks at 5,000 requests per second, the peak is 19,000. Four clusters carry the load, six are needed so that two may be missing (N+2).
- **The limit must be measured:** Google advises to load components until they break, and to look at what comes after. A healthy component rejects the excess and still answers the rest. A bad one collapses completely.
- **Requests per second alone mislead:** Requests cost different amounts. Google prefers to measure capacity in resources such as CPU time.
- **Connections are a separate limit:** PostgreSQL typically allows 100 (`max_connections`), three of them are kept for superusers, and a change needs a restart. Every app process brings its own pool. So the database can refuse connections because you added app servers, without a single extra customer. Shopify describes this too: a larger fleet overloaded upstream systems with connections even at idle load.
- **More connections are not faster:** The authors of HikariCP suggest as a starting value `cores × 2 + disks`, about 10 for 4 cores. In the PostgreSQL benchmark they show, throughput flattens at about 50.

## Real example: Shopify before Black Friday 2025

| What | Number from source 1 |
|---|---|
| Peak 2024 | 284 million requests per minute at the edge, 80 million on the app servers |
| Large tests | five from April to October, on production, from three regions at the same time |
| Fourth test | 146 million requests and more than 80,000 checkouts per minute |
| Last test | 200 million requests per minute (their p99 forecast) |

- **What the tests found:** checkout queues backed up, timeouts exhausted connection pools, Kafka needed more partitions, one test triggered an unplanned failover.
- **The most useful lesson for small teams:** Only when logged-in checkouts were part of the test did certain rate limits show up. Anonymous page views never touched them. So test the way that earns money, not the home page (second half: own conclusion).
- **Safety:** They raise load slowly, watch dashboards and are ready to abort. After the test they scale down in reverse order (source 2).
- The summary of source 1 speaks of "150% of last year's BFCM load". It does not say on which layer the test numbers were measured, so 200 million must not be compared directly with 284 million.

## Decision / rationale

| Test | Question | Shape of the load |
|---|---|---|
| Smoke | does the script work at all? | a few requests |
| Average load | is a normal day fine? | expected load, held |
| Stress | is the peak fine? | above average, held |
| Spike | does a sudden rush survive? | jump up, short |
| Soak | is something leaking? | average, for hours |
| Breakpoint | where is the limit, and what breaks? | rising until it breaks |

- **Order for a small SaaS:** smoke, then breakpoint on **one** instance (gives `break_rps`), then calculate, then the expected peak with one instance switched off. Spike before a launch or a mailing, soak before a long holiday (own assessment).
- **Calculation:** instances = round up(peak × growth ÷ (tested limit × 0.7)) + spare. The 0.7 is an own starting value that follows from the curve above: at 70 percent the model gives 3.3 times the service time. Replace it with the value at which your own latency still meets its goal.
- **Database:** (highest number of instances + extra ones during a deployment) × processes × pool + jobs and admin tools must be ≤ `max_connections` − reserved. If it does not fit: smaller pool first, then a pooler such as PgBouncer, only then a higher limit, see [database-saas-pool-index-n1-transactions](database-saas-pool-index-n1-transactions.md).
- **Fixed arrival rate instead of virtual users** as soon as you want to know the limit. With "10 users who wait for the answer", a slow server also slows the test down, and the result looks too good. In k6: `constant-arrival-rate` or `ramping-arrival-rate`.
- **Own measurement 2026-12-28:** The same local server with one lock (20 ms work, so at most 50 per second). `ab -c 10` reports 43 per second and p95 278 ms: slow, but stable. At a planned 100 per second [tests/capacity-math.py](../tests/capacity-math.py) measures p95 2,621 ms after two seconds and rising.
- **Short queues for steady traffic:** Google names half the number of threads or less. With a queue ten times as long as the thread pool and 100 ms of work, the last request waits until 1.1 s.
- **Test on production or a copy?** Copy first. A database with little data gives wrong results, so fill it with a realistic amount of invented data. On production only with an abort rule, a quiet hour and notice to providers: payment, mail and SMS services must be replaced by dummies, otherwise you test strangers and send real messages (own rule).
- **When not to use:** Below about 10 requests per second at the peak, no load test program: one smoke test, the connection calculation and an alert on latency are enough (own assessment, no source). Do not test somebody else's service. Shopify's numbers are no target for others. Autoscaling does not replace the calculation: it reacts late and multiplies database connections.
- **Unverified/gap:** All thresholds marked as own (0.7, 10 per second) are starting values. M/M/1 assumes random arrivals and one server. Shopify's costs are not named in the parts that were read.
- Related: [load-balancing](load-balancing.md), [netflix-adaptive-concurrency-limits](netflix-adaptive-concurrency-limits.md) (limit found while running), [netflix-prioritized-load-shedding](netflix-prioritized-load-shedding.md), [slack-job-queue-capacity-headroom](slack-job-queue-capacity-headroom.md), [timeouts-retries-and-breaker-math](timeouts-retries-and-breaker-math.md) (retries multiply load), [testing-tools](testing-tools.md)

## Verify

**(a) Static:** in the project folder. Searches 1 and 2 give the numbers for the calculation in (b).

```zsh
print -- '# 1 Pool size per process (missing number = library default)'
rg -n -i 'connection_limit=|pool_?size|max_?overflow|maximum-?pool-?size|new (pg\.)?Pool\(|\bpostgres\(|max_?conns?\b|setMaxOpenConns|max_connections' -g '!node_modules' -g '!*.lock' .
print -- '# 2 Processes and highest number of instances'
rg -n --hidden -i 'max_?replicas|max_?instances?(_count)?\b|max_?size *[=:]|maxScale|numReplicas|WEB_CONCURRENCY|--workers|gunicorn.*\s-w|\bworkers *[=:(]|replicas:' -g '!node_modules' -g '!.git' -g '!*.lock' .
print -- '# 3 Queues without a limit and parallel work without a limit'
rg -n -U 'Queue\(\)|LinkedBlockingQueue(<[^>]*>)?\(\)|newCachedThreadPool|Promise\.all(Settled)?\(\s*[^\[\s;][^;]*?\.map\(|gather\(\s*\*' -g '!node_modules' .
print -- '# 4 Load test present, and does it use a fixed arrival rate?'
rg -n -i 'k6/http|from locust|artillery|gatling|vegeta|wrk2|constant-arrival-rate|ramping-arrival-rate|constant-vus|ramping-vus|arrivalRate|constantUsersPerSec' -g '!node_modules' -g '!*.lock' .
```

Tried on invented TypeScript, Python, YAML, Terraform and k6 files: every planted line was found, of 6 harmless lines one matched (`Queue(maxsize=100)` in search 2). No match proves nothing: many of these numbers are set only in the console of the provider. Then enter `unclear` and look there.

| Check | ok / gap / unclear | Evidence (file:line or measurement) | Smallest fix |
|---|---|---|---|
| Peak rate and growth are known from measurements | | | read them from logs or metrics |
| Limit of one instance was measured, with date | | | breakpoint test on a copy |
| Peak still fits after one instance failed | | | one more instance or a cheaper request |
| Connections fit at the highest number of instances plus deployment | | | smaller pool, then a pooler |
| Queues and parallel work have a limit | | | set a maximum, reject the excess |
| Beyond the limit: quick rejection instead of collapse | | | limit parallel requests, HTTP 503 |
| Load test covers login and payment (with dummies) | | | add the paid path to the script |
| Test uses a fixed arrival rate and has an abort rule | | | change the executor, set thresholds |

**(b) Dynamic on your own project:** calculate, then measure your local app.

```zsh
# replace all numbers with your own
python3 tests/capacity-math.py plan instances=8 surge=2 processes=2 pool=10 other_connections=5 max_connections=100 peak_rps=100 growth=1.5 latency_s=0.1 slots=20 break_rps=80 db_time_s=0.02
# real load on your local app: GET only, at most 200 per second and 60 s in total
python3 tests/capacity-math.py measure http://127.0.0.1:3000/api/products --rates=10,20,40,80 --seconds=5 --p95=300
```

This example (invented numbers) shows the usual surprise: 4 instances would be enough for the load and 8 are running, but (8 + 2) × 2 × 10 + 5 = 205 possible connections meet a limit of 97: `gap`. A missing number leads to `unclear`, never to `ok`. `measure` refuses every address except this computer. It reports `unclear` if the computer cannot send on time or only gets 401, 404 or 429. It shares the CPU with your app, so the result shows the first bottleneck (lock, pool, slow query), not the capacity of your production. For that use k6 on a copy.

**(c) Test of the test:** the example server is built into the script.

```zsh
python3 tests/capacity-math.py selftest
```

Trial run 2026-12-28: bad 7 findings in 14 checks (too few slots, tested limit, pool, connection limit, backlog, p95, growing waiting time), good 0. Server off, foreign host, missing and invalid numbers each end with exit 2. Google's example gives 6 clusters. Takes about 7 s.

**Not verified dynamically:** k6 itself (only its documentation was read), a real PostgreSQL at its connection limit, POST requests, HTTP/2 and connections that stay open, production load.

Score according to QUALITY.md from an independent review (2026-12-28): 9/10. Source 2, core idea 2, rule/when not to use 1.5 (thresholds are own values), checks 1.5 (GET only, on the same computer), variety 2.
