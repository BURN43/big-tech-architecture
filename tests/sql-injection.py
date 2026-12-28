#!/usr/bin/env python3
"""SQL injection: values, numbers, ORDER BY, second order, rights of the database user.
  sql-injection.py selftest
  sql-injection.py probe 'http://127.0.0.1:3000/search?q=INJECT' --value=lamp      one parameter of YOUR local app
       --value=V        a value that returns data (required). INJECT is replaced by it and by the payloads
       --data=TEMPLATE  POST body with INJECT, JSON ({"q":"INJECT"}) or form (q=INJECT)
       --read=URL       second order: send INJECT to the first URL, then judge the answer of this URL
       --header='K: V'  for example a session cookie, repeatable
  sql-injection.py role-sql | psql "$DATABASE_URL" -X -At | sql-injection.py role -     rights of the app user (Postgres)
  sql-injection.py http://127.0.0.1:PORT       all checks against fixtures/sql_injection_server.py
Local servers only. Payloads only narrow a condition (AND) or break the syntax; there is no OR 1=1, no comment, no second statement.
Exit 0 = ok (for these payloads), 1 = gap, 2 = unclear. Not covered: time-based blind injection, MySQL backslash tricks."""
import html, http.client, json, os, re, subprocess, sys
from urllib.parse import quote, quote_plus, urlsplit
from sec_helpers import LOCAL, Check, Fixture, against_server, selftest, unclear

# (name, addition that keeps the result, addition that changes the result)
PAIRS = [("text value", "' AND '1'='1", "' AND '1'='2"),
         ("text value in brackets", "') AND ('1'='1", "') AND ('1'='2"),
         ("LIKE value", "%' AND '%'='", "%' AND '%'='x"),
         ("LIKE value in brackets", "%') AND ('%'='", "%') AND ('%'='x"),
         ("number", " AND 1=1", " AND 1=2"),
         ("number in brackets", ") AND (1=1", ") AND (1=2"),
         ("ORDER BY or column list", ", (SELECT 1)", ", (SELECT 1 FROM zz_no_such_table)")]
DB_ERROR = re.compile(r"SQLSTATE|syntax error at or near|unterminated quoted string|error in your SQL syntax|sqlite3?\.\w*Error|SQLITE_ERROR"
                      r"|unrecognized token|ORA-\d{5}|Unclosed quotation mark|PG::\w+Error|psycopg2?\.|PrismaClientKnownRequestError|QueryFailedError"
                      r"|SequelizeDatabaseError|near \"[^\"]*\": syntax", re.I)


class Unclear(Exception):
    pass


def local(url):
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or u.hostname not in LOCAL:
        unclear("this test runs only against local servers (127.0.0.1)")
    return url


def request(url, data=None, headers=()):
    """One request without redirects and without a proxy -> (status, text)."""
    u = urlsplit(url)
    way = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    c = way(u.hostname, u.port, timeout=15)
    h = dict(headers)
    if data is not None:
        h.setdefault("Content-Type", "application/json" if data[:1] in "{[" else "application/x-www-form-urlencoded")
    try:
        c.request("GET" if data is None else "POST", (u.path or "/") + ("?" + u.query if u.query else ""),
                  None if data is None else data.encode(), h)
        r = c.getresponse()
        return r.status, r.read().decode("utf-8", "replace")
    finally:
        c.close()


def probe(url, value, data=None, read=None, headers=()):
    """-> list of findings. Raises Unclear if the parameter cannot be judged."""
    def fill(x):
        u = url.replace("INJECT", quote(x, safe=""))
        if data is None:
            return u, None
        return u, data.replace("INJECT", json.dumps(x)[1:-1] if data[:1] in "{[" else quote_plus(x))

    def send(x):
        a = request(*fill(x), headers=headers)
        if read:
            if a[0] >= 400:
                return a[0], "write rejected"
            a = request(read, None, headers)
        if a[0] in (401, 403, 406, 429):
            raise Unclear("HTTP %d: login, filter or rate limit in front, the query was not reached" % a[0])
        text = a[1]
        if x != value:                    # an echo of the input must not look like a difference
            for form in {json.dumps(x)[1:-1], html.escape(x), x.replace("'", "&#39;"), x, quote(x, safe=""), quote_plus(x)}:
                text = text.replace(form, value)
        return a[0], text

    base = send(value)
    if not 200 <= base[0] < 300:
        raise Unclear("the normal value returns HTTP %d" % base[0])
    if send(value) != base:
        raise Unclear("the same request gives different answers (time, random ID)")
    if send(value + "zz9nomatch") == base:
        raise Unclear("the parameter has no effect on the answer: wrong parameter or value")
    found = []
    one, two = send(value + "'"), send(value + "''")
    if DB_ERROR.search(one[1]) and not DB_ERROR.search(base[1]):
        found.append("database error text in the answer")
    if one[0] >= 500 > two[0]:
        found.append("one quote breaks the query, two quotes do not")
    for name, same, other in PAIRS:
        if send(value + same) == base != send(value + other) and send(value + same) == base != send(value + other):
            found.append("input is executed as SQL (%s)" % name)
            break
    if read:
        send(value)                       # restore the normal value
    if not found and one[0] >= 500:
        raise Unclear("a quote causes HTTP %d, but no payload proves injection: read the server log" % one[0])
    return found


ROLE_SQL = """select 'superuser|' || rolsuper::text from pg_roles where rolname = current_user
union all select 'createrole|' || rolcreaterole::text from pg_roles where rolname = current_user
union all select 'createdb|' || rolcreatedb::text from pg_roles where rolname = current_user
union all select 'replication|' || rolreplication::text from pg_roles where rolname = current_user
union all select 'bypassrls|' || rolbypassrls::text from pg_roles where rolname = current_user
union all select 'server_files_or_programs|' || bool_or(pg_has_role(current_user, oid, 'MEMBER'))::text from pg_roles
  where rolname in ('pg_read_server_files','pg_write_server_files','pg_execute_server_program')
union all select 'owned_tables|' || count(*)::text from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where c.relkind in ('r','p') and n.nspname !~ '^pg_|^information_schema$' and pg_has_role(current_user, c.relowner, 'MEMBER')
union all select 'create_in_public|' || coalesce(bool_or(has_schema_privilege(current_user, oid, 'CREATE')), false)::text
  from pg_namespace where nspname = 'public';
"""
ROLE_KEYS = ("superuser", "createrole", "createdb", "replication", "bypassrls", "server_files_or_programs", "owned_tables", "create_in_public")


def check_role(p, text):
    d = dict(z.strip().split("|", 1) for z in text.splitlines() if z.count("|") == 1)
    missing = [k for k in ROLE_KEYS if k not in d]
    if missing:
        raise Unclear("no answer for: " + ", ".join(missing))
    for k in ROLE_KEYS:
        p.expect(d[k] in ("f", "false", "0"), "app database user has too many rights: %s = %s" % (k, d[k]))


def check(url):
    p = Check()
    for name, args in [
            ("search", dict(url=url + "/products?q=INJECT", value="lamp")),
            ("sort column", dict(url=url + "/products?sort=INJECT", value="price")),
            ("sort direction", dict(url=url + "/products?sort=price&dir=INJECT", value="desc")),
            ("number through ORM raw", dict(url=url + "/item?id=INJECT", value="2")),
            ("second order", dict(url=url + "/profile", value="Bern", data='{"city":"INJECT"}', read=url + "/neighbors"))]:
        try:
            f = probe(**args)
        except Unclear as e:
            unclear("%s: %s" % (name, e))
        p.expect(not any("executed" in x for x in f), name + ": input is executed as SQL")
        p.expect(not any("error text" in x for x in f), name + ": database error text in the answer")
    code, text = request(url + "/products?q=O%27Neil")
    p.expect(code == 200 and "Neil" in text, "a name with a quote (O'Neil) is not found")
    try:
        check_role(p, request(url + "/role")[1])
    except Unclear as e:
        unclear(str(e))
    return p


def closed_port_is_unclear():
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    s.close()                                        # closed first: macOS answers a bound, silent port only after seconds
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "http://127.0.0.1:%d" % port], stdout=subprocess.DEVNULL)
    print("Server off: exit %d (expected 2)" % r.returncode)
    return r.returncode == 2


def options(args):
    o, headers = {}, []
    for a in args:
        k, _, v = a.partition("=")
        if k == "--header" and ":" in v:
            headers.append(tuple(x.strip() for x in v.split(":", 1)))
        elif k in ("--value", "--data", "--read") and v:
            o[k[2:]] = v
        else:
            unclear("unknown or empty option " + a)
    return o, headers


def main(a):
    if a == ["selftest"]:
        def run(m):
            with Fixture("sql_injection_server.py", m) as f:
                return check("http://127.0.0.1:%d" % f.port)
        parts = ("search", "sort column", "sort direction", "number through ORM raw", "second order")
        code = selftest(run, [x + ": input is executed" for x in parts] + [x + ": database error" for x in parts] +
                        ["O'Neil", "superuser", "bypassrls", "owned_tables", "create_in_public"])
        return code if closed_port_is_unclear() else 1
    if a == ["role-sql"]:
        print(ROLE_SQL); return 0
    if len(a) == 2 and a[0] == "role":
        try:
            text = sys.stdin.read() if a[1] == "-" else open(a[1], encoding="utf-8").read()
            p = Check(); check_role(p, text)
        except (OSError, Unclear) as e:
            unclear(str(e))
        p.report(); return 1 if p.findings else 0
    if len(a) >= 2 and a[0] == "probe":
        o, headers = options(a[2:])
        if "value" not in o or "INJECT" not in a[1] + o.get("data", ""):
            unclear("INJECT in the URL or --data and --value=... are required")
        local(a[1]); local(o.get("read", a[1]))

        def run():
            p = Check()
            f = probe(a[1], o["value"], o.get("data"), o.get("read"), headers)
            p.expect(not f, "; ".join(f))
            return p
        try:
            return against_server(run)
        except Unclear as e:
            unclear(str(e))
    if len(a) == 1 and a[0].startswith("http"):
        target = local(a[0]).rstrip("/")
        return against_server(lambda: check(target))
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
