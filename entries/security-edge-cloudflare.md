# Edge protection: DDoS, WAF, origin bypass, bot check, DNS and API tokens (Cloudflare)

- Topic: Edge / Cloudflare | Risk: high | Keywords: DDoS, WAF, origin IP, Tunnel, Authenticated Origin Pulls, mTLS, Turnstile, Siteverify, subdomain takeover, API token, workers.dev, preview URL
- Sources (all read 2026-12-27, own summary):
  1. Cloudflare, protecting the origin: https://developers.cloudflare.com/fundamentals/security/protect-your-origin-server/
  2. Cloudflare, Authenticated Origin Pulls: https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/
  3. Cloudflare, headers and visitor IP: https://developers.cloudflare.com/fundamentals/reference/http-headers/
  4. Cloudflare, Turnstile server-side check: https://developers.cloudflare.com/turnstile/get-started/server-side-validation/
  5. Cloudflare, DDoS ruleset: https://developers.cloudflare.com/ddos-protection/managed-rulesets/http/ and WAF: https://developers.cloudflare.com/waf/managed-rules/
  6. Cloudflare, API tokens and Global Key: https://developers.cloudflare.com/fundamentals/api/get-started/create-token/ , https://developers.cloudflare.com/fundamentals/api/get-started/keys/
  7. Cloudflare, workers.dev and preview URLs: https://developers.cloudflare.com/workers/configuration/routing/workers-dev/ , https://developers.cloudflare.com/workers/configuration/previews/
  8. Cloudflare, validating the Access JWT: https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/
  9. Microsoft (independent), dangling DNS records: https://learn.microsoft.com/en-us/azure/security/fundamentals/subdomain-takeover

## Summary

- **Core problem:** WAF, DDoS protection and bot checks only act on traffic that passes through the edge. Anyone who reaches the origin (your own server) directly bypasses everything. The address often becomes known through a DNS-only record (for example mail on the same server) or old DNS data. Change the origin IP after the move.
- **An IP allowlist is not enough:** All customers share the Cloudflare addresses. They prove that traffic comes from Cloudflare, not that it comes from your zone.
- **Authenticated Origin Pulls (AOP):** The global certificate is shared across accounts and also proves only the Cloudflare network. Your own certificate per zone or hostname ties traffic to your account only if the server trusts nothing but the certificate authority (CA) created for it, or checks the specific certificate. If it accepts other certificates from the same CA, the door stays open. Switching AOP on enforces nothing by itself: the server must require the certificate. With SSL mode Off or Flexible, AOP has no effect.
- **Tunnel:** The server only opens outgoing connections, so no open inbound port is needed. AOP is then unnecessary.
- **Visitor IP:** `CF-Connecting-IP` is not proof of identity. IP rules and rate limits may trust it only if the connection itself is proven (Tunnel or mTLS). Parts of `X-Forwarded-For` supplied by the client can be forged.
- **DDoS and WAF:** DDoS protection on layers 3, 4 and 7 is included in all plans without a volume limit ([DDoS overview](https://developers.cloudflare.com/ddos-protection/)). By default, however, one of the HTTP rules only triggers from 1,000 origin errors per second (sensitivity is adjustable): small, expensive attacks need your own limits. The WAF inspects the body only up to a plan-dependent limit, and the rest may pass unchecked. It does not replace a fix in the code.
- **Turnstile:** The widget alone does not protect. The server must check every token with Siteverify. A token is valid for 300 seconds and meant for one use. The block only takes effect once the use is known across the Cloudflare network: also protect high-impact actions against double execution yourself. In addition, compare `hostname` and `action`.
- **Dangling DNS records:** If a CNAME points to a deleted resource, a stranger can create that name again there. They get a valid TLS certificate, possibly cookies of the parent domain, and a credible phishing address.
- **Side entrances with Workers:** `workers.dev`, version URLs and preview URLs are public and run past the zone rules, versions in some cases on production data. Switching off `workers.dev` does not switch off preview URLs. If it is switched off only in the dashboard, `workers.dev` comes back with the next Wrangler deploy.
- **API access:** The Global Key has all rights of the user. Use one token per purpose instead, with a single permission, a single zone, an expiry and an IP filter.

## Decision / rationale

| Situation | Choice |
|---|---|
| Server run by you, extra process possible | Tunnel, all inbound ports closed |
| Origin must be publicly reachable (e.g. load balancer) | AOP with **your own** certificate per zone from a CA used only for this zone, plus a Cloudflare IP allowlist as a second layer |
| Only a PaaS URL, neither Tunnel nor mTLS possible | secret header from the edge as a weaker substitute (own conclusion: shared secret, rotate it, do not log it), switch off the platform's default URL |
| Internal interface | Access in front AND check the JWT in the app (signature, `iss`, `aud`, `exp`) |

- **Turnstile when the verification service is down:** Reject sign-up and password reset (fail closed). For login, a strict rate limit can serve as a substitute so that customers are not locked out (own trade-off).
- **Order when tearing down:** delete the DNS record first, then the resource.
- **When not to use:** No Turnstile on pure machine APIs (use keys and quotas there). No AOP in addition to Tunnel. Do not use WAF skip rules for whole paths to solve false positives, set them per rule and parameter.
- **Unverified/gap:** Look up the body inspection limit per plan in your own account, the information read was not clear. The OWASP testing guide on subdomain takeover could not be read; the only evidence here is Microsoft. AOP, Tunnel and Turnstile rest on the vendor's own content.
- Related: [attack-surface-and-exposed-endpoints](attack-surface-and-exposed-endpoints.md), [rate-limiting](rate-limiting.md), [cdn-edge-caching](cdn-edge-caching.md), [cloudflare-2019-global-rollout-regex](cloudflare-2019-global-rollout-regex.md), [secrets-and-configuration](secrets-and-configuration.md)

## Verify

**(a) Static:** run in the project folder. No match only means "not in the code". Many settings live in the dashboard: then `unclear`.

```zsh
print -- '# 1 Side entrances: workers_dev / preview_urls set? A missing key is a finding too'
rg -n --no-ignore-vcs 'workers_dev|preview_urls' -g 'wrangler*.toml' -g 'wrangler*.json*' .
print -- '# 2 Tunnel: insecure check towards the service, catch-all rule, credentials in the repo'
rg -n --hidden 'noTLSVerify|http_status:404|credentials-file|TUNNEL_TOKEN' -g '!.git' .
print -- '# 3 Weak SSL mode, unproxied records, skip rules in Terraform'
rg -n 'ssl *= *"(off|flexible)"|proxied *= *false|action *= *"skip"' -g '*.tf' .
print -- '# 4 Global Key instead of a token'
rg -n --hidden 'X-Auth-Key|CF_API_KEY|CLOUDFLARE_API_KEY|cfk_' -g '!.git' .
print -- '# 5 Turnstile: widget without Siteverify? Compare both lines'
rg -l 'cf-turnstile|turnstile' . ; print -- '--- Server check:' ; rg -n 'siteverify' .
print -- '# 6 Who trusts the visitor IP?'
rg -n -i 'cf-connecting-ip|x-forwarded-for|trust proxy|x-real-ip' .
print -- '# 7 Access JWT: header read, but aud checked?'
rg -n -i 'cf-access-jwt-assertion|cf-access-authenticated-user-email' .
```

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Origin accepts only Tunnel or mTLS with your own certificate | | Server/proxy configuration | require a client certificate, close ports |
| SSL mode Full (strict), not Flexible/Off | | Terraform or account | switch it |
| No DNS-only record with the origin IP | | DNS export | set to proxied, separate mail, change the IP |
| Visitor IP used only after the connection is proven | | Middleware | change the order |
| Turnstile: Siteverify, `hostname`, `action`, outage rule | | Login/sign-up route | add the server check |
| Own limits for expensive endpoints below the DDoS threshold | | Rate limit rules | limit per account and IP |
| All CNAME/MX/NS targets still belong to us | | DNS export + inventory | delete the record |
| `workers_dev` and `preview_urls` set explicitly | | wrangler file | `false` or Access in front |
| API token: one purpose, one zone, expiry; no Global Key | | Token list in the account | issue a new token, revoke the old one |

**(b) Dynamic, local only:** [tests/sec-edge.py](../tests/sec-edge.py) with [fixture](../tests/fixtures/sec_edge_server.py) (needs `openssl`).

```zsh
python3 tests/sec-edge.py selftest
```

The test builds real mTLS with two certificate authorities (your own and a foreign one) and a local replica of Siteverify. Checked: access without a certificate and with a foreign one, forged visitor IP, token missing, invented, expired, used twice, wrong host, wrong action, outage. DNS part offline: `dns RECORDS.json INVENTORY.txt` reports targets outside the inventory.

Trial run 2026-12-27: bad 11 of 15 checks as a gap, good 0, DNS part ok.

**Not verified dynamically:** a real Cloudflare account, WAF rules, DDoS behavior, Tunnel, Access. The offline test does not tell whether a DNS target can actually be taken over.

Score per QUALITY.md by independent review: 8/10 (review round 4, before the defects named there were fixed).
