# Contributing

## Add or change an entry

1. Read the source yourself. No entry from memory or from a headline.
2. Copy [entries/_TEMPLATE.md](entries/_TEMPLATE.md) and use a short English file name with hyphens.
3. Write in your own words. Use quote marks only for text that is verbatim in the source. Name URL and reading date.
4. Mark what you could not confirm as "unverified". Name your own conclusions as your own.
5. Add checks. Try each search on one example it must find and one it must not find.
6. Add the entry to [INDEX.md](INDEX.md), [TOPICS.md](TOPICS.md) and, if it fits, [COMPONENTS.md](COMPONENTS.md).
7. Have someone other than the author score it with [QUALITY.md](QUALITY.md). It needs at least 8 out of 10.

## Add or change a test

- Exit 0 = ok, 1 = gap, 2 = unclear. If nothing was measured, the result is `unclear`, never `ok`.
- Add an example server with modes `bad` and `good` in `tests/fixtures/`. The selftest must find every flaw in `bad` and none in `good`.
- Bind only to `127.0.0.1` and use a free port.
- Use invented sample data. No real keys, customer data or private paths.

## Before you open a pull request

GitHub Actions runs the checks on Ubuntu for every push and pull request, including gitleaks. Run the same repository checks locally:

```sh
sh tools/verify.sh
```

That runs `tools/check_docs.py`, `tools/test_install.py` and `sh tests/run-selftests.sh`. Run gitleaks with `.gitleaks.toml`; it allows invented test values under `tests/fixtures/` and generated test output.

Everything in this repository is written in plain English.
