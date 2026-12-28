# Under overload, reject unimportant requests first (Netflix, Slack, GitHub)
- Sources:
  1. Netflix TechBlog, "Enhancing Netflix Reliability with Service-Level Prioritized Load Shedding" (Mendiratta, Wang, Lynch et al., 2024-06-25), https://netflixtechblog.com/enhancing-netflix-reliability-with-service-level-prioritized-load-shedding-e735e6ce8f7d, read on 2026-12-26 (completely except for the closing sections).
  2. Slack, "Slack's Incident on 2-22-22", https://slack.engineering/slacks-incident-on-2-22-22/, read on 2026-12-26: deliberate throttling of client startup.
  3. GitHub, "October 21 post-incident analysis", https://github.blog/news-insights/company-news/oct21-post-incident-analysis/, read on 2026-12-26: webhooks and Pages builds deliberately paused.
- Problem: On load peaks, high latency of a dependency or insufficient capacity, a simple concurrency limiter rejects all requests equally, including those without which the user cannot do anything.
- Core idea (own words):
  - Netflix PlayAPI: two request classes. User-initiated (play pressed) is critical; pre-fetch (speculative while browsing) is not. Instead of running two separate clusters (more compute cost and operations), there is one cluster with a limiter that uses partitions to guarantee the critical requests (100%) and gives pre-fetch only the rest. The decision is made on an HTTP header, so that rejected requests do not have to be parsed first and the limiter uses little CPU. In normal operation nothing happens.
  - Test with fault injection: 2 seconds of delay on pre-fetch (normal p99 under 200 ms). Without priority, the availability of both classes fell equally; with priority, the critical one stayed at 100% and only pre-fetch was throttled.
  - Real incident (months later): after an infrastructure outage there was a 12-fold jump in Android pre-fetch requests (presumably a built-up queue). Pre-fetch availability fell to as low as 20%, the critical one stayed above 99.4%; at times more than half of all requests were throttled.
  - Generalization: four levels (CRITICAL, DEGRADED, BEST_EFFORT, BULK) that services shed by CPU utilization; throttling only starts from the target CPU, so that the scaling signal is preserved.
  - Slack: During the overload of their database, client startup (boot) was throttled. Consequence: people starting fresh cannot get in, but users already connected work normally again. The limit was first raised too quickly and had to be lowered again, then raised in small steps.
  - GitHub: Webhooks and Pages builds were paused to protect data integrity (deliberate partial degradation).
- Decision rule: if requests differ in importance, define classes (at least "critical" and "dispensable"), pass the class in the header and reject dispensable ones first under overload. Ramp up in small steps after throttling.
- When not to use: If all requests are equally important or the system already runs at its limit in normal operation: then more capacity instead of prioritization. The numbers are Netflix's measurements (2024) and do not transfer. A limiter without an alert hides capacity problems: the throttling rate must be visible.
- Check in your own code:
  1. Is there a list of critical routes (login, payment, booking) versus dispensable ones (preloading, statistics, export)? (`rg -n -i 'priority|critical|prefetch' .`) ok / gap / unclear
  2. Is there a concurrency limit or CPU/queue threshold above which dispensable requests are rejected with 429/503? (`rg -n -i '429|503|concurren|shed|limiter' .`)
  3. Is the rejection rate per class measured and alerted on?
  4. Is there a switch to throttle a heavy path (client startup, import) gradually and open it in stages?
  5. Speculative requests (preloading): can they be switched off independently, and do they pile up and get replayed after an outage?
