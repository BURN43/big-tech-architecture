# Topic map

Status: ✓ = entry written from read sources, ◐ = only partly covered, — = open.

| Area | Topic | Status | Entries |
|---|---|---|---|
| Scaling | Load balancing | ✓ | [load-balancing](entries/load-balancing.md) |
| Scaling | Caching | ✓ | [caching](entries/caching.md) |
| Scaling | Replication, federation, sharding | ✓ | [sharding-replication](entries/sharding-replication.md) |
| Scaling | CDN, reverse proxy | ✓ | [cdn-edge-caching](entries/cdn-edge-caching.md) |
| Scaling | Capacity planning, load tests | ✓ | [capacity-planning-load-testing](entries/capacity-planning-load-testing.md), [slack-job-queue-capacity-headroom](entries/slack-job-queue-capacity-headroom.md) |
| Scaling | Database fleet: schema rollout, major version upgrade, coordinated restore | ✓ | [database-fleet-migration-upgrade-restore](entries/database-fleet-migration-upgrade-restore.md) |
| Availability | Resilience, cells, safe deployments | ✓ | [saas-cell-architecture-blast-radius](entries/saas-cell-architecture-blast-radius.md), [saas-multi-region-failover](entries/saas-multi-region-failover.md), [feature-flags-and-canary-release](entries/feature-flags-and-canary-release.md), [saas-multitenancy](entries/saas-multitenancy.md) |
| Stability | Timeouts, retries, circuit breakers, backoff | ✓ | [timeouts-retries-and-breaker-math](entries/timeouts-retries-and-breaker-math.md), [circuit-breaker-configuration](entries/circuit-breaker-configuration.md), [circuit-breaker-per-destination-temporal](entries/circuit-breaker-per-destination-temporal.md), [third-party-integration-adapter-outage](entries/third-party-integration-adapter-outage.md), [idempotency](entries/idempotency.md) |
| Load | Rate limits, load shedding | ✓ | [rate-limiting](entries/rate-limiting.md), [rate-limit-algorithms](entries/rate-limit-algorithms.md), [netflix-prioritized-load-shedding](entries/netflix-prioritized-load-shedding.md), [netflix-adaptive-concurrency-limits](entries/netflix-adaptive-concurrency-limits.md) |
| Data | Idempotency, double booking | ✓ | [idempotency](entries/idempotency.md) |
| Data | Data warehouse, tenant separation, deletion | ✓ | [data-warehouse-event-stream-tenant-deletion](entries/data-warehouse-event-stream-tenant-deletion.md) |
| Async | Events, queues, Kafka, outbox | ✓ | [event-streaming-kafka](entries/event-streaming-kafka.md), [saga-and-outbox](entries/saga-and-outbox.md), [background-jobs-retry-poison-dlq-idempotency](entries/background-jobs-retry-poison-dlq-idempotency.md) |
| API | Versioning, contracts, webhooks | ✓ | [api-versioning](entries/api-versioning.md), [api-operations-pagination-limits-error-format](entries/api-operations-pagination-limits-error-format.md), [saas-platform-api-versioning-events](entries/saas-platform-api-versioning-events.md), [payment-webhook-forgery](entries/payment-webhook-forgery.md), [twilio-webhook-delivery-retries-ordering](entries/twilio-webhook-delivery-retries-ordering.md) |
| SaaS | Tenant isolation, noisy neighbors, pods and cells | ✓ | [saas-multitenancy](entries/saas-multitenancy.md), [idor-and-tenant-isolation](entries/idor-and-tenant-isolation.md), [saas-noisy-neighbor-tenant-quotas](entries/saas-noisy-neighbor-tenant-quotas.md), [saas-data-residency-export-deletion-migration](entries/saas-data-residency-export-deletion-migration.md), [saas-metadata-custom-fields](entries/saas-metadata-custom-fields.md) |
| SaaS | Login, SSO, permissions, audit | ✓ | [auth-saas-password-mfa-reset-session](entries/auth-saas-password-mfa-reset-session.md), [audit-log-sso-and-sessions](entries/audit-log-sso-and-sessions.md), [permissions-roles-and-escalation](entries/permissions-roles-and-escalation.md), [auth0-identity-at-scale-resilience](entries/auth0-identity-at-scale-resilience.md) |
| SaaS | SCIM, user management by business customers | ✓ | [saas-scim-user-provisioning](entries/saas-scim-user-provisioning.md) |
| SaaS | API keys for customers | ✓ | [saas-customer-api-keys](entries/saas-customer-api-keys.md) |
| SaaS | Tenant lifecycle: onboarding, entitlements per plan, downgrade | ✓ | [saas-tenant-onboarding-entitlements-downgrade](entries/saas-tenant-onboarding-entitlements-downgrade.md) |
| SaaS | Refunds, disputes (chargebacks), PCI DSS scope | ✓ | [payments-refunds-disputes-pci](entries/payments-refunds-disputes-pci.md) |
| SaaS | Subscriptions, usage billing, ledger | ✓ | [subscription-billing-state-machine-dunning-proration](entries/subscription-billing-state-machine-dunning-proration.md), [saas-metering-usage-billing](entries/saas-metering-usage-billing.md), [saas-ledger-double-entry-bookkeeping](entries/saas-ledger-double-entry-bookkeeping.md) |
| SaaS | Database operations, RLS, Redis | ✓ | [database-saas-pool-index-n1-transactions](entries/database-saas-pool-index-n1-transactions.md), [supabase-row-level-security-tenants-postgres](entries/supabase-row-level-security-tenants-postgres.md), [redis-operations-eviction-persistence-outage](entries/redis-operations-eviction-persistence-outage.md) |
| SaaS | Files, email, search | ✓ | [file-uploads-signed-urls-and-scanning](entries/file-uploads-signed-urls-and-scanning.md), [email-deliverability-bounces-unsubscribe-queue](entries/email-deliverability-bounces-unsubscribe-queue.md), [saas-search-tenant-filter-and-reindex](entries/saas-search-tenant-filter-and-reindex.md) |
| SaaS | Real-time collaboration | ✓ | [figma-realtime-sync-multiplayer-journal](entries/figma-realtime-sync-multiplayer-journal.md) |
| Security | Threat model, browser (XSS, CSRF), edge, SSRF, encryption, support access, attack detection | ✓ | [security-threat-model-saas](entries/security-threat-model-saas.md), [security-browser-xss-csp-csrf](entries/security-browser-xss-csp-csrf.md), [security-ssrf-and-egress-control](entries/security-ssrf-and-egress-control.md), [security-encryption-kms](entries/security-encryption-kms.md), [security-support-access-and-break-glass](entries/security-support-access-and-break-glass.md), [security-detection-and-response](entries/security-detection-and-response.md), [security-edge-cloudflare](entries/security-edge-cloudflare.md) |
| Security | IDOR, price tampering, roles, exposed endpoints | ✓ | [idor-and-tenant-isolation](entries/idor-and-tenant-isolation.md), [price-and-quantity-tampering](entries/price-and-quantity-tampering.md), [permissions-roles-and-escalation](entries/permissions-roles-and-escalation.md), [attack-surface-and-exposed-endpoints](entries/attack-surface-and-exposed-endpoints.md) |
| Security | Secrets and configuration | ✓ | [secrets-and-configuration](entries/secrets-and-configuration.md), [credential-rotation-after-incident](entries/credential-rotation-after-incident.md), [source-maps-and-package-leaks](entries/source-maps-and-package-leaks.md) |
| Security | SQL injection | ✓ | [security-sql-injection](entries/security-sql-injection.md) |
| Security | Network, firewall, ports, SSH | ✓ | [network-firewall-ports-ssh](entries/network-firewall-ports-ssh.md), [attack-surface-and-exposed-endpoints](entries/attack-surface-and-exposed-endpoints.md) |
| Operations | Monitoring, logging, deployment, feature flags, rollback | ✓ | [operations-monitoring-migration-backup](entries/operations-monitoring-migration-backup.md), [datadog-event-pipeline-cardinality-tenants](entries/datadog-event-pipeline-cardinality-tenants.md), [service-mesh-sidecar-mtls](entries/service-mesh-sidecar-mtls.md), [observability-logs-ids-metrics-traces](entries/observability-logs-ids-metrics-traces.md), [feature-flags-and-canary-release](entries/feature-flags-and-canary-release.md) |
| AI | Cost, evals, prompt safety | ✓ | [ai-features-in-production-cost-timeouts-evals](entries/ai-features-in-production-cost-timeouts-evals.md), [prompt-injection-in-ai-features](entries/prompt-injection-in-ai-features.md) |
| AI | Changing models | ✓ | [ai-model-migration](entries/ai-model-migration.md) |
| Legal | Privacy in the EU, cookies, consent | ✓ | [privacy-gdpr-cookies-consent](entries/privacy-gdpr-cookies-consent.md) |
| Legal | Taxes on invoices | ✓ | [saas-taxes-vat-sales-tax](entries/saas-taxes-vat-sales-tax.md) |
| Legal | Invoice numbers, credit notes, e-invoicing | ✓ | [invoices-numbers-credit-notes-e-invoicing](entries/invoices-numbers-credit-notes-e-invoicing.md) |

New entries only after reading the source, see [CONTRIBUTING.md](CONTRIBUTING.md).

## All entries (89)

- [ai-features-in-production-cost-timeouts-evals](entries/ai-features-in-production-cost-timeouts-evals.md)
- [ai-model-migration](entries/ai-model-migration.md)
- [api-gateway-routing-offloading](entries/api-gateway-routing-offloading.md)
- [api-operations-pagination-limits-error-format](entries/api-operations-pagination-limits-error-format.md)
- [api-versioning](entries/api-versioning.md)
- [architecture-decision-records-adr](entries/architecture-decision-records-adr.md)
- [attack-surface-and-exposed-endpoints](entries/attack-surface-and-exposed-endpoints.md)
- [audit-log-sso-and-sessions](entries/audit-log-sso-and-sessions.md)
- [auth-saas-password-mfa-reset-session](entries/auth-saas-password-mfa-reset-session.md)
- [auth0-identity-at-scale-resilience](entries/auth0-identity-at-scale-resilience.md)
- [backend-for-frontend](entries/backend-for-frontend.md)
- [background-jobs-retry-poison-dlq-idempotency](entries/background-jobs-retry-poison-dlq-idempotency.md)
- [caching](entries/caching.md)
- [capacity-planning-load-testing](entries/capacity-planning-load-testing.md)
- [cdn-edge-caching](entries/cdn-edge-caching.md)
- [circuit-breaker-configuration](entries/circuit-breaker-configuration.md)
- [circuit-breaker-per-destination-temporal](entries/circuit-breaker-per-destination-temporal.md)
- [cloudflare-2019-global-rollout-regex](entries/cloudflare-2019-global-rollout-regex.md)
- [credential-rotation-after-incident](entries/credential-rotation-after-incident.md)
- [data-warehouse-event-stream-tenant-deletion](entries/data-warehouse-event-stream-tenant-deletion.md)
- [database-fleet-migration-upgrade-restore](entries/database-fleet-migration-upgrade-restore.md)
- [database-saas-pool-index-n1-transactions](entries/database-saas-pool-index-n1-transactions.md)
- [datadog-event-pipeline-cardinality-tenants](entries/datadog-event-pipeline-cardinality-tenants.md)
- [discord-partition-key-hot-partition](entries/discord-partition-key-hot-partition.md)
- [email-deliverability-bounces-unsubscribe-queue](entries/email-deliverability-bounces-unsubscribe-queue.md)
- [event-streaming-kafka](entries/event-streaming-kafka.md)
- [feature-flags-and-canary-release](entries/feature-flags-and-canary-release.md)
- [figma-realtime-sync-multiplayer-journal](entries/figma-realtime-sync-multiplayer-journal.md)
- [file-uploads-signed-urls-and-scanning](entries/file-uploads-signed-urls-and-scanning.md)
- [forgotten-legacy-systems-and-backups](entries/forgotten-legacy-systems-and-backups.md)
- [github-2018-failover-region-boundary](entries/github-2018-failover-region-boundary.md)
- [github-freno-replication-lag-throttling](entries/github-freno-replication-lag-throttling.md)
- [idempotency](entries/idempotency.md)
- [idor-and-tenant-isolation](entries/idor-and-tenant-isolation.md)
- [instagram-promise-cache-thundering-herd](entries/instagram-promise-cache-thundering-herd.md)
- [invoices-numbers-credit-notes-e-invoicing](entries/invoices-numbers-credit-notes-e-invoicing.md)
- [kubernetes-operations-and-cronjobs](entries/kubernetes-operations-and-cronjobs.md)
- [load-balancing](entries/load-balancing.md)
- [netflix-adaptive-concurrency-limits](entries/netflix-adaptive-concurrency-limits.md)
- [netflix-prioritized-load-shedding](entries/netflix-prioritized-load-shedding.md)
- [network-firewall-ports-ssh](entries/network-firewall-ports-ssh.md)
- [observability-logs-ids-metrics-traces](entries/observability-logs-ids-metrics-traces.md)
- [operations-monitoring-migration-backup](entries/operations-monitoring-migration-backup.md)
- [payment-webhook-forgery](entries/payment-webhook-forgery.md)
- [payments-refunds-disputes-pci](entries/payments-refunds-disputes-pci.md)
- [permissions-roles-and-escalation](entries/permissions-roles-and-escalation.md)
- [price-and-quantity-tampering](entries/price-and-quantity-tampering.md)
- [privacy-gdpr-cookies-consent](entries/privacy-gdpr-cookies-consent.md)
- [prompt-injection-in-ai-features](entries/prompt-injection-in-ai-features.md)
- [rate-limit-algorithms](entries/rate-limit-algorithms.md)
- [rate-limiting](entries/rate-limiting.md)
- [redis-operations-eviction-persistence-outage](entries/redis-operations-eviction-persistence-outage.md)
- [saas-cell-architecture-blast-radius](entries/saas-cell-architecture-blast-radius.md)
- [saas-customer-api-keys](entries/saas-customer-api-keys.md)
- [saas-data-residency-export-deletion-migration](entries/saas-data-residency-export-deletion-migration.md)
- [saas-ledger-double-entry-bookkeeping](entries/saas-ledger-double-entry-bookkeeping.md)
- [saas-metadata-custom-fields](entries/saas-metadata-custom-fields.md)
- [saas-metering-usage-billing](entries/saas-metering-usage-billing.md)
- [saas-multi-region-failover](entries/saas-multi-region-failover.md)
- [saas-multitenancy](entries/saas-multitenancy.md)
- [saas-noisy-neighbor-tenant-quotas](entries/saas-noisy-neighbor-tenant-quotas.md)
- [saas-platform-api-versioning-events](entries/saas-platform-api-versioning-events.md)
- [saas-scim-user-provisioning](entries/saas-scim-user-provisioning.md)
- [saas-search-tenant-filter-and-reindex](entries/saas-search-tenant-filter-and-reindex.md)
- [saas-taxes-vat-sales-tax](entries/saas-taxes-vat-sales-tax.md)
- [saas-tenant-onboarding-entitlements-downgrade](entries/saas-tenant-onboarding-entitlements-downgrade.md)
- [saga-and-outbox](entries/saga-and-outbox.md)
- [secrets-and-configuration](entries/secrets-and-configuration.md)
- [security-browser-xss-csp-csrf](entries/security-browser-xss-csp-csrf.md)
- [security-detection-and-response](entries/security-detection-and-response.md)
- [security-edge-cloudflare](entries/security-edge-cloudflare.md)
- [security-encryption-kms](entries/security-encryption-kms.md)
- [security-sql-injection](entries/security-sql-injection.md)
- [security-ssrf-and-egress-control](entries/security-ssrf-and-egress-control.md)
- [security-support-access-and-break-glass](entries/security-support-access-and-break-glass.md)
- [security-threat-model-saas](entries/security-threat-model-saas.md)
- [service-mesh-sidecar-mtls](entries/service-mesh-sidecar-mtls.md)
- [sharding-replication](entries/sharding-replication.md)
- [slack-2022-cache-cascade](entries/slack-2022-cache-cascade.md)
- [slack-job-queue-capacity-headroom](entries/slack-job-queue-capacity-headroom.md)
- [source-maps-and-package-leaks](entries/source-maps-and-package-leaks.md)
- [subscription-billing-state-machine-dunning-proration](entries/subscription-billing-state-machine-dunning-proration.md)
- [supabase-row-level-security-tenants-postgres](entries/supabase-row-level-security-tenants-postgres.md)
- [supply-chain-dependencies-and-build-scripts](entries/supply-chain-dependencies-and-build-scripts.md)
- [testing-tools](entries/testing-tools.md)
- [third-party-integration-adapter-outage](entries/third-party-integration-adapter-outage.md)
- [timeouts-retries-and-breaker-math](entries/timeouts-retries-and-breaker-math.md)
- [twilio-webhook-delivery-retries-ordering](entries/twilio-webhook-delivery-retries-ordering.md)
- [workflow-orchestration](entries/workflow-orchestration.md)
