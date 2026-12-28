#!/bin/sh
# Runs every selftest in parallel. They use only the bundled example servers on 127.0.0.1.
# Counted units are bundles: basic-selftest.py and shell-selftest.py each cover several shell tests.
# Usage: sh tests/run-selftests.sh   LOG_DIR=FOLDER keeps the full output of every test.
# Exit 0 = all passed, 1 = at least one failed, 2 = none failed, but at least one could not run (missing tool).
D=$(cd "$(dirname "$0")" && pwd); O=$(mktemp -d) || exit 2; trap 'rm -rf "$O"' EXIT
job() { n=$1; shift; ( "$@" >"$O/$n.log" 2>&1; echo $? >"$O/$n.code" ) & }
for f in "$D"/*.py; do n=$(basename "$f")
  case $n in sec_helpers.py|*-selftest.py) continue;; esac
  grep -q selftest "$f" && job "$n" python3 "$f" selftest
done
job rls-postgres.sh bash "$D/rls-postgres.sh" selftest
job saas-platform-selftest.sh sh "$D/saas-platform-selftest.sh"
job shell-selftest.py python3 "$D/shell-selftest.py"
for n in cdn-cache.sh mesh-plaintext.sh; do job $n bash "$D/$n"; done
wait
# The last two run alone, because they measure short timeouts.
job redis-config.sh bash "$D/redis-config.sh"
wait
job basic-selftest.py python3 "$D/basic-selftest.py"
wait
if [ -n "$LOG_DIR" ]; then mkdir -p "$LOG_DIR" && cp "$O"/* "$LOG_DIR"/ || exit 2; fi
fail=0; open=0; total=0
for c in "$O"/*.code; do n=$(basename "$c" .code); r=$(cat "$c"); total=$((total+1))
  case $r in 0) echo "PASS     $n";; 2) echo "UNCLEAR  $n"; tail -3 "$O/$n.log"; open=$((open+1));;
    *) echo "FAIL     $n (exit $r)"; tail -20 "$O/$n.log"; fail=$((fail+1));; esac
done
echo "Selftests: $total, failed: $fail, unclear: $open"
[ $fail -gt 0 ] && exit 1; [ $open -gt 0 ] && exit 2; exit 0
