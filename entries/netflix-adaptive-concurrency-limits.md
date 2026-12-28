# Finding the load limit automatically instead of guessing requests per second (Netflix concurrency-limits)
- Sources:
  1. GitHub repo Netflix/concurrency-limits, README (via `gh api repos/Netflix/concurrency-limits/readme`), read on 2026-12-26 (overview, algorithms, enforcement, gRPC part up to the client limiter). Repo metadata via `gh`: license Apache-2.0, 3630 stars, last push 2026-10-21 (at the time of the query).
  2. Netflix TechBlog, "Enhancing Netflix Reliability with Service-Level Prioritized Load Shedding" (2024-06-25), https://netflixtechblog.com/enhancing-netflix-reliability-with-service-level-prioritized-load-shedding-e735e6ce8f7d, read on 2026-12-26: the same library in use (see `netflix-prioritized-load-shedding.md`).
  3. Independent of Netflix: Stripe, "Scaling your API with rate limiters" (Paul Tarjan, 2017-03-30), https://stripe.com/blog/rate-limiters, read on 2026-12-28: a fixed limit of concurrent requests per user as the counterpart.
- Problem: Fixed limits in requests per second (e.g. 75% of the value found in a stress test, via token bucket) become outdated as soon as a system scales automatically or dependencies get slower. Then the service tips over instead of cleanly rejecting load.
- Core idea (own words):
  - Limit the number of concurrent requests instead of RPS. The basis is Little's law: limit = average rate x average latency. The limit is not calculated but estimated continuously, similar to the congestion window in TCP.
  - Assumptions according to the README: every system has a hard limit (e.g. CPU cores); it changes when scaling; you do not know all hard resources; latency shows when a queue is forming; timeouts and rejected requests are a signal to back off quickly.
  - Algorithms: Vegas (queue = limit x (1 - minRTT/current RTT); limit +1 if below alpha (2-3), -1 if above beta (4-6)); Gradient2 (compares a long and a short moving average of latency, lowers aggressively on a sustained deviation).
  - Enforcement: simple (a counter of running requests, reject immediately at the limit) or by percentage (classes get guaranteed shares, e.g. live 90% and batch 10%, or writes 50%).
  - Use: a server limiter protects against batch peaks, retry storms and latency spikes of dependencies (response `UNAVAILABLE`); a client limiter (loss-based like AIMD) provides backpressure and lets callers fail fast. README recommendation: delay-based (Vegas) on the server, loss-based or combined on the client.
  - Counterpart Stripe: a fixed number of concurrent requests per user (example in the article: 20), meant for compute-intensive endpoints. Plus two shedding stages for the whole fleet: a reserved share for important requests (example 20%, the rest get 503) and shedding by importance when workers are full, test traffic first. Fixed per user protects against one troublemaker, adaptive per instance protects against overload as a whole (own classification).
- Decision rule: if load or backend latency varies a lot or the number of instances changes automatically, then limit concurrency per instance adaptively and define classes with guaranteed shares; only after that add fixed RPS limits per user (see `rate-limiting.md`) as abuse protection.
- When not to use: A small service with constant load: a fixed value for concurrency (e.g. database pool size, number of workers) is enough. The README is the project describing itself; it gives no measurements of the gain, the practical numbers are in the Netflix article. The library is Java; other languages need their own implementation (unverified whether maintained ports exist).
- Check in your own code:
  1. Is there an upper limit of concurrent requests per instance (not just a user rate)? (`rg -n -i 'concurrency|max_?connections|pool|semaphore|p-?limit|bottleneck' -g '!node_modules' .`) ok / gap / unclear
  2. Is the limit adjusted on scaling or slow dependencies, or is it a fixed constant?
  3. What happens above the limit: immediate rejection (429/503) or a queue that builds up latency?
  4. Are there classes with a guaranteed share (live vs. batch/import/export)?
  5. Do client callers (batch, cron) have their own backpressure towards dependencies?
