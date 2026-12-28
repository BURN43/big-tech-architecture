#!/bin/sh
# Local checks for this repository. There is no hosted CI.
set -eu

cd "$(dirname "$0")/.."

echo "== Check docs =="
python3 tools/check_docs.py

echo "== Test installer =="
python3 tools/test_install.py

echo "== Run selftests =="
sh tests/run-selftests.sh

echo "All local checks passed."
