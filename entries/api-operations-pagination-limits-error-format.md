# APIs in production: pagination, error format, expensive queries, bulk, size limits
- Risk: high
- Keywords: pagination, cursor, offset, limit, page_size, problem-details, rfc9457, sort, filter, bulk, body-limit, 413, graphql-cost, validation
- Sources (all read on 2026-12-26):
  1. Slack Engineering, "Evolving API Pagination at Slack" (Michael Hahn, 2017-08-15, updated 2020-06-25), https://slack.engineering/evolving-api-pagination-at-slack/ . Read up to the outlook on multiple shards.
  2. Google, AIP-158 "Pagination" (as of 2019-02-18), https://google.aip.dev/158 . Main part read (not the rationale/changelog at the end).
  3. Stripe API reference, section Pagination (page https://docs.stripe.com/api/pagination, as of reading).
  4. IETF RFC 9457 "Problem Details for HTTP APIs", https://www.rfc-editor.org/rfc/rfc9457.html . Introduction and examples read, not the whole text.
  5. Shopify Engineering, "Rate Limiting GraphQL APIs by Calculating Query Complexity", https://shopify.engineering/rate-limiting-graphql-apis-calculating-query-complexity (date not noted). Read up to the cost rules.
  Scope: rate limits are covered in `rate-limiting.md`; this entry is about the shape of requests and responses.
- Problem: A single request can overload the service: `limit=1000000`, a huge body, sorting by a column without an index, bulk with millions of items. On top of that come inconsistent errors that clients cannot evaluate.
- Core idea (own words):
  - Offset vs. cursor (source 1): With `LIMIT/OFFSET` the database must read all skipped rows; with frequent writes, pages shift (duplicates/gaps). A cursor fetches everything after the last item via an index, needs a unique, ordered column, and gives no page number and no jumping. Slack uses `cursor` and `limit` and returns `next_cursor` (empty = end), with the cursor as opaque Base64 text. This lets the server change the technique behind it (even hide an offset in the cursor, or use several shards). Cursor trick: fetch one extra row to detect the end.
  - Upper limits (sources 2, 3): Google requires pagination from the start (adding it later breaks clients). Without a value, a documented default applies (example 50), values above the maximum (example 1000) are capped, negative is an error. The token is opaque and grants no permission; authorization is checked again on every request. Stripe: `limit` 1 to 100, default 10, cursors `starting_after`/`ending_before` with an object ID, response with `has_more`. All numbers are examples from these companies, not universal values.
  - Error format (source 4): RFC 9457 defines `application/problem+json` with `type`, `title`, `status`, `detail`, `instance` plus your own fields (e.g. a list of validation errors). Same structure at every endpoint; the HTTP status stays meaningful for intermediaries. The Stripe error page shows a similar principle (error type, code, `param`, `doc_url`); the details there were only skimmed.
  - Expensive queries (source 5): Shopify calculates the cost of a GraphQL request before execution (object 1 point, scalar 0, list 2 plus the number of items, mutation 10) and limits it with a point budget (50 points per second, up to 1000). The purpose: limit load instead of request count; large pages cost more. For Stripe it is documented that expanded objects (`expand`) go at most four levels deep.
  - Sorting/filtering and bulk: Source 2 only says that a skip value that cannot be fulfilled must be answered with an empty response (200 with an empty list). An allowlist for sort fields and upper limits for bulk size and body size are **not** statements from these sources but general practice; no company evidence for them was read for this entry (unverified).
- Decision rule: Every list has cursor pagination from the start, a documented default and maximum (cap or 4xx), an allowlist for sort and filter fields, limited bulk and body sizes (413 or 422) and one consistent error format (Problem Details or another one, but the same everywhere).
- When not to use: Small, fixed lists (country codes) need no cursor. Offset is acceptable if users really need to jump and the data is small and stable (Slack names this as an advantage). Problem Details are not worth it if an existing error format is already documented and consistent everywhere.
- Unverified: concrete values (default/maximum limit, body limit) for your project; choose them based on data volume and memory.

## Verify
### (a) Static (TypeScript/Node, Prisma, Next.js, Python)
```
# List endpoints and their limits
rg -n "take:|skip:|\.limit\(|LIMIT|OFFSET|limit=|pageSize|page_size|per_page" --glob '!node_modules' .
# Prisma: findMany calls without take, checked per call (a take only inside an include also counts, read those by hand)
rg -n -U -P '\.findMany(\((?:(?!\btake\b)[^()]|(?1))*+\))' -g '*.{ts,tsx,js}' -g '!**/node_modules/**' .
# Upper limit (capping) present?
rg -n "Math\.min\(.*(limit|take|pageSize)|clamp|MAX_(PAGE|LIMIT)|le=|max\(" --glob '!node_modules' .
# Cursor instead of offset
rg -n "cursor:|nextCursor|next_cursor|starting_after|has_more|page_token" --glob '!node_modules' .
# Sorting/filtering from the request straight into the query?
rg -n "orderBy:\s*\{?\s*\[?.*(req|query|params|searchParams)|ORDER BY.*(\+|f\"|\$\{)" --glob '!node_modules' .
# Body size: Next.js, Express, FastAPI, Nginx
rg -n "bodyParser|sizeLimit|express\.json\(|limit:\s*['\"]|client_max_body_size|maxFileSize|MAX_CONTENT_LENGTH|max_length" --glob '!node_modules' .
# Validation (zod/valibot/pydantic) at the boundary
rg -n "z\.object|safeParse|valibot|BaseModel|pydantic|class-validator" --glob '!node_modules' .
# Bulk endpoints
rg -ni "bulk|batch|createMany|insert_many|executemany" --glob '!node_modules' .
# Consistent error format?
rg -n "problem\+json|NextResponse\.json\(\{\s*error|res\.status\(\d+\)\.(send|json)|HTTPException|JSONResponse" --glob '!node_modules' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| 1 Every list has a default and a maximum for `limit` | | file:line | `Math.min(limit, 100)`, set a default, reject negative values |
| 2 No `findMany`/query without `take`/`LIMIT` on growing tables | | matches of the Prisma search | add `take` |
| 3 Cursor instead of offset for large/fast-growing data; cursor opaque, grants no permission | | file:line | cursor on `id`/`createdAt`+`id`, authorization on every request |
| 4 Sort and filter fields via allowlist, matching indexes | | `orderBy` with user input | mapping `{name: "name"}` instead of a free field name, create an index |
| 5 Body size limited (app and proxy), uploads with type and size checks | | config finding | set a limit (e.g. 1 MB JSON), 413 when exceeded |
| 6 Inputs validated with a schema (type, length, count) | | zod/pydantic matches per route | add a schema per route |
| 7 Bulk endpoints with a maximum count | | file:line | check `items.length <= 100`, otherwise 422 |
| 8 One error format for all endpoints, without internal details (no SQL, no stack trace) | | sample of 3 errors | central error handler |

### (b) Dynamic (local only)
- Fixture: `tests/fixtures/api_limits_server.py` (`bad` = without limits, `good` = control check).
- Test: `tests/api-limits.sh BASE_URL` (paths adjustable via `LIST=`, `UPLOAD=`, `BULK=`, `MAXITEMS=`). It sends `limit=1000000`, `sort=password_hash`, a 5 MB body, a bulk request with 10000 items and invalid JSON, and reports ok or gap for each check, ending with `RESULT: ok` or `RESULT: gap (...)`.
- Trial run 2026-12-26: `bad` gave a gap on all five (1,000,000 items, 500, 200, 200, 500 without JSON); `good` gave ok on all (100 items, 400, 413, 422, 400 as Problem Details).
- Not checked dynamically: deep offsets, cost of expensive filters, GraphQL depth, file type checks on uploads, proxy limits (Nginx/CDN in front of the app).
