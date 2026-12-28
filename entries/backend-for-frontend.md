# One backend per user interface (Backend for Frontend, BFF)
- Sources (read on 2026-12-26):
  1. Sam Newman, "Backends For Frontends", https://samnewman.io/patterns/architectural/bff/ (article "Written on Nov 18 2015")
  2. Microsoft Azure Architecture Center, "Backends for Frontends pattern", https://learn.microsoft.com/en-us/azure/architecture/patterns/backends-for-frontends (no date on the page)
- Problem: One general API backend serves web, iOS and Android. Mobile needs less data and fewer calls (screen, battery, data volume). All requests end up in one release artifact, and a separate backend team becomes the bottleneck.
- Core idea (own words): One small backend per user experience, maintained by the same team as the interface. It bundles several service calls into one fitting response (Newman's wish list example: list + catalog + stock = at least 3 calls). Handle partial failure deliberately: if only the stock service fails, respond without the stock display instead of failing completely; the client must be able to render partial responses. Rule "one experience, one BFF": very similar iOS/Android experiences may share a BFF; if they diverge, split it. Azure adds: authentication, caching and monitoring stay in a gateway in front; the BFF contains only client-specific logic.
- The duplication question: Newman prefers tolerating duplicated code between BFFs over shared libraries (coupling). According to him, a general-purpose aggregating edge service has repeatedly turned into bloated code (his experience, not a measurement).
- Decision rule: If at least two interfaces need clearly different data/call patterns, or the shared backend is constantly blocked by client requests, use one BFF per experience. Shared behavior (auth, limits) goes into the gateway or service, not into the BFF.
- When not to use: Only one client, or clients make the same requests. Azure also mentions: GraphQL with client-specific resolvers or an API gateway with microservices can be enough. More BFFs = more operations work and an additional network hop.
- Unverified / gap: Both sources are pattern explanations without their own measurements. REA/SoundCloud practice only via Newman's report, not checked independently.
- Check in your own code:
  1. Are there endpoints or parameters for only one interface in the general API (`rg -n -i 'mobile|isApp|\bplatform\b|user-?agent|x-client' .` in routes)? Are there many? Then it is a BFF candidate.
  2. Does the client make several calls in a row to build one screen (waterfall in the network tab / consecutive `await fetch`)?
  3. Does an aggregator answer a partial failure with a partial response, or does it throw a 500? (`Promise.all` without fallback vs. `Promise.allSettled`)
  4. Is auth/rate limiting duplicated in every BFF? Then move it into the gateway.
  5. Business rules (price, permissions) in the BFF instead of the service? Gap.
