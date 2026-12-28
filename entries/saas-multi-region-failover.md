# Multi-region and failover for SaaS: when, how, who decides
- Topic: Multi-region operation, failover rules, data loss limit. Risk: high (data loss, split brain). Keywords: multi-region, failover, RPO, RTO, replication lag, split brain, fencing, active-passive, regional dependency, control plane.
- Sources (read 2026-12-26):
  - AWS Prescriptive Guidance, "AWS multi-Region fundamentals" (John Formento, page date 2025-03-11), introduction and chapters 1-4, https://docs.aws.amazon.com/prescriptive-guidance/latest/aws-multi-region-fundamentals/aws-multi-region-fundamentals.html
  - Slack, "Slack's Migration to a Cellular Architecture" (2023-08-22), section on the zone drain, https://slack.engineering/slacks-migration-to-a-cellular-architecture/
  - Incident evidence in the repo: `github-2018-failover-region-boundary.md` (not reread).
- Problem: A region fails. Without rules agreed in advance, failover turns into data loss, two regions writing at the same time, or an outage because the switchover itself depends on the broken region.
- Summary:
  - AWS: Reasons for multi-region are availability/continuity, data sovereignty and proximity to users. First exhaust resilience within one region (several zones); multi-region is hard and not right for every application.
  - Define requirements per application (RTO, RPO, availability) and sort them into tiers. Example table from the source: top tier 99.99% (about 52.6 minutes/year), RTO 15 minutes, RPO 5 minutes (an example, not a standard).
  - Data: Between regions, consistency trades off against availability (CAP). Asynchronous replication: after an outage, writes not yet replicated are missing, so you need reconciliation. Synchronous replication avoids loss but raises write latency sharply (by an order of magnitude), and it is hard to retrofit. Primary-standby is usually enough instead of active-active; splitting customers across regions (regions as cells) limits the damage.
  - Dependencies: No calls between regions during operation, everything needed in every region (services, keys, certificates, parameters, quotas). The failover tool must not depend on the failed region (example from the source: DNS control plane in us-east-1). Services of one capability switch over together.
  - Operations: Deploy region by region; run health checks from outside/from the standby region too; the switchover itself is fully automated, but the DECISION is made by people named in advance using clear criteria; practice regularly.
  - Slack: A zone outage led to a "drain" button. They do without automatic detection of partial failures, a human decides, and the mechanism must work without the sick zone.
- Decision: Failover is a practiced process with a clear loss limit (RPO) and human approval, not an automatic reflex.
- Rule: Zone resilience first, then primary-standby; RPO/RTO in writing; failover refuses to run without approval if replication lag > RPO; the old primary region is locked after the switchover (fencing); lost writes are listed and reconciled.
- When not to use: No hard availability target, small data volumes with backup-restore as the plan, or teams that cannot practice failover. Then be honest: single region plus a tested backup.

## Verify
(a) Static:
```
rg -n -i "region|AWS_REGION|us-east|eu-west|failover|standby|replica" --glob '!node_modules' --glob '!*.lock' .
rg -n -i "RPO|RTO|recovery|disaster|runbook" --glob '*.md' --glob '*.yml' .
rg -n -i "route53|dns|cloudflare|geo.?dns|health.?check" --glob '*.{tf,yml,yaml,json}' .      # what performs the switchover, and is it in the primary region?
rg -n -i "READ_REPLICA|replica|DATABASE_URL_(RO|REPLICA)|replicationLag|pg_stat_replication" --glob '!node_modules' .
rg -n "datasource|url\s*=|directUrl|replicaUrl" prisma/schema.prisma                           # Prisma: only one region in the schema?
rg -n -i "kms|secret|certificate|cert" --glob '*.{tf,yml,yaml}' . | rg -i "region"             # keys/certificates tied to a region?
rg -n -i "failover|promote|replica" --type py .
```
| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Are RPO/RTO written down per service (and do they match the replication type)? | | | Table in the operations docs |
| Is replication lag measured with an alert? | | | Metric + alert |
| Does the failover procedure check the lag and require approval? | | | Check in the script, approval step |
| Is the old primary region locked (no second writer)? | | | Fencing token/write lock |
| Is there a reconciliation for lost/stuck writes after failover? | | | List of writes since the last replication point |
| Does the switchover depend on the failed region (DNS control, secrets, CI)? | | | Make the tools usable from the standby region |
| Are keys, certificates, quotas and images present in every region? | | | Create them per region, stagger expiry dates |
| Has failover been practiced (date, result)? | | | Schedule a game day |

(b) Dynamic (local fixture with two simulated regions and a replication lag of 3):
```
python3 tests/fixtures/failover_server.py bad 19471 &  python3 tests/saas-failover.py http://127.0.0.1:19471   # RESULT: gap
python3 tests/fixtures/failover_server.py good 19472 & python3 tests/saas-failover.py http://127.0.0.1:19472   # RESULT: ok
```
Test: 6 writes, then failover without approval (must be rejected with 409 and the lag), forced failover (lost writes must be reported), write attempt to the old primary region (must be locked). This is a model of the rules, not a test of real databases or networks. For real systems: a game day with replication stopped in a test environment.
Not verified: real replication behavior, DNS/routing, time until switchover (RTO), recovery (failback).

## Addition 2026-12-27: Geo routing via DNS
- Sources (read 2026-12-27, in part): AWS Route 53, geolocation https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-policy-geo.html , how location is determined https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-policy-edns0.html , latency https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-policy-latency.html ; Google Cloud DNS https://docs.cloud.google.com/dns/docs/routing-policies-overview ; Azure Traffic Manager https://learn.microsoft.com/en-us/azure/traffic-manager/traffic-manager-routing-methods
- Core idea:
  - DNS can return a different address depending on where the query comes from. Two goals that are often confused: **by location** (country, continent) and **by latency** (fastest region). Close on the map does not mean fast.
  - DNS often does not see the user but the user's DNS server (resolver). It only gets more precise if that server passes along part of the user's address (EDNS Client Subnet). Company VPNs and third-party resolvers therefore lead to the wrong region.
  - Origin that cannot be mapped: without a catch-all record (Default or World), Route 53 and Azure return **no address**. For these users the site is then gone.
  - Outage: with location rules and a health check, Google switches to the nearest region. With a geofence, traffic stays in the region even if everything there is sick. Responses stay cached until the TTL expires.
- Decision rule: Use latency routing for speed, location routing for language or offering. **Neither is enough for data residency** (own conclusion from the imprecise location; Azure names data sovereignty as a use case): the home region is stored on the tenant, and every region checks it on every request and redirects or rejects before it stores anything.
- When not to use: One region plus a CDN. Geo DNS then only adds another source of errors.
- Check in your own code:
```zsh
print -- '# 1 Location rules and catch-all record'
rg -n -i 'geolocation|geoproximity|latency_?routing|steering_policy|enable_geo_fencing|routing_policy|GeoMapping' -g '*.tf' -g '*.yml' -g '*.yaml' -g '*.json' -g '*.ts' -g '*.py' -g '!node_modules' .
print -- '# 2 Home region on the tenant and check on the server'
rg -n -i 'home_?region|data_?region|tenant.*region|region.*tenant' -g '!node_modules' .
```
  1. Is there a catch-all record? 2. Does the wrong region reject a write instead of storing it? Test locally: start two instances with different regions and have a tenant of one write to the other. 3. Is it clear at switchover which tenants must not leave their region?
- Not verified: real DNS responses, Cloudflare (the page returned no readable content), share of wrongly located users (no number read).

Self-assessment, only the part before the addition: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 0 (AWS guide detailed, Slack only the zone drain; GitHub repo entry not reread; no numbers from real SaaS failover cases) = 8/10.
