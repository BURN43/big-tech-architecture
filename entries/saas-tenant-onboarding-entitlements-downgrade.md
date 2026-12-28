# Tenant lifecycle: create a customer account, features per plan (entitlements), downgrade without data loss

- Topic: A tenant (customer account) from signup to plan change | Risk: high (half-created accounts, unpaid features, deleted customer data) | Keywords: tenant onboarding, provisioning, signup, slug, subdomain, workspace, entitlement, plan, pricing, grandfathering, override, seats, limit, quota, downgrade, upgrade, read-only
- Sources (all read 2026-12-28, own summary; 1 to 8 are documentation or posts by the vendor):
  1. AWS Partner Network blog, "Tenant Onboarding Best Practices in SaaS with the AWS Well-Architected SaaS Lens" (2023-09-26): https://aws.amazon.com/blogs/apn/tenant-onboarding-best-practices-in-saas-with-the-aws-well-architected-saas-lens/
  2. Microsoft, Azure Architecture Center, "Tenant life cycle considerations in multitenant solutions" (updated 2026-11-16): https://learn.microsoft.com/en-us/azure/architecture/guide/multitenant/considerations/tenant-life-cycle and, in part, "Considerations for multitenant control planes": https://learn.microsoft.com/en-us/azure/architecture/guide/multitenant/considerations/control-planes
  3. Stripe docs, "Entitlements" (API variant): https://docs.stripe.com/billing/entitlements.md?dashboard-or-api=api
  4. Chargebee docs, "Grandfathering Entitlements": https://www.chargebee.com/docs/billing/2.0/entitlements/grandfathering-entitlements
  5. GitHub docs, "Impact of changing your plan on billing": https://docs.github.com/en/billing/concepts/impact-of-plan-changes and "Downgrading your account's plan": https://docs.github.com/en/billing/how-tos/manage-plan-and-licenses/downgrade-plan
  6. GitLab docs, "Free tier user and group limits": https://docs.gitlab.com/user/free_user_limit/ and "Read-only namespaces and projects": https://docs.gitlab.com/user/read_only_namespaces/
  7. Stigg, "How to gate end-user access to features" (2023-06-18; the company sells an entitlement product): https://dev.to/getstigg/how-to-gate-end-user-access-to-features-shortcomings-of-plan-identifiers-authorization-feature-flags-38dh
  8. PostgreSQL 19 docs, "Index Uniqueness Checks" and "Explicit Locking" (row locks): https://www.postgresql.org/docs/current/index-unique-checks.html, https://www.postgresql.org/docs/current/explicit-locking.html

## Problem

- **Signup:** Creating a customer touches several systems. If one step fails, a half tenant stays behind: a name without an owner, or an owner without a database.
- **Plans:** `if plan == "pro"` is copied into many files. One route is forgotten, and every price change needs a code change.
- **Downgrade:** The customer has 5 projects, the new plan allows 2. Nobody decided what happens with the other 3.

## Core idea

### 1. Creating a tenant is a small workflow with a state

- **What the sources say:** One mechanism runs all steps, for self-service and for the sales team. The steps are: tenant ID and data, first admin user, resources depending on the plan, billing. The billing step can run asynchronously (source 1). Any step can fail, and events can arrive twice, late or in the wrong order. The state of the subscription and the state of the tenant are two different things. For a failed step you can retry, continue, or hand it to a person (source 2).
- **States** (own conclusion): `pending` -> `active` or `failed`; `failed` -> `pending` on retry. Only `active` accepts logins and work. Set `active` last, in one write, after a check that data store and owner exist.
- **Retry:** The signup request has an idempotency key. The same key continues the same tenant. The same key with other data is refused. Each step first looks whether its result exists, then creates it. Do not store a failure as the final answer, otherwise the retry never helps. If the answer to a repeat contains a login token, as in the fixture, then the key is as valuable as a password: make it long and random, and let it expire (own conclusion).
- **Half tenants:** A job looks for tenants that stay `pending` or `failed` too long. It retries, then alerts, then cleans up and releases the name.
- **Unique name:** Reserve the name with a unique index on the lower-case form. PostgreSQL makes a second insert wait for the first transaction and then reports the violation. Its docs say that there is no obvious way to avoid the race unless the check is part of the insert (source 8). A `SELECT` before the `INSERT` is only a hint for the form. Also keep a list of reserved names (`www`, `api`, `admin`).
- **First owner:** The signup creates exactly one owner. Everybody else comes by invitation: one use, bound to the address, with an expiry date. The limit is checked again when the invitation is **accepted**, not only when it is sent. An invitation never changes the role of an existing member. Otherwise an owner who accepts an invitation to their own address becomes a normal member, and the tenant has no owner. The first owner must confirm their address before inviting others, otherwise anybody can open an account in someone else's name (own judgement; not in the test).
- **Region and shard:** Ask for the region before data is created, because the customer may have rules about data location (source 2). The system chooses the shard inside the region and stores both in the tenant catalogue. An unknown region is an error, never a silent default. Moving later is a project of its own: [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md).

### 2. One question in the code: may this tenant do this?

The code asks `can(tenant, "reports")` or `limit(tenant, "projects")`. Only this one function knows plans. The check concerns **whether** a customer has access, not **why** (source 7). It runs on the server; hiding a button is not a check.

| | Question | Belongs to | Who changes it |
|---|---|---|---|
| Feature flag | Is the code switched on? | release | engineering |
| Entitlement | Did the customer buy it? | tenant, contract | product, sales, billing |
| Permission | May this person do it? | user in the tenant | the customer's admin |

Source 7 checks in the order flag, entitlement, permission. All three must say yes. Keep them apart: an admin on the free plan does not get a paid feature, and a member on the paid plan may not change the plan.

- **Catalogue as data:** `plan`, `version`, `features`, `limits`. A published version never changes. The tenant stores plan **and version**.
- **Old customers:** A new version applies to new customers. Existing ones keep theirs until you move them on purpose; Chargebee offers exactly this choice (source 4). Careful with Stripe: a change to the features of a product reaches **existing** subscriptions at the start of their next billing period (source 3). If old customers should keep the old set, use a new product or your own versions (own conclusion).
- **Exceptions per customer:** a separate row with feature or limit, reason, author and end date. Do not create a new plan for each large customer. Result = plan version, then the exceptions that are still valid.
- **Limits under load:** Count and insert must be one step. Otherwise two requests both see 4 of 5, and both add one. This is called a race. A lock prevents it: the second request waits until the first is finished. Either lock the tenant row, count, insert, commit, or raise a counter with a condition. Always compare with `>=`. With `==`, a tenant with 5 of 2 gets through without a limit.
- **Cache:** Store the result in your own database; Stripe recommends keeping entitlements internally (source 3). If you add a cache, clear it on every plan change, and give it a short lifetime as a safety net. Write down the longest delay; the test allows 1 second. Do not put the plan in a login token: it stays old until the token is renewed (source 7). For limits, count in the database, not in the cache.
- **Lost messages:** Stripe sends the full list on each change, with at most 10 entries in the message; the rest must be fetched (source 3). Compare your copy with billing regularly.
- **Billing unreachable:** Normal requests never call billing. They read the last known state. It stays valid until the end of the paid period plus a fixed grace period (7 days in the fixture, own choice). After that the free plan applies and data stays readable. Unknown never means "everything allowed", and it never means "locked out at once".

```sql
-- name: the index decides, not a SELECT before it
CREATE UNIQUE INDEX tenant_slug ON tenant (lower(slug));
-- one address, one membership
CREATE UNIQUE INDEX member_email ON member (tenant_id, lower(email));
-- seat: one request per tenant at a time
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT id FROM tenant WHERE id = $1 FOR NO KEY UPDATE;
INSERT INTO member (tenant_id, email)
  SELECT $1, $2 WHERE (SELECT count(*) FROM member WHERE tenant_id = $1) < $3;   -- 0 rows = limit reached
COMMIT;
```

This works only with `READ COMMITTED`, the PostgreSQL default. With `REPEATABLE READ` the count uses an old view of the data. That is why the first line sets the level. `FOR NO KEY UPDATE` is enough here. `FOR UPDATE` would also hold up inserts into other tables that point to the tenant.

Own measurement on 2026-12-28 with PostgreSQL 16, limit 3, 12 simultaneous requests:

| Isolation level and lock | Seats given out |
|---|---|
| `READ COMMITTED` with lock (3 runs) | 3, 3, 3 |
| `REPEATABLE READ` with lock (3 runs) | 12, 11, 12, **without any error** |
| `SERIALIZABLE` with lock (1 run) | 1; the other 11 requests failed with an error and would need a retry |
| `READ COMMITTED` without lock (2 runs) | 12 and 3: it depends on timing, so one good run proves nothing |

The second name `ACME` next to `acme` was refused, and so was the same address with other capitalization.

The lock helps only if **every** way to add a member uses it: invitation, SCIM, import, support tool.

### 3. A downgrade takes away options, never data

- **When:** At GitHub an upgrade applies immediately. A downgrade or cancellation applies at the end of the current billing cycle. Removed seats stay usable until then too, unless access is revoked by hand (source 5). Store the open change as `pending: {to, at}`. Until then the customer can cancel it.
- **Preview:** GitHub shows the features that will be lost before the confirmation (source 5). Also show numbers: "5 projects, 2 allowed; 3 people, 2 seats", the date, and what will happen (own addition).
- **Above the limit:** Existing things stay. New ones are blocked. GitLab.com sets private groups with more than 5 users on the free plan to read-only. The customer gets out by removing members or buying a plan (source 6).
- **Choose per limit** (own conclusion): block new items if the old ones cost you little. Read-only if every write costs you money. Reading, exporting, deleting and paying must always work. Otherwise the customer cannot fix the problem.
- **Seats above the limit** (own conclusion): Remove nobody automatically, because the system cannot know who is important. Block new invitations and old open ones. Let the owner choose. If you must restrict after a deadline, set people to read-only and never the last owner.
- **Data of a lost feature:** Hide it, keep it. GitHub shows the cost of the other way: a downgrade from Enterprise Cloud disables the SAML settings, and the customer has to set them up again later (source 5).
- **Way back:** An upgrade opens everything at once. This works only if nothing was deleted. Decide in advance whether a returning customer gets the old or the current plan version.
- **Deleting:** Only by a separate retention rule with notice and deadline. Source 2 says not to delete immediately on suspension or cancellation, unless contract or law requires it.

## Decision rule

- If signup touches more than one system, then store a state and an idempotency key, and make every step repeatable.
- If a second place in the code asks for a plan name, then build the central function now and move both places.
- If you change what a plan contains, then publish a new version and decide openly what happens to existing customers.
- If a limit counts something, then count and insert under one lock and compare with `>=`.
- If a customer is above the new limit, then block new items and show the way out. Do not delete.
- **Order for a small team:** unique index and state first, then the central check, then the downgrade rules. An external entitlement product only when sales changes plans often (own judgement).

## When not to use

- One plan and no limits: one `active` flag is enough. Still use the unique index.
- Everything about a new tenant is rows in one database: one transaction creates tenant and owner together. You need no workflow, only the idempotency key. Send the email afterwards ([saga-and-outbox](saga-and-outbox.md)).
- Few customers set up by hand: Microsoft calls a full control plane possibly unnecessary below 10 tenants, but wants a process and a central list anyway (source 2).
- Limits that protect the servers (requests per second) are something else: [saas-noisy-neighbor-tenant-quotas](saas-noisy-neighbor-tenant-quotas.md).
- Billing by usage without a hard limit: [saas-metering-usage-billing](saas-metering-usage-billing.md).

**Gaps in the sources:** The AWS SaaS Lens itself was not read, only the AWS post about it. A field report from a company that runs its own entitlement system was not found; one post (arnon.dk) refused automated reading. No source gives a number for the cache delay or the grace period.

Related: [subscription-billing-state-machine-dunning-proration](subscription-billing-state-machine-dunning-proration.md), [idempotency](idempotency.md), [workflow-orchestration](workflow-orchestration.md), [feature-flags-and-canary-release](feature-flags-and-canary-release.md), [permissions-roles-and-escalation](permissions-roles-and-escalation.md), [saas-scim-user-provisioning](saas-scim-user-provisioning.md), [saas-multitenancy](saas-multitenancy.md), [saas-cell-architecture-blast-radius](saas-cell-architecture-blast-radius.md)

## Verify

**(a) Static:** in the project folder. No hit = `unclear`, not `ok`. A hit is a place to read, not yet a gap.

```zsh
print -- '# 1 Plan names spread over the code (more than one file = candidate for a gap)'
rg -n -i "plan(_?(id|name|type|key))?\b[\"')\]]* *(={2,3}|!==?|in\b)|\.includes\([^)]*plan|\b(is|has)_?(pro|premium|paid|enterprise|business)\b|case [\"'](free|pro|team|business|enterprise)[\"']|\b(tier|price_?id|product_?id|lookup_?key)\b[\"')\]]* *(={2,3}|!==?)|switch *\([^)]*(plan|tier)|\[[^\]]*\.(plan|tier)\]" -g '!node_modules' .
print -- '# 2 Is there one central check?'
rg -n -i 'entitle|(has|can_?use|require|check)_?(feature|limit|quota)|feature_?gate' -g '!node_modules' .
print -- '# 3 Count, then insert: is there a lock or a conditional update around it?'
rg -n -i -C 4 '\.count\(|count\(\*\)' -g '!node_modules' . | rg -i 'seat|member|project|limit|for (no key )?update|isolation|transaction|advisory'
print -- '# 4 Limit compared with equality (lets everything through once the tenant is above it)'
rg -n -i '(count|used|usage|length|total)\)? *={2,3} *[a-z_.]*(limit|max|quota|seats)' -g '!node_modules' .
print -- '# 5 Tenant creation: state, steps, unique name'
rg -n -i '(create|provision|onboard|register|setup)_?(tenant|org|organi[sz]ation|workspace|account|team)|(tenant|org|workspace).*(pending|provisioning|failed)' -g '!node_modules' .
rg -n -i '(slug|subdomain).*(unique)|unique.*(slug|subdomain)' -g '!node_modules' .
print -- '# 6 Plan stored in a token or session (arrives late)'
rg -n -i '(jwt|token|session|claims).*(plan|entitle|features)' -g '!node_modules' .
print -- '# 7 Downgrade: is anything deleted nearby?'
rg -n -i -A 6 'downgrade|subscription\.(updated|deleted)|plan_?change' -g '!node_modules' . | rg -i 'downgrade|delete|remove|destroy|truncate|revoke'
```

Run once on 2026-12-28 against a small made-up sample (TypeScript, Python, Prisma, SQL): every search found its planted line. In `rg`, `-A` and `-C` show only nearby lines, so a deletion in a called function stays invisible.

**(b) Result table**

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Tenant has a state, only `active` can be used | | | status column, check at login |
| Signup can be repeated with the same key, every step too | | | idempotency key, "exists?" before each step |
| Stuck signups are found | | job, alert | query on `pending` older than one hour |
| Name unique in the database, lower case, reserved list | | migration | unique index on `lower(slug)` |
| Unknown region is an error, region and shard stored | | | validate against the list |
| Invitation: one use, bound to address, expires, limit checked on accept, role of a member unchanged | | | check in the accept route |
| Plan names only in one place | | | function `can()` / `limit()` |
| Every way to a paid feature is checked (API, export, job, webhook) | | list of routes | check in the service, not in the page |
| Plan versions, old customers unchanged | | | `plan_version` at the tenant |
| Exceptions with reason and end date | | | table `entitlement_override` |
| Count and insert under one lock, `>=` | | | lock on the tenant row, `READ COMMITTED` |
| Delay after a plan change known and short | | measured value | clear the cache on change |
| Billing down: last known state, with an end | | | store `paid_until`, grace period |
| Downgrade at period end, can be cancelled, preview with numbers | | | `pending` change, preview route |
| Nothing deleted on downgrade, reading, export, deleting possible | | | remove the delete, block new items only |
| Plan changes and exceptions in the audit log | | | add the entry |

**(c) Dynamic, local only:** [tests/saas-entitlements.py](../tests/saas-entitlements.py) with [fixture](../tests/fixtures/entitlements_server.py). The contract and the test hooks (clock, billing on/off, failing step) stand at the top of the fixture.

```zsh
python3 tests/saas-entitlements.py selftest
python3 tests/saas-entitlements.py http://127.0.0.1:PORT     # your test system, exit 0 ok, 1 gap, 2 unclear
```

- **Signup:** repeat, same key with other data, same name six times at once, capitalization, reserved name, unknown region, failure at the data step and at the owner step, repeat after each.
- **Entitlements:** second route, plan from a header, simultaneous projects and seats, a project deleted by another tenant, invitations (twice, other address, expired, own address of the owner), exception for one customer and its end, new catalogue version (at once and after the renewal), delay after an upgrade, billing down for a moment, 1 day after the paid period and for 60 days.
- **Downgrade:** preview, member without the owner role, not before the period end, cancelling, effect after the period end, data and members kept, new items blocked, old invitation, back below the limit, way back up with all data and all members.

Trial run 2026-12-28: 43 flaws, each started alone and found by its own check; the good server passes all 65 checks. Time about 6 seconds. If the server refuses the invitation needed for the seat check and nothing else is wrong, the result is `unclear`.

**Not verified dynamically:** a real billing provider and its messages, payment before an upgrade, stuck signups and cleanup, email delivery and address confirmation, expiry of the idempotency key, feature flags, moving between plan tiers with own infrastructure, a race between two servers (the fixture is one process), an upgrade in the same second as the period end, audit log, background jobs that use paid features. The hooks do not exist in most projects; without them the test reports `unclear`.

Self-assessment per QUALITY.md: sources 2, core idea 2, decision rule 2, checks 1 (the test needs the contract and test hooks), variety of sources 1.5 (eight publishers, but almost only vendor documentation) = 8.5/10. An independent review on 2026-12-28 gave 8/10; the second round, after the fixes, gave 8.5/10.
