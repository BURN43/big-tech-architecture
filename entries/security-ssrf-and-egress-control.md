# SSRF and egress control: the server calls foreign URLs (webhooks, import, preview)

- Topic: SSRF / outgoing traffic | Risk: high | Keywords: SSRF, webhook delivery, DNS rebinding, redirect, metadata service, IMDSv2, egress proxy, Smokescreen, 169.254.169.254
- Sources (all read 2026-12-27, own summary):
  1. OWASP, preventing SSRF: https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
  2. webhooks.fyi, SSRF in webhook delivery: https://webhooks.fyi/security/ssrf
  3. Stripe Smokescreen (egress proxy): https://github.com/stripe/smokescreen
  4. AWS, instance metadata: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-service.html
  5. AWS Security Blog, IMDSv2 (2019-11-19): https://aws.amazon.com/blogs/security/defense-in-depth-open-firewalls-reverse-proxies-ssrf-vulnerabilities-ec2-instance-metadata-service/

## Summary

- **SSRF:** A customer provides a URL and your server calls it, from inside your network. This lets them reach internal services or the cloud metadata service (`169.254.169.254`, IPv6 `fd00:ec2::254`), which can hand out credentials. Affected: webhook delivery, image and file import, link previews, PDF generation, SSO metadata.
- **Checking at registration is not enough:** The name can later point to an internal address (DNS rebinding). So for **every** delivery, resolve the name, check all addresses and connect to exactly the checked address. Hostname and certificate verification stay in place. This applies to retries too.
- **Do not follow redirects:** They lead around the check and can carry a signature or credentials to a foreign host. For webhooks, 3xx counts as failed.
- **Notations:** `2130706433`, `0x7f000001`, `127.1`, `[::ffff:127.0.0.1]` are all internal. Text blocklists lose. Resolve first, then check the address against network ranges. Reject URLs that different parsers read differently (`http://example.com\@evil.com`).
- **The network as a second layer:** Smokescreen is a CONNECT proxy from Stripe. It resolves names itself, allows only public addresses and can assign roles to clients through mTLS. Side effect: fixed egress addresses that customers can allowlist.
- **Metadata service:** IMDSv2 first requires a token through PUT, valid for 1 second to 6 hours, with a hop limit of 1. It only helps if v1 is switched off (`required`): otherwise both versions are allowed.
- **Availability too:** A response that trickles in ties up a worker even though every single read operation is fast. You need an overall deadline and a size limit.
- **Own measurement:** Python 3.9.6 reports `64:ff9b::7f00:1` (NAT64 to 127.0.0.1), `2002:7f00:1::` (6to4) and `224.0.0.1` as `is_global = True`. So a library function alone is not enough for every version.

## Decision / rationale

- **Is the target fixed (your own partner API)?** Allowlist with the exact hostname, no suffix comparison. Done.
- **Can the target be chosen freely (customer webhook)?** All six: HTTPS on 443 only; resolve once and check **every** address; bind to that address; no redirect; overall deadline and size limit; delivery from a separate worker through an egress proxy without access to the internal network.
- **Is the check in code enough?** For a start yes, if all points are tested. Add an egress proxy or firewall as soon as internal services without their own authentication are in the same network, or more than one place calls foreign URLs (own rule).
- **If the proxy fails:** pause delivery and retry later, never send directly.
- **Customer log:** Show status and duration, not the response text. Otherwise blind SSRF becomes readable SSRF.
- **When not to use:** No blocklist if an allowlist is possible. Do not run your own proxy for a single fixed target API. Smokescreen v2 still had no release tag when read: use v1.
- **Unverified/gap:** No evidence for good deadline values; the starting value of 10 s overall and 64 KB is an own choice. On platforms without access to the connection (some serverless runtimes) it may not be possible to pin the address: then only with an egress proxy.
- Related: [payment-webhook-forgery](payment-webhook-forgery.md) (inbound), [twilio-webhook-delivery-retries-ordering](twilio-webhook-delivery-retries-ordering.md), [file-uploads-signed-urls-and-scanning](file-uploads-signed-urls-and-scanning.md), [prompt-injection-in-ai-features](prompt-injection-in-ai-features.md) (AI tools that fetch URLs), [service-mesh-sidecar-mtls](service-mesh-sidecar-mtls.md)

## Verify

**(a) Static:** in the project folder.

```zsh
print -- '# 1 Calls with a variable URL (for each match: where does the URL come from?)'
rg -n '(fetch|axios(\.\w+)?|got|requests\.\w+|httpx\.\w+|urlopen|http\.Get|curl_init)\( *[a-zA-Z_]|(fetch|axios(\.\w+)?|got)\( *`(https?://[^`/]*)?\$\{|https?\.(get|request)\(' -g '!node_modules' .
print -- '# 2 Fields in which customers store URLs'
rg -n -i 'webhook_?url|callback_?url|image_?url|avatar_?url|import_?url|metadata_?url|jwks_?uri' -g '!node_modules' .
print -- '# 3 Redirects switched off?'
rg -n -i "redirect: *['\"](manual|error)|allow_redirects *= *False|follow_redirects *= *False|maxRedirects: *0|CheckRedirect" -g '!node_modules' .
print -- '# 4 Address check and pinning of the address'
rg -n -i 'is_private|is_global|ipaddress|ipaddr\.js|private-ip|request-filtering-agent|smokescreen|lookup:' -g '!node_modules' .
print -- '# 5 Suspicious: text blocklist'
rg -n "['\"](127\.0\.0\.1|localhost|169\.254\.169\.254)['\"]" -g '!node_modules' .
print -- '# 6 Metadata service: v2 enforced, hop limit?'
rg -n 'http_tokens|HttpTokens|http_put_response_hop_limit|HttpPutResponseHopLimit' .
```

No match proves nothing: enter `unclear` and look for the place in the code.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| All variable targets go through **one** shared send function | | | introduce the function, replace direct calls |
| Check on every delivery and every retry | | | move it into the worker |
| All addresses (IPv4 and IPv6) checked, then bound to them | | | own resolution and pinned connection setup |
| Redirects off, 3xx = error | | | set the option |
| HTTPS/443 only, no user part in the URL | | | parse strictly |
| Overall deadline and size limit | | | abort by clock, not per read operation |
| Response text not in the customer log | | | store only the status |
| IMDSv2 `required` or no metadata access | | | Terraform/launch template |
| Network rule forbids workers internal targets, proxy outage = stop | | | default-deny egress rule |

**(b) Dynamic, local only:** [tests/sec-ssrf.py](../tests/sec-ssrf.py) with [fixture](../tests/fixtures/sec_ssrf_server.py). Names, addresses and network are simulated, nothing leaves the machine.

```zsh
python3 tests/sec-ssrf.py selftest
```

Checked: 23 internal targets and notations, rebinding (first answer public, second internal), redirect to the inside and to a foreign host with a signature, four schemes, port 22, trickling and oversized response.

Trial run 2026-12-27: bad 34 of 38 checks as a gap, good 0 (takes about 4 s because of the slow counterpart).

**Not verified dynamically:** TLS with a pinned address (SNI and certificate), real DNS, a real metadata service, Smokescreen, HTTP libraries of other languages.

Score per QUALITY.md by independent review: 9.5/10 (review round 4, before the defects named there were fixed).
