# SQL injection: values, raw escapes, ORDER BY, second order and the rights of the database user

- Topic: injection / database access | Risk: high | Keywords: SQL injection, parameterized query, prepared statement, bind parameter, ORM raw query, $queryRawUnsafe, ORDER BY, identifier, second order, least privilege, CWE-89
- Sources (all read 2026-12-28, own summary):
  1. OWASP, SQL Injection Prevention: https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html
  2. OWASP, Database Security: https://cheatsheetseries.owasp.org/cheatsheets/Database_Security_Cheat_Sheet.html
  3. PortSwigger Web Security Academy, SQL injection: https://portswigger.net/web-security/sql-injection
  4. CISA and FBI, advisory AA23-158A on MOVEit Transfer (2023): https://www.cisa.gov/news-events/cybersecurity-advisories/aa23-158a
  5. Django, security release for CVE-2021-35042 (2021-07-01): https://www.djangoproject.com/weblog/2021/jul/01/security-releases/
  6. Library docs: [Prisma raw queries](https://www.prisma.io/docs/orm/v7/prisma-client/using-raw-sql/raw-queries), [Drizzle sql](https://orm.drizzle.team/docs/sql), [Sequelize raw queries](https://sequelize.org/docs/v6/core-concepts/raw-queries/), [node-postgres](https://node-postgres.com/features/queries), [psycopg sql](https://www.psycopg.org/psycopg3/docs/api/sql.html), [Django security](https://docs.djangoproject.com/en/5.2/topics/security/)
  7. PostgreSQL: [role attributes](https://www.postgresql.org/docs/current/role-attributes.html), [predefined roles](https://www.postgresql.org/docs/current/predefined-roles.html), [format()](https://www.postgresql.org/docs/current/functions-string.html)

## Summary

- **Mechanism:** The application glues input into SQL text. The database cannot tell which part came from the developer, so a quote in the input ends the value and the rest runs as SQL. A bound parameter travels separately from the text, so it can only ever be a value.
- **Why it still matters:** From 2023-05-27 the CL0P group used a previously unknown SQL injection (CVE-2023-34362) in the file transfer product MOVEit Transfer. They installed a web shell and stole data from the databases behind it (source 4). One hole in one product hit all of its customers.
- **ORMs protect only their normal path:** Every ORM has an exit for finished SQL text. Prisma: `$queryRaw` with a template is a prepared statement, `$queryRawUnsafe` is not, and `Prisma.raw()` inside the safe form opens the hole again. Drizzle: `sql.raw()` does not escape. Sequelize: `replacements` are escaped into the text, `bind` is sent separately. Django: be careful with `raw()`, `extra()` and `RawSQL`.
- **One character decides:** ``sql`... ${id}` `` (tagged template) binds the value. ``query(`... ${id}`)`` pastes it. In a review both look almost the same.
- **ORDER BY, table and column names cannot be bound:** Placeholders stand only for values. This is where careful teams still build strings. Even Django had this gap: CVE-2021-35042 was a possible injection through unchecked input to `order_by()`.
- **Second order:** The input is stored correctly with a parameter. Later another query reads it from your own table and pastes it into SQL, because "it comes from our database". So the origin of a value never decides, only how it gets into the query.
- **Quoting an identifier is not permission:** `format('%I')`, `sql.Identifier` and `pg-format` stop the injection. The caller can still name any existing table or column, for example sort by `password_hash` and learn from the order (the example is an own conclusion).
- **The database user limits the damage:** A PostgreSQL superuser bypasses all permission checks except the login check. Members of `pg_execute_server_program` can start programs on the server. OWASP: most applications need only SELECT, UPDATE and DELETE, and the account should not own the database.

## Decision / rationale

| What comes from outside | Do this | Not this |
|---|---|---|
| Value (text, number, date) | bind parameter | escape by hand, strip quotes |
| List for `IN` | one parameter per value, or one array parameter (`= ANY($1)` in PostgreSQL) | join with commas |
| Sort column, direction, table | map from allowed request value to fixed SQL text, otherwise HTTP 400 | paste after a regex check |
| Name that is only known at run time (report builder, tenant schema) | read it from your own catalog, check permission, then quote as identifier | quote only |
| Dynamic SQL in a function | `EXECUTE format('... %I ... $1', name) USING value` | `EXECUTE '...' \|\| value` |

- **If a raw exit is needed** (window functions, hints): allow it in one folder only, with constant text and parameters. Block the function names everywhere else with a lint rule. That turns a review question into a build failure (own conclusion).
- **If the code is old and has hundreds of places:** First take rights away from the database user (it limits every hole at once), then fix places without login, then the rest (own assessment, order not taken from a source).
- **Two database users:** the migration user owns the tables, the app user only gets rights on rows. If row-level security separates tenants, the app user must not own the tables and must not have `BYPASSRLS`, see [supabase-row-level-security-tenants-postgres](supabase-row-level-security-tenants-postgres.md).
- **A web application firewall or input validation** is an extra layer, never the fix. A name like `O'Neil` must work.
- **When not to use:** No sort map if the ORM already checks the column against its schema and the version is maintained: then only limit which columns are allowed. No ban on raw SQL as such: a constant text with bound values is safe. Read rights per table are not worth it for a small app with one role; "no superuser, no owner" always is (own assessment).
- **Unverified/gap:** No source gives a number for how common raw exits are in ORM projects. The MOVEit advisory does not describe the faulty line of code. Binding does not answer whether the caller may see the row: that is [idor-and-tenant-isolation](idor-and-tenant-isolation.md).
- Related: [secrets-and-configuration](secrets-and-configuration.md) (connection string), [network-firewall-ports-ssh](network-firewall-ports-ssh.md) (database not public), [database-saas-pool-index-n1-transactions](database-saas-pool-index-n1-transactions.md), [prompt-injection-in-ai-features](prompt-injection-in-ai-features.md) (AI tools that write SQL)

## Verify

**(a) Static:** in the project folder. Search 2 also finds text that spans several lines.

```zsh
print -- '# 1 Raw exits of ORMs and query builders (each match: constant text with parameters?)'
rg -n '(query|execute)RawUnsafe|(Prisma|sql|knex|db|DB|Arel)(\.|::)(raw|sql)\(|\bsql\.unsafe\(|(\.|::)(raw|extra|(where|order|orderBy|having|select|group|groupBy)Raw)\(|RawSQL\(|\btext\( *f["'\'']|createNativeQuery\(|[sS]equelize\.literal\(|\b(where|andWhere|orWhere)\(("[^"]*(#\{|"\s*\+)|`[^`]*\$\{)' -g '!node_modules' -g '!*.lock' .
print -- '# 2 SQL text built from pieces: template literal, f-string, +, %, .format, Sprintf, PHP and Ruby variables'
rg -n -U -i '\bf"{1,3}\s*(select\s[^"]*?\sfrom|insert\s+into|update\s[^"]*?\sset|delete\s+from)\b[^"]*\{|(?:^|[^\w}])`\s*(select\s[^`]*?\sfrom|insert\s+into|update\s[^`]*?\sset|delete\s+from)\b[^`]*\$\{|"{1,3}\s*(select\s[^"]*?\sfrom|insert\s+into|update\s[^"]*?\sset|delete\s+from)\b[^"]*("{1,3}\s*(\+|%|\.\s*\$|\.format\()|\$[A-Za-z_{]|#\{)|\bf'\''\s*(select\s[^'\'']*?\sfrom|insert\s+into|update\s[^'\'']*?\sset|delete\s+from)\b[^'\'']*\{|'\''\s*(select\s[^'\'']*?\sfrom|insert\s+into|update\s[^'\'']*?\sset|delete\s+from)\b[^'\'']*'\''\s*(\+|%|\.\s*\$|\.format\()|Sprintf\(\s*["`]\s*(select|insert|update|delete)\b' -g '!node_modules' .
print -- '# 3 ORDER BY and column names from the request'
rg -n -i '(order_?by|\.order|sort)\(.*(req(uest)?\b|params|query|args|GET)|order by[ "'\''`+.]*(\$\{|\{|#\{|\$\w|["'\''] *(\+|\.|%)|%s)' -g '!node_modules' .
print -- '# 4 Dynamic SQL inside the database'
rg -n -i 'execute +(format\(.*%s|.*\|\|)|sp_executesql|exec *\(@' -g '*.sql' -g '!node_modules' .
print -- '# 5 App user is owner or superuser (passwords are masked)'
rg -n --hidden -i '(postgres(ql)?|mysql)://(postgres|root|admin|sa)[:@]|\bsuperuser\b|\bbypassrls\b|grant +all' -g '!node_modules' -g '!.git' . | sed -E 's#(://[^:/@]+:)[^@]*@#\1***@#'
```

All five were tried on samples: in invented TypeScript, JavaScript, Python, PHP, Go, Java, Ruby and SQL files every planted flaw was found, and 16 of 17 harmless lines gave no match (the plain sentence `'Update the set ' + x` did, it looks like SQL). Known blind spots: SQL text assembled over several statements, JPQL that starts with `from`. No match proves nothing: enter `unclear` and look for the place where queries are sent.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Every value is bound, also values from your own tables | | | replace the pasted value with a parameter |
| Raw exits only with constant text | | | use the tagged template or parameters |
| Sort column and direction come from a fixed map | | | map plus HTTP 400 for unknown values |
| Dynamic SQL in database functions uses `%I` and `USING` | | | rewrite the `EXECUTE` line |
| Database errors do not reach the client | | | generic error, details only in the log |
| App user: no superuser, no owner, no `BYPASSRLS`, no `CREATE` in `public` | | | second user for migrations |
| Lint rule or CI search blocks new raw exits | | | put search 1 into CI |

**(b) Dynamic on your own project, local only:** [tests/sql-injection.py](../tests/sql-injection.py) checks one parameter of your running local app and the rights of the app user.

```zsh
python3 tests/sql-injection.py probe 'http://127.0.0.1:3000/search?q=INJECT' --value=lamp
python3 tests/sql-injection.py probe 'http://127.0.0.1:3000/products?sort=INJECT' --value=price
# second order: store through one URL, judge the answer of another one
python3 tests/sql-injection.py probe http://127.0.0.1:3000/profile --data='{"city":"INJECT"}' --value=Bern --read=http://127.0.0.1:3000/neighbors
# rights of the app user, read-only (use the connection string of the app, not of the migration)
python3 tests/sql-injection.py role-sql | psql "$DATABASE_URL" -X -At | python3 tests/sql-injection.py role -
```

The probe sends one condition that keeps the result and one that changes it. If the answer follows, the input was executed. It only narrows conditions or breaks the syntax, never `OR 1=1`. Still use a development database, because a write route stores the payloads.

**(c) Test of the test:** with this [fixture](../tests/fixtures/sql_injection_server.py) (real SQLite).

```zsh
python3 tests/sql-injection.py selftest
```

Trial run 2026-12-28: bad 15 findings in 19 checks, good 0, server off = exit 2. On a temporary local PostgreSQL 16 the probe found text, bracket, number and ORDER BY injection and passed two parameterized routes. The role check reported 8 of 8 rights for a superuser, 1 for a table owner and 0 for a plain app user.

**Not verified dynamically:** the ORMs named above (only their documentation was read), time-based blind injection, MySQL backslash tricks, NoSQL injection.

Score according to QUALITY.md from an independent review (2026-12-28): 9/10. Source 2, core idea 2, rule/when not to use 2, checks 1.5 (one parameter per run, the ORMs only from their docs), variety 1.5 (much vendor documentation).
