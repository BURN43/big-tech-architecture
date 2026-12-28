# Operations: monitoring/SLO/health checks, migrations without downtime, backup with a restore test
- Topic: Does anyone notice in time that the app is broken? Can database changes be rolled out without an outage? Can you really get to the data after a loss? | Risk: high | Keywords: slo, sli, error budget, burn rate, golden signals, healthz, readyz, liveness, readiness, expand contract, migration, backup, restore, pg_dump
- Sources (all read on 2026-12-26, own summary):
  1. Google, SRE Book, "Monitoring Distributed Systems", https://sre.google/sre-book/monitoring-distributed-systems/
  2. Google, SRE Workbook, "Alerting on SLOs", https://sre.google/workbook/alerting-on-slos/
  3. Kubernetes docs, "Configure Liveness, Readiness and Startup Probes", https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/
  4. Stripe, "Online migrations at scale", https://stripe.com/blog/online-migrations
  5. GitLab, "Postmortem of database outage of January 31", https://about.gitlab.com/blog/postmortem-of-database-outage-of-january-31/ (2017)

## Summary
- Measure at least the four "golden signals" (Google): latency (successful and failed requests separately), traffic, error rate (including a 200 with wrong content), saturation (how full the scarcest resource is). Averages deceive, use distributions (percentiles). Only alert humans on symptoms that affect users; too many alerts get ignored (SRE Book).
- SLO alert (Workbook): example SLO 99.9% over 30 days = 0.1% error budget. A short window (10 min) alerts too often; "burn rate" (how fast the budget is consumed) with two windows is better. Example: page someone when the burn rate is 14.4 over both the last hour and the last 5 minutes; that corresponds to 2% of the monthly budget. The short window makes the alert go quiet soon after the problem ends. I did not check further levels in the source text.
- Health vs. readiness (Kubernetes): Liveness probe failed → the container is restarted. Readiness probe failed → no traffic, but no restart (e.g. while loading large data or when a dependency is missing). A startup probe protects slow-starting apps. Consequence: dependency checks belong in readiness, not in liveness (otherwise restarts although the process is healthy; this conclusion is my inference from the docs).
- Migrations without downtime (Stripe): four phases: 1) write to the old and new table, 2) move all reads to the new one (compare the results of both paths with GitHub's Scientist), 3) write only to the new one, 4) remove the old one. Fill in old data with a background job (backfill). This is the expand/contract pattern (first expand, then switch over, finally remove); the name does not come from the Stripe text.
- Backup (GitLab 2017): After the data directory on the primary server was deleted by accident, the daily `pg_dump` backups turned out to be empty: the bucket was empty because `pg_dump` 9.2 ran against a 9.6 database and failed. Error mails were rejected because of missing DMARC, so nobody saw them. What remained was an LVM snapshot from about 6 hours earlier; copying during the restore took around 18 hours because of slow staging disks. GitLab names the root cause: no owner who regularly tests backups.

## Decision / rationale
- One SLO per service and an alert on burn rate instead of single CPU/error spikes; dashboards show the four signals.
- Two endpoints: `/healthz` (process is alive, without the database) and `/readyz` (database, cache, warm-up phase).
- Never make a schema change in one step that breaks old and new code at the same time: first expand (new column nullable), then let the code write twice/switch over, then remove.
- A backup only counts as existing once a restore into a fresh environment has been tested and an alert for a missing backup is in place.
- When not to use: A hobby project needs no burn rate alerts; an uptime check plus error tracking plus a tested backup are enough. Short planned maintenance windows are allowed if users accept them.
- Unverified: concrete alert thresholds apart from the example read (14.4×); how long migrations took at other companies.

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 Health and readiness endpoints
rg -n -i 'healthz?\b|readyz|readiness|liveness|HEALTHCHECK' -g '*.{ts,js,py,yml,yaml,json,toml}' -g '*Dockerfile*' .
# 2 Does liveness depend on the database: read the handler, then search for queries
rg -n -B2 -A12 'health' -g '*.{ts,js,py}' .
rg -n 'prisma\.\$queryRaw|SELECT 1|db\.execute|redis\.ping' -g '*.{ts,js,py}' .
# 3 Metrics and tracing: library, then usage
rg -n 'prom-client|prometheus|opentelemetry|@sentry|statsd|datadog|dd-trace|structlog' -g 'package.json' -g 'pyproject.toml' -g 'requirements*.txt' .
rg -n '/metrics|Histogram|Counter|Gauge' -g '*.{ts,js,py}' .
# 4 Alerts and SLO defined
rg -n -i --hidden '\bslo\b|burn|alert|pagerduty|opsgenie' -g '*.{yml,yaml,json,md,tf}' -g '!**/node_modules/**' -g '!**/.git/**' .
# 5 Migrations: dangerous steps, then how they are started
rg -n -i 'DROP COLUMN|DROP TABLE|\bRENAME\b|ALTER COLUMN .* (SET NOT NULL|TYPE|SET DATA TYPE)|ADD COLUMN .*NOT NULL|drop_column|drop_table' -g '**/migrations/**/*.{sql,py}' -g '**/alembic/**/*.py' .
rg -n --hidden 'migrate (deploy|dev)|alembic upgrade' -g 'package.json' -g '*Dockerfile*' -g '**/.github/**' -g '*.sh' .
# 6 Index without a lock: matches without CONCURRENTLY lock large tables
rg -n -i 'CREATE (UNIQUE )?INDEX' -g '**/migrations/**/*.sql' .
# 7 Backup jobs
rg -n -i --hidden 'pg_dump|pg_basebackup|backup|snapshot|\bwal\b' -g '*.{sh,yml,yaml,tf,json,md}' -g '!**/node_modules/**' -g '!**/.git/**' .
# 8 Restore tested, no match is a gap here
rg -n -i --hidden 'restore|recovery' -g '*.{sh,yml,yaml,md}' -g '!**/node_modules/**' -g '!**/.git/**' .
# 9 Compare the version with the database version
pg_dump --version
```
Reading guide: for 2, database queries belong in readiness, not in liveness; for 4, no match = unclear (possibly in the provider's dashboard); for 6, Prisma does not generate `CONCURRENTLY` by itself, adapt the SQL; for 7, are there error notifications and an alert for a *missing* backup?; for 8, look for the date of the last test in the runbook; for 9, see the GitLab mistake.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Liveness without dependencies, readiness with database | | | separate into two endpoints |
| 4 signals measured (requests, errors, latency, saturation) | | | metrics library + `/metrics` |
| Alert on symptom/SLO, not on single values | | | one alert "error rate > x for y min" |
| Destructive migration separate from the code release | | | first expand, remove later |
| Backup job reports errors and a missing backup | | | alert on "no backup in 25 h" |
| Restore test documented with a date | | | monthly test into a fresh DB |

**(b) Dynamic** (local only): `tests/health-readiness.sh BASE_URL` with a test hook that simulates the database outage (`DB_DOWN`/`DB_UP`, POST). Checks: with a healthy app, liveness and readiness return 200; on a DB outage liveness stays 200 and readiness becomes something other than 200; `/metrics` contains requests, errors, latency, saturation.
- Trial run: `python3 tests/fixtures/ops_server.py bad 19320` / `good 19321`. Result on 2026-12-26: bad = `RESULT: gap` (liveness depends on the DB, readiness always 200, no metrics), good = `RESULT: ok`.
- Limits: Without a DB hook in your own project the script only checks the healthy state and reports the rest as unclear. Migrations without downtime and backup/restore are NOT tested dynamically (static only); a restore test needs a real database and belongs in its own test environment.
- See also: restoring to a point in time (PITR) in [forgotten-legacy-systems-and-backups](forgotten-legacy-systems-and-backups.md).
