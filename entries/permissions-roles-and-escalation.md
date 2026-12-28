# Permissions: roles, admin areas and role escalation (RBAC/ABAC, mass assignment)
- Topic: Who may do what, and how does a normal user make themselves an admin? | Risk: high | Keywords: rbac, abac, role, isAdmin, admin, mass assignment, autobinding, deny by default, middleware, guard
- Sources (all read on 2026-12-26, own summary):
  1. OWASP, Authorization Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html
  2. OWASP, Mass Assignment Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Mass_Assignment_Cheat_Sheet.html
  3. GitHub blog (Tom Preston-Werner, 2012-03-04), "Public Key Security Vulnerability and Mitigation", https://github.blog/news-insights/company-news/public-key-security-vulnerability-and-mitigation/ (company example; page updated in 2021)

## Summary
- Permissions must be checked on every request on the server, no matter whether it comes from AJAX, a server or elsewhere. A single forgotten check is enough for the attacker. Better to configure centrally (middleware, policy) than per function (OWASP 1).
- "Deny by default": without a matching rule the request is rejected. Every granted permission must be justifiable. Configure explicitly, do not trust framework defaults, which can change (OWASP 1).
- RBAC (roles) is simple but can lead to "role explosion". ABAC (attributes such as owner, tenant, time of day) fits the principle of least privilege more finely (OWASP 1).
- Mass assignment: Frameworks bind request fields to objects automatically. If the attacker additionally sends `isAdmin=true`, that field is set too. OWASP recommends dedicated input objects (DTO) with only the allowed fields, and allow-lists instead of block-lists, because block-lists forget new fields (OWASP 2).
- GitHub 2012: Through a form for public keys, a user added their own key to the `rails` organization and could push there. Cause according to GitHub: form parameters were not checked (mass assignment). Fix after about an hour (8:49 attack, 9:53 fix), three accounts affected, followed by an audit of the entire code.

## Decision / rationale
- Writing endpoints accept only explicitly allowed fields (allow-list/DTO); role, owner, tenant, price and status never come from the request body but from the session/server.
- Changing a role is a separate admin action with its own check, not part of the profile update.
- When not to use: Very small apps with only one role need no ABAC; they still need an allow-list for fields. Hiding a menu is not protection (the check belongs at the server endpoint).
- Unverified (not read in the sources): how large companies model permissions internally (e.g. the Google Zanzibar paper was not readable, PDF).

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok". For a plain `node:http` server or a custom router, search `createServer`, `url.pathname` and `req.method` and read the handler by hand.
```bash
# 1 List all routes (Next.js, Express, FastAPI/Flask, plain node:http), then read auth and role per route
rg --files . | rg 'app/api/.*/route\.(ts|js|mjs)$'
rg -n '(router|app)\.(get|post|put|patch|delete)\(' -g '*.{ts,tsx,js,jsx,mjs,cjs}' .
rg -n 'createServer\(|url\.pathname|req\.method' -g '*.{ts,tsx,js,jsx,mjs,cjs}' .
rg -n '@(app|router)\.(get|post|put|patch|delete|route)' -g '*.py' .
# 2 Central check instead of individual checks
rg -n 'middleware|requireRole|requireAdmin|authorize|\bcan\(|Depends\(|login_required|permission_classes' -g '*.{ts,tsx,js,jsx,mjs,cjs,py}' .
# 3 Role taken from the request body
rg -n 'req\.body|request\.json|await req\.json\(\)|\.\.\.body|Object\.assign\(' -g '*.{ts,tsx,js,jsx,mjs,cjs,py}' .
rg -n -i '\brole\b|is_?admin' -g '*.{ts,tsx,js,jsx,mjs,cjs,py}' .
# 4 Prisma: whole object in update or create, also across several lines
rg -n -U '(update|create|upsert)(Many)?\(\{[^;]*?data: *(body|req\.body|input|data)\b' -g '*.ts' .
rg -n -U 'data: *\{\s*\.\.\.' -g '*.ts' .
# 5 Python: model update with a whole dict, Django form with all fields
rg -n 'setattr\(|\.update\(\*\*|\*\*(request|payload|data)|fields = "__all__"' -g '*.py' .
# 6 Schemas with an allow-list
rg -n 'z\.object\(|\.strict\(\)|\.pick\(|class .*\(BaseModel\)' -g '*.{ts,py}' .
# 7 Server Actions check for themselves: session and role at the start of the function
rg -n '["\x27]use server["\x27]' -g '*.{ts,tsx}' .
# 8 Admin areas: check on the server or only in the frontend
rg -n '/admin|isAdmin|role *===? *["\x27]admin' -g '*.{ts,tsx,js,jsx,mjs,cjs,py}' .
```
Reading guide: for 2, open `middleware.ts` (does the matcher cover `/api` and `/admin`?); for 3, check matches of both lines in the same file, plus `data: req.body` and `**request.json`; for 5, Pydantic: does the input schema contain `role`?; for 6, Zod `.strict()` rejects extra fields.

Result table (to be filled in by the reviewer):

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Every route has auth or an explicit local-only guard (token plus Host/Origin; own rule), admin routes also a role check | | | central middleware/token check, default = reject; loopback alone is not access control |
| Role/owner/tenant never from the request body | | | set fields from the session |
| Update endpoints with an allow-list/DTO | | | Zod `pick`/`.strict()`, Pydantic schema without `role` |
| Role change only through a separate admin endpoint | | | endpoint with a role check, audit entry |
| Admin UI check also on the server | | | check in the route handler/Server Action |

**(b) Dynamic** (opt-in; skip in read-only reviews; local only, test user with a normal role!): `tests/authz-escalation.sh BASE_URL USER_TOKEN [ADMIN_PATH] [ROLE_PATH with ID] [PROFILE_PATH] [USER_ID]`. Checks: admin path without a token and with a normal token, role change with a normal token, profile update with `role`/`roles`/`isAdmin`/`is_admin`/`admin`/`superuser`/`permissions`, also nested under `user`. First a harmless change must succeed (default: the name from the profile, otherwise `HARMLESS='{...}'` and for PUT `METHOD=PUT`), otherwise `unclear`. Afterwards all role fields in the profile must be unchanged and the admin path must still reject. The test changes data of the test user; do not run it against real accounts.
- Trial run: `python3 tests/fixtures/authz_server.py bad 19300` and `good 19301`, then `tests/authz-escalation.sh http://127.0.0.1:19300 tok_user`. Result on 2026-12-26: bad = `RESULT: gap` (admin list 200, role change 200, role changed via profile), good = `RESULT: ok`.
- `unclear` (exit 2) appears when the role cannot be read beforehand or a path returns 404. With `ADMIN_TOKEN=...` in front, the test proves that the admin path exists.
- Limit: If the role is in the token, the test only sees a changed database after a new login: put `NEW_LOGIN='command that prints a fresh token'` in front.
- Limit: The test only knows the field names listed and needs a token of a non-admin role. Horizontal escalation (other people's objects) is covered by `tests/tenant-isolation.sh`.
