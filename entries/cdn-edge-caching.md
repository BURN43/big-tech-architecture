# CDN and edge caching: Cache-Control, Vary, cache key, poisoning, private responses
- Topic: Caching responses at the CDN/proxy without leaking private data or poisoning the cache. Risk: high. Keywords: cdn, cache-control, private, no-store, vary, cache-key, purge, cache-poisoning, web-cache-deception, x-forwarded-host, set-cookie
- Sources (read on 2026-12-26):
  1. Cloudflare docs "Default cache behavior", https://developers.cloudflare.com/cache/concepts/default-cache-behavior/ (page "Last updated Dec 22, 2026")
  2. PortSwigger Web Security Academy "Web cache poisoning", https://portswigger.net/web-security/web-cache-poisoning (research by Kettle 2018/2020)
  3. PortSwigger "Web cache deception", https://portswigger.net/web-security/web-cache-deception
  4. MDN "HTTP caching", https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Caching (only the private/shared cache part read, the rest only skimmed)
- Summary (own words):
  - The CDN follows the headers of the origin server. Cloudflare does not cache on `private`, `no-store`, `no-cache`, `max-age=0`, on `Set-Cookie`, or for methods other than GET; it caches on `public` with `max-age` above 0. HTML and JSON are not cached by default; the decision is based on the file extension (css, js, png, pdf, zip ...), not on the content type. Without headers, default times per status code apply (200/301: 120 minutes, 404: 3 minutes).
  - The cache key is usually the request line plus the host. Everything else is "unkeyed" and ignored. Poisoning: An attacker finds a header (e.g. `X-Forwarded-Host`) that changes the response but is not part of the key, gets the cache to store the manipulated response, and all users with the same key receive it. Countermeasures according to the source: switch off caching where it is not needed; restrict it to static content; disable unneeded headers at the CDN; where a header influences the response, include it in the key (`Vary`, unverified in my reading; the page treats this as a design question).
  - Web cache deception: The attacker lures a victim to an ambiguous URL (such as `/account/x.css`); the origin delivers the private page, the CDN takes it for static because of the extension and stores it, and the attacker requests the same URL. Remedy: dynamic responses with `Cache-Control: no-store, private`, CDN rules must not override the header, enable the CDN's protection feature (content type must match the extension), align path interpretation between origin and cache.
  - MDN: A cookie alone does not automatically make a response private; personalized content needs `private`. The combined mix `no-store, no-cache, max-age=0, must-revalidate, proxy-revalidate` is a workaround for old proxies.
- Decision/Rationale: For personal responses: when in doubt, do not cache. The CDN should hold static content and deliberately released public pages; the origin controls this via headers, not the CDN via a "cache everything" rule.
- Decision rule: Static, versioned files: `public, max-age=31536000, immutable` (file name with hash). Public HTML pages: short time + purge on change. Everything with login, cookie, shopping cart, API with token: `private, no-store`. If the response varies by header (language, compression): set `Vary` or remove the header at the CDN.
- When not to use: Very small sites without load; responses that always differ per user. "Cache everything" rules only with exceptions for private paths.
- Purge/invalidation: not covered in depth in the sources read, unverified; in practice: cache busting via file names with a hash instead of purge for assets.

## Verify
**(a) Static.** Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 Where are headers set
rg -n -i 'Cache-Control|s-maxage|stale-while-revalidate|Surrogate-Control' -g '!**/node_modules/**' .
# 2 Next.js: dynamic pages and configuration
rg -n 'revalidate|force-dynamic|cache: *["\x27]|unstable_cache|headers\(\)|cookies\(\)' -g '*.{ts,tsx,js,jsx,mjs}' -g '!**/node_modules/**' .
# 3 Express, Fastify, Django, Flask, nginx
rg -n 'set\(.Cache-Control|[hH]eader\(.Cache-Control|add_header|@cache_page|cache_control' -g '!**/node_modules/**' .
# 4 Header reflected in links or URLs of the response
rg -n -i 'X-Forwarded-Host|req\.hostname|request\.host|headers.*\bhost\b' -g '!**/node_modules/**' .
# 5 CDN configuration (vercel.json, Cloudflare rules, nginx)
rg -n -i 'proxy_cache|cache everything|edge_cache_ttl' -g '!**/node_modules/**' .
```
Reading guide: on 2, pages with `cookies()`/`headers()` are dynamic; in `next.config.*` read the `headers()` block for `source` patterns that are too broad. On 3, auth routes must have `no-store`.

- Result table:

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| All login/account/API responses `no-store` or `private` | | `curl -sI` per path with cookie | middleware sets the header for `/api`, `/account` |
| No `public`/`s-maxage` together with `Set-Cookie` | | header output | remove header or cookie |
| Hash static files and cache them for a long time | | build output, headers | `immutable` + hash |
| No "cache everything" CDN rule without exceptions | | CDN configuration | exceptions for private paths |
| Path `/account/x.css` or similar returns 404 (no path mapping) | | `curl` | strict router, 404 |
| Reflected headers (Host, X-Forwarded-*) not in responses/links | | `rg` matches, test | fixed base URL from configuration |
| `Vary` correct for responses that vary by header | | headers | add `Vary` or remove the variant |
| Purge process/file name hash in place | | docs, pipeline | hash instead of purge |

- Dynamic (local only): `tests/cdn-cache.sh` (self-test) or `tests/cdn-cache.sh http://localhost:PORT /path1 /path2` against your OWN environment. Fixture `tests/fixtures/cdn_server.py bad|good PORT`: origin plus a simple edge cache (key = path). Checks Cache-Control on private paths, whether user B sees user A's data (web cache deception) and whether `X-Forwarded-Host` ends up in the cached body. Self-test result: bad detects 4 gaps (missing header, public on the private `.css` variant, leak, poisoning), good passes; `RESULT: ok/gap`.
- Not checked: a real CDN (only a model with my simplifications, e.g. Vary is not evaluated at the edge), purge, tiered cache, cache key customizations of individual vendors, timing behavior (TTL).
- Self-assessment: source read 2, core idea 2 (numbers: 120/3 minutes), rule + when not to use 2, checks 2, source diversity 1 (three independent sources, but no company case study, purge unverified) = 9/10, honestly 8.5.
