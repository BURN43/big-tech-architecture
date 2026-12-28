# Auth0: identity as a service at scale (multi-zone operation, practiced failover, limits per tenant, alert routing)
- Topic: Login is a single point of total failure. What an identity provider does for availability, failover and overload protection, and what your own project (own login or integration with Auth0/Okta/Keycloak) can check based on that. | Risk: high | Keywords: auth0, okta, identity, login, sso, multi-az, failover, route53, bcrypt, rate limit, tenant limits, credential stuffing, pingdom, pagerduty, playbook
- Sources (1 and 2 read on 2026-12-26, 3 read on 2026-12-27; vendor pages, own summary):
  1. Auth0 Engineering, "Auth0 Architecture: 5 Years In" (Dirceu Tiegs, 2019-02-26), https://auth0.com/blog/auth0-architecture-running-in-multiple-cloud-providers-and-regions/ . The article contradicts itself on the numbers: the subtitle says more than 1.5 billion logins per month, the text says 2.5 billion per month; I treat neither as confirmed.
  2. Auth0 docs "Rate Limit Policy", https://auth0.com/docs/troubleshoot/customer-support/operational-policies/rate-limit-policy (as of reading, only the introduction and tenant sections)
  3. Microsoft Entra, "Backup authentication system", https://learn.microsoft.com/en-us/entra/architecture/backup-authentication-system (a different vendor, independent of Auth0, but also self-reported)
  Gap: Okta incidents and Auth0 post-mortems: not read (post-mortem URL returned 404); for Okta as an attack target see `credential-rotation-after-incident` (Cloudflare 2023). Source 1 is more than 7 years old.

## Summary
- Evolution (2014 to 2019): from a few million to billions of logins per month (number contradictory, see above); from under 10 to over 30 services; from a few dozen nodes in one environment to over a thousand in four environments (US, US-2, EU, AU).
- Cloud decision: multi-cloud in 2014 (Azure/AWS/Google); Azure stayed as an emergency option with a reduced feature set. After severe outages in 2016, Auth0 decided on AWS only and invested in resilience within AWS instead: at least 3 availability zones per region, auto scaling, infrastructure as code (Terraform, SaltStack) and playbooks.
- Effect of automation (self-reported): from partly automated environments with about 300 logins/s to fully automated ones with over 3.4 thousand logins/s.
- Availability: All services including databases run in every AZ of the main region (us-west-2). If one zone fails, the other two carry the load; if the region fails, Route53 switches to the second region (us-west-1). Failover is practiced at least once a year, with playbooks and automation. Maturity is uneven: some services (user search via an Elasticsearch cache) run with slightly stale data in an emergency, core functions remain. Data layer: cross-region MongoDB cluster, RDS replication for PostgreSQL, Elasticsearch per region with regular snapshots.
- Tests/monitoring: functional suites (Selenium/CodeceptJS) before the deploy on staging and after the deploy in production; Pingdom probes every minute for core functions; alerts mostly from CloudWatch (via Terraform) and Datadog; only alerts that affect customers ("wake people up") go to PagerDuty, the rest to Slack.
- Their own pattern: customer code (Rules/Custom DB) runs in separate Extend clusters with auto scaling, so that third-party code does not block core login. Bcrypt computation as a separate cluster (according to a reference to another article; not read).
- Limits (docs): Requests are limited per tenant, first against the API-wide limit, then against the endpoint limit; limits depend on production or development tenant and on the subscription. For database logins, Auth0 limits repeated attempts per user account and IP address. Load and benchmark tests against production can trigger this.
- Alternative model Microsoft Entra (source 3): Instead of only switching regions, a separate backup system has been running alongside since 2021. It synchronizes login data while everything is healthy and takes over automatically in an outage. But it only covers known cases: same app and same device within the last three days, no new interactive login needed, no revocation. The price: access rules are partly based on the last evaluation, and certificates are not freshly checked for revocation. Not protected are, among others, OIDC web applications that request access tokens. Commitment: 99.99% availability.

## Decision / Rationale
- One cloud, several zones, practiced switchover instead of theoretical multi-cloud: Auth0 gave up platform independence because feature parity became too expensive (self-reported).
- Keep the login path small and strictly limited; separate third-party code (hooks, webhooks, rules) and run it with its own timeout.
- When integrating an identity provider: plan for the provider's outage (let existing sessions live on, as Entra's backup system also does; define in advance how old the last check may be and how to revoke a session immediately anyway, short time limits, a clear error page), know the provider's limits (handle 429), send only actionable alerts to people.
- When not to use: A small product does not need its own multi-region failover; a provider with an SLA or a framework login (e.g. Better Auth) plus backups is enough. Multi-region is only worth it once a login outage of several hours breaks the business (threshold: own assessment).
- Unverified: today's setup at Auth0/Okta (source from 2019), availability numbers, bcrypt cluster details, concrete limit values (not read from the table).

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 Which identity provider, which library
rg -n -i 'auth0|okta|clerk|keycloak|next-auth|better-auth|passport|supabase|cognito|msal' -g 'package.json' -g 'pyproject.toml' -g 'requirements*.txt' .
# 2 Provider limits handled, read next to login and token calls
rg -n -i '\b429\b|retry-after|rate.?limit' -g '*.{ts,tsx,js,py}' .
# 3 Timeouts when calling the provider
rg -n -i 'timeout|AbortSignal|fetch\(.*(auth0|okta)' -g '*.{ts,tsx,js,py}' .
# 4 Signing keys cached, otherwise a provider outage takes all logins down with it
rg -n -i 'jwks|getKey|cacheMaxAge|cache_keys' -g '*.{ts,tsx,js,py}' .
# 5 Password hash with your own login, does it block the request path
rg -n -i 'bcrypt|argon2|scrypt' -g '*.{ts,tsx,js,py}' .
# 6 Failover concept documented
rg -n -i 'failover|multi-?region|replica' -g '*.{yml,yaml,tf,json,md}' .
# 7 Probe for the login flow
rg -n -i 'healthz|uptime|pingdom|synthetic' -g '*.{yml,yaml,tf,md}' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Behavior during an identity provider outage defined (existing sessions, error page) | | file:line | keep the session valid locally, notice page |
| Provider limits (429) handled, retries limited | | file:line | backoff with a limit (see `timeouts-retries-and-breaker-math`) |
| Token keys (JWKS) cached | | file:line | cache with expiry |
| Login path without third-party code in the request (hooks with timeout/decoupling) | | file:line | timeout, asynchronous |
| Brute-force protection per account and IP | | file:line, `tests/ratelimit.sh` | limit per account + IP |
| Synthetic login test every minute and alert only on user impact | | monitoring | add a probe |
| Failover/recovery of the identity store practiced (date) | | runbook | schedule a drill |
| Load tests only against your own test environment, not against the provider's production | | test scripts | different environment |

**(b) Dynamic:** Static only for the core of this entry (failover and provider operations cannot be tested meaningfully on a local machine). Partial checks run in existing tests: login brute force `tests/ratelimit.sh`, SSO/OAuth errors `tests/sso-oauth.sh`, outage of an external dependency `tests/integration-outage.sh` (stub the provider as the external API).
- Not checked: Auth0/Okta operations, current limit values, multi-region behavior, numbers from 2019 (self-reported, contradictory).
- Self-assessment against QUALITY.md: 1 source read 2 (contradiction openly noted); 2 core idea with numbers (3 AZ, 300 to 3.4 thousand logins/s, 1x failover per year) 2; 3 rule + when not to use 2; 4 checks 1 (static good, dynamic only via existing tests); 5 source diversity 2 (Auth0 and Microsoft Entra, two independent vendors, both self-reported; post-mortems/Okta not read) = 9/10, honestly 8.5.
- See also: key rotation for login tokens (JWKS) in [security-encryption-kms](security-encryption-kms.md).
