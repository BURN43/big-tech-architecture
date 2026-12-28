# Caching (cache layers and refreshing)
- Sources:
  1. donnemartin/system-design-primer, chapter "Cache", https://github.com/donnemartin/system-design-primer, read on 2026-12-26. Teaching material.
  2. Amazon Builders' Library, "Caching challenges and strategies" (Jas Chhabra, 2019-12-05), https://aws.amazon.com/builders-library/caching-challenges-and-strategies/ (redirects to builder.aws.com), read on 2026-12-28. Operational experience.
- Problem: Identical read requests put unnecessary load on the database and servers. But a cache also makes the service dependent: if it fails, the full load hits the database.
- Core idea: The layers are browser, CDN, reverse proxy, application (Redis/Memcached) and database. The common approach is cache-aside: the app asks the cache, loads from the database on a miss and fills the cache with an expiry time. Whole objects are easier to invalidate than query results.
- **Is it worth it?** Amazon: only with a good hit rate, and only if everyone can live with slightly stale data.
- **Two expiry times (Amazon):** After the soft limit, the app tries to refresh. If that fails, it uses the old value until the hard limit. This carries you through short outages of the source.
- **Cache errors too:** "Not found" or an error from the source gets its own short expiry time. Otherwise every retry goes straight through again.
- **Avoid a stampede:** When a popular entry expires, only **one** request may reload it; the others wait for its result, see [instagram-promise-cache-thundering-herd](instagram-promise-cache-thundering-herd.md).
- **Cache gone:** Do not blindly fall back to the database. A small in-process store or load shedding is better. Amazon deliberately tests services with the cache switched off.
- Security: Encrypt external caches (in transit and at rest). The key contains tenant, language and version, otherwise customer B sees customer A's data.
- Rule: First measure what is read often and slowly. Object cache with an expiry time, plus targeted deletion on write. Spread expiry times slightly so that not everything expires at once (own conclusion).
- When not to use: Balances, payment status and permissions not at all, or only very briefly. Also not as a patch for a query that merely lacks an index (own conclusion).

**Check in your own code**
```zsh
print -- '# 1 Which caches exist?'
rg -n -i '(redis|kv)\.(get|set|setex)|cache\.(get|set)|unstable_cache|["\x27]use cache["\x27]|lru_cache|new LRU|new Map\b' -g '!node_modules' .
print -- '# 2 Writes without an expiry time? (look at matches without EX/PX/ttl)'
rg -n -i '(redis|cache)\w*\.set\(' -g '!node_modules' . | rg -v -i ':\d+:.*(\b(ex|px|exat|pxat)\b|ttl|expir|max_?age)'
print -- '# 3 Keys without a tenant?'
rg -n -i '(redis|cache)\w*\.(get|set)\(' -g '!node_modules' . | rg -v -i ':\d+:.*(tenant|\borg(ani[sz]ation)?(_?id\b|:)|workspace)'
print -- '# 4 Stampede protection'
rg -n -i 'inflight|singleflight|dedupe|coalesc|stale-while-revalidate' -g '!node_modules' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Every entry has an expiry time and is deleted on write | | searches 1, 2 | set an expiry time |
| Tenant in the key | | search 3 | build keys in one central place |
| Only one request reloads | | search 4 | share the in-flight request |
| App keeps running without the cache, without overrunning the database | | stop the test Redis, then apply load | timeout, limit on concurrent queries |
| Permissions and payment status not stale | | search 1 | remove the entry |

- Dynamic (local): `tests/redis-config.sh` starts its own Redis servers and checks the memory limit, eviction and behavior during an outage. `tests/cdn-cache.sh` checks whether a CDN serves private pages to other users.
