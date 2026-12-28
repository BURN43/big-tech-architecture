# Redis in production: eviction, persistence, outage behavior, pool
- Topic: Running Redis as a cache or queue. Risk: high. Keywords: redis, maxmemory, maxmemory-policy, noeviction, allkeys-lru, rdb, aof, sentinel, cluster, fail-open, fail-closed, pool, sidekiq
- Sources (all read 2026-12-26, only the pages listed):
  1. Redis docs "Key eviction", https://redis.io/docs/latest/develop/reference/eviction/
  2. Redis docs "Redis administration", https://redis.io/docs/latest/operate/oss_and_stack/management/admin/ and "Redis persistence", https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/
  3. Redis docs "High availability with Sentinel", .../management/sentinel/ (the end of the "Fundamental things" section was cut off in the text read) and "Scale with Redis Cluster", .../management/scaling/, replication .../management/replication/
  4. Sidekiq wiki "Using Redis" (Mike Perham), https://github.com/sidekiq/sidekiq/wiki/Using-Redis (independent operator advice for queues)
- Summary (own words):
  - On 64-bit systems `maxmemory` defaults to 0 = unlimited. Without a limit, Redis grows until the machine or the OOM killer steps in. The docs advise setting the limit below the free RAM (example: 8 to 9 GB with 10 GB free), because overhead, fragmentation and saving (RDB/AOF rewrite) can need up to twice the memory.
  - When memory is full, `maxmemory-policy` decides: `noeviction` rejects new writes with an error (reads continue), `allkeys-lru` evicts the least recently used keys. The docs call `allkeys-lru` a good default for caches. `volatile-*` only affects keys with a TTL and behaves like `noeviction` when there are no TTLs.
  - Both the Redis docs and Sidekiq advise against mixed use (a cache plus data that must persist) in one instance: use two separate instances.
  - Persistence: RDB = snapshot (the last minutes can be lost), AOF = log of every write operation; with fsync every second you lose at most about one second. For safety comparable to PostgreSQL, the docs advise RDB and AOF together. A pure cache may run without persistence.
  - Replication is asynchronous: a window for data loss remains during failover. `min-replicas-to-write` / `min-replicas-max-lag` can limit it. Sentinel (at least 3 instances, independent machines) fails over automatically; Cluster splits data into 16384 hash slots and becomes unavailable when the majority of masters fail.
  - Sidekiq: run the queue instance with `noeviction` and as a persistent store, never as a cache. Pool and network timeouts default to 1 s; on an unstable network raise them deliberately, but keep them bounded.
- Decision/rationale: A cache may lose data, a queue may not. Hence opposite settings (cache: limit plus LRU, queue: noeviction plus persistence) and separate instances.
- Decision rule: Cache = `maxmemory` set + `allkeys-lru`/`allkeys-lfu`, persistence optional. Queue/sessions/locks that matter = `noeviction`, AOF (+RDB), its own server, alert when memory exceeds about 80% (the threshold is my rule of thumb, unverified).
- Outage behavior of the application (own assessment, the sources say little about it): Read cache = fail-open (on error read from the database, short timeout, circuit breaker). Rate limit/login counter = decide deliberately: fail-closed protects against brute force but makes Redis a single point of total failure; a compromise is a local emergency counter. Locks/idempotency keys: fail-closed.
- When not to use: If Redis is meant to replace a database with strong guarantees, these sources offer no evidence for that; use a real database instead. Hot keys (one key with a load spike) and cluster details: not covered in the sources read, unverified; for related patterns see `instagram-promise-cache-thundering-herd`, `discord-partition-key-hot-partition`, `slack-2022-cache-cascade`.

## Verify
- Static (run in the project folder; TypeScript/Node, Prisma, Next.js, Python):
  - `rg -n "maxmemory|maxmemory-policy|appendonly|--save" -g "*.{conf,yml,yaml,json,tf}" -g "Dockerfile*" .`: Is there any configuration?
  - `rg -n "new Redis\(|createClient\(|ioredis|redis\.Redis\(|from_url\(|connectTimeout|commandTimeout|socket_timeout|retryStrategy|maxRetriesPerRequest" .`: Timeouts and retry limits?
  - `rg -n "redis" -g "*.{ts,tsx,js,py}" . | rg -n "catch|except|\.on\(.error"`: Have you read the error path for an outage?
  - `rg -n -i '\bbull(mq)?\b|sidekiq|celery|\brq\b' .`: Is there a queue? If so, does it share the instance with the cache?
- Result table (fill in, "ok" without evidence = read only):

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| `maxmemory` set (cache and queue) | | file:line or `redis-cli CONFIG GET maxmemory` | Set `maxmemory` below the free RAM |
| Cache: `allkeys-lru`/`-lfu`, queue: `noeviction` | | `CONFIG GET maxmemory-policy` | Set the policy per instance |
| Cache and queue in separate instances | | Connection URLs in code/env | Create a second instance |
| Queue with AOF (`appendonly yes`) | | `CONFIG GET appendonly` | Enable AOF |
| Client timeout and retry limit set | | `rg` match | `commandTimeout`/`socket_timeout` about 0.5 to 1 s |
| Read cache: on an error or timeout read from the database (fail-open), with a circuit breaker so that not every request waits for the timeout first | | file:line of the error path and the breaker | try/catch with fallback to the DB, breaker as in [circuit-breaker-configuration](circuit-breaker-configuration.md) |
| The database survives the load without the cache | | load test with Redis switched off | limit parallel database reads, shed the rest |
| Rate limit, locks, idempotency keys: decided deliberately what happens during an outage | | file:line | locks and idempotency keys fail-closed, rate limit with a local emergency counter |
| Connection pool/singleton (no new client per request) | | `rg "new Redis"` in request handlers | Create the client once at startup |
| Sentinel/Cluster: at least 3 Sentinels, `min-replicas-to-write` where loss is critical | | Compose/Helm | Only if HA is needed |

- Dynamic (local, needs `redis-server`, `redis-cli`, Python 3): `tests/redis-config.sh` (selftest). It starts its own instances on ports 19381 to 19383 and measures: (1) the config check recognizes bad (no limit, noeviction as a cache) and good; (2) a full 2 MB instance: `noeviction` returns write errors (measured 5110 of 6000), `allkeys-lru` 0; (3) fixture app `tests/fixtures/redis_app_server.py`: bad hangs when Redis is frozen (timeout) and returns 500 when Redis is stopped, good answers both with 200 (fail-open). Check your own instance: `tests/redis-config.sh check HOST PORT cache|queue`. The output ends with `RESULT: ok` or `RESULT: gap`.
- Not verified: Cluster/Sentinel failover, hot keys, pool sizes, real persistence after a restart, fail-closed behavior (only the read cache was tested).
- Self-assessment QUALITY.md: 1 source read 2, 2 core idea with numbers 2, 3 rule + when not to use 2 (hot keys open), 4 checks 2, 5 source diversity 1 (the Redis docs count as one source plus Sidekiq, no company case study here) = 9/10, honestly closer to 8.5.
