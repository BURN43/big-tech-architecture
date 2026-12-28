# Secrets and configuration: secret manager, rotation without downtime, nothing in logs, images, bundles
- Topic: Where are keys and passwords stored, who may read them, how are they replaced without downtime, and do they show up in logs, Docker images or browser code? | Risk: high | Keywords: .env, secret manager, vault, rotation, least privilege, NEXT_PUBLIC, docker build secret, gitleaks, log redaction, staging/prod separation
- Sources (all read 2026-12-26, only the pages listed, own summary):
  1. OWASP Cheat Sheet "Secrets Management", https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html (sections on least privilege, rotation 2.4/2.4.1, distribution, containers, CI/CD, incident response)
  2. The Twelve-Factor App, "III. Config", https://12factor.net/config
  3. Next.js docs "Environment Variables", https://nextjs.org/docs/app/guides/environment-variables (section on `NEXT_PUBLIC_`)
  4. Docker docs "Build secrets", https://docs.docker.com/build/building/secrets/
  Also in the repo: `credential-rotation-after-incident` (Cloudflare/GitBook case study), `source-maps-and-package-leaks`.

## Summary
- Twelve-Factor: Strictly separate configuration from code; the litmus test: the code could become public at any time without giving away a key. Environment variables are better than config files in the repo because they are less often checked in by accident. Explicitly: set variables individually per deployment, do not bundle them as "development/staging/production" groups (groups grow unwieldy).
- OWASP qualifies this: environment variables can become visible through process lists, child processes, crash dumps and diagnostic logs; where possible, fetch secrets from a secret manager or mount them as an access-restricted file/in-memory volume. In Docker never use `ENV`/`ARG` for secrets (they stay in the image).
- Docker docs: do not pass secrets as build arguments or environment variables, because they stay in the finished image; instead use `RUN --mount=type=secret,id=...` (only available under `/run/secrets/<id>` while the command runs).
- Next.js: Only variables with the `NEXT_PUBLIC_` prefix are baked into the browser JavaScript at build time; after that, changing the variable has no effect (one image for several environments then has the same value everywhere). Everything with this prefix is public.
- OWASP rotation: Where the service allows two credentials at once, introduce the new key, switch consumers within a limited overlap window, then revoke the old one. If only one key is allowed, first prepare and test the new value, and only then release it. Rotate immediately on suspicion. A newly delivered file does not change what a running application holds in memory: plan for a reload/restart.
- OWASP least privilege: path-based, fine-grained permissions per workload; separate admin and read roles; no direct human access to production secrets. Pipelines use short-lived OIDC tokens instead of stored keys; limit credentials to a job/stage.
- Never log secrets: either encrypt or mask them; it must be possible to remove secrets that ended up in logs without destroying the logs.

## Decision / rationale
- Order by effort: (1) nothing in the repo (`.env*` ignored, gitleaks in CI), (2) production secrets only in the runtime environment/a secret manager, (3) a separate key with minimal permissions per service, (4) a practiced rotation procedure with overlap, (5) short-lived credentials where the provider supports them.
- Browser code only knows public values; everything else goes through the server.
- When not to use: A small project with one platform (Vercel/Railway) and few keys needs no Vault server; platform variables plus separate staging/production values are enough. Dynamic database credentials only pay off if the database supports them and someone takes on the operation (own assessment).
- Unverified: concrete rotation intervals (OWASP: risk-based, no fixed number). I did not read statements about specific providers (Vercel, Railway, AWS) here.

## Verify
**(a) Static** (TypeScript/Node, Prisma, Next.js, Python):

Run in the project folder (`rg` = ripgrep), each line separately. No match means "unclear", not "ok".
```bash
# 1 Secrets in files and in the Git history
gitleaks dir . --no-banner --redact
gitleaks git . --no-banner --redact
# 2 Checked-in .env files, only .env.example without values is ok
git ls-files | rg '(^|/)\.env(\.|$)'
# 3 Secret with a public prefix ends up in the bundle; -o shows only the name, not the value
rg -n -o --hidden --no-ignore '(NEXT_PUBLIC|VITE|EXPO_PUBLIC|REACT_APP)_\w*(SECRET|KEY|TOKEN|PASSWORD)\w*' -g '!**/node_modules/**' -g '!**/.git/**' -g '!**/.next/**' .
# 4 Secret in an image layer, then the control check
rg -n -o '^\s*(ENV|ARG)\s+\w*(SECRET|TOKEN|KEY|PASSWORD)\w*' -g '*Dockerfile*' .
rg -n 'mount=type=secret' -g '*Dockerfile*' .
# 5 Secrets or headers in log output
rg -n -i '(console\.\w+|logger\.\w+|print)\(.*(process\.env|password|token|authorization|secret)' -g '*.{ts,tsx,js,py}' .
# 6 Where secrets are read, forbidden in client components
rg -n 'DATABASE_URL|process\.env\.\w*(SECRET|KEY)|os\.environ' -g '*.{ts,tsx,js,py}' .
# 7 Secret in the built bundle: build first, without a build folder this line reports unclear
if rg --files -uu -g '**/{.next,dist,build}/**' -g '!**/node_modules/**' . | rg -q .; then rg -l -a -uu 'sk_live_|-----BEGIN [A-Z ]*PRIVATE KEY' -g '**/{.next,dist,build}/**' -g '!**/node_modules/**' . || echo 'ok: build checked, no match'; else echo 'unclear: no build folder, build first'; fi
# 8 CI: stored keys or OIDC
rg -n --hidden 'secrets\.|OIDC|id-token: write|aws-actions/configure-aws-credentials' -g '**/.github/workflows/*' .
```
On 3: `NEXT_PUBLIC_ANALYTICS_ID` or similar is ok; keys meant to be public (e.g. `NEXT_PUBLIC_SUPABASE_ANON_KEY`) also show up here and must be judged individually.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| gitleaks finds nothing in files and history | | output | rotate what was found (do not just delete it), clean the history |
| No `NEXT_PUBLIC_` variable contains a secret | | `rg` match | access via Route Handler/Server Action |
| Dockerfile without `ENV/ARG` holding a secret; build secrets via `--mount=type=secret` | | Dockerfile | `docker build --secret id=...` |
| Production and staging use different keys | | hosting variables (staging ≠ production) | separate keys per environment |
| Every service/integration has its own key with minimal permissions | | provider console (e.g. Stripe restricted key) | create restricted keys |
| Rotation procedure with overlap described and practiced | | runbook, date of last exercise | two keys at once, then revoke the old one |
| Application loads rotated secrets without downtime | | code reads at startup or rereads on a 401 error | restart plan or reload |
| Logs mask secrets/tokens/connection URLs | | logger configuration (redaction) | redaction list for headers `authorization`, `cookie`, fields `password`, `token` |
| Alert on unusual secret access / emergency shutoff practiced | | provider audit log | enable the audit log |

**(b) Dynamic** (local, fixture only): `python3 tests/secrets-config.py selftest` starts `tests/fixtures/secrets_server.py` as `bad` and `good` on free ports. The test loads the client bundle (`/static/app.js`) and the log (`/app.log`), scans both with gitleaks (`gitleaks dir`, v8.30.1) and its own patterns (in my trial run gitleaks did not find a connection URL with a password or a bearer token, hence the own patterns), and checks `/.env`, least privilege (the integration key must not access `/admin`) and rotation (old key still valid after `/rotate`, invalid after `/revoke-old`). Measured 2026-12-26: bad = gap (secrets in bundle and log, `/.env` readable, `/admin` open, rotation invalidates the old key immediately), good = ok. Check your own test environment: `python3 tests/secrets-config.py http://127.0.0.1:PORT` (the app needs the same paths; otherwise adapt the checks in the file). The output ends with `RESULT: ok` or `RESULT: gap`.
- Not verified: a real secret manager (Vault, AWS Secrets Manager), Docker image layers (the test works with HTTP responses, not with `docker history`), Git history, CI configuration, rotation for services with only one key, memory/crash dumps. The test values are made-up patterns, not real keys.
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea with mechanism 2 (no numbers available, OWASP gives none); 3 rule + when not to use 2; 4 checks 2 (static + dynamically measured); 5 source diversity 1 (four sources, but only docs/standards, no company case study in this entry; case studies are in `credential-rotation-after-incident`) = 9/10, honestly 8.5.
