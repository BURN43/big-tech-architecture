# Observability: structured logs, correlation IDs, metric cardinality, traces, PII
- Topic: When an error occurs, can you find the related lines across all services without logs or metrics leaking personal data or blowing up the bill? | Risk: medium to high (data protection, cost, flying blind during an incident) | Keywords: structured logging, json, request-id, correlation id, traceparent, opentelemetry, w3c trace context, cardinality, labels, pii, log injection, alert fatigue
- Sources (all read on 2026-12-26, own summary):
  1. OWASP Cheat Sheet "Logging", https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html (sections Interaction identifier, Data to exclude, log injection)
  2. W3C Recommendation "Trace Context" (2021-11-23), https://www.w3.org/TR/trace-context/
  3. OpenTelemetry docs "Context propagation", https://opentelemetry.io/docs/concepts/context-propagation/ (only the concept page read)
  4. Prometheus docs "Metric and label naming", https://prometheus.io/docs/practices/naming/ (section Labels)
  5. Datadog Engineering, "Introducing Husky" (2022-05-17), https://www.datadoghq.com/blog/engineering/introducing-husky/ (only the section "From Metrics to Logs"); alerting part: in this repo `operations-monitoring-migration-backup` (Google SRE, burn rate)

## Summary
- Correlation: OWASP requires an "Interaction identifier" that links all events of one user action (form, page view, service call). W3C standardizes this for chains of services: header `traceparent` (example `00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01`, i.e. version, trace ID, parent ID, flags) and `tracestate` for vendor data. Every tool must at least pass on both headers unchanged, otherwise the trace breaks at that point.
- OpenTelemetry: context (trace ID etc.) is carried across process and network boundaries by propagation; logs and metrics can carry the same context, which lets you connect signals.
- Structure: OWASP advises against unstructured text logs (a line break in the input can forge log lines, CWE-93) and recommends structured formats such as JSON with correctly escaped values.
- Not in the log (mask, hash, remove): session IDs, access tokens, passwords, connection strings, keys, card/account data, sensitive personal data; remove URL userinfo and sensitive query parameters; even non-sensitive personal data (names, phone, email) only with a purpose and protection. Validate input from other trust zones before logging it.
- Metrics: Every unique combination of label values is its own time series; Prometheus explicitly warns against using labels with high cardinality such as user ID or email. Datadog describes the same pattern: metrics systems store pre-aggregated values and are efficient as long as tags are long-lived (data center, service, pod); short-lived dimensions such as `transaction_id` belong in logs, which are built for them (Husky: logs must be able to store stack traces and UUIDs, metric data points are tiny by comparison).
- Alerts: only alert on user symptoms, burn rate instead of single spikes (see `operations-monitoring-migration-backup`).

## Decision / rationale
- One ID per incoming request (take it from `traceparent`, otherwise generate it), attach it to every call, write it into every log line and into the response. Logs as JSON, one object per line.
- Metric labels only from a small fixed set (route template instead of a URL with IDs, status class, service). Everything with high cardinality (user, tenant if there are many tenants, request ID) goes into logs/traces.
- Logger with a redaction list; do not pass PII fields in the first place.
- When not to use: A single service without calls to other services needs no trace, a request ID in the logs is enough. Full OpenTelemetry pays off from several services or queues/jobs. Tenants as a label are ok if there are few (two digits); the threshold is my rule of thumb, unverified.
- Unverified: concrete cost per time series at vendors, sampling rates, retention periods (legal: needs its own review).

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 ID is assigned and carried along
rg -n -i 'request[-_]?id|correlation|traceparent|AsyncLocalStorage|contextvars' -g '*.{ts,tsx,js,py}' .
# 2 Read outgoing calls: is the ID or traceparent attached as a header
rg -n 'fetch\(|axios|\bgot\(|requests\.(get|post)|httpx' -g '*.{ts,tsx,js,py}' .
# 3 Structured logger or just console.log
rg -n 'pino|winston|bunyan|structlog|python-json-logger' -g 'package.json' -g 'pyproject.toml' -g 'requirements*.txt' .
rg -n 'console\.(log|error)|logging\.getLogger' -g '*.{ts,tsx,js,py}' .
# 4 Redaction configured
rg -n -i 'redact|censor|\bmask|scrub' -g '*.{ts,tsx,js,py,json}' .
# 5 Whole objects or PII in the log
rg -n '(log|logger|console)\S*\(.*(email|phone|req\.body|request\.body|headers|user\b)' -g '*.{ts,tsx,js,py}' .
# 6 Tracing and metrics present
rg -n 'opentelemetry|@sentry|dd-trace|prom-client|prometheus_client|prometheus-client' -g 'package.json' -g 'pyproject.toml' -g 'requirements*.txt' .
# 7 Read label names: user, email, id, url or path without a template is a cardinality gap
rg -n 'labelNames|labels\(|\.labels|tags:' -g '*.{ts,tsx,js,py}' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| ID per request, in logs and response | | file:line | add middleware |
| ID/`traceparent` on every outgoing call and in queue messages | | file:line | set the header centrally in the HTTP client |
| Logs structured (JSON), input escaped | | logger configuration | `pino`/`structlog` instead of string concatenation |
| No PII/token/password in the log | | sample of real logs + redaction list | remove fields from the log object |
| Metric labels limited (no IDs, no raw URLs) | | `rg` matches | route template instead of URL; IDs into the log |
| Alerts only on user symptoms, owner/runbook per alert | | alert configuration | delete alerts without an action |
| Log access restricted, retention defined | | vendor setting | set a period |

**(b) Dynamic** (local): `python3 tests/observability.py selftest` starts `tests/fixtures/observability_server.py` (service A on PORT, service B on PORT+1) as `bad` and `good` on free ports. It sends checkouts with and without `X-Request-ID`, with an email, with a line break in the input and for 60 different users, and checks: (1) same ID in log A and log B, (2) without an ID one is generated and returned, (3) no email/card number in the log, (4) no forged log line, (5) at most 10 time series and no label `user_id` in `/metrics`. Measured on 2026-12-26: bad = gap in all five points (64 time series after 60 users), good = ok. Your own test environment: `python3 tests/observability.py A_URL B_LOGS_URL` (needs `POST /checkout?user=&email=`, `GET /logs`, `GET /metrics`).
- Not checked: real OpenTelemetry pipeline (collector, sampling, exporter), `traceparent` format (the fixture uses `X-Request-ID`), alert quality/alert fatigue (only from sources, not measurable in the fixture), retention and access rights of the logs, Datadog bill.
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea 2 (header example from W3C, measured value in the test); 3 rule + when not to use 2; 4 checks 2; 5 source diversity 1 (five sources, but standards/docs, no operations case study apart from the Datadog section) = 9/10, honestly 8.5.
