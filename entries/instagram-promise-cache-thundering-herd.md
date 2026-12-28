# Preventing a cache stampede: a promise instead of a value in the cache (Instagram)
- Sources:
  1. Instagram Engineering, "Thundering Herds & Promises" (Nick Cooper, 2019-04-16), https://medium.com/instagram-engineering/thundering-herds-promises-82191c8af57d (the original site instagram-engineering.com did not load: timeout), read on 2026-12-26 (completely, 5 min).
  2. Meta Engineering, "Scaling memcache at Facebook" (2013-04-15), https://engineering.fb.com/2013/04/15/core-infra/scaling-memcache-at-facebook/, read on 2026-12-26: only the short blog text (fan-in problem with very popular objects, billions of requests/s). The linked NSDI paper (PDF) could not be opened, so it was NOT read: details on leases/stampede protection there are unverified.
  3. Counterpart from practice: Discord request coalescing, see `discord-partition-key-hot-partition.md` (same idea in a data service).
- Problem: An empty cache (restart, new cluster, brand-new query) makes many simultaneous requests miss at once. All of them go to the backend (100 simultaneous requests = 100 backend queries). This is called a thundering herd.
- Core idea (own words):
  - The source's starting calculation: if 90% of requests are the same, a cache saves a factor of 10 in backend load. This assumption breaks with an empty cache or a truly new request.
  - Common remedies (external cache, warming up with test requests, slow rollout of new clients, warming up from neighboring instances) help, but not with unpredictably new requests, and they increase complexity.
  - Instagram's solution: On a miss, a promise (a placeholder for a result to come) is atomically put into the cache and the backend query is started. All simultaneous requests find this promise and wait for it, and only one query goes to the backend. In C++ with `folly::Future`/`SharedPromise`. Effect: the 90% rate is kept even on a restart (qualitative; the source gives no concrete measurements).
- Decision rule: if many simultaneous readers can request the same expensive key (new cluster, cache flush, announcement), then allow only one running computation per key and attach the others to it (in-flight promise, singleflight, lock per key).
- When not to use: If requests are almost never the same (low cache hit rate) it brings nothing. Mind errors: if the one query fails, all waiting requests fail; do not cache the failed promise permanently (the source does not cover this: unverified, own addition). Works per process; across several instances only with routing by key (see Discord) or a distributed lock.
- Check in your own code:
  1. Where is there a cache with get, load on a miss, set, without protection against parallel misses? (`rg -n -i 'cache(Manager)?\.(get|set|fetch)|unstable_cache|lru_?cache|use cache|@cache|(redis\w*|kv)\.(get|set)|new Map\b' .`) ok / gap / unclear
  2. Is there a shared in-flight entry per key? (`rg -n -i 'in[-_]?flight|single-?flight|pending.*Map|dedupe' .`)
  3. Is a failed in-flight entry removed again?
  4. Test: empty the cache, send 100 parallel requests for the same key, count backend calls (expected: 1).
