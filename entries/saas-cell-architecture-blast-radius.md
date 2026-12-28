# Cells instead of a total outage: limiting the blast radius (SaaS)
- Topic: Cell architecture / pods, limiting outages to a few customers. Risk: high (once there is real load), medium (small projects). Keywords: cell, pod, shard, blast radius, routing table, drain, AZ, siloing, cell migration.
- Sources (read 2026-12-26):
  - Slack, "Slack's Migration to a Cellular Architecture" (Cooper Bethea, 2023-08-22), https://slack.engineering/slacks-migration-to-a-cellular-architecture/
  - AWS Well-Architected, "Reducing the Scope of Impact with Cell-Based Architecture" (2023-09-20), pages "When to use" and "Best practices", https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/when-to-use-a-cell-based-architecture.html
  - Shopify pods: not reread, see `saas-multitenancy.md`.
- Problem: A fault in a shared component (network, database, deploy) hits all customers at once.
- Summary:
  - Slack: A network fault in one availability zone (2021-06-30) was visible to users even though the architecture ran across several zones. Reason: one request fans out into hundreds of calls, and fault detection is hard ("gray failure": components see the situation differently).
  - Slack's solution: Each zone is a cell. Services only talk to services in the same zone ("siloing"). Users are routed away from a sick zone at the edge (Envoy weights). Goals: drain as much traffic as possible within 5 minutes, without user errors, in 1% steps, without depending on the sick zone. Reason: a 99.99% availability promise (less than 1 hour of downtime per year). According to the article, migrating the most important services took 1.5 years.
  - AWS: cell = a complete copy of the application for a subset of customers, with a routing layer in front. The guiding question: would you rather have 100% of customers see 5% errors, or 5% of customers see 100% errors?
  - AWS names these drawbacks: more complexity, higher cost, dedicated operations tooling, a routing layer is required. Tips: treat the current state as "cell 0", have several cells from the start, have a mechanism for moving customers from the start, analyze failures per cell.
- What the companies decided: Slack prefers a button (switch a zone away) over automatic detection of partial failures. AWS advises cells only for critical systems (among others RPO under 5 s and RTO under 30 s as examples from the source, also large customers with their own cell).
- Rule: If an outage for all customers is unacceptable and there is more than a handful of tenants: assign each tenant to a fixed cell (routing table), share no runtime state between cells, deploy cell by cell.
- When not to use: Few customers, one database, no hard availability target. Cells cost operational effort. Also not if all cells still use the same central database or queue (then the isolation is only for show).

## Verify
(a) Static (repo root; adapt the patterns):
```
# 1 Tenant and cell keys
rg -n -i 'tenant.?id|shop.?id|\borg.?id|\b(cell|pod|shard)(s|.?id|.?key)?\b' -g '!**/node_modules/**' -g '!*.lock' .
# 2 Mapping from tenant to cell
rg -n -i 'routing_?table|get_?shard|resolve_?cell|tenant_to_|cell_?for' -g '!**/node_modules/**' .
# 3 One connection for all tenants
rg -n 'DATABASE_URL|REDIS_URL|process\.env\.(DB|REDIS)|os\.environ.*(DATABASE|REDIS)' -g '*.{ts,tsx,js,py,yml,yaml}' -g '!**/node_modules/**' .
# 4 Prisma: a single datasource block
rg -n 'datasource|url\s*=\s*env' -g '*.prisma' .
# 5 Deploy cell by cell
rg -n -i --hidden 'rollout|canary|region|zone' -g '**/.github/workflows/*' -g '**/{k8s,deploy}/**' .
```

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Is there a mapping tenant -> cell/pod (table or function)? | | | Create a `tenant_cell` table, resolve it in one place |
| Does every request use exactly ONE cell, with no access across cells? | | | Cell ID in the request context, forbid access to another cell |
| Do cells share a database, cache or queue? (then blast radius = everything) | | | Separate connection data per cell (env per cell) |
| Is there a mechanism to move a tenant to another cell? | | | See `saas-data-residency-export-deletion-migration.md` |
| Deploy to one cell first, then continue? | | | Canary cell in the workflow |
| Is there a switch to take a sick cell out of routing (without needing the cell)? | | | Weight/flag in the edge/load balancer |

(b) Dynamic (local fixture server only, `bad` = shared dependency, `good` = isolated):
```
python3 tests/fixtures/cells_server.py bad 19401 &  python3 tests/saas-cells.py http://127.0.0.1:19401   # RESULT: gap
python3 tests/fixtures/cells_server.py good 19402 & python3 tests/saas-cells.py http://127.0.0.1:19402   # RESULT: ok
```
The test sends `POST /admin/fail?cell=2` and checks whether a tenant from cell 1 still gets answers. For your own system you need your own failure hook or a chaos tool (e.g. toxiproxy per cell); without one, only the static part is possible.
Not verified: real zone outages, gray failures, routing at the edge, moving tenants in live operation.

## Addition 2026-12-27: Operating the cell table (tenant -> cell)
- Sources (read 2026-12-27): AWS Well-Architected, pages [Cell routing](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/cell-routing.html), [Cell migration](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/cell-migration.html), [Resilience of the cell router](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/about-resilience-of-the-cell-router.html), [Router with S3 mapping](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/using-a-compute-layer-like-ec2-ecs-or-eks-and-s3-for-cell-mapping-as-cell-router.html); AWS Builders' Library, [Reliability, constant work](https://builder.aws.com/content/3F05oqNtNUWxHJ5r6L6I2HrH4rI/reliability-constant-work-and-a-good-cup-of-coffee).
- Supported by the sources:
  - The router is the one layer all cells share, so it is a possible total outage. It should be as simple as possible and contain hardly any business logic.
  - AWS example: The control plane writes the mapping to an S3 bucket. Each router keeps it in memory and refreshes it on changes.
  - A move in four steps: clone the data as a non-authoritative copy, make the copy authoritative, redirect from the old location, delete the old data.
  - Network Load Balancers fetch their complete configuration every few seconds, even without changes. So there is no different, untested procedure during an incident.
- Own conclusion, not stated explicitly by the pages read:
  - If the table store fails, the router keeps working with the last valid state. Only new tenants and moves have to wait.
  - Reject an empty or heavily shrunken table instead of loading it.
  - Unknown tenant: return a clear error, never guess a default cell.
  - Every entry carries a version. The old cell rejects writes for moved tenants in case a router still has the old state.
  - Roll out changes to the router and table to a few routers first, and monitor the age of the loaded table.
- When not to use: Without several cells, a column in the tenant table is enough, or nothing at all.
- Search: `rg -n -i "tenant_?(to_?)?cell|cell_?(id|map|table|router)|resolve_?cell|cell_?for|routing_?table" -g "*.{ts,tsx,js,py,go,sql,prisma}" -g "!**/node_modules/**" .`

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Does the router query a central database on every request? | | | Keep the table in memory, refresh it in the background |
| What happens when the table cannot be loaded or is empty? | | | Keep the last valid state, alert |
| What happens with an unknown tenant? | | | Error instead of a default cell |
| Does the old cell reject writes after a move? | | | Check a version or lock per tenant |

Not tested dynamically. `saas-cells.py` only checks the isolation of the cells, not a failure of the table.

Self-assessment (QUALITY.md), old part only: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 1 (two independent sources, but Shopify not reread; AWS "Implementing" pages only seen as a list of titles) = 9/10.
