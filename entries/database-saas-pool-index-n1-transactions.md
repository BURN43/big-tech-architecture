# Databases in SaaS operations: connection pool, indexes, N+1, transactions, deadlocks, long transactions
- Topic: Keeping a Postgres database behind a SaaS stable and fast. Risk: high (total outage through pool exhaustion or locks, slow pages). Keywords: pgbouncer, pool, max_connections, transaction-pooling, n+1, index, explain, seq-scan, isolation, read-committed, serializable, deadlock, lock_timeout, statement_timeout, idle_in_transaction, prisma, query_wait_timeout
- Sources (all read on 2026-12-26, only the pages named; the PostgreSQL docs were "current" = version 19 according to the page header):
  1. PgBouncer "Features", https://www.pgbouncer.org/features.html and "Configuration", https://www.pgbouncer.org/config.html
  2. PostgreSQL docs "Transaction Isolation", https://www.postgresql.org/docs/current/transaction-iso.html and "Explicit Locking" (section Deadlocks), .../explicit-locking.html
  3. PostgreSQL docs "Client Connection Defaults" (timeouts), .../runtime-config-client.html; "Using EXPLAIN", .../using-explain.html; "Indexes: Introduction", .../indexes-intro.html
  4. Prisma docs "Query optimization and performance" (n+1), https://www.prisma.io/docs/orm/prisma-client/queries/query-optimization-performance
  No company case study read (vendor docs); field reports from large operators on pool outages are not documented here.
- Summary (own words):
  - PgBouncer has three modes: session (the connection belongs to the client until the end, all Postgres features work), transaction (connection only during a transaction, breaks session features "by design" (according to the table, among others `SET`/`RESET`, `LISTEN`, `PREPARE`, session advisory locks, `LOAD`)), statement (autocommit only). Prepared statements work in transaction mode only with `max_prepared_statements` not equal to 0. About 2 kB of memory per client connection: many clients, few real server connections.
  - `default_pool_size` is 20 per user/database pair. `query_wait_timeout` is set to 120 s; with 0 a client waits in the queue without limit. `reserve_pool_*` allows additional connections when a client waits too long. Consequence: without a time limit, "pool full" turns into a queue that makes all pages hang.
  - N+1: one more query per result row (Prisma docs: GraphQL resolver per user). Remedy: one query with `include`/JOIN (`relationLoadStrategy: "join"`) or batched with `in`.
  - Index: without an index, Postgres must read the whole table row by row (Seq Scan). `EXPLAIN` shows the plan; `EXPLAIN ANALYZE` really executes the query, so check write queries inside a transaction with ROLLBACK.
  - Isolation: the default is Read Committed (each query sees the state at its start; repeated reads can differ). Serializable and Repeatable Read can abort with a serialization error; the docs require repeating the whole transaction.
  - Deadlock: two transactions each hold a lock and want the other's. Postgres detects this and aborts one. Best defense according to the docs: always take locks in the same order. Otherwise, whoever waits for a lock waits without limit; do not leave transactions open while waiting for user input or external systems.
  - Safety switches (each default 0 = off): `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout`. An open, idle transaction holds locks and prevents cleanup (vacuum). The docs advise against setting `statement_timeout` globally in `postgresql.conf`; set it per role/session instead.
- Decision/Rationale: The scarce resource is the database connection. Every second a connection waits for something else (external API, user, loop with 51 queries) costs throughput for everyone.
- Decision rule: Many instances/serverless against Postgres: put a pool in front (PgBouncer or a provider pool), keep the pool size small (rule of thumb 2 to 4 times the DB's core count, own assumption, unverified). Set timeouts for query, lock and idle transaction per role. List endpoints: measure the number of queries per request, the goal is constant instead of growing with n. Locking several rows = fixed order (e.g. sort by ID). Never make external calls inside a transaction.
- When not to use: No transaction pooling if the app uses session advisory locks, `SET`/`RESET`, `LISTEN`, `PREPARE`, `WITH HOLD` cursors or `LOAD` (according to the "SQL feature map" table on the PgBouncer page, "Never" in transaction mode). Serializable only where a retry wrapper exists. No index on every column (each index costs write time; no number for this in the sources). Solving N+1 with a JOIN can become larger than several queries for very wide relations: measure.

## Verify
**(a) Static.** Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 Pool size and wait time, new client per request
rg -n 'connection_limit|pgbouncer=true|\bpool\b|\bmax:|PrismaClient\(|createPool|Pool\(|create_engine|pool_size|max_overflow|pool_timeout' -g '*.{ts,js,py,yml,yaml,prisma}' .
# 2 The same in .env files; -o shows only the parameter, not the password
rg -n -o --hidden --no-ignore '(connection_limit|pool_timeout|connect_timeout|statement_timeout)=[0-9]+|pgbouncer=true' -g '.env*' -g '!**/node_modules/**' -g '!**/.git/**' .
# 3 Query in a loop, suspected N+1
rg -n 'for \(.*of .*\)|\.map\(async|forEach\(async|for .* in .*:' -A3 -g '*.{ts,tsx,js,py}' . | rg 'findUnique|findFirst|findMany|\.get\(|execute|query\('
# 4 Relations loaded in batches
rg -n 'include:|select:|relationLoadStrategy|joinedload|selectinload|select_related|prefetch_related' -g '*.{ts,tsx,js,py}' .
# 5 Existing indexes against the filters in use
rg -n '@@index|@@unique|@unique|@id|CREATE (UNIQUE )?INDEX|index=True|db_index' -g '*.{prisma,sql,py}' .
rg -n 'where:|filter\(|WHERE' -g '*.{ts,tsx,js,py,sql}' .
# 6 Transaction scope and locks
rg -n '\$transaction|\bBEGIN\b|transaction\.atomic|session\.begin|isolationLevel|FOR UPDATE|ORDER BY' -g '*.{ts,tsx,js,py,sql}' .
# 7 Time limits in code, SQL and configuration
rg -n 'statement_timeout|lock_timeout|idle_in_transaction_session_timeout' -g '*.{ts,js,py,sql,conf,yml,yaml,tf,prisma}' .
```
Reading guide:
- On 1: new `PrismaClient` per request (Next.js dev hot reload!)? On 5: does every frequent filter/sort column (above all `tenantId`, foreign keys, `createdAt`) have an index?
- On 6: does the transaction contain `fetch(`, `axios`, `await sleep` or email delivery? Are locks taken in sorted order?
- Against your own development DB: `EXPLAIN (ANALYZE, BUFFERS) SELECT ...` with data of realistic size; `SELECT pid, state, now()-xact_start FROM pg_stat_activity WHERE state LIKE 'idle in transaction%';`

- Result table (fill in, "ok" without evidence = only read):

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| One client/pool per process, pool size set deliberately, sum of all instances below `max_connections` | | file:line, `SHOW max_connections` | singleton, set `connection_limit` |
| Wait time for a pool connection limited (`pool_timeout`, `query_wait_timeout`) | | configuration | time limit 1 to 5 s, fast 503 |
| Pool mode fits the app (transaction pooling only without session features, prepared statements) | | PgBouncer config, `pgbouncer=true` | session mode or remove the features |
| List endpoints: constant number of queries (no N+1) | | query counter/log, test `tests/db-saas.py` | `include`/JOIN/`in` |
| Filter and sort columns indexed (tenant, foreign keys) | | `EXPLAIN` without Seq Scan on a large table | `@@index([tenantId, createdAt])` |
| No external calls/waiting inside a transaction | | code of the transactions | move the call before or after the transaction |
| Multi-row locks in a fixed order; serialization errors are retried | | code, error handling (SQLSTATE 40001/40P01) | sort by ID, retry loop |
| `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout` set per role | | `ALTER ROLE ... SET` or config | set values per role |

- Dynamic (local, Python 3; SQLite fixture plus, if `initdb`/`psql` are available, a temporary real Postgres): `python3 tests/db-saas.py selftest` starts `tests/fixtures/db_saas_server.py` as `bad`/`good` and checks 5 points: queries per list (N+1, real counter via SQLite trace: bad 51, good 1), index according to the query plan (bad `SCAN users`, good `SEARCH ... USING INDEX`), pool wait time with a full pool (bad 2.6 s wait and 200, good 503 after 0.5 s), connection during an external call (15 reports: bad 1.8 s, good 0.6 s), deadlock (SIMULATED with Python locks: bad two 500s, good two 200s). Then `pgdemo` on a real Postgres 16: opposite order produces "deadlock detected", same order does not, `idle_in_transaction_session_timeout` terminates an idle transaction. Run 2026-12-26: bad 5 of 5 gap, good 5 of 5 ok, pgdemo ok. Your own test server: `python3 tests/db-saas.py http://127.0.0.1:PORT` (endpoints see fixture; the query count comes via the header `X-Query-Count`). Output ends with `RESULT: ok` or `RESULT: gap`.
- Not checked: real PgBouncer (not installed, the pool in the fixture is a semaphore), isolation level anomalies (only read), index drawbacks under write load, migrations with locks (see `operations-monitoring-migration-backup`), replication/lag (see `github-freno-replication-lag-throttling`), real load, Prisma/Django-specific behavior beyond the docs.
- Self-assessment against QUALITY.md: 1 source read 2, 2 core idea with numbers 2 (20, 120 s, 2 kB, measurements), 3 rule + when not to use 2 (pool rule of thumb marked as unverified), 4 checks 2, 5 source diversity 1 (four vendor docs, no operator case study) = 9/10, honestly 8.5.
