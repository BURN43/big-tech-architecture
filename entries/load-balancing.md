# Distributing load (load balancer, reverse proxy, horizontal scaling)
- Sources for the main part:
  1. donnemartin/system-design-primer, chapter "Load balancer", https://github.com/donnemartin/system-design-primer, read on 2026-12-26. Teaching material.
  2. nginx docs "Using nginx as HTTP load balancer", https://nginx.org/en/docs/http/load_balancing.html, read on 2026-12-28 (in part)
- Problem: One server becomes the bottleneck and the single point of failure.
- Core idea: A load balancer distributes requests across several servers, avoids unhealthy servers and can terminate TLS and bind sessions to an instance by cookie. Methods: random, least loaded, round robin (also weighted), layer 4 (only IP and port, cheap) or layer 7 (reads headers, content, cookies, more flexible). Several load balancers (active-passive or active-active), otherwise it is itself the point of failure. Precondition for scaling out: servers without their own state, sessions in a database or Redis. Consequence: database and cache get more simultaneous connections.
- Which method? nginx uses round robin if nothing is specified. If requests vary a lot in duration, least connections (`least_conn`) is fairer. Binding to an instance works via the IP (`ip_hash`), otherwise every request can land somewhere else. An app that needs this is not stateless.
- Rule: First make it stateless, then add instances. Layer 7 if you route by path, header or tenant.
- When not to use: A single small service with low load: one instance plus automatic restart is enough.
- Check in your own code:
  1. Does the app run stateless (sessions, uploads, caches not in the process or on a local disk)?
  2. Two separate health endpoints? `/readyz` (may this instance get traffic?) checks only what **every** request needs, usually the database. If it fails, the instance leaves the rotation. `/livez` (is the process stuck?) checks no database and no Redis, otherwise a database outage restarts all instances. A cache that the app can do without belongs in neither. If all instances report "not ready" at once, removing them does not help: decide what the load balancer does then.
  3. Does the database connection pool match the number of instances?
  4. Client IP behind a proxy read correctly (trusted proxies configured)?
  5. Scheduled jobs do not run twice when two instances are running?
```zsh
print -- '# 1 State in the process or on disk'
rg -n -i 'MemoryStore|express-session|sessions?\b.*= *(new Map\b|\{\})|writeFile|createWriteStream|diskStorage' -g '!node_modules' .
print -- '# 2 Health endpoints'
rg -n -i 'healthz?|readyz|livez|readinessProbe|healthcheck' -g '!node_modules' .
print -- '# 4 Client IP: trusted proxies set?'
rg -n -i 'trust proxy|x-forwarded-for|x-real-ip|cf-connecting-ip|ProxyFix|set_real_ip_from' -g '!node_modules' .
print -- '# 5 Scheduled jobs in the app process'
rg -n -i 'node-cron|cron\.schedule|setInterval\(|apscheduler|@Cron\(' -g '!node_modules' .
```
  Dynamic (local): `tests/health-readiness.sh BASE_URL` checks whether an instance leaves the rotation on a database outage without being restarted. Simplest test for point 1: start two instances, sign in on the first, call the second with the same cookie.

## Addendum 2026-12-27: Autoscaling stateless services
- Sources (read on 2026-12-27, in part): Kubernetes, Horizontal Pod Autoscaling https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/ ; AWS, Target Tracking https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-scaling-target-tracking.html ; Amazon Builders' Library, Static Stability https://aws.amazon.com/builders-library/static-stability-using-availability-zones/ ; Google Cloud Run https://docs.cloud.google.com/run/docs/about-instance-autoscaling
- Core idea: A controller compares the actual value with the target value and changes the number of instances in the same proportion. Example: 4 instances at 90% CPU and a target of 60% give 6.
- **The right metric:** It must fall when instances are added. CPU or requests per instance fit. According to AWS, response time and pure queue length do not fit, but backlog **per instance** does.
- **Up fast, down slowly:** Kubernetes checks every 15 seconds and by default waits 5 minutes when scaling down. With several metrics, the largest number wins.
- **Autoscaling does not save you from a zone outage:** Amazon keeps the reserve ready in advance. With 3 zones that is 50% more than needed, and each zone runs at 66% of the tested load in everyday operation. Getting new instances right during the outage is uncertain.
- Traps: Without a resource request (`requests`) on the container, the Kubernetes controller does nothing for this metric. Every new instance opens database connections: maximum number of instances × pool size must stay below the database limit (own conclusion).
- Rule: Set the lower bound so that one zone may fail. Derive the upper bound from the database limit and the budget. Take the target value from a load test, 60% is Cloud Run's default. Absorb overload until scale-up with a rate limit, see [rate-limiting](rate-limiting.md).
- When not to use: Steady small load: a fixed two to three instances are simpler. If the database is the bottleneck, autoscaling makes it worse.
- Check in your own code:
```zsh
print -- '# 1 Controller, bounds and metric'
rg -n -i 'HorizontalPodAutoscaler|minReplicas|maxReplicas|averageUtilization|target_tracking|(min|max)_?(instance|size|capacity)|min_machines_running|maxScale|minScale' -g '*.tf' -g '*.y*ml' -g '*.json' -g '*.toml' -g '!node_modules' .
print -- '# 2 Resource request present?'
rg -n -A 4 'requests:' -g '*.y*ml' -g '!node_modules' .
print -- '# 3 Pool size for the calculation with the maximum number'
rg -n -i 'connection_limit|pool_?size|max_?connections|pool *: *\{' -g '!node_modules' .
print -- '# 4 Clean shutdown when scaling down'
rg -n 'SIGTERM|preStop|terminationGracePeriod|graceful' -g '!node_modules' .
```
- Not checked: no local load test with a controller was run; Vercel, Railway and Fly not read.
