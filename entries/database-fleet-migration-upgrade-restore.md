# Database operations across many shards: schema rollout, Postgres major version, restore of several stores
One database is an operation. Many databases are a rollout: for hours or days some are done, some are not and one has failed.

- Topic: Running and restoring a fleet of databases. Risk: high (outage, lost writes, used numbers twice, deleted customers back). Keywords: shard, fleet, tenant database, expand contract, canary, wave, lock_timeout, schema drift, pg_upgrade, link, clone, swap, blue/green, logical replication, sequence, analyze, point-in-time recovery, reconciliation, rpo, rto.
- Sources (all read 2026-12-28; PostgreSQL docs for version 19, the current one, compared with 15 to 18 where versions differ):
  - PostgreSQL: pg_upgrade https://www.postgresql.org/docs/current/pgupgrade.html (17: https://www.postgresql.org/docs/17/pgupgrade.html), upgrade methods https://www.postgresql.org/docs/current/upgrading.html, limits of logical replication https://www.postgresql.org/docs/current/logical-replication-restrictions.html, sequences https://www.postgresql.org/docs/current/logical-replication-sequences.html, slots https://www.postgresql.org/docs/current/logical-replication-upgrade.html, `origin` https://www.postgresql.org/docs/16/sql-createsubscription.html, ALTER TABLE https://www.postgresql.org/docs/current/sql-altertable.html, `lock_timeout` https://www.postgresql.org/docs/current/runtime-config-client.html, release notes https://www.postgresql.org/docs/current/release-19.html
  - Knock, "Zero downtime Postgres upgrades", 2023-12-12, https://knock.app/blog/zero-downtime-postgres-upgrades
  - GitLab, "How we upgraded PostgreSQL at GitLab.com", 2020-09-11, https://about.gitlab.com/blog/gitlab-pg-upgrade/
  - Notion, "The Great Re-shard", 2023-07-17, https://www.notion.com/blog/the-great-re-shard (a move to more shards, not a version upgrade)
  - PlanetScale, "Gated Deployments", 2022-09-06, https://planetscale.com/blog/gated-deployments-addressing-the-complexity-of-schema-deployments-at-scale
  - Atlas guide, "Staged Rollout Strategies for Multi-Tenant Schema Migrations", https://atlasgo.io/guides/database-per-tenant/rollout
  - Microsoft, "Manage schema in a SaaS application using the database-per-tenant pattern", https://learn.microsoft.com/en-us/previous-versions/sql/database/saas-tenancy-schema-management?view=azuresql
  - Manouvrier, Pautasso, Rukoz, "Microservice Disaster Crash Recovery: A Weak Global Referential Integrity Management", ICCS 2020, https://pmc.ncbi.nlm.nih.gov/articles/PMC7302836/
  - AWS Well-Architected REL09-BP04 (the page says "for historical reference only"), https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/rel_backing_up_data_periodic_recovery_testing_data.html
  - Stripe: https://docs.stripe.com/api/events/list, https://docs.stripe.com/api/idempotent_requests, https://docs.stripe.com/api-v2-overview
  - Not readable: Instacart's post on Postgres upgrades (HTTP 403).
- Words: **DDL** = commands that change tables, not rows. **WAL** = Postgres's change log. **Slot** = bookmark of a reader in that log; Postgres keeps the log until the reader has it. **Standby** = live copy of a server. **Reflink** = file copy that shares the disk blocks until one side changes. **Replica identity** = how a row is found on the other side, normally the primary key. **Projection** = totals computed from events. **RPO/RTO** = how much data and how much time you may lose.
- Problem: Scripts written for one database assume "before" and "after". A fleet has a long "in between". A restore has the same problem in time: every store comes back to its own moment.
- Summary (core idea): **Keep the truth per shard, move in waves, stop early, and make every step safe to repeat. After a restore, compare the stores with each other and with the outside world.**

**Part 1: schema change over many shards**
  - **Expand, then contract (own summary, close to Stripe's four phases in the related entry on operations).** Add the new form. Write both forms. Fill old rows in small batches that can be repeated (backfill): only rows that are still empty, never overwrite newer values. Compare. Read the new form. Stop writing the old one. Only then remove it.
  - **Shards never finish together.** PlanetScale's gated deployment holds the last step until all shards are ready and still calls the result almost simultaneous, not atomic. Without the gate, shards can finish hours apart.
  - **State per shard.** The version is stored in the shard, in the same transaction as the change (own conclusion). One central "we are at 42" is wrong as soon as one shard fails.
  - **Canary, waves, stop.** Atlas describes a canary group first, then groups that depend on it. By default it stops on an error; the same command run again skips finished databases.
  - **`lock_timeout`.** Most forms of `ALTER TABLE` take the strongest lock. While one waits behind a long query, later queries queue behind it (own explanation). The limit applies to each single attempt to get a lock and is off by default. Set it in the migration session, not for the whole server.
  - **Cheap and expensive changes.** A new column with a constant default is quick. A changing default such as `clock_timestamp()` rewrites the table. Foreign keys and checks (from 18 also not-null) can be added as `NOT VALID` and checked later with `VALIDATE CONSTRAINT` under a weaker lock. Unique and primary keys cannot.
  - **New shards.** Microsoft's example (reference data and an index, not a table change) runs on all tenant databases **and** the template for new ones. Otherwise tomorrow's shard starts old.

**Part 2: Postgres major version**

| Way | Write stop | Way back | Watch out |
|---|---|---|---|
| `pg_upgrade`, copy (default) | Length of the copy | Old cluster unchanged | Needs space for both |
| `pg_upgrade --clone` | Short | Old cluster unchanged | Same file system with reflinks: Btrfs or XFS on Linux, APFS on macOS |
| `pg_upgrade --link` | Short | Until the first start of the new cluster: remove `.old` from `global/pg_control`. After it: **none**, only a backup | Both clusters share the same files |
| `pg_upgrade --swap` (new version 18 or later) | Short, maybe the fastest with many tables | **None** once file transfer begins | Same file system |
| Logical replication, blue/green | Seconds according to the docs | Complete only with reverse replication **and** sequences set on the old side | Copies rows, not the whole database |

  - "Old cluster unchanged" means: without the writes made since the switch (own conclusion).
  - **Not copied by logical replication:** table structure and later DDL, running sequence values, large objects, views, materialized views and foreign tables. `REFRESH SEQUENCES` helps only if the **old** side is 19 or later, has a publication `FOR ALL SEQUENCES`, and the subscription already knows the sequence. Otherwise set them yourself. Knock added 100,000 to each.
  - **Extensions:** install their program files for the new version first; `pg_upgrade` cannot check whether they are binary compatible. Version 19 refuses clusters with certain `btree_gist` indexes on `inet` and `cidr`. `pg_upgrade --check` also runs against the live old server; add the mode, for example `--clone --check`.
  - **Statistics (what the planner needs for fast queries):** to **18 or later**, `pg_upgrade` keeps most of them; run `vacuumdb --all --analyze-in-stages --missing-stats-only`, then `vacuumdb --all --analyze-only`. To **17 or older**, none are kept; run `vacuumdb --all --analyze-in-stages`. With logical replication the new side needs its own `ANALYZE` (own conclusion).
  - **Standbys:** `pg_upgrade` does not run on them. Create them again afterwards, or with link mode follow the `rsync` steps of the docs exactly. Until then there is no failover (own conclusion).
  - **Slots:** `pg_upgrade` carries logical slots and subscriptions only if the **old** cluster is 17 or later. From older ones they are silently left out; plan for change streams.
  - **Practice:** Knock rehearsed several times and paused queries for one second. GitLab kept 4 of 12 nodes on the old version. Notion switched one database after the other.

**Part 3: restore of several stores**
  - **There is no common moment by itself.** The paper shows: independent backups of several services do not add up to a consistent state, links between them break. A snapshot of everything at once is hardly feasible.
  - **Primary and derived (own conclusion).** Primary stores hold facts (shards, files, ledger). Derived stores can be computed again (search index, cache, projections). Restore the first, rebuild the second.
  - **The outside world is not set back.** Payments were taken and mails were sent after your target time. Stripe lists events for up to 30 days. Its API v1 can forget idempotency keys after 24 hours, API v2 after 30 days. Then a repeat counts as new, so an old queue can charge twice (own conclusion).
  - **Measure.** AWS advises regular practice, a check of the content, and measuring from the start of the restore to the end of the check. Below we count from the failure, because customers do (own choice, stricter).

- Decision: `--clone` or copy if the write stop is affordable; logical replication if only seconds are allowed; `--link` or `--swap` only with a tested backup or an untouched replica.
- Rule (order and thresholds are own conclusions from the sources):
  1. If a change goes to many shards, then: canary shard, small wave, rest. Stop at the first failure in a wave.
  2. If a step runs, then in one transaction with its version, or in small steps that can each be repeated. A repeat changes nothing. Commands such as `CREATE INDEX CONCURRENTLY` cannot run in a transaction; look for invalid indexes afterwards.
  3. If shards differ, then only code that supports the lowest and the highest version may run. Check it before each start of the app.
  4. If a shard is behind or failed, then it gets no new tenants.
  5. If the lock limit is hit, then give up, wait and try again. Do not raise the limit during traffic.
  6. If the old form is to be removed, then ask every shard, not the central list: right version, no old code, **zero rows not yet filled**. Do it as a separate rollout with its own canary.
  7. If you change the major version, then rehearse with a copy of the largest shard and note the times. Then upgrade the canary shard and wait at least one full business cycle (own value).
  8. If you switch with logical replication, then in this order:
     - **Before, with writes running:** freeze DDL until the way back is given up (a column added only on the new side stops the reverse direction). On the new side install extensions, then create the structure, then copy the rows. Compare the structure, run `ANALYZE` there.
     - **Write stop:** stop writes. Block the old login for the app and end its open connections. Wait for zero lag. Compare counts. Set the sequences on the new side.
     - **Turn around:** drop the old subscription **with its slot**. Only then start reverse replication with `copy_data = false`, and `origin = none` if the old side is 16 or later. If both directions run without `origin = none`, new rows come back and replication stops with a duplicate key.
     - **Open:** change the route, allow writes.
     - **Going back:** stop writes, **block the app's login on the new side and end its connections**, wait for zero lag, compare counts, **set the sequences on the old side**, drop the reverse subscription with its slot, open the old login, change the route.
     - **Finish:** when you give up the way back, drop the reverse subscription and its slot. Otherwise the slot holds back log without a limit by default.
  9. If you restore, then: stop mails, webhooks, jobs and payments first. Choose **one** target time. Restore primary stores to it next to the damaged ones, never over them.
  10. If files and rows do not match, then mark rows without a file, and move files without a row to quarantine. Do not delete: the row may be the missing part.
  11. If money is involved, then compare with the provider in both directions and add what is missing with its origin. Continue invoice numbers after the highest number ever given out.
  12. If a tenant was deleted after the target time, then delete them again before opening. This needs a deletion list outside the restored database.
  13. If a stream feeds a projection, then start empty and read from the start, or restore the projection together with its position. Never read old events into a newer state.
  14. If all comparisons are clean, then open sending last, item by item against the list of what was already sent. That list comes from the mail provider or the damaged database, never from the restored one. Unknown items go to a person, not to the customer.
- When not to use: With one database and a permitted maintenance window, waves and blue/green are too much; expand and contract, `lock_timeout` and a tested restore are still worth it. Do not use logical replication if you rely on large objects or cannot freeze DDL. If a managed service offers blue/green, use it, but check the same list. If one tenant deleted something by accident, restore aside and copy only that tenant.
- Related: [operations-monitoring-migration-backup](operations-monitoring-migration-backup.md) (a single database), [sharding-replication](sharding-replication.md), [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md) (moving one tenant, deletion), [forgotten-legacy-systems-and-backups](forgotten-legacy-systems-and-backups.md), [saas-cell-architecture-blast-radius](saas-cell-architecture-blast-radius.md), [saga-and-outbox](saga-and-outbox.md), [saas-ledger-double-entry-bookkeeping](saas-ledger-double-entry-bookkeeping.md), [saas-search-tenant-filter-and-reindex](saas-search-tenant-filter-and-reindex.md), [data-warehouse-event-stream-tenant-deletion](data-warehouse-event-stream-tenant-deletion.md).

## Verify
(a) Static (a search without a hit is `unclear`, not `ok`):
```
# 1 Where is the version kept, and what loops over the shards?
rg -n -i 'schema_migrations|schema_version|flyway_schema_history|_prisma_migrations|alembic_version|django_migrations|__drizzle_migrations|databasechangelog|knex_migrations|(each|all|every|over)_?shards?\b|\bfor\b.{0,40}\b(shards?|databases|tenants)\b|\b(shard|database|tenant)\w*\.(each|find_each|map|forEach)\b' -g '!**/node_modules/**' .
# 2 Files that change tables but never set a lock limit (every line is a file to look at; the limit may also be in the runner or the login role)
rg -l -0 -i 'alter\s+table|add_column|op\.(add|alter|drop)_column|addColumn|\balterTable\(|\btable\.(string|text|integer|bigInteger|boolean|timestamp|jsonb?|uuid|foreign|unique|index|drop\w*)\(|migrations\.(AddField|AlterField|RemoveField)' -g '!**/node_modules/**' . | xargs -0 -r rg --files-without-match -i 'lock_?timeout'
# 3 Steps that break the old code or hold the lock for long
rg -n -i 'drop\s+(column|table)|rename\s+(column|to)|alter\s+column\s+.{0,60}\btype\b|set\s+not\s+null|(remove|rename|change)_column|op\.(drop|alter)_column|(drop|rename)Column|(Remove|Rename|Alter)Field' -g '!**/node_modules/**' .
# 3b Index or constraint added in one long step (without CONCURRENTLY or NOT VALID on the same line)
rg -n -i 'create\s+(unique\s+)?index\s+(if\s+not\s+exists\s+)?("?[\w.]+"?\s+)?on\b|add\s+constraint|\badd_(index|foreign_key)\b' -g '!**/node_modules/**' . | rg -v -i 'concurrently|not\s+valid|validate:\s*false'
# 4 Who places a new tenant, and does it ask for the version?
rg -n -i -A10 '(create|provision|place|assign|pick|choose|select|allocate)_?(new_?)?(tenant|shard|workspace|organi[sz]ation|database)\w*\s*(=\s*)?(async\s*)?(function\s*)?\(' -g '!**/node_modules/**' .
# 5 Upgrade scripts: mode, sequences, statistics, way back
rg -n -i --hidden 'pg_upgrade|--(link|clone|swap)\b|(create|alter|drop)\s+(publication|subscription)|pglogical|setval\(|refresh\s+sequences|vacuumdb|analyze-(only|in-stages)|blue.?green' -g '!.git' -g '!**/node_modules/**' .
# 6 Restore: one target time, comparison, stopped sending, measured times
rg -n -i --hidden 'recovery_target_(time|lsn|name)|point.?in.?time|\bpitr\b|restore-db-(instance|cluster)-to-point|pg_restore|quarantine|reconcil|\b(rpo|rto)\b|(pause|hold|disable|stop)_?(mails?|webhooks?|outbox|sending|jobs)' -g '!.git' -g '!**/node_modules/**' .
```
SQL, read-only, on the primary, once **per shard and database** (a role with `pg_monitor`; to see sequence values it also needs `SELECT` on them):
```sql
select current_database() as db, current_setting('server_version') as version, current_setting('lock_timeout') as lock_timeout_of_this_session;
-- limits stored for a role or database (a limit set inside the migration script is not visible here)
select coalesce(r.rolname, 'all roles') as role, s.setconfig from pg_db_role_setting s left join pg_roles r on r.oid = s.setrole;
-- leftovers of a failed rollout: must be empty
select 'invalid index' as what, indexrelid::regclass::text as name from pg_index where not indisvalid
union all select 'constraint not validated', conrelid::regclass::text || '.' || conname from pg_constraint where not convalidated;
-- what logical replication does not carry, or carries only with more work
select 'no replica identity' as what, c.oid::regclass::text as name from pg_class c join pg_namespace n on n.oid = c.relnamespace
 where c.relkind in ('r','p') and n.nspname not in ('pg_catalog','information_schema') and n.nspname not like 'pg_toast%'
   and (c.relreplident = 'n' or (c.relreplident = 'd' and not exists (select 1 from pg_index i where i.indrelid = c.oid and i.indisprimary)))
union all select 'unlogged, view or foreign table', c.oid::regclass::text from pg_class c join pg_namespace n on n.oid = c.relnamespace
 where (c.relpersistence = 'u' and c.relkind = 'r' or c.relkind in ('m','f','v')) and n.nspname not in ('pg_catalog','information_schema')
union all select 'sequence at ' || coalesce(last_value::text, '? (unused, or no right to read it)'), format('%I.%I', schemaname, sequencename) from pg_sequences
union all select 'large objects', count(*)::text from pg_largeobject_metadata having count(*) > 0
union all select 'extension ' || extversion, extname from pg_extension;
-- tables that were never analyzed on this side (after a switch: only tables you know to be empty; after pg_upgrade: every table until --analyze-only has run)
select relid::regclass as never_analyzed, n_live_tup from pg_stat_user_tables where last_analyze is null and last_autoanalyze is null;
-- slots: how far is the reader behind, and how much log is held back for it?
select slot_name, active, pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn) as lag_bytes,
       pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn) as held_back_bytes from pg_replication_slots;
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Version per shard, compared with the router's list (rule 1, 3) | | | Version table per shard, nightly comparison |
| Stop at the first failure, repeat is harmless, `lock_timeout` set (1, 2, 5) | | | Fixed waves, `SET lock_timeout` in the runner |
| New tenants and new shards only on the target version (4) | | | Filter in placement, template in the rollout list |
| Rows not yet filled = 0 on every shard before removal (6) | | | Count query per shard |
| Upgrade and way back rehearsed, times noted (7, 8) | | | `switch.json` filled in at every rehearsal |
| One target time; files, payments, deletions, mails compared (9 to 14) | | | Four lists, `restore.json` |
| RPO and RTO measured, from failure to finished check | | | Note four times in the next practice |

(b) Dynamic. The script checks **your own lists** (offline, it never connects to a database). Get the form with `example`, fill it from the SQL above, your router, the file store and the provider's export:
```
python3 tests/db-fleet.py example versions > fleet.json     # also: switch, restore. Made-up data, replace all of it
python3 tests/db-fleet.py versions fleet.json               # RESULT: ok | gap | unclear (exit 0 | 1 | 2)
python3 tests/db-fleet.py switch switch.json
python3 tests/db-fleet.py restore restore.json
python3 tests/db-fleet.py selftest
```
A missing section, `null` or an unfinished rollout is `unclear`. An empty list too, unless `confirmed_empty` names it, because a failed export also looks empty. Take `expected_shards` from another source than the migration tool, otherwise a forgotten shard stays invisible. A sequence that was never used is `0`. As a way back only a rehearsed reverse replication that also sets the sequences counts. Two strict points: `restored_to` must equal the target to the second, and a sequence that counts down is reported as behind. `restore` compares IDs and amounts, not file contents.

`selftest` runs a **simulation** (SQLite files as shards) with 41 built-in flaws. Each must be found alone, and the correct variant must be clean. It shows the order of steps, not how PostgreSQL behaves.

Observed on 2026-12-28 on temporary PostgreSQL **16.15** servers with tiny data:
- All SQL above runs. `lock_timeout` ended a waiting `ALTER TABLE`. An aborted `CREATE UNIQUE INDEX CONCURRENTLY` leaves an invalid index.
- Without setting the sequence, the first insert on the new side failed with a duplicate key.
- Rule 8 between two servers, including going back: no row lost, no circle. A forgotten job could still write to the new side until its login was blocked, which is why that step is in the rule.
- `pg_upgrade` from 16 to 16: after `--clone` the old server started again; `--link` renamed its `pg_control`; no statistics were carried over.

Not verified: `pg_upgrade` between two different major versions, `--swap`, standbys, PostgreSQL 17 to 19 in practice (only their docs), `REFRESH SEQUENCES`, replication between different versions, times and lock behavior with large data, tools of managed services, MySQL, a real restore over several stores, file contents and checksums. Whether stopped jobs, webhooks and payments really stay quiet must be tested in your own system.

Score (QUALITY.md): 9/10, second independent review (first round 7.5/10, both 2026-12-28); its remaining small points were fixed afterwards and not reviewed again.
