# One entrance for many services (API gateway: routing, auth at the edge, overload protection)
- Sources (read on 2026-12-26):
  1. Microsoft Azure Architecture Center, "Gateway Routing pattern", https://learn.microsoft.com/en-us/azure/architecture/patterns/gateway-routing (page shows no date; content is maintained)
  2. Microsoft Azure Architecture Center, "Gateway Offloading pattern", https://learn.microsoft.com/en-us/azure/architecture/patterns/gateway-offloading (no date)
  3. Dropbox, "Meet Bandaid, the Dropbox service proxy" (Kopytkov, Lee), https://dropbox.tech/infrastructure/meet-bandaid-the-dropbox-service-proxy, 2018-03-01
- Problem: Clients know many service addresses, versions and instances. Cross-cutting concerns (TLS certificates, token checks, logging, throttling) are rebuilt in every service and drift apart.
- Core idea (own words):
  - Routing (source 1): A gateway in front of the services distributes traffic at layer 7 (header, URL, port, IP). The client knows only one endpoint. Services can be merged, split or replaced without changing the client. Roll out a new version in parallel and switch over or roll back through gateway configuration.
  - Offloading (source 2): TLS termination, authentication, throttling and basic monitoring move into the gateway. Important pitfalls according to the source: prevent gateway bypass (backends accept only gateway traffic), encrypt again with TLS towards the backend, do not treat forwarded headers as proof of identity, never put business logic into the gateway, and remember that the gateway is a single point of failure and a high-value target.
  - Practice (source 3): Dropbox's proxy accepts connections itself and holds requests in its own queue (LIFO: newest first, because the oldest will time out soon anyway). A fixed number of workers limits concurrency per upstream. Several weighted queues (e.g. 90% production / 10% canary), priority and limits separate critical from non-critical routes. Configuration is loaded without a restart. Observation: with round robin, according to the authors, slow hosts (50 times slower, only 5% of the hosts) can tie up around 70% of the capacity; "Least N Random Choices" mitigates this.
- Decision rule: If several clients talk to several services or versions, use a gateway with routing. If the same security or limit logic sits in more than one service, offload it to the gateway. If load spikes push out critical routes, use priority/queues per route group in the gateway.
- When not to use: A single service with one client (an extra hop without benefit). Service-specific rules that would force a gateway change with every backend change. When the gateway team releases more slowly than the service teams (source 2 names this as a bottleneck).
- Unverified / gap: The Dropbox numbers date from 2018 and are their own measurements. The Azure texts are close to the vendor (Azure products as examples). Service mesh (sidecar proxies) was NOT read here, only gateways.
- Check in your own code (ok / gap / unclear):
  1. Is there exactly one public entrance? Are backends reachable only from the gateway/private network? (port/firewall config, `rg -n -i '0\.0\.0\.0|\.listen\(|^\s*ports:' .`)
  2. Do backends check the token themselves, or do they trust headers such as `X-User-Id`/`X-Forwarded-*`? (`rg -n -i 'x-(user|tenant|auth|forwarded|real-ip)' .`)
  3. Is there TLS again, or a dedicated service identity, between gateway and backend?
  4. Does business logic (prices, permissions per record) sit in gateway/middleware configuration instead of in the service?
  5. Is there a correlation/request ID that the gateway assigns and all services log? (`rg -n -i 'correlation|request.?id|traceparent' .`)
  6. Rate limit, timeout and queue limit at the edge per route group (critical vs. export/PDF)? See rate-limiting.md.
  7. Is certificate expiry monitored?
