# Service mesh, sidecar and mTLS: when yes, when no
- Topic: Securing and controlling service-to-service traffic. Risk: medium. Keywords: service-mesh, istio, linkerd, sidecar, ambient, mtls, peerauthentication, strict, permissive, envoy, spiffe
- Sources (read 2026-12-26):
  1. Istio docs "Sidecar or ambient?", https://istio.io/latest/docs/overview/dataplane-modes/ (vendor measurements, not independently checked)
  2. Istio docs "Security concepts", https://istio.io/latest/docs/concepts/security/ (only the peer authentication/permissive section read)
  3. Linkerd docs "Automatic mTLS", https://linkerd.io/2.18/features/automatic-mtls/ (page read only in part)
  4. Istio home page "What is a service mesh", https://istio.io/latest/about/service-mesh/ (feature overview)
- Summary (own words):
  - A mesh puts proxies in front of services: the data plane (proxies) enforces rules, the control plane distributes configuration. It solves: automatic mTLS with short-lived certificates per service identity (Istio: SPIFFE identity), authorization of the kind "A may call B", uniform metrics/traces, traffic control (canary, percentage splits), retries/timeouts outside the code.
  - By default, Linkerd encrypts all TCP traffic between meshed pods. The docs name ways in which traffic still remains without mTLS (the list was cut off in the text read; pods without a proxy as an example is my assumption); Linkerd's default trust anchor expires after 365 days and must be renewed manually, otherwise set your own lifetime.
  - Istio: Sidecar mode has existed since 2017 and is proven, but it costs resources and operational effort (every pod carries an Envoy; pods must be restarted). Ambient mode (since 2022, production-ready for a single cluster from Istio 1.22 according to the docs) uses one layer 4 proxy per node and optionally a waypoint proxy for layer 7. For p90/p99 latency, Istio states 0.63 to 0.88 ms for sidecar, 0.16 to 0.20 ms for ambient and 0.40 to 0.50 ms for waypoint (vendor figures). Anyone who needs only encryption and identity should stay at layer 4, because layer 7 processing is considerably more expensive.
  - The PERMISSIVE trap: During rollout, Istio allows a service to accept plaintext and mTLS at the same time. This is meant for the migration; afterwards switch to `STRICT`, otherwise the plaintext path stays open.
- Decision/rationale: Choose a mesh if many services need uniform encryption, identity and telemetry and a platform team carries the operation. The costs are an additional proxy hop, CPU/RAM per pod (sidecar) and operational knowledge.
- Decision rule: Few services (up to roughly a dozen, my rule of thumb, unverified): first TLS directly (e.g. database connections with `sslmode=require`), gateway/ingress controller, library retries with timeouts. If compliance requires encryption inside the cluster, or there are many teams: mesh, and consider ambient/Linkerd if only L4 is needed. After the rollout: `STRICT`.
- When not to use: A single service/monolith, no Kubernetes, no operations team, tight latency and resource budget. Then start with network policies and TLS to databases. For short-running jobs, sidecars are complicated according to the Istio table.

## Verify
- Static (Kubernetes/Helm/Compose; projects with Node, Python, Next.js, Prisma):
  - `rg -n "PeerAuthentication|mode: *(STRICT|PERMISSIVE|DISABLE)|AuthorizationPolicy" .`: mTLS enforced?
  - `rg -n "sidecar.istio.io/inject|linkerd.io/inject|istio-injection|dataplane-mode|skip-(in|out)bound-ports" .`: which services are exempt?
  - `rg -n "http://[a-z0-9.-]+\.svc|sslmode=(disable|prefer|allow)|rejectUnauthorized: *false|ssl: *false" .`: plaintext or unverified TLS (Prisma: `DATABASE_URL`, Python: `sslmode` with psycopg).
  - `rg -n "NetworkPolicy" .`: traffic restricted?
- Result table:

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Mesh needed? (number of services, compliance, team) | | Architecture diagram | otherwise: TLS directly, NetworkPolicy |
| Mesh present: `PeerAuthentication` set to `STRICT` | | YAML | set the namespace to STRICT after migration |
| No services with `inject: false` without a reason | | `rg` matches | include or document |
| Database/Redis/external: TLS required (`require`, verified) | | `DATABASE_URL` | `sslmode=require` / `verify-full` |
| No `http://` between services without a STRICT mesh | | `rg` matches | `https` or mesh |
| Certificate/trust anchor expiry known and renewed | | Docs/calendar | expiry alert |
| Retries/timeouts not duplicated (mesh and code) | | Mesh and code configuration | retry at one level only (see `timeouts-retries-and-breaker-math`) |

- Dynamic (small, only reads files, no network): `tests/mesh-plaintext.sh FOLDER`, or without an argument a selftest against `tests/fixtures/mesh_bad` (PERMISSIVE, `inject: "false"`, `sslmode=disable`, no STRICT) and `mesh_good` (STRICT, `sslmode=require`). Output `RESULT: ok/gap/unclear`. This is a static linter test with fixtures, not a runtime test.
- Not verified: a real cluster, traffic that is actually encrypted (e.g. packet capture), mesh latency in your own system, Helm templates (only rendered YAML makes sense), ambient specifics, Cilium/eBPF alternatives.
- Self-assessment: source read 2 (two pages only in part), core idea with numbers 2, rule + when not to use 1 (the "dozen" threshold is an own rule of thumb), checks 2, source diversity 1 (two projects, but vendor docs, no company case study such as Lyft/Airbnb) = 8/10.
