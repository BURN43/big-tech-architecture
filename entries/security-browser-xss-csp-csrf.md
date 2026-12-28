# Browser protection: XSS, Content Security Policy, CSRF and session cookies

- Topic: Browser security | Risk: high | Keywords: XSS, CSP, nonce, strict-dynamic, Trusted Types, CSRF, SameSite, Sec-Fetch-Site, __Host- cookie, clickjacking, Next.js
- Sources (all read 2026-12-27, own summary):
  1. OWASP, preventing XSS: https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html
  2. OWASP, CSP: https://cheatsheetseries.owasp.org/cheatsheets/Content_Security_Policy_Cheat_Sheet.html
  3. OWASP, preventing CSRF: https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html
  4. Google web.dev, strict CSP: https://web.dev/articles/strict-csp
  5. GitHub, the road to CSP (2016, updated 2022): https://github.blog/engineering/platform-security/githubs-csp-journey/
  6. Next.js, CSP: https://nextjs.org/docs/app/guides/content-security-policy

## Summary

- **XSS (foreign code runs in your page):** The weakest spot counts. 99 protected outputs and one forgotten one make a vulnerable app. Every output must be encoded for its location: HTML text, attribute, script, CSS and URL need different rules.
- **The framework helps, but not everywhere:** Bypasses such as `dangerouslySetInnerHTML`, `innerHTML` and links with `javascript:` remain your own responsibility. React 19 blocks `javascript:` URLs, but that does not replace your own scheme check.
- **User HTML allowed?** Sanitize it with DOMPurify and do not change it afterwards. Serve uploaded files from a separate domain.
- **CSP is the second layer:** It limits the damage but fixes no hole. Lists of allowed domains can often be bypassed. For that reason GitHub even dropped `'self'` for scripts.
- **Strict CSP:** `script-src 'nonce-…' 'strict-dynamic'; object-src 'none'; base-uri 'none'`. The nonce is new for each response and cannot be guessed. Static pages use hashes. No middleware that automatically gives every `<script>` a nonce: it would approve injected code too.
- **The price of the nonce in Next.js:** It forces dynamic rendering. No CDN cache for the page, no ISR, no Partial Prerendering.
- **CSRF (a foreign page triggers actions with your cookie):** The basic protection is a token bound to the session on the server side, ideally from the framework. Merely comparing a cookie with a form field is not enough, because a sibling subdomain can set cookies.
- **`Sec-Fetch-Site`:** in all major browsers since March 2023, over 98% coverage according to OWASP. For the rest, the fallback to `Origin` is mandatory.
- **SameSite is not complete protection:** It applies to the whole registrable domain, and `Lax` lets GET navigation through. Without an explicit value, Chromium still sends new cookies for about 2 minutes on POST as well; Firefox and Safari set no Lax default.
- **XSS defeats every CSRF protection**, because the code then runs in your own origin. So close XSS first.

## Decision / rationale

| Situation | CSP | Why |
|---|---|---|
| Signed-in area, dynamic anyway | Nonce per response | no cache loss, strongest protection |
| Marketing pages, static, CDN | Hashes | stays cacheable |
| Legacy app with inline scripts | `Report-Only` first, fix the reports, then enforce | otherwise the page breaks |

- **CSRF rule:** Every state-changing route that a browser can call with ambient authority (own rule) needs (1) no GET, (2) an exact check of `Sec-Fetch-Site: same-origin` or a matching `Origin`; reject when both headers are missing, (3) a token: bound to the session for cookie-authenticated routes, or a per-launch random token for unauthenticated local services. This includes an unauthenticated service on `127.0.0.1`: any foreign page can still send a `text/plain` POST there without a session cookie. Local services also accept only their own `Host` (`localhost`, `127.0.0.1`, `::1`), so a foreign hostname pointed at `127.0.0.1` cannot read replies (own rule).
- **The login form counts too:** Otherwise an attacker signs the victim in to the attacker's account.
- **JSON does not protect by itself:** A form or `fetch` can send JSON text as `text/plain`. Check `Content-Type` strictly and require a token.
- **Cookie:** `__Host-` in the name, `Secure`, `HttpOnly`, `Path=/`, no `Domain`, `SameSite=Lax` set explicitly.
- **When not to use:** Pure APIs that require a non-cookie `Authorization` header on every request need no CSRF token. No nonce on pages that come entirely from the CDN cache, because then the nonce is the same for everyone. No `SameSite=Strict` for the main cookie if links from emails should open signed in.
- **Unverified/gap:** Trusted Types only read about at OWASP, browser coverage not checked. No own test in a real browser.
- Related: [auth-saas-password-mfa-reset-session](auth-saas-password-mfa-reset-session.md), [file-uploads-signed-urls-and-scanning](file-uploads-signed-urls-and-scanning.md), [cdn-edge-caching](cdn-edge-caching.md), [prompt-injection-in-ai-features](prompt-injection-in-ai-features.md) (model output is foreign text too)

## Verify

**(a) Static:** in the project folder.

```zsh
print -- '# 1 Bypasses of automatic encoding'
rg -n 'dangerouslySetInnerHTML|\.innerHTML *\+?=|\.outerHTML *\+?=|insertAdjacentHTML|document\.write|v-html|\{@html|\|safe\b|mark_safe|raw\(|html_safe' -g '!node_modules' .
print -- '# 2 Is there sanitization?'
rg -n -i 'dompurify|sanitize-html|bleach|nh3' -g '!node_modules' .
print -- '# 3 CSP: where is it set, with unsafe parts?'
rg -n -i 'content-security-policy|unsafe-inline|unsafe-eval|strict-dynamic' -g '!node_modules' .
print -- '# 4 Links from data (scheme checked?)'
rg -n 'href=\{[^}"]+\}|:href=' -g '*.tsx' -g '*.jsx' -g '*.vue' .
print -- '# 5 CSRF protection and origin/host check'
rg -n -i 'csrf|sec-fetch-site|CrossOriginProtection|allowedOrigins|verifyOrigin|verifyHost|allowedHosts' -g '!node_modules' .
rg -n -i "headers\.(host|origin)|headers\[['\"](host|origin)['\"]\]|headers\.get\(['\"](host|origin)['\"]\)|request\.headers\.get\(['\"](host|origin)['\"]\)|request\.get_host\(\)|request\.META\[['\"]HTTP_(?:HOST|ORIGIN)['\"]\]|request\.META\.get\(['\"]HTTP_(?:HOST|ORIGIN)['\"]|\bHost\b" -g '!node_modules' .
print -- '# 6 State-changing GET routes (suspects, read by hand)'
rg -n -i '\.get\(.*(delete|remove|update|logout|confirm|cancel)' -g '*.{ts,js,mjs,cjs,py}' .
print -- '# 7 Cookies and CORS'
rg -n -i 'set-cookie|cookies\(\)\)?\.set|\.cookie\(|set_cookie|samesite|credentials: *true|origin: *true' -g '!node_modules' .
print -- '# 8 postMessage without a fixed counterpart'
rg -n "postMessage\(.*['\"]\*['\"]|addEventListener\(['\"]message|onmessage *=" -g '!node_modules' .
```

No match proves nothing: enter `unclear` and look for the place in the code. For a plain `node:http` server, also search `createServer`, `url.pathname` and `req.method` and read the handler by hand.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Every bypass from 1 has trusted content or sanitization directly before it | | | `textContent` or DOMPurify |
| Data in `<script>` is encoded for scripts (`<` as `\u003c`) | | | safe JSON output |
| Links from data only `http`/`https` | | | scheme allowlist |
| CSP as a header, nonce per response, no effective `unsafe-inline` | | | strict CSP, Report-Only first |
| `object-src`, `base-uri`, `frame-ancestors`, `form-action` set | | | add them |
| Every state-changing route reachable from a browser (including localhost without login) checks origin and token (session token or per-launch random token) | | | central middleware instead of per route |
| Local-only services accept only their own `Host` header | | | allowlist `localhost`, `127.0.0.1` and `::1` |
| No GET changes state | | | switch to POST |
| Session cookie with `__Host-` and all flags | | | set the attributes |
| CORS with credentials only for fixed origins | | | exact list |

**(b) Dynamic, local only (opt-in; starts local example servers):** [tests/sec-browser.py](../tests/sec-browser.py) with [fixture](../tests/fixtures/sec_browser_server.py). The second command evaluates a copied CSP offline and must report `ok` here.

```zsh
python3 tests/sec-browser.py selftest
python3 tests/sec-browser.py csp "script-src 'nonce-abc' 'strict-dynamic'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
```

Checked: four output locations, `javascript:` link, nonce change, CSP rules, cookie flags and eleven CSRF paths (no token, another session, foreign origin, `null`, similar prefix, `cross-site`, sibling subdomain, no origin, JSON as `text/plain`, GET, foreign `Host` header). What counts is whether the state really changes, not just the status.

Trial run 2026-12-28: bad 21 of 24 checks as a gap, good 0. In addition, 29 individual CSP cases evaluated correctly.

**Not verified dynamically:** execution in a real browser, DOM XSS through frontend code, DOMPurify bypasses, clickjacking, Next.js itself.

Score per QUALITY.md by independent review: 9/10 (review round 4, before the defects named there were fixed).
