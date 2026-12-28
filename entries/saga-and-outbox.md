# Consistency across several services (saga) and reliable event sending (transactional outbox)
- Sources (read 2026-12-26):
  1. Chris Richardson, "Pattern: Saga", https://microservices.io/patterns/data/saga.html (page shows copyright 2026, no original date)
  2. Chris Richardson, "Pattern: Transactional outbox", https://microservices.io/patterns/data/transactional-outbox.html (no date on the page)
  3. Microsoft Azure Architecture Center, "Saga distributed transactions pattern", https://learn.microsoft.com/en-us/azure/architecture/patterns/saga (no date)
  4. Microsoft, "Transactional Outbox pattern with Azure Cosmos DB", https://learn.microsoft.com/en-us/azure/architecture/databases/guide/transactional-outbox-cosmos (only introduction/problem read)
- Problem: Every service has its own database, and one business action (order + credit limit + payment) touches several. Two-phase commit is often unavailable or unwanted. In addition, changing the database AND sending a message is not atomic. If the service crashes in between, the event is missing or it is sent without a commit.
- Core idea (own words):
  - Saga: A sequence of local transactions; if a step fails for business reasons, compensating transactions undo the previous steps. Two ways: choreography (each service reacts to events) or orchestration (a coordinator sends commands). Richardson's example: an order is created as `PENDING`, the customer service reserves credit, the order becomes `APPROVED` or is rejected. Azure: pivot step = the point of no return; everything after it must be retryable (idempotent). Drawbacks: no automatic rollback, no isolation (parallel sagas see intermediate states), hard to debug, and compensation can fail too. The client needs a way to get the result (response after completion, polling `GET /orders/{id}` or a callback).
  - Outbox: The message is written to an outbox table in the SAME database transaction; a separate "message relay" reads it and sends it to the broker (log tailing or polling). Guarantee: sent if and only if committed; order is preserved. Price: the relay can send twice, so receivers must be idempotent (store message IDs, see idempotency.md).
- Decision rule: If a business action changes several databases/services and no distributed commit is possible, use a saga; few steps: choreography, many steps/branches: orchestration (see workflow-orchestration.md). If a service has to change the DB and send an event, use an outbox instead of "save first, then send".
- When not to use: Everything in one database/one service (a normal transaction is enough). Actions that must be strictly consistent immediately (a saga only provides eventual consistency, without isolation; own conclusion). An outbox without idempotent receivers only produces double effects.
- Unverified / gap: No field report with numbers (throughput, error rates) read; the sources are pattern descriptions. Cosmos article only partly read.
- Check in your own code:
  1. Multi-step flows (order, donation, payment+email+booking): is there a state such as `PENDING`/`FAILED` and a way back for each step? (`rg -n -i 'pending|compensat|rollback|refund' .`)
  2. Is a message/email/webhook sent after `db.commit` without an outbox? (`rg -n -i 'publish|send_?(e?mail|message)|resend|inngest|queue\.add|enqueue|producer\.send|perform_later|\.delay\(|fetch\(' .` near transactions). A crash in between = gap.
  3. Is there an `outbox` table or an equivalent, and who reads it, with retries?
  4. Do receivers process events idempotently (stored event ID)? Related to idempotency.md check 5.
  5. Which step is the pivot (e.g. money charged)? Are all steps after it retryable?
  6. Can the client see the final state (polling/webhook/status endpoint)?

## Addition 2026-12-27: CDC, reading changes directly from the database log
- Sources (read 2026-12-27, in part): Debezium for PostgreSQL https://debezium.io/documentation/reference/stable/connectors/postgresql.html and Outbox Event Router https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html ; PostgreSQL, Logical Decoding https://www.postgresql.org/docs/current/logicaldecoding-explanation.html
- Core idea: Instead of constantly polling the outbox table, a tool reads along in the database's change log (WAL). A bookmark in the database (replication slot) remembers how far it has got.
- **The biggest danger is the slot:** If the reader stops, the database keeps retaining the log until the disk is full. A forgotten slot can thus bring down the **production database**. Delete unused slots, alert on lag.
- Duplicates remain: After a crash, events are sent again. Receivers still need an event ID.
- Deletions: `REPLICA IDENTITY` determines how much of the old record is in the event. By default it is only the primary key. Debezium then also sends a deletion marker (tombstone) for Kafka.
- Switching to the standby: Slots only move along from PostgreSQL 17 on, and only if configured. Otherwise there is a risk of a gap in the stream.

| Approach | For | Against |
|---|---|---|
| Poll the outbox | simple, no new system | small delay, constant queries |
| CDC on the outbox table | business events, hardly any database queries | operate a slot and a tool |
| CDC on all tables | fits warehouse and search, no app code needed | receivers depend on the internal table structure, new sensitive columns flow along |

- Decision rule: Start with an outbox and polling. Use CDC when measured delay or query load is a problem or a warehouse is being fed. For other services, always capture only the outbox table, with a fixed column list (the last clause is an own conclusion).
- When not to use: Nobody monitors the slot, or the database provider does not allow logical replication (look it up first, not checked here).
- Check in your own code:
```zsh
print -- '# 1 CDC in use, and which tables?'
rg -n -i 'debezium|wal2json|pgoutput|logical_replication|wal_level|CREATE PUBLICATION|table\.include\.list' -g '!node_modules' .
print -- '# 2 All tables captured? Safeguard against a full disk?'
rg -n -i 'FOR ALL TABLES|max_slot_wal_keep_size|idle_replication_slot_timeout|REPLICA IDENTITY' -g '!node_modules' .
print -- '# 3 Slots monitored?'
rg -n -i 'pg_replication_slots|confirmed_flush_lsn' -g '!node_modules' .
```
  In the test database: `select slot_name, active, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) from pg_replication_slots;` A slot with `active = f` and growing size is a gap.
- Limit on disk space ([PostgreSQL, replication](https://www.postgresql.org/docs/current/runtime-config-replication.html), read 2026-12-28): Without `max_slot_wal_keep_size`, a slot may retain an unlimited amount of log (default -1). With a limit, PostgreSQL deletes files that are still needed, and the receiver may then be unable to continue reading. `idle_replication_slot_timeout` invalidates slots that have been unused for a long time (only from PostgreSQL 18 on, off by default). Consequence: set a limit **and** warn beforehand, then reload from scratch (own conclusion).
- Not verified: no real Debezium or slot run. For loading into the warehouse, including duplicate and deletion tests, see [data-warehouse-event-stream-tenant-deletion](data-warehouse-event-stream-tenant-deletion.md).
