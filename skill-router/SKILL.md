---
name: system-design-router
description: Combine the local architecture knowledge (big-tech-architecture entries, system-design-primer, awesome-scalability, engineering-articles) with security and project-check skills. Use when the user asks how to design, scale, secure or review a backend or SaaS, or wants a design checked against real company practice.
---

# System Design Router
Pick by question, then combine. Read only what the question needs.

| Question | Use |
|---|---|
| Fundamentals (load balancer, cache, DB, CAP, sharding) | `system-design-primer` (local repo) |
| How did company X solve Y | `big-tech-architecture` entries first (`TOPICS.md`), then `awesome-scalability` / `engineering-articles` for links |
| How do all parts of a SaaS fit together, what first, what later | `ARCHITECTURE.md` in big-tech-architecture |
| Check my code against a pattern | `big-tech-architecture-check` |
| Attack doors, secrets, live site | `app-attack-checklist`, `gitleaks`, `external-surface-check`, `security-audit` |
| Auth, sessions, 2FA, orgs | better-auth skills |
| Postgres, RLS, tenants | supabase-postgres-best-practices |

## Flow
1. For a whole system, start with `ARCHITECTURE.md` (start small, then add a part when its limit is reached). Clarify requirements and scale numbers (users, requests/s, data size, budget). If unknown, state assumptions.
2. Map to topics in `TOPICS.md`. Mark gaps honestly (status — means no entry yet: say so, do not invent).
3. Give options with trade-offs and a rule ("if X then Y"), citing the entry and source URL.
4. For existing code: run the entry checks read-only, report ok / gap / unclear with file evidence.
5. Link-only sources are unread: read the article before stating details.
