# Supabase/Postgres: row level security for tenant separation, views, service_role, performance
- Topic: Separating tenants and users directly in the database (Postgres RLS) instead of only in application code, and the typical gaps (RLS forgotten, views, keys in the browser, slow policies). Complements `idor-and-tenant-isolation` and `saas-multitenancy`. | Risk: high | Keywords: supabase, postgres, rls, row level security, policy, auth.uid, service_role, anon, security_invoker, with check, bypassrls, pgtap, tenant_id
- Sources (1 and 2 read 2026-12-26, 1 again and 3, 4 read 2026-12-27; docs, own summary):
  1. Supabase docs "Row Level Security", https://supabase.com/docs/guides/database/postgres/row-level-security
  2. Supabase docs "RLS performance and best practices", https://supabase.com/docs/guides/database/postgres/row-level-security-performance
  3. PostgreSQL docs "Row Security Policies", https://www.postgresql.org/docs/current/ddl-rowsecurity.html
  4. PostgreSQL docs "CREATE POLICY", https://www.postgresql.org/docs/current/sql-createpolicy.html
  Gap: Vercel Engineering (edge/multi-tenant) could not be read (404); no independent operational retrospective on RLS read. This is reference documentation, not a case study.

## Summary
- A policy is a rule that Postgres attaches to every query on the table like an additional `WHERE` (example from the docs: `using ( (select auth.uid()) = user_id )`). A table without RLS in a schema reachable through the API can be read and written by every role that has the privilege. Policies do not revoke privileges: without `revoke`, the insert path for `anon`, for example, stays open.
- Roles: `anon` (not signed in), `authenticated`, `service_role` (bypasses RLS, server side only; "Never use a secret key in the browser"). A secret key only bypasses RLS if the request carries no user token; with a user token, that user's policies apply.
- Traps according to the docs: (1) `to anon using ( true )` gives all visitors read access; (2) views are created with the owner `postgres` and bypass RLS, except from Postgres 15 with `security_invoker = true` (older: revoke access or move to a schema that is not exposed); (3) UPDATE needs a matching SELECT policy. If `with check` is missing, `using` also applies to the new row (sources 1 and 4). Set it explicitly if the new row should be checked more strictly; (4) `security definer` functions run as the owner and bypass RLS if the owner is allowed to (on Supabase `postgres` with `bypassrls`); (5) if `to` is missing, the policy applies to all roles, including `anon`.
- Who bypasses RLS (source 3): superusers and roles with `BYPASSRLS` always. The table owner normally does too, except after `ALTER TABLE ... FORCE ROW LEVEL SECURITY`. If RLS is on but there is no policy, everything is blocked. Several policies are combined with OR (permissive, the default), only `restrictive` ones with AND: so a single policy that is too broad opens the table. Unique and foreign key checks bypass RLS and can reveal that a value exists.
- Performance: The docs' examples write `(select auth.uid())` instead of `auth.uid()` and advise indexing the columns filtered in policies; policies without joins ("no join" example). Reason according to source 1: the `select` wrapper creates an `initPlan`, and Postgres remembers the result per statement instead of calling the function for every row. This only works if the result does not depend on the row. Diagnosis according to the docs: `EXPLAIN ANALYZE` with JWT claims and role set; warning sign `Rows Removed by Filter` (example plan: execution 171 ms when filtering across the table, docs example, not reproduced by me).
- Tests: per table, pgTAP tests (`supabase/tests/`) for allow and deny per operation and role.

## Decision / rationale
- RLS is the last line of defense: even a bug in the application code then returns no rows of others. For tenant separation: `tenant_id` on every row, membership through a table/`app_metadata` (not from data the user can change), `with check` required for INSERT, and for UPDATE/ALL when the new row should be checked more strictly than the old one (otherwise `using` applies).
- When not to use: If you work only through your own server API with a single database user, RLS gives you little as long as the server filters tenants itself; RLS pays off when the browser accesses the database directly through the Data API/Realtime or several services use the same database. Policies with complex joins on very large tables need measurement (see plan), otherwise a server filter plus tests.
- Prisma and other servers with their own database user: If the same user runs migrations and serves the app, it owns every table, and RLS has no effect for it without `FORCE ROW LEVEL SECURITY`. Smallest fix: `FORCE` per table. Better: separate roles, with an app role that owns nothing, without `superuser`, without `bypassrls`. The app must set the tenant per transaction (e.g. `set_config('app.tenant_id', ..., true)`); I have not read exactly how this works with Prisma and pooling (unverified).
- Unverified: measurements on your own data, execution times (docs examples only).

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line separately. No match means "unclear", not "ok".
```bash
# 1 Scanner: adjust the path to this repo and to the project
python3 tests/rls-static.py .
# 2 Manual check: tables against ENABLE and FORCE
rg -n -i 'create\s+(unlogged\s+)?table' -g '*.sql' .
rg -n -i '(enable|disable|force)\s+row\s+level\s+security' -g '*.sql' .
# 3 where the admin key is read, allowed on the server only
rg -n 'service_role|SERVICE_ROLE|SUPABASE_SECRET' -g '*.{ts,tsx,js,jsx,mjs,py}' .
# 4 Functions that can bypass RLS
rg -n -i 'security\s+definer' -g '*.sql' .
# 5 Roles that always bypass RLS
rg -n -i '\bbypassrls\b|\bsuperuser\b' -g '*.sql' .
# 6 Index on tenant_id or user_id present
rg -n -i 'create\s+(unique\s+)?index' -g '*.sql' .
# 7 pgTAP tests present
rg --files -g '**/supabase/tests/**' .
```
The scanner reports as a gap: table without RLS (also in Prisma notation `"User"`), `using (true)` for `anon`, `public` or without `to`, view without `security_invoker`, `auth.uid()` without `(select ...)`, service_role/secret key with a public prefix. As a note: missing `FORCE`, missing `with check`. If no table is found, it reports `unclear`.

Against your own test database (shows owner, RLS, FORCE per table; then whether the app role may bypass RLS):
```sql
select relname, relowner::regrole, relrowsecurity, relforcerowsecurity from pg_class where relkind in ('r','p') and relnamespace = 'public'::regnamespace;
select rolname, rolsuper, rolbypassrls from pg_roles where rolname = current_user;
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| RLS on every table in exposed schemas | | `rls-static.py` output | `alter table ... enable row level security` |
| Privileges for `anon`/`authenticated` revoked where not needed | | SQL | `revoke all ... from anon` |
| Views with `security_invoker = true` | | SQL | recreate the view |
| Table owner = app user? Then `FORCE` on every table; app role without `superuser`/`bypassrls` | | SQL query above | `alter table ... force row level security` or a separate app role |
| INSERT policies with `with check`; UPDATE/ALL decided deliberately (if missing, `using` applies) | | SQL | set `with check` if the new row should be checked more strictly |
| No `using (true)` and no `with check (true)` for `anon`, `public` or without `to` (unless deliberately public) | | `rls-static.py` output | `to authenticated` and a tenant condition |
| Secret key/service_role never in browser code or `NEXT_PUBLIC_` | | `rg` matches | route handler |
| Policy columns indexed, `(select auth.uid())` | | SQL, `EXPLAIN` | index + select wrapper |
| pgTAP tests for allow/deny per role | | `supabase/tests/` | test per table |
| Tenant test passed against the running app | | `tests/tenant-isolation.sh` | see `idor-and-tenant-isolation` |

**(b) Dynamic:** Two tests, both local only, last measured 2026-12-27:
- `python3 tests/rls-static.py selftest` checks the scanner on four fixture folders and 61 individual cases (dump format of the Supabase CLI, several actions in one `alter table`, commented-out RLS, `to public`, missing `to`, `with check (true)`, later `alter policy` and `drop` commands, `$$` texts and functions, rolled-back transactions, renamed tables, folder without SQL and so on): `rls_bad` = gap (five findings), `rls_prisma_bad` = gap (four findings: `"User"` and `"public"."Invoice"` without RLS, two open policies), `rls_good` and `rls_prisma_good` = ok, without SQL = unclear.
- `bash tests/rls-postgres.sh selftest` starts a temporary Postgres (measured with 16.15), loads the Prisma fixture and checks six points: With `FORCE`, the owner sees only their tenant (1 of 2 rows), and nothing without a tenant set; without `FORCE` they see everything; a superuser always sees everything; without `with check`, Postgres rejects rewriting a row to another tenant. All six ok.
- Whether the policies in your own project are right for the business is only shown by a test against your own test database (pgTAP) or the running app (`tests/tenant-isolation.sh`).
- Not verified: Supabase itself (roles, Realtime/Storage policies, JWT claims), Prisma client with pooling, performance on real data, Postgres versions before 15. Limit of the scanner: regex, not an SQL parser (RLS through dynamic SQL gives `unclear`, then look in `pg_class`; it may assign table names without a schema wrongly when `search_path` is set; "always true" only as `true`, `1=1`, `not false`).
- Self-assessment QUALITY.md (author, not independent): 1 source read 2; 2 core idea with mechanism 2; 3 rule + when not to use 2; 4 checks 2 (scanner and real Postgres measured); 5 source diversity 1.5 (Supabase and PostgreSQL, both reference documentation, no operational retrospective) = 9.5/10, honestly 8.5 to 9.
