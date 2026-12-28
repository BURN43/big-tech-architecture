# Tenant data: pinning the region, exporting, deleting, moving between shards
- Topic: Data residency, GDPR export/deletion, tenant migration. Risk: high (legal, data loss). Keywords: data residency, GDPR, Art. 17, Art. 20, export, deletion, backup, shard move, Ghostferry, cutover, tenant migration.
- Sources (read 2026-12-26):
  - Shopify, "Shard Balancing: Moving Shops Confidently with Zero-Downtime at Terabyte-scale" (Paarth Madan, 2021-09-24), https://shopify.engineering/mysql-database-shard-balancing-terabyte-scale
  - Notion, "Herding elephants: Lessons learned from sharding Postgres at Notion" (Garrett Fidalgo, 2021-10-06), https://www.notion.com/blog/sharding-postgres-at-notion
  - Atlassian Support, "Understand data residency", https://support.atlassian.com/security-and-access-policies/docs/understand-data-residency/ (page date not given)
  - GDPR Art. 17 and 20, text via https://gdpr-info.eu/art-17-gdpr/ and https://gdpr-info.eu/art-20-gdpr/ (unofficial reproduction of the text; the Official Journal text is authoritative). Not legal advice.
  - Not found: the Slack help page on data residency returned 404.
- Problem: Customers demand data storage in one region, an export of their data and real deletion. Internally, tenants have to move between databases (load, region) without losing data.
- Summary:
  - Shopify: A pod has its own MySQL shard; `shop_id` is the shard key. A shop moves in three phases: (1) copy rows in batches (Ghostferry, `SELECT ... FOR UPDATE`) while tailing the binlog; (2) cutover once the lag is only seconds: a Redis-backed read/write lock stops writing work until everything is transferred; (3) switch the routing table (its own unsharded database), release the lock, clean up old data only after verification. Verifiers run before/during/after; the algorithm is specified in TLA+. The source describes the time window only as short and gives no number.
  - Notion: All tables reachable from `block` are sharded by workspace ID so that related data stays together; 480 logical shards on 32 databases (2021). One large customer creates more load than many small ones.
  - Atlassian: The data location can be set per organization/unit ("pinned") or is "Not set" (data moves dynamically between regions). According to the page, moving to another region means downtime of up to 24 hours and up to 3 days of search reindexing. Daily database backups, also in the target region when residency is selected. "In-scope" data is limited, not all data types are covered (details not read).
  - GDPR: Art. 17 deletion "without undue delay" (with exceptions), Art. 20 portability in a structured, machine-readable format. It does not say how long backups may contain the data; unverified, clarify with your data protection officer.
- Decision: The tenant is the unit for placement, moves, export and deletion. That is why the tenant ID is in all tables, the search index, cache, file storage and logs.
- Rule: Record per tenant: region, shard/cell, storage locations. Export and deletion run over exactly this list. Move: copy, catch up, lock briefly, switch, verify, and only then clean up the source.
- When not to use: Single-tenant software or data without personal information. Distributed legacy data with hundreds of tables and no tenant ID: clean up first before attempting a move.

## Verify
(a) Static:
```
rg -n -i "region|residency|data_?location|eu-|us-east" --glob '!node_modules' --glob '!*.lock' .
rg -n -i "export|portab|takeout|download.*all" --glob '!node_modules' .                       # Is there an export?
rg -n -i "deleteMany|DELETE FROM|onDelete|softDelete|deletedAt|anonymi[sz]e" --glob '!node_modules' .
rg -n "onDelete:\s*(Restrict|NoAction)|deletedAt" prisma/schema.prisma                        # Prisma: delete cascade/soft delete
rg -n -i "elasticsearch|opensearch|algolia|meilisearch|redis|s3|bucket|cdn" --glob '!node_modules' .   # other storage locations of the tenant
rg -n -i "logger\.|console\.log" --glob '!node_modules' . | rg -i "email|name|phone"          # personal data in logs
rg -n -i "def delete_tenant|erase|purge|gdpr" --type py .                                     # Python
rg -n -i "retention|expire|lifecycle|backup" --glob '*.{tf,yml,yaml,json,md}' .
```
| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Is the region/shard stored per tenant and used on every write/read? | | | `region` column, central resolution |
| Are copies (cache, search, files, analytics) also in the region? | | | List of storage locations, region per store |
| Does the export contain all of the tenant's own data but nobody else's (tenant test)? | | | Export over the same list as deletion, test with 2 tenants |
| Does "delete tenant" clear ALL stores (DB, search, cache, files, jobs)? | | | Deletion plan per store, then a verification query |
| Audit entries of the deleted tenant: kept with IDs only, own end date, deletion recorded? | | | Rule in [audit-log-sso-and-sessions](audit-log-sso-and-sessions.md) |
| Backups: retention period and deletion marker documented, restore reapplies deletions? | | | Define the retention period, apply a deletion list on restore |
| Is there a verified way to move tenants (copy, catch up, lock, switch, clean up)? | | | Script + verification (row count, checksum) |
| Can writes happen during the move without being lost? | | | Short write lock at cutover |

(b) Dynamic (local fixture server with `/debug/stores`, `/debug/tomb`):
```
python3 tests/fixtures/tenantdata_server.py bad 19441 &  python3 tests/saas-tenantdata.py http://127.0.0.1:19441   # RESULT: gap
python3 tests/fixtures/tenantdata_server.py good 19442 & python3 tests/saas-tenantdata.py http://127.0.0.1:19442   # RESULT: ok
```
The test creates two tenants and checks region (EU not in US storage), export (own data only), a move to shard 2 (source empty, target filled) and deletion (no leftovers in primary, search, shards; backup only with a reported deletion marker and expiry). The fixture server is heavily simplified; it shows the checking logic, not a real database system. Running it against your own system only makes sense if you have a debug listing of the stores; otherwise run the same checks as SQL/index queries after deletion.
Not verified: moving under load (cutover race), binlog replication, real backups, deletion deadlines, legal situation per country.

Self-assessment: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 0 (four sources, but backup deletion and data residency details unverified, Slack page not readable, move times without numbers) = 8/10.
