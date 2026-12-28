# Datadog: metrics vs. logs, cardinality, tenant isolation in the event pipeline (Husky)
- Topic: How an observability vendor deals with high cardinality and noisy tenants, and what your own project can take from it for metrics, logs and cost. | Risk: medium (cost, outage caused by a noisy tenant) | Keywords: datadog, husky, event store, cardinality, metrics without limits, custom metrics, kafka, shard, multi-tenant, noisy neighbor, separating compute/storage, object storage, foundationdb
- Sources (1 to 3 read on 2026-12-26, 4 read on 2026-12-27; company blogs and docs, own summary):
  1. Datadog Engineering, "Introducing Husky, Datadog's third-generation event store" (Richard Artoul, Cecilia Watt; 2022-05-17), https://www.datadoghq.com/blog/engineering/introducing-husky/
  2. Datadog blog "Dynamically control your custom metrics volume with Metrics without Limits" (2021-10-29, product announcement), https://www.datadoghq.com/blog/metrics-without-limits/
  3. Datadog docs "Custom Metrics" (only the definition read: one custom metric = a unique combination of name and tag values), https://docs.datadoghq.com/metrics/custom_metrics/
  4. Cloudflare, "How Cloudflare runs Prometheus at scale" (2023-03-03), https://blog.cloudflare.com/how-cloudflare-runs-prometheus-at-scale/ (independent of Datadog, operator's view)
  Limit: sources 1 to 3 are self-promotion/self-reported, source 4 is self-reported. Part 2 of the Husky series (exactly-once, multi-tenancy) not read.

## Summary
- Metrics systems store pre-aggregated time series `<id, time, number>`. That is cheap (according to the article, one million events in a second can fit into one 16-byte tuple, on average under 2 bytes after compression), but tags (dimensions) must stay limited and long-lived: data center, service, pod yes; pre-aggregate `transaction_id` or `packet_id`. Logs, by contrast, need high cardinality (stack traces, UUIDs) and entries of several KB.
- Metrics without Limits (product idea): ingest everything, but index only the tags you want (example: `basket-size` only by `sales-region` instead of `customer-id`/host); the rest is archived and can be indexed again later. Billing/volume depends on the unique name-and-tag combinations (definition in the docs).
- Before Husky: the first logs system ran on multi-tenant search clusters. One badly behaving node disturbed all tenants, and scaling up often made it worse (nodes moved data among themselves). Second generation: nodes do not know each other (clusters of 1), a shard router sits on top of Kafka, and tenants are spread across shards by their data volume over the last 5 minutes. Even there, a tenant with a sudden burst of events disturbed the others on the same shard.
- Husky (third generation): writing, compaction and reading are separate roles. Data lives in object storage, metadata in FoundationDB (strictly serializable). Writers are stateless and are never contacted at query time, so queries do not slow down ingestion. Queries can be placed in their own reader pools by product, tenant or type (automated monitors vs. humans).
- Measurements according to the article: median latency slightly higher (a few hundred ms, because of remote storage), p95/p99/max clearly lower. Migration: dual writes and mirroring 100% of queries for months; more than 1.5 years from the first code to the migration of one product. Exact numbers in the charts: not read off, unverified.
- Operator's view from Cloudflare (source 4, as of 2023): 916 Prometheus instances with about 4.9 billion time series in total, around 5 million on average, the largest around 30 million. Every new label combination is a new time series in memory. If the number explodes, Prometheus runs out of memory and all metrics are missing. Typical mistakes: the request path or raw error texts as a label.
- Their protection comes in layers: limits per scrape (default 200 time series per application, 64 labels, names up to 128 and values up to 512 characters). Anyone who wants more sets it explicitly, and CI first checks the free capacity. A normal Prometheus discards the whole scrape when `sample_limit` is exceeded; Cloudflare patched this and drops only the surplus new time series. According to the article, a total limit per server existed only in their patch.

## Decision / rationale
- What transfers to your own projects (without building a Husky): (1) Keep metric labels few and long-lived, put high-cardinality data in logs/traces. (2) Separate background/monitoring queries from user queries. (3) Give noisy tenants an upper limit (see `saas-noisy-neighbor-tenant-quotas`, `saas-cell-architecture-blast-radius`). (4) Own Prometheus: set `sample_limit` per application and alert on failed scrapes, because otherwise exceeding the limit means all metrics of that application are missing. (5) For migrations, write twice and mirror queries (see `operations-monitoring-migration-backup`).
- When not to use: Building Husky yourself only pays off for vendors with PiB volumes and their own multi-tenant operation (more than 1.5 years of effort according to the article). A SaaS with a few services uses Prometheus/Loki/a vendor and keeps cardinality under control.
- Unverified: cost, tenant numbers, data volumes apart from the mention of PiB searches.

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 Metrics and their labels
rg -n 'labelNames|\.labels\(|Counter\(|Histogram\(|Gauge\(|statsd|dogstatsd|tags:' -g '*.{ts,tsx,js,py}' .
# 2 Suspicious high-cardinality labels, including error texts
rg -n -i 'labelNames.*(user|email|id\b|url|path|tenant|error|message)|\.labels\(.*(user_?id|req\.url|req\.path|request\.path|err)' -g '*.{ts,tsx,js,py}' .
# 3 Upper limit per tenant if you ingest data yourself, read next to ingest and log endpoints
rg -n -i 'rate.?limit|quota|tenant' -g '*.{ts,tsx,js,py}' .
# 4 Do monitors run separately from user queries
rg -n -i '\bcron|schedule|monitor' -g '*.{ts,js,py,yml,yaml}' .
# 5 Limits in your own Prometheus, default is 0 = off
rg -n 'sample_limit|label_limit|label_name_length_limit|label_value_length_limit|target_limit' -g '*.{yml,yaml}' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Metric labels come from a small fixed set | | file:line | IDs into the log, route template |
| Cost/number of time series is monitored (alert on a jump) | | vendor console | alert on the number of time series |
| Hard limit per application (`sample_limit`, number and length of labels) and alert when exceeded | | Prometheus configuration | set a limit, raise it deliberately |
| High-cardinality data in logs/traces instead of metrics | | file:line | `logger.info({...})` |
| A noisy tenant cannot crowd out others (quota/isolation) | | file:line | quota per tenant |
| Monitoring queries isolated from user queries | | configuration | separate pools/priorities |

**(b) Dynamic:** Partly covered by `tests/observability.py selftest` (point 5: cardinality of `/metrics` after 60 users, bad 64 time series, good at most 10) and `tests/saas-quota.py` (tenant quotas). A dedicated fixture test for the Husky architecture (compaction, reader pools) is not sensibly doable locally: static only.
- Not checked: Datadog bill, Husky internals, FoundationDB, part 2 of the series, effectiveness of "Metrics without Limits" in practice (product announcement).
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea with numbers (16-byte tuple, 5-minute distribution, 1.5 years) 2; 3 rule + when not to use 2; 4 checks 1 (static good, dynamic only indirect); 5 source diversity 2 (Datadog 2021/2022 and Cloudflare 2023, independent operator's view) = 9/10, honestly 8.5.
