# Audit log, SSO/OAuth/OIDC and sessions
- Topic: Who changed what and when (no secrets in the log, not changeable afterwards), and which mistakes happen with login via OAuth/OIDC and with sessions/logout? | Risk: high | Keywords: audit log, logging, state, redirect_uri, pkce, nonce, id_token, iss, aud, session, logout, cookie, httponly, samesite
- Sources (all read on 2026-12-26, own summary; standards/guidelines throughout, no company blogs, see gap below):
  1. IETF, RFC 9700 "Best Current Practice for OAuth 2.0 Security", https://www.rfc-editor.org/rfc/rfc9700.html
  2. OpenID Foundation, OpenID Connect Core 1.0, https://openid.net/specs/openid-connect-core-1_0.html (section on ID token validation)
  3. OWASP, Logging Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html
  4. OWASP, Session Management Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html

## Summary
- Redirect URI: The authorization server must compare the `redirect_uri` with the registered address character by character (only exception: the port for local native apps). Prefix or pattern matching lets codes and tokens leak to foreign addresses (RFC 9700).
- CSRF on the callback: The client must prevent a third party from injecting a callback. The classic way is a random `state` value that is bound to the browser and compared on the callback; the alternative is PKCE if the server supports it. Public clients must use PKCE, for confidential clients it is recommended (RFC 9700).
- No longer use: password grant ("MUST NOT"), access token in the URL (query parameter). With several identity providers, use mix-up protection (check the issuer).
- Validate the OIDC ID token: signature, `iss` must exactly match the expected issuer, `aud` must contain your own client ID, `exp` must not have passed, `nonce` must match the value sent (OIDC Core 3.1.3.7).
- Audit log: record who (user/source), when (synchronized time), what (event, target) and with which result. Passwords, access tokens, session IDs and sensitive personal data do not belong in the log; remove, mask or hash them. Protect the log against modification and deletion, make tampering detectable, make logging impossible to switch off, test logging failure (OWASP 3).
- Session: session ID from a cryptographically secure random generator, at least 128 bits (OWASP minimum for the entropy: 64 bits); cookie with `Secure`, `HttpOnly`, `SameSite`; invalidate on the server at logout, idle and absolute timeout (OWASP 4). After login (and every privilege change) the session ID must be renewed, otherwise session fixation is possible. On expiry the session is invalidated on both client and server; on the server this is mandatory.

## Decision / Rationale
- Login only via the code flow (with PKCE, `state`), exact `redirect_uri` list, validate the ID token completely (use a library, do not build it yourself).
- Audit events as a separate, append-only table/sink; application code has no update/delete on it. Log a list of fields (keys) instead of the raw body.
- **When a tenant is deleted, its audit entries are not simply deleted with it** (own rule, not legal advice): Entries hold internal IDs instead of names and emails from the start. The deletion job removes the table that maps IDs to people, the entries stay until their own retention period ends, and then an automatic job deletes them. Offer the customer an export before the deletion. The deletion itself is an entry too (which tenant ID, when, who ordered it, which stores were cleared). Fix the period and the legal basis per type of entry with your data protection officer. Free text and IP addresses are personal data: leave them out or give them a shorter period. No foreign key with `ON DELETE CASCADE` from the tenant to the audit table.
- When not to use: Merely logging all request bodies is not an audit log. Small internal tools without external users need no hash-chained log; append-only is enough.
- Unverified/gap: No company source read (e.g. Okta/Auth0 incident reports); "immutable" in the technical sense (WORM storage, hash chain) is not backed by a company example here, OWASP only names tamper detection.

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 state or PKCE at login start
rg -n '\bstate\b|code_challenge|code_verifier|pkce|generators\.state|randomBytes' -g '*.{ts,tsx,js,py}' .
# 2 state compared on the callback: open and read the files
rg -l 'callback' -g '*.{ts,tsx,js,py}' .
# 3 Hard-coded, exact redirect_uri; in .env show only the name
rg -n 'redirect_uri|redirectUri|callbackUrl|redirects?:' -g '*.{ts,tsx,js,py,json}' .
rg -n -o --hidden --no-ignore '^\w*(REDIRECT|CALLBACK)\w*' -g '.env*' -g '!**/node_modules/**' .
# 4 ID token validation
rg -n 'jwt\.(verify|decode)|jwtVerify|decodeJwt|decode\(.*verify.*false|verify_signature.*False|algorithms|audience|issuer|nonce' -g '*.{ts,tsx,js,py}' .
# 5 Auth library and version
rg -n -i 'next-auth|@auth/|better-auth|passport|authlib|python-jose|pyjwt' -g 'package.json' -g 'pyproject.toml' -g 'requirements*.txt' .
# 6 Cookie flags
rg -n -i 'httpOnly|sameSite|secure:|SESSION_COOKIE_|set_cookie\(' -g '*.{ts,tsx,js,py}' .
# 7 Logout on the server
rg -n 'logout|signOut|sign_out|session\.(destroy|delete|clear)' -g '*.{ts,tsx,js,py}' .
# 8 Session ID renewed after login
rg -n 'regenerate|rotate|cycle_key|session\.new' -g '*.{ts,tsx,js,py}' .
# 9 Audit log: events
rg -n -i 'audit|activity_?log' -g '*.{ts,tsx,js,py,prisma,sql}' .
# 10 Audit log append-only: every match is a gap
rg -n -i 'audit_?log\.(update|delete)|(DELETE FROM|UPDATE) "?audit' -g '*.{ts,tsx,js,py,sql}' .
# 11 Secrets in the log
rg -n -i '(console\.log|logger\.\w+|logging\.\w+)\(.*(req\.body|request\.json|password|token|authorization|headers)' -g '*.{ts,tsx,js,py}' .
```
Reading guide:
- On 1: NextAuth/Auth.js uses `checks: ["pkce","state"]`, Authlib/oauthlib `state=`. On 2: comparison with cookie/session, otherwise abort.
- On 3: `startsWith`, `includes`, `endsWith` or `indexOf` nearby = prefix mistake; value taken unchecked from the query = gap.
- On 4: only `decode` without `verify` = gap; allowing `alg: none` = gap. On 6 (Django): `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY`, `SESSION_COOKIE_SAMESITE`.
- On 7: Is the session deleted in the DB/store, or only the cookie? JWT sessions: revocation or short expiry?
- On 9: Are the fields actor, action, target, createdAt, ip present? On 10: Does the app's DB role have no UPDATE/DELETE on the table?

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| state or PKCE present and checked | | | turn on the library option (`checks`) |
| redirect_uri registered exactly | | | hard-code the list, no prefix |
| ID token: signature, iss, aud, exp, nonce | | | library function instead of `decode` |
| Session cookie HttpOnly, Secure, SameSite | | | set cookie options |
| Logout invalidates the session on the server | | | delete the session entry/increase the token version |
| New session ID after login | | | add `regenerate`/rotation |
| Tenant deletion: audit entries stay with IDs only, have an end date, no cascade | | | separate retention job, remove the foreign key with `CASCADE` |
| Audit log with who/when/what, without secrets, without update/delete | | | append-only table, field list instead of body |

**(b) Dynamic** (only locally against your own test servers): 
- `tests/sso-oauth.sh BASE_URL` (paths adjustable via environment): checks that `state` is random, a foreign `redirect_uri` (including the prefix trick `app.test.evil.test`) is rejected, a wrong `state` on the callback is rejected, a new session ID is issued despite a preset one, cookie flags, session invalid after logout.
- `tests/audit-log.sh BASE_URL USER_TOKEN ADMIN_TOKEN`: triggers an action with a marker password and a rejected attempt, then reads the log: who/when/what present, marker/token not in the log, deleting an entry rejected, rejected attempt logged.
- Trial run: `python3 tests/fixtures/sso_audit_server.py bad 19310` / `good 19311`. Result 2026-12-26: bad = `RESULT: gap` (both scripts, each detected all built-in flaws), good = `RESULT: ok`.
- Not checked dynamically: real IdP flows (the fixture plays IdP and app in one), ID token signature/`aud`/`nonce` (static only), PKCE, idle/absolute timeout.
- See also: creating and disabling users automatically (SCIM) in [saas-scim-user-provisioning](saas-scim-user-provisioning.md).
