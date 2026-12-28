# Scaling a database (replication, federation, sharding)
- Sources for the main part:
  1. donnemartin/system-design-primer, chapter "Database", https://github.com/donnemartin/system-design-primer, read 2026-12-26 (sharding section; replication and federation only skimmed). Teaching material.
  2. PostgreSQL docs "Hot Standby", https://www.postgresql.org/docs/current/hot-standby.html, read 2026-12-28 (in part)
- Problem: A database hits read, write or size limits.
- Core idea: Replication (master-slave, master-master) spreads reads and raises availability. Federation splits by function into several databases. Sharding splits data of the same type across several databases: less load per shard, smaller indexes, and a shard failure affects only a part. Drawbacks: application logic and queries become more complicated, data can be unevenly distributed (redistribution is costly, consistent hashing helps), joins across shards are hard, more hardware. Shopify's experience (see saas-multitenancy.md): sharding alone lowers resilience if actions run across all shards.
- **Read replica trap:** It lags measurably behind (PostgreSQL calls the state "eventually consistent"). Anyone who has just saved and then reads from the replica may see the old state. Solution: read from the primary for a short time after writing (own conclusion). Long queries on the replica can be cancelled if they get in the way of replay.
- Rule: Order: indexes and queries, then cache, then read replicas, then federation, sharding last.
- When not to use: Below a few million rows and without a measured bottleneck.
- Check in your own code:
  1. Measured slow queries and missing indexes first (`EXPLAIN`).
  2. Can read load be separated from write load (replica URL in the configuration)?
  3. Does a table grow without limit (logs, audit, raw webhook data)? Cleanup or archive rule?
  4. Foreign keys and joins across tenants that make later sharding harder?
```zsh
print -- '# 2 Replica used, and does anyone read from it right after writing?'
rg -n -i 'read_?replica|replica_?url|readonly_?url|withReplicas|\$primary' -g '!node_modules' .
print -- '# 3 Tables that only grow, and their cleanup rule'
rg -n -i '(create table( if not exists)?|model|class|create_table|pgTable\() *[^ ]{0,20}(log|audit|event|webhook)' -g '!node_modules' .
rg -n -i 'retention|deleteMany|delete from|pg_cron|DETACH PARTITION' -g '!node_modules' .
```
  In the test database: `select relname, seq_scan, idx_scan, n_live_tup from pg_stat_user_tables order by seq_tup_read desc limit 10;` Many `seq_scan` on large tables means: index first, then talk about scaling. Dynamic: `python3 tests/db-saas.py selftest`.

## Addition 2026-12-27: Partitioning, synchronous standby, shard router
- Sources (read 2026-12-27, in part): PostgreSQL, partitioning https://www.postgresql.org/docs/current/ddl-partitioning.html and standby https://www.postgresql.org/docs/current/warm-standby.html ; AWS RDS Multi-AZ https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html ; Vitess https://vitess.io/docs/overview/whatisvitess/ ; Citus https://docs.citusdata.com/en/stable/sharding/data_modeling.html ; Notion, field report https://www.notion.com/blog/sharding-postgres-at-notion

**Partitioning (one database, table in pieces)**
- Core idea: A large table is split, for example by month. The main gain is cleanup: detaching or dropping an old month is fast and avoids the `VACUUM` load of millions of single `DELETE` statements. Queries only get faster if they filter by the partition key.
- Rule: Only when the table is very large (rule of thumb from the PostgreSQL docs: larger than the server's memory) or old data must be removed regularly (logs, events, audit).
- Traps: Primary key and UNIQUE must contain the partition column, so "event ID is unique" no longer holds across all months. A normal table cannot simply be converted. If the partition for the next month is missing, the insert fails: create it in advance and set an alert.
- When not to use: small tables, or queries that almost always lack the partition key.

**Synchronous standby in another zone (no data loss on failover)**
- Core idea: PostgreSQL replicates **asynchronously** by default. If the primary fails, the last confirmed writes are missing. In synchronous mode the commit waits for the standby: loss only if both fail at the same time, and the price is at least one network round trip per write.
- Trap: If the **only** synchronous standby fails, all commits hang. So use two candidates of which one is enough (`synchronous_standby_names = 'ANY 1 (…)'`).
- Rule: Payments, permissions and contracts synchronous across zones, relax unimportant writes per transaction (`synchronous_commit`). Across regions usually asynchronous, see [saas-multi-region-failover](saas-multi-region-failover.md). With RDS Multi-AZ with one standby, that standby is synchronous but does not answer reads: it is insurance, not capacity.
- A standby is not a backup: an accidental `DELETE` is replicated too.

**Shard router (who knows where tenant X lives?)**

| Way | How | Fits when |
|---|---|---|
| In the app | Table or calculation rule tenant → shard in your own data access layer | one codebase, full control wanted (Notion) |
| Vitess (MySQL) | VTGate proxy routes queries, a directory service knows the location | MySQL, many services access it |
| Citus (Postgres) | Extension distributes tables by a column | Postgres, `tenant_id` in every table |

- Notion: The key is the workspace, 480 **logical** shards on 32 databases. This way whole shards can be moved later without recalculating. The triggers were a `VACUUM` backlog and an imminent transaction ID overflow, not slow queries. Migration: double-write, backfill, compare, switch over.
- Citus: The tenant ID belongs in every table, including child tables, and small shared tables are copied everywhere. Timestamps are not suitable as a distribution key.
- Rule: Today, `tenant_id` in every table and every query, a router only once a bottleneck has been measured. An unknown tenant means an error, never a default shard (own conclusion).

**Check in your own code**
```zsh
print -- '# 1 Partitions and how new ones are supplied'
rg -n -i 'PARTITION (BY|OF)|pg_partman|DETACH PARTITION' -g '!node_modules' .
print -- '# 2 Mass deletion by age, candidate for partitions'
rg -n -i 'delete from .*(created_at|timestamp|occurred)' -g '!node_modules' .
print -- '# 3 Synchronous or asynchronous?'
rg -n -i 'synchronous_(commit|standby_names)|multi_az|availability_type' -g '!node_modules' .
print -- '# 4 Routing: is there a default shard?'
rg -n -i 'shard|create_distributed_table|vtgate|vschema' -g '!node_modules' -g '!*.lock' .
```
In a test database: `select application_name, sync_state from pg_stat_replication;` shows `sync`, `quorum` or `async`.
- Not verified: no local test with real replication or partitions was run. Only the Vitess overview was read, cost and operational effort of Vitess and Citus are unverified.
