# Keep an API stable and still evolve it (versioning)
- Sources:
  1. Stripe, "APIs as infrastructure: future-proofing Stripe with versioning" (Brandur Leach, 2017-08-05), https://stripe.com/blog/api-versioning, read on 2026-12-26
  2. GitHub docs "API Versions", https://docs.github.com/en/rest/about-the-rest-api/api-versions, read on 2026-12-28
  3. Google AIP-180 "Backwards compatibility" (2019-07-23, last changed 2025-10-21), https://google.aip.dev/180, read on 2026-12-28
- Problem: An API is a contract. Changes break other people's code, which you cannot see and cannot ship along with yours.
- Core idea: Stay backwards compatible. Instead of big v1/v2 jumps, use many small, dated versions. Stripe pins each account to the version of its first request, overridable by header. The core knows only the newest shape. Each change is a small module that converts the response back by one version.
- GitHub does it in a similar way: a date in the header `X-GitHub-Api-Version`. Without the header, a fixed old version applies (2022-11-28). Old versions keep running for at least 24 months after a new one, then comes `410 Gone`.

| Change | Breaks other people's code? |
|---|---|
| New optional field, new endpoint | no |
| Remove or rename a field (renaming is removing plus adding) | **yes** |
| New required field in the request | **yes** |
| Change a type or default value | **yes** (Google) |
| Remove a value from an enum | **yes** (GitHub) |
| New value in an enum | no according to GitHub, but clients need a default case (own conclusion) |

- Rule: As soon as third parties (customers, apps, webhooks) use the API: record the version per account, make changes as small dated steps, keep a changelog, announce the shutdown date. Webhook payloads are part of this.
- When not to use: A purely internal API with one client in the same release. A mobile app in the store does **not** count as that, because old versions stay installed for a long time (own conclusion).

**Check in your own code**
```zsh
print -- '# 1 Is there a version at all?'
rg -n -i 'api[-_]?version|/v[0-9]+/|sunset|deprecat' -g '!*.lock' -g '!package-lock.json' .
print -- '# 2 Fields removed in the last year (look at every line)'
git log -p --since='1 year ago' -- '*openapi*' '*schema*' '*dto*' '*serializer*' '*.prisma' | rg '^-\s+["\x27]?\w+["\x27]?\??\s*[:=]?\s*[\w"\x27{\[]'
print -- '# 3 Changelog and automatic comparison in CI'
rg -n -i --hidden 'oasdiff|openapi-diff|buf breaking|api.*changelog' -g '!.git' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Responses and webhooks for third parties carry a version | | search 1 | date as version in the header and in the webhook payload |
| Account stays on its version after a deploy | | test below | store the version on the account |
| No field removed or renamed without a new version | | search 2 | return the old field again |
| Changelog and shutdown date | | search 3 | `CHANGELOG` per API version |

- Dynamic (only your own test server with the fixture's paths): `python3 tests/saas-apiversion.py http://127.0.0.1:PORT`. The test ships a new response shape and checks whether an old account keeps the old one. More on this: `saas-platform-api-versioning-events`.
- Not checked: real clients, SDK generation.
