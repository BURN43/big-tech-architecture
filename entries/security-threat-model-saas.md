# Threat model for a SaaS: trust boundaries across the whole architecture

- Topic: Threat model | Risk: high | Keywords: threat model, STRIDE, trust boundary, data flow, attack surface, tenant isolation, residual risk
- Sources (all read 2026-12-27, own summary):
  1. Threat Modeling Manifesto: https://www.threatmodelingmanifesto.org/
  2. OWASP, Threat Modeling: https://cheatsheetseries.owasp.org/cheatsheets/Threat_Modeling_Cheat_Sheet.html
  3. Microsoft, STRIDE: https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-threats
  4. OWASP, multi-tenant security: https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html
  5. AWS, tenant isolation (marked as historical by the provider): https://docs.aws.amazon.com/whitepapers/latest/saas-architecture-fundamentals/tenant-isolation.html

## Summary

- **Four questions are enough:** What are we working on? What can go wrong? What are we doing about it? Was it good enough? The model is a living document, not a one-off report.
- **Trust boundary:** every place where data arrives from someone with different rights. That is where the checks belong, not spread evenly everywhere.
- **STRIDE as a memory aid per boundary:** false identity (Spoofing), modification (Tampering), denying an action (Repudiation), data leak (Information Disclosure), outage (Denial of Service), more rights (Elevation of Privilege). Each letter has a protection goal, for example authentication or proof.
- **What is special about SaaS:** Signed in and authorized does not yet mean isolated. According to AWS, tenant isolation is a layer of its own. A tenant ID from the client is only a selection, not proof.
- **Four possible answers to every threat:** mitigate, avoid, transfer, accept. Accepting needs a name and a date.
- **Example of why chains count:** A customer webhook (boundary 7) reaches the metadata service, obtains the app's credentials (boundary 5) and reads the backup (boundary 6). Each boundary on its own looks harmless. Only the path across three shows the damage.

## Decision / rationale

```mermaid
flowchart LR
  B[Browser and API customer] -->|1| E[Edge: DNS, CDN, WAF]
  E -->|2| G[Gateway and app]
  G -->|3| I[Identity and permissions]
  G -->|4| D[(Database, cache, search)]
  Z[Build, deploy, secrets] -->|5| G
  D -->|6| S[(Files and backups)]
  G --> W[Queue and workers]
  W -->|7| K[Customer's server]
  P[Payment, login provider] -->|8| G
  G -->|9| L[AI model and tools]
  M[Support and operations] -->|10| D
```

The table is the template: in your own project, fill in the evidence for each row. Without evidence the answer is `unclear`, not `ok`.

| No. | Boundary | Main threat (STRIDE) | Must always hold | Entry |
|---|---|---|---|---|
| 1 | Browser to edge | foreign code, foreign action (S, T, I) | Input is text, actions come from your own page | [Browser](security-browser-xss-csp-csrf.md), [Rate limit](rate-limiting.md) |
| 2 | Edge to app | bypass of WAF and limits (S, D) | App accepts only proven edge traffic | [Edge](security-edge-cloudflare.md), [exposed endpoints](attack-surface-and-exposed-endpoints.md) |
| 3 | App to identity and permissions | someone else's session, too many rights (S, E) | Rights checked on the server for every request | [Login](auth-saas-password-mfa-reset-session.md), [Roles](permissions-roles-and-escalation.md) |
| 4 | App to data | access to another tenant (I, T) | Tenant comes from the session, in cache and search too | [IDOR](idor-and-tenant-isolation.md), [RLS](supabase-row-level-security-tenants-postgres.md), [Search](saas-search-tenant-filter-and-reindex.md) |
| 5 | Build and secrets to app | malicious code in a package, key leak (T, E) | no secret in the code, dependencies pinned | [Secrets](secrets-and-configuration.md), [Supply chain](supply-chain-dependencies-and-build-scripts.md), [Source maps](source-maps-and-package-leaks.md) |
| 6 | Data to files and backups | copy outside your control (I) | Backup worthless without the key, restore practiced | [KMS](security-encryption-kms.md), [Uploads](file-uploads-signed-urls-and-scanning.md), [Legacy systems](forgotten-legacy-systems-and-backups.md) |
| 7 | Workers to foreign URLs | access to your own network (I, E) | only a checked public address, no redirect | [SSRF](security-ssrf-and-egress-control.md) |
| 8 | Third party to app | forged payment or message (S, T) | Signature checked, amount from the server | [Webhooks](payment-webhook-forgery.md), [Prices](price-and-quantity-tampering.md) |
| 9 | App to AI | foreign text controls tools (T, E) | Model never has more rights than the user | [Prompt injection](prompt-injection-in-ai-features.md) |
| 10 | Support and operations to customer data | hijacked internal account (S, R, I) | Access time-limited, justified, visible | [Support](security-support-access-and-break-glass.md), [Audit log](audit-log-sso-and-sessions.md) |

Across all boundaries: [detection and response](security-detection-and-response.md) and [quotas per tenant](saas-noisy-neighbor-tenant-quotas.md) against outages caused by a single customer.

- **Order (own rule):** first the boundaries a stranger without an account can reach (1, 2, 8), then those reachable with a free account (3, 4, 7, 9), then internal ones (5, 6, 10). Within each group, first whatever hits **all** tenants.
- **When to look again:** new boundary, new kind of data, new third party, after every incident. Otherwise once a quarter (own starting value).
- **Keep the scope small:** one page of diagram, one table, at most 250 lines. Mark assumptions as "(assumed)".
- **When not to use:** No full STRIDE per component for a prototype without real data: boundaries 3, 4 and 5 are enough there. For privacy questions, add LINDDUN, STRIDE does not cover them.
- **Unverified/gap:** The selection and ranking of the ten boundaries are an own conclusion from ARCHITECTURE.md and the sources. Physical security, staff devices and legal duties are not included.
- Related: [saas-multitenancy](saas-multitenancy.md), [saas-cell-architecture-blast-radius](saas-cell-architecture-blast-radius.md)

## Verify

**(a) Static:** in the project folder. Finds the boundaries in the code; every kind of match without a row in the model is a gap.

```zsh
print -- '# 0 Is there a model?'
rg --files . | rg -i 'threat|security\.md'
print -- '# 1 Entrances: routes and webhooks (boundaries 1, 2, 8)'
rg -l -i 'webhook|app\.(get|post|put|delete)\(|router\.(get|post|put|delete)\(|@app\.route|export (async )?function (GET|POST|PUT|PATCH|DELETE)' -g '!node_modules' .
print -- '# 2 Exits: external services (boundaries 7, 8, 9)'
rg -o -N -I --no-filename 'https://[a-z0-9.-]+\.[a-z]{2,}' -g '*.ts' -g '*.js' -g '*.py' -g '*.go' -g '!node_modules' . | sort | uniq -c | sort -rn | head -30
print -- '# 3 Permission bypass (boundaries 4, 10)'
rg -n -i 'service_role|bypassrls|superuser|security definer' -g '!node_modules' .
print -- '# 4 Workers and scheduled jobs (forgotten paths without user sign-in)'
rg -l -i 'cron|schedule|queue|worker|consumer' -g '!node_modules' .
```

No match proves nothing: enter `unclear` and look for the place in the code.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Every entrance and exit in the code is assigned to a boundary | | Model | add a row |
| Every boundary has a rule **and** a place in the code that enforces it | | File and function | move the check to one place |
| Every rule has a test that fails without it | | Test file | write a negative test |
| Accepted risks with a name and an expiry date | | Model | record them |
| At least one chain across three boundaries played through | | Model | apply the example above |
| Last review more recent than the last new boundary | | Date | schedule a review |

**(b) Checker for the document:** [tests/sec-threat-model.py](../tests/sec-threat-model.py) reads a boundary table and reports empty cells, missing STRIDE letters, dead links and threat types that are not covered.

```zsh
python3 tests/sec-threat-model.py selftest
python3 tests/sec-threat-model.py entries/security-threat-model-saas.md
```

Trial run 2026-12-27: selftest bad 5 of 5 error types detected, good 0; this entry without findings.

**Not verified dynamically:** The checker only sees the form. Whether the threats are complete and the rules effective is shown only by the tests of the linked entries and a person who knows the architecture.

Score per QUALITY.md by independent review: 9/10 (review round 4, before the defects named there were fixed).
