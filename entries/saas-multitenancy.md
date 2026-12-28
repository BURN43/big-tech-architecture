# Separating tenants, containing outages (SaaS: pods, cells, tenant data)
- Sources (read 2026-12-26):
  - Shopify, "A Pods Architecture To Allow Shopify To Scale" (Xavier Denis, 2018-03-02), https://shopify.engineering/a-pods-architecture-to-allow-shopify-to-scale
  - Salesforce, "Architectural Principles for High Availability on Hyperforce", https://engineering.salesforce.com/architectural-principles-for-high-availability-on-hyperforce/ (only the first three principles read)
  - Atlassian, "Tenant data isolation in Forge apps" (as of 2026-08-01), https://developer.atlassian.com/platform/forge/tenant-data-isolation/
  - Not read: Slack "How Slack Built Shared Channels", Salesforce "L33T M10y".
- Problem: Many customers share one system. An outage, a customer with load spikes or a code error must not hit everyone and must not mix data between tenants.
- Core idea:
  1. Shopify: Sharding the database alone was not enough, because when one shard failed, every action across all shards broke. Solution: pods = groups of shops with completely separate data stores. Every request and every job belongs to exactly one pod and never reaches across pods. A routing layer in the load balancer ("Sorting Hat") uses rules to assign the request to a pod and sets a header. Every pod has a pair of data centers (active and standby) and can be moved in about one minute.
  2. Salesforce: Keep the blast radius small. Customers are split into isolated "cells" that run across several availability zones. If a cell is sick, only its customers are affected. Added to this are safe deployments (rolling, staggered canary, blue-green, fast rollback).
  3. Atlassian: In serverless functions/processes with a reused runtime, module memory persists between invocations for different tenants. Never keep data in global variables, or else separate the cache by tenant ID.
- Rule: Early on: every row and every cache key carries the tenant ID, and queries filter by it centrally. Once there is real load or outage risk: tenants in groups (pods/cells) with their own data stores, exactly one target per request.
- When not to use: Few tenants and one database. Pods and cells mean operational effort.
- Check in your own code:
  1. Does every tenant-related table have `tenantId`/`shop`, and does EVERY query filter by it (or RLS)? Do not wrongly report queries whose filter sits in a previously built `where`.
  2. Global caches (`const x = new Map()`) with the tenant ID in the key?
  3. Background jobs that run across all tenants: deliberate and bounded?
  4. A tenant with a lot of load: limits per tenant?
  5. Is there a data leak test with two tenants? From this collection: `tests/tenant-isolation.sh` (other tenants' data by ID), `python3 tests/rls-static.py` (Postgres rules in migrations), `python3 tests/saas-cells.py` (failure of a cell, needs a test hook). Usage is in the header of each file.
