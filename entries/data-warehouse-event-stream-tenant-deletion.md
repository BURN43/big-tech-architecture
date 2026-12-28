# Data warehouse from the event stream: load correctly, separate tenants, really delete

- Topic: Analytics database next to the production database | Risk: high | Keywords: data warehouse, event stream, CDC, ELT, BigQuery, Snowflake, Databricks, tenant isolation, row access policy, GDPR, deletion, tombstone, replay, time travel
- Sources (all read on 2026-12-27, long pages in parts, own summary):
  1. Google BigQuery, applying changes (CDC): https://docs.cloud.google.com/bigquery/docs/change-data-capture
  2. Google BigQuery, row-level security: https://docs.cloud.google.com/bigquery/docs/row-level-security-intro and best practices: https://docs.cloud.google.com/bigquery/docs/best-practices-row-level-security
  3. Google BigQuery, many tenants: https://docs.cloud.google.com/bigquery/docs/best-practices-for-multi-tenant-workloads-on-bigquery and time travel: https://docs.cloud.google.com/bigquery/docs/time-travel
  4. Snowflake, Time Travel: https://docs.snowflake.com/en/user-guide/data-time-travel , Fail-safe: https://docs.snowflake.com/en/user-guide/data-failsafe , row policies: https://docs.snowflake.com/en/user-guide/security-row-intro , sharing: https://docs.snowflake.com/en/user-guide/data-sharing-secure-views
  5. Databricks, implementing deletion obligations (as of 2026-12-23): https://docs.databricks.com/aws/en/security/privacy/gdpr-delta
  6. Confluent, Kafka log compaction: https://docs.confluent.io/kafka/design/log_compaction.html

## Summary

- **What for?** Large analytics queries slow down the production database. So changes flow through the event stream into a second store. This is a **complete second copy of the customer data**, with the same obligations.
- **Order does not come for free:** Unless told otherwise, BigQuery takes the change that **arrived** last. A late arrival then overwrites the newer state. The remedy is a sequence number sent along (`_CHANGE_SEQUENCE_NUMBER`); the larger one wins.
- **Duplicates are normal:** A stream delivers again after disruptions. Databricks removes duplicates by key. If you only add up while loading, you count revenue twice.
- **Tenant isolation, from strong to weak:** separate data area per tenant (Google names one dataset per tenant as the standard for SaaS), separate tables, row filters on a shared table.
- **Row filters have pitfalls:** In BigQuery they are lost **without a message** when a table is replaced (`CREATE OR REPLACE TABLE`, `WRITE_TRUNCATE`). Many transformation runs work exactly this way. The duration and cost of a query can reveal whether other tenants' rows exist. Google advises using them only within your own organization. In Snowflake, row policies do not prevent inserts.
- **Deletion has several stages:** Row gone does not mean data gone.

| Location | What remains after deletion? |
|---|---|
| Event stream (Kafka) | old events until retention or compaction takes effect; deletion markers themselves disappear after 24 hours by default |
| Raw layer and derived tables | everything, if only the main table is cleaned |
| BigQuery | 7 days of time travel (configurable from 2 to 7), then 7 days of fail-safe (fixed) |
| Snowflake | 1 day of Time Travel (0 to 90 depending on the plan), then 7 days of Fail-safe (fixed) |
| Databricks | old files until `VACUUM` (default 7 days), with deletion vectors `REORG … APPLY (PURGE)` first |

- **Resurrection:** A consumer that lags behind by more than the marker period never sees the deletion. Reloading from old events brings deleted data back. That is why Databricks controls deletions through a table of deletion requests and works layer by layer, including the source.

## Decision / Rationale

1. **Load only what is needed.** A fixed list of allowed fields. Password hashes, tokens and free text stay out. What is not there, nobody has to delete.
2. **Every event carries** event ID, tenant, key, sequence number from the source. The key in the warehouse is always **tenant + ID**. Put incomplete events in quarantine with an alert, do not discard them silently.
3. **Customers never see the warehouse directly.** Queries go through a dedicated service that takes the tenant from the session. Separate the internal analytics project from customer analytics, with separate access for each purpose.
4. **Choose the isolation:** a few large customers or a contract that requires separation: one area per tenant. Many small ones: a shared table with a filter in the service, a row policy as a second safety net, a test after every rebuild.
5. **Deletion list as gatekeeper:** tenant, ID, sequence number of the deletion, no content. Every load run and every replay checks against it. It lives longer than the oldest loadable source (own conclusion).
6. **Recompute derived tables,** do not patch them by hand. Deadline communicated to the customer = run time + time travel + fail-safe, so with BigQuery defaults up to 14 days after the deletion run (own calculation).
7. **Reconcile daily:** count and highest sequence number per tenant against the source.

- **When not to use:** As long as analytics on a read replica is fast enough, do not build a warehouse. No warehouse for decisions that must be correct immediately (account balance, permissions): it lags behind.
- **Unverified/gap:** Whether fail-safe days legally count as "deleted" is not settled: ask your data protection officer. No costs compared. No field report from a SaaS read, only vendor documentation. ClickHouse, Redshift and Postgres as a warehouse not read.
- Related: [event-streaming-kafka](event-streaming-kafka.md), [saga-and-outbox](saga-and-outbox.md) (producing events safely, CDC), [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md), [saas-multitenancy](saas-multitenancy.md), [security-encryption-kms](security-encryption-kms.md)

## Verify

**(a) Static:** in the project folder, and also in the folder with the transformations.

```zsh
print -- '# 1 Is there a warehouse, and who loads it?'
rg -n -i 'bigquery|snowflake|databricks|redshift|clickhouse|duckdb|\bdbt\b|airbyte|fivetran' -g '!node_modules' -g '!*.lock' .
print -- '# 2 Tables are replaced: row policies still there afterwards?'
rg -n -i 'create or replace table|WRITE_TRUNCATE|materialized *[=:] *.?table' -g '!node_modules' .
rg -n -i 'row access policy|row_access_policy|FILTER USING' -g '!node_modules' .
print -- '# 3 Order and duplicates while loading'
rg -n -i '_CHANGE_SEQUENCE_NUMBER|MERGE INTO|ON CONFLICT|dropDuplicates|row_number\(\)|QUALIFY' -g '*.sql' -g '*.py' -g '*.ts' -g '!node_modules' .
print -- '# 4 All fields taken over unchecked?'
rg -n -i 'select \*|JSON\.stringify\((row|event|user)\)|json\.dumps\((row|event|user)' -g '*.sql' -g '*.py' -g '*.ts' -g '!node_modules' .
print -- '# 5 Does deletion reach the warehouse?'
rg -n -i 'tombstone|deletion_request|deletion_list|erasure|gdpr|VACUUM|APPLY \(PURGE\)' -g '!node_modules' .
print -- '# 6 Retention in stream and history'
rg -n -i 'retention\.ms|cleanup\.policy|max_time_travel_hours|DATA_RETENTION_TIME_IN_DAYS' -g '!node_modules' .
```

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Fixed field list, no secrets loaded | | load job | list instead of `select *` |
| Key is tenant + ID | | table definition | extend the key, reload |
| Sequence number decides, not arrival | | merge statement | send the sequence number along |
| Row policy checked after every rebuild | | test in the transformation run | query as another tenant after the run |
| Tenant comes from the session | | analytics service | ignore the parameter |
| Deletion runs through raw, main and derived tables | | deletion job with date | create a deletion list |
| Replay checks the deletion list | | load job | filter before writing |
| Reconciliation with the source and alert | | log | daily run |

**(b) Dynamic, local only:** [tests/warehouse-stream.py](../tests/warehouse-stream.py) with [model](../tests/fixtures/warehouse_model.py) (sqlite in memory).

```zsh
python3 tests/warehouse-stream.py selftest
```

Checked: duplicate, late arrival, same customer number for two tenants, event without a tenant, field that is not approved, query without a tenant or with another tenant, rebuild, deletion in four layers, replay afterwards, tenant that has cancelled.

For real data without access to the warehouse: `reconcile SOURCE.csv WAREHOUSE.csv DELETED.csv` compares two exports that contain only identifiers and reports missing, duplicate, outdated, surplus and undeleted records.

Trial run 2026-12-27: bad 15 of 20 checks as gap, good 0. The reconciliation detected all five kinds of error.

**Not checked dynamically:** real BigQuery, Snowflake, Databricks or Kafka, real row policies, time travel and fail-safe, load and cost. The model shows the rules, not the behavior of a product.

Score according to QUALITY.md from an independent review (review round 6, 2026-12-28): 9/10.
