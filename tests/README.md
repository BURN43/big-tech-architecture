# Tests

Run them only against local servers or your own test systems, never against live or third-party systems.

## Exit codes

| Code | Result | Meaning |
|---|---|---|
| 0 | ok | Measured, no gap found |
| 1 | gap | Flaw found |
| 2 | unclear | Server off, wrong path, missing token or missing control check. Not ok |

## Requirements

- Always: Python 3.9 or newer, `sh`, `bash`, `curl`, `openssl`.
- Only for single tests: `cryptography` (Python package, for `sec-kms.py`), PostgreSQL with `initdb` and `psql` (`rls-postgres.sh`, `db-saas.py`), Redis (`redis-config.sh`), `dig` (`mail-dns.py`), `rg`, `gitleaks` (`secrets-config.py`), `k6` (`ratelimit.k6.js`).

## Selftests

```sh
sh tests/run-selftests.sh
```

This runs all selftests in about a minute. `JOBS=4` limits how many bundles run in parallel; the bundles that measure response time or run timed shell checks always run alone so a busy CI machine does not distort them. A selftest starts the bundled example servers in `fixtures/`: `bad` has known flaws that the test must find, `good` is the control run that must stay clean. A passed selftest says nothing about your project.

One test alone: `python3 tests/sec-ssrf.py selftest`. Keep the full output of every test: `LOG_DIR=results sh tests/run-selftests.sh`.

The summary of the last run is in [TEST-RESULTS.md](../TEST-RESULTS.md). `python3 tools/test_report.py` runs everything again and rewrites the summary. Add `--full test-results/TEST-RESULTS-FULL.md` to also write the full output of every test; that folder is git-ignored and the full output is attached to GitHub releases.

## Testing your project

1. Start your project locally with test secrets.
2. Find the entry in [INDEX.md](../INDEX.md). Its "Dynamic" part shows the call and the arguments.
3. Run the test, for example `bash tests/ratelimit.sh http://localhost:3000/api/login`. Every test can be called from any folder.

To rehearse first, start `python3 tests/fixtures/server.py bad 19200` (or `good`). Its secret is `test_secret`.

## Good to know

- **`ratelimit.sh`:** `COUNT=60` sets the number of requests, `TOKEN=...` the login. If a forged `X-Forwarded-For` lifts the block, the result is `unclear`: measure again behind your proxy.
- **`tenant-isolation.sh`:** without the token of a second tenant the result is `unclear` at best.
- **`sec-kms.py dump`:** checks your own database dump for plain text: `python3 tests/sec-kms.py dump FILE --control=OPEN_TEST_VALUE SECRET_TEST_VALUE`. Without `--control` the result stays `unclear`.
- **`ratelimit.k6.js`:** checks whether HTTP 429 appears under load: `k6 run -e URL=http://localhost:3000/api/login tests/ratelimit.k6.js`.
