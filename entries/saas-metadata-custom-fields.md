# Configurable platform: custom fields without schema sprawl
- Topic: Metadata platform, extensibility per tenant. Risk: medium. Keywords: custom fields, metadata, metafield, metaobject, EAV, flex column, definition, namespace, governor, schema evolution.
- Sources (read 2026-12-26):
  - Salesforce, "Platform Multitenant Architecture" (technical brief, date not given), https://developer.salesforce.com/wiki/multi_tenant_architecture
  - Shopify Dev, "About custom data" (metafields/metaobjects, definitions first), https://shopify.dev/docs/apps/build/custom-data (page date not given; limit pages NOT read)
- Problem: Customers want their own fields and objects. One column or table per customer cripples the database, and free-form key-value fields without rules end in chaos.
- Summary:
  - Salesforce: One shared database with a fixed schema. Customers' objects and fields are only metadata (tables `MT_Objects`, `MT_Fields`), not real columns/tables. Data sits in one large table with generic text columns ("flex columns"), and every row carries the tenant ID (OrgID). A field is mapped to a slot, with a canonical format and type conversion on read/write.
  - Consequence: Schema changes are only metadata updates and block nobody; indexes and uniqueness run through helper tables (`MT_Indexes`, `MT_Unique_Indexes`), relationships through a separate table. Metadata is heavily cached in memory. All data is partitioned by OrgID.
  - Rules instead of freedom: field types with checks (required, validation rules), governors for resources (see `saas-noisy-neighbor-tenant-quotas.md`), tests before production.
  - Shopify: Custom data belongs to a definition (name, namespace, type, validation). Defined fields get an editor, checks on write, search and filters. Without a definition, a value is just unchecked text. Every app has a reserved namespace so that data does not overlap. Metafield = an extra field on something existing, metaobject = a new record type.
- Decision: The platform core stays stable; customer customization is data (metadata), not code or schema. Trade-off (own assessment, not quantified in the sources): queries over generic columns need their own indexes and optimizers.
- Rule: If customers need their own fields: use a definition table (tenant, object, name, type, rules), store values type-checked, set upper limits per tenant and a namespace per tenant/app, and change definitions only additively or with a migration. With Postgres: a typed table or `jsonb` plus a definition check, with indexes only for fields marked as searchable.
- When not to use: Few fixed customers with known fields: normal columns are simpler and faster. Also not when reports/joins are central and the fields are known.

## Verify
(a) Static:
```
rg -n -i "custom.?field|metafield|metadata|extra.?fields|attributes|properties\s*:\s*Json|jsonb" --glob '!node_modules' --glob '!*.lock' .
rg -n "\bJson\b" prisma/schema.prisma                                                # Prisma: free JSON columns without a definition?
rg -n -i "ALTER TABLE .* ADD COLUMN|addColumn|migrate.*tenant" --glob '!node_modules' .      # schema change per customer?
rg -n -i "z\.record|additionalProperties|\.passthrough\(\)|Record<string, any>" --glob '!node_modules' .   # unchecked extra fields
rg -n -i "extra\s*=\s*['\"]allow|Dict\[str, Any\]|JSONField" --type py .            # Python/Pydantic/Django
rg -n -i "maxFields|MAX_(CUSTOM|FIELDS)|fieldLimit" --glob '!node_modules' .
rg -n -i "GIN|@@index.*(custom|meta)" prisma/schema.prisma sql 2>/dev/null
```
| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Is there a definition (name, type, rules) per custom field, and are values checked against it? | | | `field_definitions` table + validation on write |
| Are free-form extra fields stored unchecked (`passthrough`, `Record<string, any>`)? | | | Schema check, reject unknown fields |
| Upper limit for fields/objects/size per tenant? | | | Limit from the plan, 409 when exceeded |
| Namespace per tenant/app, other tenants' fields invisible? | | | Tenant ID in the key, test with 2 tenants |
| Does a customer action trigger ALTER TABLE/a new table? | | | Metadata model or jsonb instead of DDL |
| Indexing only for fields marked as searchable? | | | `searchable` flag, partial index |
| Deleting/renaming fields defined (migration, old values)? | | | Deactivate fields instead of deleting them, background job |

(b) Dynamic (local fixture server):
```
python3 tests/fixtures/customfields_server.py bad 19461 &  python3 tests/saas-customfields.py http://127.0.0.1:19461   # RESULT: gap
python3 tests/fixtures/customfields_server.py good 19462 & python3 tests/saas-customfields.py http://127.0.0.1:19462   # RESULT: ok
```
Test: tenant B must not see A's fields, creating 10 fields must fail at an upper limit, text in a number field and an unknown field must be rejected. The limit of at most 5 in the test is an example value, not a value from a source. Against your own system you need the endpoints `POST /t/<t>/fields`, `PUT /t/<t>/records/<id>`, or you adapt the script.
Not verified: query performance with generic columns, migration of existing fields, indexing, permissions per field.

Self-assessment: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 0 (two sources, both vendor docs; Salesforce brief without a date, Shopify limits not read) = 8/10.
