#!/bin/sh
# Repository checks. GitHub Actions runs the same checks on Ubuntu (see .github/workflows/ci.yml).
set -eu

cd "$(dirname "$0")/.."

echo "== Check docs =="
python3 tools/check_docs.py

echo "== Test installer =="
python3 tools/test_install.py

echo "== Run selftests =="
sh tests/run-selftests.sh

echo "All local checks passed."
