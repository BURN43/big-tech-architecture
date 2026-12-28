# Reference architecture "Ultra-SaaS"

**This is a map for learning, not a building plan.** It shows a very large setup with cells, shards and a second region. Its 83 components only pay off with very high load and several teams. Begin with [Start small](#1-start-small) and add a part only when you hit the limit that it solves.

Numbers such as limits, RPO and RTO are yours to set. Where this page gives an example, it says so.

| Question | Section |
|---|---|
| What does a new SaaS need? | [1. Start small](#1-start-small) |
| How does the large setup fit together? | [2. Overview and cells](#2-overview-and-cells) |
| What happens on a request, login, payment? | [3](#3-request), [4](#4-login), [6](#6-payment) |
| How do database, queues and workers scale? | [5](#5-database), [7](#7-async) |
| What if a region fails? | [8. Outage](#8-outage) |
| How is customer data deleted? | [9. Privacy](#9-privacy) |

**How to read the pictures:** Thick = main path. Thin = the caller waits. Dashed = runs later. The colors show the area.

## 1. Start small

![What a new SaaS needs](diagrams/start-small.png)

The table [At the start or only at scale](#at-the-start-or-only-at-scale) says when each further part is worth it.

## 2. Overview and cells

![Overview](diagrams/overview.png)

A **cell** is a complete copy of the product for a group of customers. Each customer belongs to exactly one cell. If a cell fails or a release breaks it, only its customers notice.

| Own copy in every cell | Shared by all cells |
|---|---|
| BFF, core services, audit log | Edge, gateway, webhook receiver, cell table |
| Subscriptions, metering, invoices, payment service | Identity, sessions, limit counters, support access |
| Cache, database shards, search index, files | Ledger, reconciliation, data warehouse |
| Webhook inbox, outbox, event stream, queues, workers, scheduler | Privacy service, operations, backup, second region |

Rules:

- Cells never call each other and share no database, queue or cache. Cells that share one database are only for show.
- Shared parts can still take everyone down. Keep them small, run them in several zones and release them in steps.
- If the ledger is down, the cells keep working. Events wait in the stream and are posted later.
- Releases go cell by cell, starting with the smallest one.
- The cell table also holds the region in which a customer's data must stay.

More: [cells](entries/saas-cell-architecture-blast-radius.md), [noisy neighbors and quotas](entries/saas-noisy-neighbor-tenant-quotas.md).

### Everything in one picture

[Full architecture](diagrams/ultra-saas-full.png): all 83 components and the most important connections as 82 lines. In the [HTML version](diagrams/ultra-saas-full.html), clicking a box lists all its connections. GitHub only shows the code of HTML files, so download the file and open it in a browser. Source of all 223 connections: [ultra-saas.mmd](diagrams/ultra-saas.mmd).

## 3. Request

![One request](diagrams/flow-request.png)

<details>
<summary><b>The same as a sequence</b></summary>
<br>

```mermaid
sequenceDiagram
  participant B as Browser/App
  participant E as CDN + Gateway
  participant A as Token check
  participant S as Backend
  participant D as DB/Redis
  B->>E: Request (WAF)
  E->>A: Check signature, expiry, session
  A-->>E: Identity + tenant
  E->>E: Rate limit per tenant, pick the cell
  E->>S: Request with tenant context
  S->>S: Check role and tenant again, check quota
  S->>D: One transaction with tenant filter: data, audit entry, outbox event
  S-->>B: Response (correct cache headers, consistent error format)
```

</details>

**Audit log:** a table in the same shard as the data. The entry is written in the same database transaction as the change. If the entry cannot be saved, the change does not happen. This applies to:

- users: added, changed, locked
- roles and permissions
- subscriptions and manual changes to payments

Some actions happen outside this database: refunds at the provider, support access, releases, deletion of customer data. Here the entry with the intent is saved first, then the action runs, then the result is added.

Logins are the exception: they live in the identity DB, so their entries are added afterwards if the audit log is down.

## 4. Login

![Login and password reset](diagrams/flow-login.png)

The auth service first checks the password against the hash in the identity DB. Only then does the second factor follow, and its data comes from the same database.

The reset email goes through the outbox of the identity DB. Identity is shared, so its relay looks up the cell and sends the event to the message queue there. The event contains no link and no token. The link is created only when the email is sent, so it never sits in a stream, a queue or a log.

## 5. Database

![Database scaling](diagrams/database-scaling.png)

**Order, cheapest step first:** 1. index and query, 2. connection pooler, 3. cache, 4. read replicas, 5. partitioning, 6. sharding. Standby and backup do not belong in this list: they protect against outages and add no performance.

The entry `sharding-replication` lists index, cache, read replicas, federation, sharding. Pooler and partitioning are added here.

### Who talks to Redis? (decide by task)
| User | Purpose | If Redis fails | Entry |
|---|---|---|---|
| Gateway | Rate limit counters | Depends on risk: login fail-closed, normal API fail-open | rate-limiting, redis-operations-eviction-persistence-outage |
| Auth | Sessions, reset tokens, MFA codes with TTL | Login does not work. Without persistence, all sessions are lost | audit-log-sso-and-sessions |
| API | Read cache | fail-open, straight from the DB (protect against a stampede) | caching, instagram-promise-cache-thundering-herd |
| Quotas | Counters per tenant | throttle conservatively | saas-noisy-neighbor-tenant-quotas |
| Jobs | Queue | Jobs wait, the outbox in the DB protects against loss | slack-job-queue-capacity-headroom, saga-and-outbox |

Cache and queue belong in separate Redis instances: cache with `allkeys-lru`, queue with `noeviction`.

## 6. Payment

![Payment](diagrams/flow-payment.png)

**When a posting fails:**

1. The ledger holds the event with its event ID and raises an alert. Other accounts go on.
2. Somebody fixes the cause, for example a missing account.
3. The same event is posted again. The event ID prevents a double posting.
4. The month is closed only when no posting is held and the reconciliation shows no open difference.

Never skip an event and never change an existing posting. A correction is a new posting. If the ledger is down as a whole, events wait in the stream. Its retention must therefore be longer than your longest expected outage. More: [ledger](entries/saas-ledger-double-entry-bookkeeping.md).

## 7. Async

![Async](diagrams/async.png)

- **Separate pools:** payments, messages, customer webhooks and other jobs each have their own queue, workers and dead letters. A flood in one does not block the others.
- **Limits per tenant:** workers take jobs in turn from all customers, with a maximum of running jobs for each. Customer webhooks also have a limit per target server.
- **Everything through the outbox:** also reset emails, invoices and reminders. A direct call to the email service is lost if the process stops at the wrong moment.
- **Duplicates are normal:** the relay can send an event twice. Every receiver remembers the event ID, and saves it together with the result. If it is saved before the work is done, a crash or missing data loses the event for good.

More: [background jobs](entries/background-jobs-retry-poison-dlq-idempotency.md), [saga and outbox](entries/saga-and-outbox.md).

## 8. Outage

![A region fails](diagrams/flow-outage.png)

The second region is a warm standby: it receives copies but serves no customers. Geo routing does not fit here, because it would send users to a region that cannot save anything. DNS is switched by hand as the last step.

**Set two numbers first, for each kind of data:**

| Number | Meaning | What it decides |
|---|---|---|
| RPO | How much data may be lost, in minutes | How far a copy may run behind. If one is further behind, the switch needs explicit approval |
| RTO | How long until it works again | How much must already run in the second region |

An RPO of zero is not possible with asynchronous copies. It needs synchronous copies to another region, which makes every write slower.

**What the copies do not solve:**

- Shards, identity DB, ledger and webhook inbox can be at different points in time. After the switch, compare them: payments without a posting, users without a tenant, rows without a file.
- Sessions, event stream, queues and cache are not copied. Users log in again. Queues are rebuilt from the outbox and the webhook inbox, so keep outbox rows for longer than the RPO plus the time of an outage.
- Receivers can only drop duplicates if the list of processed event IDs was copied too. Keep it in the database, not in Redis. A few emails can still go out twice.
- Webhooks that were confirmed with 2xx but not yet copied do not come back by themselves. The runbook therefore has its own step: the payment service re-reads the payments from the provider before customers come in.

**Practise it** at fixed dates and measure the real RPO and RTO. A plan that was never tested is a guess. More: [second region](entries/saas-multi-region-failover.md), [GitHub 2018](entries/github-2018-failover-region-boundary.md), [restore of several stores to one moment, upgrades, migrations across shards](entries/database-fleet-migration-upgrade-restore.md).

## 9. Privacy

Customer data is in more places than the database. The privacy service keeps the list of places and works through it for every request to delete or export.

| Place | Delete | Note |
|---|---|---|
| Database shards, identity DB | Delete rows or remove the personal parts | Per tenant and per user |
| Files, search index, cache | Delete | Search and cache are easily forgotten |
| Data warehouse, event stream | Delete or let it expire | Keep personal data out of events where possible |
| Logs, telemetry | Let it expire | Do not log personal data in the first place |
| Email, AI and other providers | Delete through their interface | Needs a list of all providers |
| Ledger, invoices | Remove names where allowed, keep the rest | Legal duties to keep records come first. Ask a tax adviser or lawyer |
| Audit log | Keep, with IDs instead of names | It also proves the deletion |
| Backups, second region | Copies follow. Backups expire | After every restore or region switch, run all later deletions again |

- **Retention:** every type of data has a limit and somebody responsible for it. An automatic job deletes what has expired.
- **Location:** the cell table holds the region per customer. Copies, backups, logs and providers must follow it too, not only the main database. Shared services also hold customer data: identity, ledger and warehouse then need a separate copy for each location.

More: [data location, export, deletion](entries/saas-data-residency-export-deletion-migration.md), [GDPR](entries/privacy-gdpr-cookies-consent.md), [warehouse](entries/data-warehouse-event-stream-tenant-deletion.md). This is not legal advice.

## Security

For each layer, the security map shows the attack (bold) and the protection below it. "Covered" means: this knowledge base has an entry for it, independently rated at least 8 out of 10. It says nothing about any specific product.

The [full architecture](diagrams/ultra-saas-full.png) shows the protection components as red boxes. Map to open in a browser: [HTML file](diagrams/security-map.html).

<details>
<summary><b>Show the security map</b></summary>
<br>

[![Attack and protection per layer](diagrams/security-map.png)](diagrams/security-map.png)

</details>

## At the start or only at scale

Own assessment based on the entries, not a measurement.

| Area | At the start | Only at scale, and how to tell |
|---|---|---|
| Edge | CDN and WAF as a managed service, one load balancer | Second region as a warm standby: see Operations. Geo routing only when several regions serve customers at the same time |
| Gateway | Token check, limit and webhook receiver as part of the app | Separate gateway and BFF: several services or frontends with different needs |
| Identity | Managed login service or a proven package, MFA, permission check in code on every request | SSO and SCIM: when business customers require it. Separate permission service: when many services need the same rules |
| Services | One app, two instances | Separate services, autoscaling: when load varies a lot. Cells: when an outage must no longer affect everyone |
| Database | One Postgres with index, pooler, backup and tested restore | Steps in [Database](#5-database), each only when the previous one is not enough |
| Redis | One instance with `noeviction` and expiry times, if needed at all | Separate instances: as soon as the cache fills the memory |
| Async | Outbox table, one queue, workers, dead-letter queue | Separate queues and worker pools: as soon as one kind of work delays another. Event stream: from several independent readers. Data warehouse: when analytics slow down the database |
| Money | Managed billing system, verified webhooks, re-reading status, regular reconciliation | Own metering and ledger: for usage-based billing or credits |
| Security | Check secrets and packages in the build, encrypt backups, block internal addresses as soon as customers provide their own URLs | Dedicated support access: as soon as employees need to access customer data. Attack detection: when someone actually handles the alerts |
| Operations | Logs with request ID, few alerts, secrets outside the code, rollback | Canary, SLOs, second region: when an outage costs more than the setup |
| Privacy | List of all places with customer data, a tested way to delete and export, retention limits, one known storage location | Own privacy service: when deleting by hand takes too long. Several regions: when customers require a storage location |
