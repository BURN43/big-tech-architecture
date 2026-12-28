#!/usr/bin/env bash
# RLS behaviour on a real Postgres (temporary, 127.0.0.1 only, free port, deleted afterwards). Usage: bash tests/rls-postgres.sh selftest
# Checks with the fixture rls_prisma_good: FORCE and table owner, superuser, another role, rewriting without "with check".
set -euo pipefail
[ "${1:-}" = selftest ] || { echo "Usage: bash tests/rls-postgres.sh selftest"; exit 2; }
SQL="$(cd "$(dirname "$0")" && pwd)/fixtures/rls_prisma_good/prisma/migrations/20260101000000_init/migration.sql"
B=""; for d in /opt/homebrew/opt/postgresql@16/bin /opt/homebrew/bin /usr/local/bin /usr/lib/postgresql/*/bin; do [ -x "$d/initdb" ] && B=$d && break; done
[ -n "$B" ] || { echo "RESULT: unclear (no local Postgres found)"; exit 2; }
export LC_ALL=en_US.UTF-8; D=$(mktemp -d /tmp/rlspg.XXXXXX); P=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
trap '"$B/pg_ctl" -D "$D" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$D"' EXIT
"$B/initdb" -D "$D" -U postgres -A trust >/dev/null 2>&1
"$B/pg_ctl" -D "$D" -w -o "-p $P -c listen_addresses=127.0.0.1 -c unix_socket_directories=$D" -l "$D/log" start >/dev/null
q(){ "$B/psql" -h 127.0.0.1 -p "$P" -U "$1" -d app -X -qAt -c "$2" 2>&1 || true; }
"$B/psql" -h 127.0.0.1 -p "$P" -U postgres -d postgres -X -q -v ON_ERROR_STOP=1 -c "create role app login" -c "create role other login" -c "create database app owner app"
"$B/psql" -h 127.0.0.1 -p "$P" -U app -d app -X -q -v ON_ERROR_STOP=1 -f "$SQL"
q postgres "insert into \"User\" values ('1','a'),('2','b'); grant select, update on \"User\" to other"
F=0; t(){ if [[ "$3" == $2 ]]; then echo "ok     | $1 | $3"; else echo "FAILED | $1 | expected $2, was $3"; F=1; fi; }
A="set app.tenant_id='a';"; N='select count(*) from "User"'
t "FORCE: owner as tenant a only sees their own row" 1 "$(q app "$A $N")"
t "FORCE: owner without a set tenant sees nothing" 0 "$(q app "$N")"
t "FORCE: superuser bypasses RLS anyway" 2 "$(q postgres "$N")"
q app 'alter table "User" no force row level security'
t "without FORCE: owner sees all tenants" 2 "$(q app "$A $N")"
t "without FORCE: another role stays restricted" 1 "$(q other "$A $N")"
q app "drop policy user_tenant on \"User\"; create policy p on \"User\" using (\"tenantId\" = current_setting('app.tenant_id', true))"
t "without with check: rewriting to tenant b is rejected" "*violates row-level security*" "$(q other "$A update \"User\" set \"tenantId\"='b' where id='1'")"
[ $F = 0 ] && echo "SELFTEST: ok (Postgres $("$B/postgres" --version | awk '{print $3}'))" || { echo "SELFTEST: FAILED"; exit 1; }
