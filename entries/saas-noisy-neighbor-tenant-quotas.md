# Noisy neighbor: one tenant must not slow down the others (quotas, plan limits)
- Topic: Tenant quotas, fair distribution. Risk: high (shared resources), medium (otherwise). Keywords: noisy neighbor, quota, governor limit, per-tenant, rate limit, throttling, plan limit, fairness, bulkhead.
- Sources (read 2026-12-26):
  - Microsoft, "Noisy Neighbor antipattern" (Azure Architecture Center), https://learn.microsoft.com/en-us/azure/architecture/antipatterns/noisy-neighbor/noisy-neighbor (page date not given)
  - Salesforce, "Platform Multitenant Architecture" (technical brief, Governors section; date not given), https://developer.salesforce.com/wiki/multi_tenant_architecture
  - AWS SaaS Lens, "Noisy Neighbor" (only the short introduction, without measures), https://docs.aws.amazon.com/wellarchitected/latest/saas-lens/noisy-neighbor.html
  - In addition (already in the repo): Stripe rate limiters in `rate-limiting.md`.
- Problem: One tenant (on purpose or by accident) consumes shared CPU, database or queue capacity. Everyone else gets slow responses or errors.
- Summary:
  - Azure: The problem also occurs when many small tenants peak at the same time. You can detect it through errors or slowness for a tenant that itself consumes little, and through consumption per tenant in the telemetry (e.g. Request Units per tenant ID).
  - Azure measures: measure consumption per tenant and alert on it; resource governance (quotas, throttling, rate limiting); more capacity/additional shards or stamps; reserved capacity for tenants who buy it; rebalance tenants (mix complementary load patterns); run expensive work asynchronously at off-peak times; bound operations (maximum number of results, query time limit); quality-of-service priorities. The source is honest here: with shared resources it cannot be avoided completely. Communicate quotas openly.
  - Salesforce: Governors protect against one tenant monopolizing resources: CPU time, memory, number of queries and writes, outgoing calls; queries that are too expensive abort with an error. New production code needs tests with at least 75% coverage.
- Decision: Limits are part of the product, not just protection: hard limits per tenant make load behavior predictable.
- Rule: Every shared resource (requests, concurrent work, query duration, storage, background jobs) gets a limit per tenant (from the plan or a default), a 429 response with `Retry-After`, and measurement per tenant. For expensive endpoints, add a concurrency limit on top of the rate.
- When not to use: A single tenant or internal use. Then a global limit is enough. Individual tenants that are permanently too large: give them their own cell/capacity instead of throttling them forever (see `saas-cell-architecture-blast-radius.md`).

## Verify
(a) Static:
```
rg -n -i "rate.?limit|throttle|quota|limiter|429|Retry-After" --glob '!node_modules' --glob '!*.lock' .
rg -n -i "(tenant|org|account|team|shop)(Id|_id)?.*(limit|quota|plan)" --glob '!node_modules' .         # Limit per tenant?
rg -n -i "key:\s*(req\.ip|ip)|getClientIp|x-forwarded-for" --glob '!node_modules' .                        # Limit only per IP?
rg -n -i "setInterval|cron|queue\.add|Worker\(" --glob '!node_modules' .                                   # Jobs: fair access per tenant?
rg -n -i "findMany\(\{\s*\}\)|take:|limit\s*\(|LIMIT " --glob '!node_modules' .                            # Upper limit on results
rg -n -i "slowapi|limits|throttle|celery.*rate_limit" --type py .                                          # Python
```
| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Limit by tenant (not only by IP or global)? | | | `tenantId` as the key in the limiter |
| Concurrency limit per tenant for expensive endpoints (export, search, PDF)? | | | Semaphore/counter per tenant |
| Plan limits from configuration, not scattered in the code? | | | `plan_limits` table |
| Background jobs: fair queue (one tenant does not occupy all workers)? | | | Maximum workers per tenant or separate queues |
| Queries with an upper limit (page length, time limit)? | | | `take`/`LIMIT`, statement timeout |
| Consumption per tenant measured with alerts? | | | Metric with a `tenant` label (watch cardinality) |
| 429 with `Retry-After`, client docs? | | | Set the header |

(b) Dynamic (local fixture server, endpoint `/work`, header `X-Tenant`; 4 shared slots, 0.3 s each):
```
python3 tests/fixtures/quota_server.py bad 19431 &  python3 tests/saas-quota.py http://127.0.0.1:19431 /work   # RESULT: gap
python3 tests/fixtures/quota_server.py good 19432 & python3 tests/saas-quota.py http://127.0.0.1:19432 /work   # RESULT: ok
```
Tenant A floods with 12 threads while tenant B sends 5 requests. `ok` only if A gets rejections (429) AND B completes all requests in under 0.6 s. `unclear` (exit 2) if B stays fast but A was never limited (capacity not exhausted). The test works against your own test system with the same header conventions; otherwise adapt the path/header. The script is time-dependent (latency limit 0.6 s) and can fluctuate on very slow machines: the selftest ran 4 times without deviation.
Not verified: database/CPU saturation, long-term behavior, fairness with many small tenants.

Self-assessment: source 2, core idea 2 (Azure/Salesforce measures, but without hard numbers except 75%), rule/when not to use 2, checks 2, diversity 0 (vendor docs, only the introduction of the AWS page read, no field reports with measurements) = 8/10.
