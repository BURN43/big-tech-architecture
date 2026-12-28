# Architecture diagrams

The pictures for [ARCHITECTURE.md](../ARCHITECTURE.md). Begin with the overview, then open the topic you need.

| Diagram | Files |
|---|---|
| Overview: cells and shared services | [PNG](overview.png), [HTML](overview.html) |
| Start small: what a new SaaS needs | [PNG](start-small.png), [HTML](start-small.html) |
| Flow: one request | [PNG](flow-request.png), [HTML](flow-request.html) |
| Flow: payment | [PNG](flow-payment.png), [HTML](flow-payment.html) |
| Flow: login and password reset | [PNG](flow-login.png), [HTML](flow-login.html) |
| Flow: a region fails | [PNG](flow-outage.png), [HTML](flow-outage.html) |
| Async: one pool per kind of work | [PNG](async.png), [HTML](async.html) |
| Database scaling | [PNG](database-scaling.png), [HTML](database-scaling.html) |
| Security: attack and protection per layer | [PNG](security-map.png), [HTML](security-map.html) |
| Full architecture, 83 boxes, 82 lines | [PNG](ultra-saas-full.png), [HTML, click a box to see all its connections](ultra-saas-full.html) |
| Source of the full architecture, 223 connections | [Mermaid](ultra-saas.mmd) |

**On GitHub:** PNG files open directly. GitHub shows HTML files only as code, so download them and open them in a browser. They work offline.

**How to read them:** Thick = main path. Thin = the caller waits. Dashed = runs later. The colors show the area, red boxes are protection. In the flows, the numbers on the lines or boxes belong to the explanations below the picture.

**Full architecture:** It draws the most important connections as 82 lines so that it stays readable. Lines from a whole area, such as the clients, stand for several connections. The notes at the bottom sum up most of the rest. Dead letters are drawn only for the payment workers, but every queue has its own. The dashed frame is one cell. Boxes in it with a dashed outline are outside the cell: backup, second region and external services.

## Rebuild the pictures

```sh
python3 tools/build_full_diagram.py     # full architecture
python3 tools/build_flow_diagrams.py    # all others except the security map
```

Both write HTML and PNG. The PNG needs Google Chrome. Both check that lines match the Mermaid source, do not run through boxes and do not cross. The full architecture allows one crossing. Lines that sum up several connections are marked `free=1` in the script and are not compared with the source.

## Box to entry

Names as in the [Mermaid source](ultra-saas.mmd). Some are shorter in the pictures. "Gap" means there is no matching entry in `entries/`.

| Area | Box | Entries | Gap |
|---|---|---|---|
| Clients | Web app, Mobile app, Admin UI | [backend-for-frontend](../entries/backend-for-frontend.md), [security-browser-xss-csp-csrf](../entries/security-browser-xss-csp-csrf.md), [source-maps-and-package-leaks](../entries/source-maps-and-package-leaks.md), [figma-realtime-sync-multiplayer-journal](../entries/figma-realtime-sync-multiplayer-journal.md), [privacy-gdpr-cookies-consent](../entries/privacy-gdpr-cookies-consent.md) |  |
| Clients | Partner and customer servers | [saas-platform-api-versioning-events](../entries/saas-platform-api-versioning-events.md), [api-versioning](../entries/api-versioning.md) |  |
| Edge | DNS | [saas-multi-region-failover](../entries/saas-multi-region-failover.md), [auth0-identity-at-scale-resilience](../entries/auth0-identity-at-scale-resilience.md) |  |
| Edge | CDN | [cdn-edge-caching](../entries/cdn-edge-caching.md) |  |
| Edge | WAF | [security-edge-cloudflare](../entries/security-edge-cloudflare.md), [cloudflare-2019-global-rollout-regex](../entries/cloudflare-2019-global-rollout-regex.md) |  |
| Edge | Load balancer | [load-balancing](../entries/load-balancing.md), [network-firewall-ports-ssh](../entries/network-firewall-ports-ssh.md) |  |
| API gateway | Gateway instances | [api-gateway-routing-offloading](../entries/api-gateway-routing-offloading.md), [api-versioning](../entries/api-versioning.md), [observability-logs-ids-metrics-traces](../entries/observability-logs-ids-metrics-traces.md), [attack-surface-and-exposed-endpoints](../entries/attack-surface-and-exposed-endpoints.md) |  |
| API gateway | Token check | [auth0-identity-at-scale-resilience](../entries/auth0-identity-at-scale-resilience.md), [api-gateway-routing-offloading](../entries/api-gateway-routing-offloading.md) |  |
| API gateway | Rate limit | [rate-limiting](../entries/rate-limiting.md), [rate-limit-algorithms](../entries/rate-limit-algorithms.md), [saas-noisy-neighbor-tenant-quotas](../entries/saas-noisy-neighbor-tenant-quotas.md) |  |
| API gateway | Cell router | [saas-cell-architecture-blast-radius](../entries/saas-cell-architecture-blast-radius.md), [saas-multitenancy](../entries/saas-multitenancy.md) |  |
| API gateway | BFF | [backend-for-frontend](../entries/backend-for-frontend.md) |  |
| API gateway | Webhook receiver, Webhook inbox | [payment-webhook-forgery](../entries/payment-webhook-forgery.md), [twilio-webhook-delivery-retries-ordering](../entries/twilio-webhook-delivery-retries-ordering.md), [idempotency](../entries/idempotency.md) |  |
| API gateway | Cell table | [saas-cell-architecture-blast-radius](../entries/saas-cell-architecture-blast-radius.md) |  |
| Identity | Auth service | [auth-saas-password-mfa-reset-session](../entries/auth-saas-password-mfa-reset-session.md), [auth0-identity-at-scale-resilience](../entries/auth0-identity-at-scale-resilience.md) |  |
| Identity | MFA and passkeys | [auth-saas-password-mfa-reset-session](../entries/auth-saas-password-mfa-reset-session.md) |  |
| Identity | SSO, Company login of the customer | [audit-log-sso-and-sessions](../entries/audit-log-sso-and-sessions.md), [saas-scim-user-provisioning](../entries/saas-scim-user-provisioning.md) |  |
| Identity | Public keys | [auth0-identity-at-scale-resilience](../entries/auth0-identity-at-scale-resilience.md), [security-encryption-kms](../entries/security-encryption-kms.md) |  |
| Identity | Identity DB | [auth-saas-password-mfa-reset-session](../entries/auth-saas-password-mfa-reset-session.md), [auth0-identity-at-scale-resilience](../entries/auth0-identity-at-scale-resilience.md) |  |
| Core services | Tenants and users | [saas-multitenancy](../entries/saas-multitenancy.md), [saas-data-residency-export-deletion-migration](../entries/saas-data-residency-export-deletion-migration.md) |  |
| Core services | Product core | [api-operations-pagination-limits-error-format](../entries/api-operations-pagination-limits-error-format.md), [idempotency](../entries/idempotency.md), [price-and-quantity-tampering](../entries/price-and-quantity-tampering.md), [saas-metadata-custom-fields](../entries/saas-metadata-custom-fields.md), [netflix-prioritized-load-shedding](../entries/netflix-prioritized-load-shedding.md), [netflix-adaptive-concurrency-limits](../entries/netflix-adaptive-concurrency-limits.md), [service-mesh-sidecar-mtls](../entries/service-mesh-sidecar-mtls.md), [timeouts-retries-and-breaker-math](../entries/timeouts-retries-and-breaker-math.md), [load-balancing](../entries/load-balancing.md), [security-sql-injection](../entries/security-sql-injection.md) |  |
| Core services | File service, Object storage | [file-uploads-signed-urls-and-scanning](../entries/file-uploads-signed-urls-and-scanning.md) |  |
| Core services | Search service, Search index | [saas-search-tenant-filter-and-reindex](../entries/saas-search-tenant-filter-and-reindex.md) |  |
| Core services | AI service, AI provider | [ai-features-in-production-cost-timeouts-evals](../entries/ai-features-in-production-cost-timeouts-evals.md), [prompt-injection-in-ai-features](../entries/prompt-injection-in-ai-features.md), [circuit-breaker-configuration](../entries/circuit-breaker-configuration.md), [circuit-breaker-per-destination-temporal](../entries/circuit-breaker-per-destination-temporal.md), [ai-model-migration](../entries/ai-model-migration.md) |  |
| Core services | Permission service | [permissions-roles-and-escalation](../entries/permissions-roles-and-escalation.md), [idor-and-tenant-isolation](../entries/idor-and-tenant-isolation.md), [supabase-row-level-security-tenants-postgres](../entries/supabase-row-level-security-tenants-postgres.md) |  |
| Core services | Audit log | [audit-log-sso-and-sessions](../entries/audit-log-sso-and-sessions.md) |  |
| Money | Subscriptions, Invoices and dunning | [subscription-billing-state-machine-dunning-proration](../entries/subscription-billing-state-machine-dunning-proration.md), [saas-taxes-vat-sales-tax](../entries/saas-taxes-vat-sales-tax.md) |  |
| Money | Metering | [saas-metering-usage-billing](../entries/saas-metering-usage-billing.md) |  |
| Money | Payment service, Payment provider | [payment-webhook-forgery](../entries/payment-webhook-forgery.md), [third-party-integration-adapter-outage](../entries/third-party-integration-adapter-outage.md), [idempotency](../entries/idempotency.md) |  |
| Money | Ledger, Held postings, Reconciliation with the provider | [saas-ledger-double-entry-bookkeeping](../entries/saas-ledger-double-entry-bookkeeping.md) |  |
| Redis | Cache | [caching](../entries/caching.md), [instagram-promise-cache-thundering-herd](../entries/instagram-promise-cache-thundering-herd.md), [slack-2022-cache-cascade](../entries/slack-2022-cache-cascade.md), [redis-operations-eviction-persistence-outage](../entries/redis-operations-eviction-persistence-outage.md) |  |
| Redis | Sessions | [redis-operations-eviction-persistence-outage](../entries/redis-operations-eviction-persistence-outage.md), [audit-log-sso-and-sessions](../entries/audit-log-sso-and-sessions.md), [auth-saas-password-mfa-reset-session](../entries/auth-saas-password-mfa-reset-session.md) |  |
| Redis | Limit counters | [rate-limiting](../entries/rate-limiting.md), [redis-operations-eviction-persistence-outage](../entries/redis-operations-eviction-persistence-outage.md) |  |
| Database | Shard router, Shards 2 to N, Dedicated shard (large customer) | [sharding-replication](../entries/sharding-replication.md), [discord-partition-key-hot-partition](../entries/discord-partition-key-hot-partition.md), [saas-data-residency-export-deletion-migration](../entries/saas-data-residency-export-deletion-migration.md) |  |
| Database | Connection pooler | [database-saas-pool-index-n1-transactions](../entries/database-saas-pool-index-n1-transactions.md), [capacity-planning-load-testing](../entries/capacity-planning-load-testing.md) |  |
| Database | Shard 1 primary | [database-saas-pool-index-n1-transactions](../entries/database-saas-pool-index-n1-transactions.md), [sharding-replication](../entries/sharding-replication.md), [security-sql-injection](../entries/security-sql-injection.md) |  |
| Database | Standby | [github-2018-failover-region-boundary](../entries/github-2018-failover-region-boundary.md), [sharding-replication](../entries/sharding-replication.md) |  |
| Database | Read replicas | [sharding-replication](../entries/sharding-replication.md), [github-freno-replication-lag-throttling](../entries/github-freno-replication-lag-throttling.md) |  |
| Async | Outbox relay | [saga-and-outbox](../entries/saga-and-outbox.md) |  |
| Async | Event stream | [event-streaming-kafka](../entries/event-streaming-kafka.md), [discord-partition-key-hot-partition](../entries/discord-partition-key-hot-partition.md) |  |
| Async | Queue: payments, Queue: messages, Queue: customer webhooks, Queue: jobs | [background-jobs-retry-poison-dlq-idempotency](../entries/background-jobs-retry-poison-dlq-idempotency.md), [slack-job-queue-capacity-headroom](../entries/slack-job-queue-capacity-headroom.md), [redis-operations-eviction-persistence-outage](../entries/redis-operations-eviction-persistence-outage.md) |  |
| Async | Payment workers, Job workers, Dead letters | [background-jobs-retry-poison-dlq-idempotency](../entries/background-jobs-retry-poison-dlq-idempotency.md), [slack-job-queue-capacity-headroom](../entries/slack-job-queue-capacity-headroom.md), [workflow-orchestration](../entries/workflow-orchestration.md) |  |
| Async | Scheduler | [kubernetes-operations-and-cronjobs](../entries/kubernetes-operations-and-cronjobs.md) |  |
| Async | Notifications, Email and SMS | [email-deliverability-bounces-unsubscribe-queue](../entries/email-deliverability-bounces-unsubscribe-queue.md) |  |
| Async | Webhook delivery, Customer's server | [saas-platform-api-versioning-events](../entries/saas-platform-api-versioning-events.md), [twilio-webhook-delivery-retries-ordering](../entries/twilio-webhook-delivery-retries-ordering.md), [security-ssrf-and-egress-control](../entries/security-ssrf-and-egress-control.md) |  |
| Other storage | Data warehouse | [data-warehouse-event-stream-tenant-deletion](../entries/data-warehouse-event-stream-tenant-deletion.md) |  |
| Other storage | Backup | [operations-monitoring-migration-backup](../entries/operations-monitoring-migration-backup.md), [forgotten-legacy-systems-and-backups](../entries/forgotten-legacy-systems-and-backups.md) |  |
| Other storage | Second region | [saas-multi-region-failover](../entries/saas-multi-region-failover.md), [github-2018-failover-region-boundary](../entries/github-2018-failover-region-boundary.md) |  |
| Security | Origin protection | [security-edge-cloudflare](../entries/security-edge-cloudflare.md), [api-gateway-routing-offloading](../entries/api-gateway-routing-offloading.md) |  |
| Security | Bot check | [security-edge-cloudflare](../entries/security-edge-cloudflare.md), [auth-saas-password-mfa-reset-session](../entries/auth-saas-password-mfa-reset-session.md) |  |
| Security | Egress proxy | [security-ssrf-and-egress-control](../entries/security-ssrf-and-egress-control.md), [attack-surface-and-exposed-endpoints](../entries/attack-surface-and-exposed-endpoints.md) |  |
| Security | Key service | [security-encryption-kms](../entries/security-encryption-kms.md), [forgotten-legacy-systems-and-backups](../entries/forgotten-legacy-systems-and-backups.md), [secrets-and-configuration](../entries/secrets-and-configuration.md) |  |
| Security | Support access | [security-support-access-and-break-glass](../entries/security-support-access-and-break-glass.md) |  |
| Security | Supply chain check | [supply-chain-dependencies-and-build-scripts](../entries/supply-chain-dependencies-and-build-scripts.md), [secrets-and-configuration](../entries/secrets-and-configuration.md), [testing-tools](../entries/testing-tools.md) |  |
| Security | Attack detection | [security-detection-and-response](../entries/security-detection-and-response.md) |  |
| Core services | Privacy service, Retention rules | [saas-data-residency-export-deletion-migration](../entries/saas-data-residency-export-deletion-migration.md), [privacy-gdpr-cookies-consent](../entries/privacy-gdpr-cookies-consent.md), [data-warehouse-event-stream-tenant-deletion](../entries/data-warehouse-event-stream-tenant-deletion.md) |  |
| Operations | Failover runbook | [saas-multi-region-failover](../entries/saas-multi-region-failover.md), [github-2018-failover-region-boundary](../entries/github-2018-failover-region-boundary.md) |  |
| Operations | CI/CD | [feature-flags-and-canary-release](../entries/feature-flags-and-canary-release.md), [cloudflare-2019-global-rollout-regex](../entries/cloudflare-2019-global-rollout-regex.md), [supply-chain-dependencies-and-build-scripts](../entries/supply-chain-dependencies-and-build-scripts.md) |  |
| Operations | Feature flags | [feature-flags-and-canary-release](../entries/feature-flags-and-canary-release.md) |  |
| Operations | Secret manager | [secrets-and-configuration](../entries/secrets-and-configuration.md), [credential-rotation-after-incident](../entries/credential-rotation-after-incident.md) |  |
| Operations | Telemetry collector, Logs, metrics, traces, SLO alerts | [observability-logs-ids-metrics-traces](../entries/observability-logs-ids-metrics-traces.md), [datadog-event-pipeline-cardinality-tenants](../entries/datadog-event-pipeline-cardinality-tenants.md), [operations-monitoring-migration-backup](../entries/operations-monitoring-migration-backup.md) |  |

Without a box, because they describe how to work and are not a component: [architecture-decision-records-adr](../entries/architecture-decision-records-adr.md), [security-threat-model-saas](../entries/security-threat-model-saas.md).

## Boxes that appear only in single diagrams

| Box | Diagram | Entries |
|---|---|---|
| Cell 1, Cell 2, Cell N, Dedicated cell | Overview | [saas-cell-architecture-blast-radius](../entries/saas-cell-architecture-blast-radius.md) |
| Payout report | Payment | [saas-ledger-double-entry-bookkeeping](../entries/saas-ledger-double-entry-bookkeeping.md) |
| All steps of the switch | Outage | [saas-multi-region-failover](../entries/saas-multi-region-failover.md), [github-2018-failover-region-boundary](../entries/github-2018-failover-region-boundary.md) |
| Your app, Queue, Worker and the other parts | Start small | The entries of the matching boxes above |

## What the single diagrams leave out

| Diagram | Left out |
|---|---|
| Request | Origin protection, given as a note. Cell table, session store and limit counters behind the gateway |
| Payment | Audit log and the way through the shard router, given as notes. Payment jobs that come from the event stream |
| Login | Event stream between outbox and queue, given as a note. The auth service also reads the identity DB directly. Notifications get the reset link from the auth service |
| Async | Scheduler, webhook inbox, dead letters (given as a note), customer server behind the egress proxy |
| Database scaling | Pool, standby, replicas and backup of the other shards, given as a note |
