# Search in SaaS: tenant filter in every query, reindex without downtime, relevance basics
- Topic: Full-text search (Elasticsearch/OpenSearch, Meilisearch, Postgres Full Text Search) in an application with several tenants. Risk: high (data leak between tenants). Keywords: elasticsearch, opensearch, meilisearch, tsvector, tsquery, gin, alias, reindex, tenant-token, document-level-security, tenant_id, facets, suggest, get-by-id
- Sources (read 2026-12-26, only the pages listed):
  1. Elastic docs "Aliases", https://www.elastic.co/docs/manage-data/data-store/aliases
  2. Meilisearch docs "Security and tenant tokens", https://www.meilisearch.com/docs/capabilities/security/overview (read via the page on tenant tokens)
  3. OpenSearch docs "Document-level security", https://opensearch.org/docs/latest/security/access-control/document-level-security/
  4. PostgreSQL docs "Full Text Search: Introduction", https://www.postgresql.org/docs/current/textsearch-intro.html
  (An attempt to read an Elastic blog article on multi-tenancy only returned a 404 page: not used.)
- Summary (own words):
  - Elastic aliases: A single atomic actions request can move an alias from one index to another; according to the docs there is no downtime while this happens, and the alias never points to both indexes at once. This is the pattern for a reindex without downtime: fill the new index in the background, then swap the alias; `must_exist: true` makes the whole request fail if the alias is missing. A filtered alias limits documents via Query DSL (e.g. per tenant), but it is NOT applied when you fetch a document by ID. Routing can direct requests to one shard.
  - Meilisearch: Tenants share one index. A "tenant token" is a short-lived credential generated from a key with built-in filter rules (`searchRules`, e.g. `tenant_id = 42`) that automatically apply to every search. It is only valid for the search endpoint, not for indexing or settings; the backend server generates it per session. The docs compare it to Algolia's Secured Keys and PostgreSQL row-level security.
  - OpenSearch document-level security: A role gets a query that defines which documents it may read (search and get). By default DLS does NOT restrict writes; anyone allowed to index/delete can do so regardless of the read filter.
  - PostgreSQL FTS: Simple text operators (LIKE, regex) have no ranking of matches and no index support, so they are slow. Full text search preprocesses documents: tokens, normalization to lexemes (e.g. lowercasing), stop words; stored as `tsvector`, queried as `tsquery`, with position data for proximity and ranking.
- Decision/rationale: The tenant filter must not come from the client, and it must not be possible to forget it in one place. It belongs in a central function that ALL read paths use: search, match counters/facets, suggestions, get-by-ID, export. For engines with tokens/roles, also secure it at the engine level (tenant token, DLS); with Postgres use row-level security or a mandatory `WHERE tenant_id = $1`.
- Decision rule: Few large tenants or strict separation -> a separate index per tenant (effort grows with the number, engine limits not covered in the sources: unverified). Many small tenants -> a shared index with a mandatory filter plus routing/token. Fewer than a few 100,000 records and no special relevance needs: Postgres FTS is often enough (the threshold is my rule of thumb, unverified) and saves a second system including synchronization. For every reindex: new index + alias swap (or with Postgres: new column/index first, then switch over; `CREATE INDEX CONCURRENTLY` is PostgreSQL knowledge, not read here).
- When not to use: A single tenant or exclusively public data need no tenant filter. Relevance (weighting, typos, synonyms, language) is only mentioned here at a basic level (normalization, ranking, stop words); tuning was not read. Restoring consistency between database and index (outbox, deletions): see `saga-and-outbox`; not part of this entry.

## Verify
**(a) Static.** Run in the project folder (`rg` = ripgrep), each line separately. No match means "unclear", not "ok".
```bash
# 1 Find search code
rg -n 'elasticsearch|opensearch|meilisearch|typesense|algolia|tsvector|to_tsquery|plainto_tsquery|websearch_to_tsquery|@@ ' -g '*.{ts,tsx,js,py,sql,prisma}' .
# 2 Does the tenant appear in the files with search
rg -l --null -i 'elasticsearch|opensearch|meilisearch|typesense|algolia|to_tsquery' -g '*.{ts,tsx,js,py}' . | xargs -0 -r rg -n -i 'tenant|org_?id|organization_?id|workspace_?id'
# 3 Tenant or filter from user input
rg -n '(req|request)\.(query|body|args)\.(tenant|org|filter)|searchParams\.get\(.(tenant|org|filter)' -g '*.{ts,tsx,js,py}' .
# 4 Filter via string concatenation, injection into the filter expression
rg -n 'filter\s*[:=]\s*(`|f["\x27])|filter\s*[:=]\s*["\x27].*\+|\$\{.*\}.*(filter|query)' -g '*.{ts,tsx,js,py}' .
# 5 Reindex with alias swap
rg -n 'putAlias|updateAliases|aliases|reindex|swapIndexes|CREATE INDEX' -g '*.{ts,tsx,js,py,sql,sh}' .
```
Reading aid: for 2, the tenant must appear in EVERY query (search, count/facets, suggest, get by id, delete by query).

- Result table (fill in, "ok" without evidence = read only):

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Tenant filter in a central function for all search paths | | file:line | one `scopedSearch(tenantId, ...)` |
| Tenant from the session, never from URL/body | | file:line | read it from the session |
| Match counters, facets, suggestions filtered too | | file:line | same filter function |
| Get-by-ID/export checks the tenant (the alias filter does not help here) | | file:line | check the tenant on fetch |
| Direct frontend access only with a tenant token/own role, never with an admin key | | config | backend generates a token with a short lifetime |
| Filter values not built via string concatenation | | file:line | parameters/escaping |
| Write paths (index, delete) also bound to the tenant (DLS only applies to reads) | | file:line | document ID contains a tenant prefix |
| Reindex via new index + alias swap | | script | swap the alias atomically |
| Postgres: index on `tsvector` (GIN) and ranking used | | migration | `CREATE INDEX ... USING GIN` |

- Dynamic (local): `python3 tests/search-tenant.py selftest` starts `tests/fixtures/search_server.py` (bad/good): matches, empty query, counters, `?tenant=B` from the URL, get-by-ID of another tenant's document, search during a reindex (bad empties the index, good swaps atomically). bad reports 6 gaps, good none. Your own test server with the same contract: `python3 tests/search-tenant.py URL [--no-reindex]`. The output ends with `RESULT: ok` or `RESULT: gap`.
- Not verified: real engines (aliases, DLS, tenant tokens, RLS do not run here), relevance quality and language analysis, performance/size, consistency between database and index, write/delete paths, filter injection.
- Self-assessment QUALITY.md: 1 source read 2 (one source attempt was a 404, disclosed); 2 core idea with mechanism 2 (atomic alias swap, get-by-ID gap of the alias filter, DLS read-only), hardly any numbers; 3 rule + when not to use 1 (thresholds unverified, relevance only basic); 4 checks 2; 5 source diversity 2 (four independent product docs, but no company case study) = 9/10, honestly 8.
