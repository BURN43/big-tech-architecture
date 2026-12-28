# Testing tools: which tool measures which check?
- Sources:
  1. GitHub metadata through `gh repo view` on 2026-12-26 (stars, last activity, license)
  2. Toxiproxy README, https://github.com/Shopify/toxiproxy, read 2026-12-28
  3. Gitleaks README, https://github.com/gitleaks/gitleaks, read 2026-12-28
  4. k6 docs "Thresholds", https://grafana.com/docs/k6/latest/using-k6/thresholds/, read 2026-12-28
  5. Own trial on this machine, 2026-12-28 (k6 2.4.0, gitleaks 8.30.1, toxiproxy 2.13.0)
- Problem: The checks in the other entries are questions. Without measurement, the answer stays "only read".
- Core idea: Three tools cover most of it. **k6** generates load, **toxiproxy** sits between app and database and makes the line slow or dead, **gitleaks** searches the Git history for credentials. The exit code is decisive: only if the tool ends with something other than 0 on an error does it stop a CI run.

| Question | Tool | Status here | License |
|---|---|---|---|
| Does it withstand load, does the limit take effect? | grafana/k6 | tried | AGPL-3.0 |
| Do timeout and circuit breaker take effect? | Shopify/toxiproxy | tried | MIT |
| Credentials in the Git history? | gitleaks | tried | MIT |
| Known vulnerabilities on open paths? | nuclei | installed, not tried here | MIT |
| Is the tenant filter missing in the code? | semgrep/semgrep | not installed | LGPL-2.1 |
| Vulnerabilities in dependencies and containers? | aquasecurity/trivy | not installed | Apache-2.0 |
| API against its specification? | schemathesis/schemathesis | not installed | MIT |
| Web attacks from outside? | zaproxy/zaproxy | not installed | Apache-2.0 |
| Load test in Python? | locustio/locust | not installed | MIT |

**How to do it, with measured results**
```zsh
# 1 Credentials in the whole history. Exit 1 = finding (or error), 0 = nothing
gitleaks git --no-banner --redact .
# 2 Delay a dependency by 4 s: point the app to port 26379 instead of 6379
toxiproxy-server &
toxiproxy-cli create -l 127.0.0.1:26379 -u 127.0.0.1:6379 redis_test
toxiproxy-cli toxic add -t latency -a latency=4000 redis_test
tests/timeout.sh http://127.0.0.1:3000/page-that-uses-redis 2
toxiproxy-cli toxic remove -n latency_downstream redis_test
# 3 Load with a threshold: only ends with something other than 0 if the script contains "thresholds"
k6 run -e URL=http://127.0.0.1:3000/api/login tests/ratelimit.k6.js
```
- Gitleaks: An invented key was committed and then deleted. `gitleaks git` found it (exit 1), `gitleaks dir` did not (exit 0), because it only sees the current state. So for the history, always use `git`. According to the README, only security fixes are still coming, and the author is working on the successor Betterleaks.
- Toxiproxy: Without the fault 1 ms, with `latency=4000` 4.0 s. `timeout.sh` correctly reported `gap`, because no timeout took effect. The control interface on port 8474 has no password: never make it publicly reachable.
- k6: Threshold met exit 0, threshold violated exit 99. A `check` alone does not change the exit code, that takes `thresholds`.
- Rule: First use the installed tool that answers exactly the open question. New tools only if a check would otherwise stay `unclear`. Before each use, plant a known defect once: if the tool does not find it, its "ok" does not count either.
- Limits: Load and faults only against local or your own test servers, never against third-party systems. Use AGPL tools only for testing, do not build them into the product. Use `--redact` for gitleaks findings, otherwise the secret ends up in the CI log.
- When not to use: A small prototype without user data only needs gitleaks.

**Check in your own project**
```zsh
print -- '# Does any of this run automatically?'
rg -n -i --hidden 'gitleaks|trufflehog|semgrep|trivy|codeql|k6 run|npm audit|pip-audit' -g '!.git' -g '**/.github/**' -g '.gitlab-ci.yml' -g '.pre-commit-config.yaml' -g 'package.json' .
print -- '# Is an error swallowed? Every line is a gap'
rg -n -i --hidden '(continue-on-error|allow_failure): *true|(gitleaks|semgrep|trivy|k6|audit).*\|\| *true' -g '!.git' -g '**/.github/**' -g '.gitlab-ci.yml' -g 'package.json' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Git history without credentials | | Exit code | change the key immediately, see `credential-rotation-after-incident` |
| Check runs on every PR and stops it | | CI file | step without `continue-on-error` |
| One dependency artificially slowed down | | Output of `timeout.sh` | set a timeout |

- Not verified: semgrep, trivy, schemathesis, zaproxy, locust and nuclei were not run here.
