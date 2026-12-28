#!/usr/bin/env python3
# Static RLS check for Supabase/Postgres/Prisma projects (local, only reads files). Usage: python3 rls-static.py PROJECT_DIR | selftest
# Gap (exit 1): (1) table in public without "enable row level security" (also "User", "public"."Invoice"), (2) policy with using ( true ) or with check ( true )
#   for anon, public or without "to" (then applies to all roles), (3) view without security_invoker, (4) auth.uid() without "(select ...)" (performance),
#   (5) service_role/secret key in client code or with a NEXT_PUBLIC_/VITE_/EXPO_PUBLIC_ prefix.
# Note (does not count as a gap): no FORCE (table owner bypasses RLS), UPDATE/ALL without "with check" (then using also applies to the new row),
#   using/with check ( true ) for authenticated, table in another schema without RLS, materialized view.
# unclear (exit 2): no table found in public. Then nothing was checked, which is not an ok.
#   Also unclear: RLS is only enabled inside a function or via execute format(...). Only the database shows whether that ever runs.
# begin … rollback does not count, do blocks count, function bodies do not count.
# Limit: regex, not an SQL parser (no set search_path: names without a schema count as public; "always true" only as true, 1=1, not false). Files
#   are replayed in name order, later drop and alter commands count; says nothing about whether policies are right for the business logic.
import sys, os, re, tempfile
I = re.I | re.S
AN = re.compile(r"enable\s+row\s+level\s+security", re.I); DYN = "\x01"   # marker: RLS is only enabled dynamically or inside a function
NAME = r'(?:"[^"]+"|[\w$]+)'; REL = rf'({NAME}(?:\s*\.\s*{NAME})?)'
def natural(s): return [int(x) if x.isdigit() else x for x in re.split(r"([0-9]+)", s)]  # V2 before V10
def files(root, exts):
    for d, sub, fs in os.walk(root):
        sub[:] = sorted((x for x in sub if x not in ("node_modules", ".git", ".next")), key=natural)
        for f in sorted(fs, key=natural):
            if f.endswith(exts) or (".env" in exts and f.startswith(".env")): yield os.path.join(d, f)
def clean(sql):
    """Remove the down part of migrations and comments (also nested), empty string literals so that SQL inside them does not count."""
    sql = re.sub(r"^--\s*(?:migrate:down|\+goose\s+down)\b.*?(?=^--\s*(?:migrate:up|\+goose\s+up)\b|\Z)", "", sql, flags=re.I | re.S | re.M)
    tok, comment = re.compile(r"""/\*|(?<![\w$])[eE]'(?:\\.|''|[^'\\])*'|'(?:[^']|'')*'|"[^"]*"|--[^\n]*|(?<![\w$])\$(?:[^\W\d]\w*)?\$""", re.S), re.compile(r"/\*|\*/"); out, pos = [], 0
    while m := tok.search(sql, pos):
        out.append(sql[pos:m.start()]); s, pos = m.group(0), m.end()
        if s == "/*":   # inside a comment only /* and */ count
            depth = 1
            while depth:
                k = comment.search(sql, pos)
                if not k: pos = len(sql); break
                depth += 1 if k.group(0) == "/*" else -1; pos = k.end()
            out.append(" ")
        elif s[0] == "$":   # $$ … $$: a do block runs at once, a function body only when called
            end = sql.find(s, pos); text = sql[pos:] if end < 0 else sql[pos:end]; pos = len(sql) if end < 0 else end + len(s)
            if re.search(r"(?:^|;)\s*do(?:\s+language\s+\w+)?\s*$", "".join(out), re.I):
                static = re.sub(r"\bexecute\s+'((?:[^']|'')*)'\s*;", lambda k: k[1].replace("''", "'") + ";", text, flags=re.I)
                if AN.search(re.sub(r"\bexecute\b[^;]*", "", static, flags=re.I)) is None and AN.search(static): out.append(DYN)
                out.append(" ''; " + re.sub(r"\b(?:into|begin|then|else|loop)\b", lambda k: " " if k[0].lower() == "into" else ";", clean(static), flags=re.I) + ";")
            else: out.append(" '' " + (DYN if AN.search(text) else ""))
        elif s[0] in "eE" and s[1:2] == "'": out.append("''")
        elif s[0] == "'": out.append(s if re.fullmatch(r"'(?:true|false|on|off|yes|no|0|1)'", s, re.I) else "''")
        else: out.append(s.replace(";", " ") if s[0] == '"' else " ")
    out.append(sql[pos:])
    out = [re.sub(r"(?:(?<=;)|^)\s*(?:begin|start\s+transaction)\b(?:\s+(?:work|transaction))?[^;]*;((?:(?!;\s*(?:commit|end)\b).)*?);\s*(?:rollback|abort)(?!\s+(?:(?:work|transaction)\s+)?(?:to|prepared)\b)[^;]*(?:;|$)", " ; ", "".join(out), flags=I)]
    # pg_dump --quote-all-identifiers (this is how the Supabase CLI works)
    return re.sub(r'"(security_invoker)"', r"\1", re.sub(r'"auth"\s*\.\s*"uid"', "auth.uid", "".join(out)))
def rel(s):
    """Schema and name like Postgres: lower case without quotes, unchanged with quotes."""
    p = [x[1:-1] if x[0] == '"' else x.lower() for x in re.findall(NAME, s)]; return tuple(p) if len(p) == 2 else ("public", p[0])
def show(t): return t[1] if t[0] == "public" else ".".join(t)
TRUE = re.compile(r"[\s(]*(?:true|1\s*=\s*1|not\s+false)(?:\s*::\s*bool(?:ean)?)?[\s)]*", re.I)  # the expression as a whole is always true
def parts(p):
    """Split the rest of a policy: head, using expression, with check expression (None = not given)."""
    x = re.split(r"\bwith\s+check\b", p, maxsplit=1, flags=re.I); y = re.split(r"\busing\b", x[0], maxsplit=1, flags=re.I)
    return y[0], (y[1] if len(y) > 1 else None), (x[1] if len(x) > 1 else None)
def to_roles(head):
    m = re.search(r"\bto\s+(.+)$", head, I); return re.findall(r"[\w$]+", m.group(1).lower()) if m else None
def scan(root):
    gaps, hints, tables, views, pol = set(), set(), {}, {}, {}
    down = re.compile(r"(?:^|[._-])(?:down|rollback|undo)\.sql$", re.I)   # do not replay down migrations
    sql = "\n;\n".join(clean(open(f, errors="ignore").read()) for f in files(root, (".sql",)) if not down.search(os.path.basename(f)))
    N2 = rf"{NAME}(?:\s*\.\s*{NAME})?"; LIST = rf"({N2}(?:\s*,\s*{N2})*)"; EX = r"(?:if\s+exists\s+)?"
    inv = r"security_invoker\s*(?:=\s*'?(?:true|on|1|yes)\b|(?=\s*[,)]))"
    new_t = lambda: {"rls": False, "force": False}; rels = lambda s: [rel(x) for x in re.findall(N2, s)]
    def create_table(m): tables.setdefault(rel(m[2]), {**new_t(), "foreign": bool(m[1])})
    def drop_schema(m):
        for s in [rel(x)[1] for x in re.findall(NAME, m[1])]:
            for d, i in ((tables, 0), (views, 0)):
                for k in [k for k in d if k[i] == s]: del d[k]
            for k in [k for k in pol if k[1][0] == s]: del pol[k]
    def drop_table(m):
        for t in rels(m[1]):
            tables.pop(t, None)
            for k in [k for k in pol if k[1] == t]: del pol[k]
    def relocate(old, new):
        for d in (tables, views):
            if old in d: d[new] = d.pop(old)
        for k in [k for k in pol if k[1] == old]: pol[k[0], new] = pol.pop(k)
    def move(m):
        t = rel(m[1]); n = rel(m[3])[1]
        if t not in tables and t not in views and m[2].lower().startswith("set") and not m[0].lower().startswith("alter view"): tables[t] = new_t()
        relocate(t, (n, t[1]) if m[2].lower().startswith("set") else (t[0], n))
    def rls(m):
        if rel(m[1]) in views:   # alter table also affects views
            if o := re.match(r"\s*(set|reset)\s*(\(.*)", m[2], I): view_option(rel(m[1]), o[1], o[2])
            return
        for x in re.finditer(r"\b(enable|disable|no\s+force|force)\s+row\s+level\s+security", m[2], I):   # one command can have several actions
            t = tables.setdefault(rel(m[1]), new_t()); act = x[1].lower()
            if act in ("enable", "disable"): t["rls"] = act == "enable"
            else: t["force"] = act == "force"
    def create_policy(m):
        head, us, ch = parts(m[3]); cmd = re.search(r"\bfor\s+(select|insert|update|delete|all)\b", head, I)
        pol[rel(m[1])[1], rel(m[2])] = {"cmd": cmd[1].lower() if cmd else "all", "restr": bool(re.search(r"\bas\s+restrictive\b", head, I)), "to": to_roles(head), "using": us, "check": ch}
    def alter_policy(m):
        k = (rel(m[1])[1], rel(m[2])); ren = re.match(rf"\s*rename\s+to\s+({NAME})", m[3], re.I)
        if ren:
            if k in pol: pol[rel(ren[1])[1], k[1]] = pol.pop(k)
            return
        q = pol.setdefault(k, {"cmd": "all", "restr": False, "to": None, "using": None, "check": None}); head, us, ch = parts(m[3])
        for key, v in (("to", to_roles(head)), ("using", us), ("check", ch)):
            if v is not None: q[key] = v
    def create_view(m): views[rel(m[2])] = "mat" if m[1] else bool(re.search(inv, m[3], I))
    def view_option(v, verb, opt):
        if "security_invoker" in opt.lower(): views[v] = verb.lower() == "set" and bool(re.search(inv, opt, I))
    def alter_view(m): view_option(rel(m[1]), m[2], m[3])
    def drop_view(m):
        for v in rels(m[1]): views.pop(v, None)
    ev = [(rf"create\s+(?:unlogged\s+|(foreign)\s+)?table\s+(?:if\s+not\s+exists\s+)?{REL}", create_table), (rf"drop\s+table\s+{EX}{LIST}", drop_table),
        (rf"select\b(?:(?!\b(?:insert|merge|into)\b)[^;])*\binto\s+(?!temp|pg_temp)(?:(unlogged)\s+)?(?:table\s+)?{REL}", lambda m: tables.setdefault(rel(m[2]), new_t())),
        (rf"alter\s+(?:table|view)\s+{EX}(?:only\s+)?{REL}\s+(rename\s+to|set\s+schema)\s+({NAME})", move),
        (rf"alter\s+table\s+{EX}(?:only\s+)?{REL}([^;]*)", rls), (rf"drop\s+schema\s+{EX}({NAME}(?:\s*,\s*{NAME})*)", drop_schema),
        (rf"create\s+policy\s+({NAME})\s+on\s+{REL}([^;]*)", create_policy), (rf"alter\s+policy\s+({NAME})\s+on\s+{REL}([^;]*)", alter_policy),
        (rf"drop\s+policy\s+{EX}({NAME})\s+on\s+{REL}", lambda m: pol.pop((rel(m[1])[1], rel(m[2])), None)),
        (rf"create\s+(?:or\s+replace\s+)?(?:recursive\s+)?(materialized\s+)?view\s+(?:if\s+not\s+exists\s+)?{REL}([^;]*)", create_view),
        (rf"alter\s+view\s+{EX}{REL}\s+(set|reset)\s*(\([^;]*)", alter_view), (rf"drop\s+(?:materialized\s+)?view\s+{EX}{LIST}", drop_view)]
    # replay in SQL order so that later migrations (drop, alter) count
    for _, f, m in sorted(((m.start(), f, m) for rx, f in ev for m in re.finditer(r"\b" + rx, sql, I)), key=lambda x: x[0]): f(m)
    dyn, dyn_tables = DYN in sql, []
    if re.search(r"\bset\s+(?:session\s+|local\s+)?search_path\b", sql, re.I): hints.add("set search_path found: tables without a schema name are counted as public here, which may be wrong")
    for t, s in tables.items():
        if s.get("foreign"):
            (gaps if t[0] == "public" else hints).add(f"foreign table {show(t)}: RLS does not exist for it, control access via grant/revoke or another schema"); continue
        if not s["rls"]:
            if t[0] == "public" and dyn: dyn_tables.append(t); hints.add(f"table {show(t)}: RLS is only enabled inside a function or dynamically, look in the database (pg_class.relrowsecurity)")
            elif t[0] == "public": gaps.add(f"table {show(t)}: RLS not enabled")
            else: hints.add(f"table {show(t)}: RLS not enabled (only needed if the schema is reachable)")
        elif not s["force"]: hints.add(f"table {show(t)}: without FORCE ROW LEVEL SECURITY the table owner bypasses RLS")
    for (name, tab), q in pol.items():
        P = f"policy {name} on {show(tab)}"; is_open = q["to"] is None or {"anon", "public"} & set(q["to"]); who = ", ".join(q["to"]) if q["to"] else "all roles (no to)"
        if q["using"] and TRUE.fullmatch(q["using"]) and not q["restr"]:
            if is_open: gaps.add(f"{P}: using (true) for {who}: open even without login")
            else: hints.add(f"{P}: using (true) for {who}, so no separation by tenant")
        if q["check"] and TRUE.fullmatch(q["check"]) and not q["restr"] and q["cmd"] in ("insert", "update", "all"):
            if is_open: gaps.add(f"{P}: with check (true) for {who}: anyone may write rows for any tenant")
            else: hints.add(f"{P}: with check (true) for {who}: rows can be assigned to a foreign tenant")
        if q["cmd"] in ("update", "all") and q["check"] is None: hints.add(f"{P}: without with check, using also applies to the new row")
        if re.search(r"auth\s*\.\s*uid\s*\(\s*\)", re.sub(r"\(\s*select\s+auth\s*\.\s*uid\s*\(\s*\)[^()]*\)", "", f"{q['using']} {q['check']}", flags=re.I), re.I):
            gaps.add(f"{P}: auth.uid() without (select ...), is evaluated per row instead of per statement")
    for v, ok in views.items():
        if ok == "mat": hints.add(f"materialized view {show(v)}: RLS does not apply there, control access via grant/revoke")
        elif not ok: gaps.add(f"view {show(v)}: without security_invoker=true it bypasses RLS")
    for f in files(root, (".ts", ".tsx", ".js", ".jsx", ".mjs", ".py", ".env", ".example", ".yml")):
        txt = open(f, errors="ignore").read(); p = os.path.relpath(f, root)
        if re.search(r"(NEXT_PUBLIC|VITE|EXPO_PUBLIC|REACT_APP)_\w*(SERVICE_ROLE|SECRET)\w*", txt): gaps.add(f"{p}: service_role/secret key with a public prefix (ends up in the browser bundle)")
        elif re.search(r"service_role|SERVICE_ROLE", txt) and re.search(r"""^\s*['"]use client['"]""", txt, re.M): gaps.add(f"{p}: service_role in client component")
    n = sum(t[0] == "public" for t in tables)
    return ("gap" if gaps else "unclear" if dyn_tables or not n else "ok"), sorted(gaps), sorted(hints), n
def check(root):
    if not os.path.isdir(root): print(f"Directory missing: {root}\nRESULT: unclear"); return "unclear", [], []
    res, gaps, hints, n = scan(root); print(f"Tables in public: {n}")
    for g in gaps: print("GAP     |", g)
    for h in hints: print("Note    |", h)
    print(f"RESULT: {res}" + (f" ({len(gaps)} findings)" if gaps else " (no table found, nothing checked)" if res == "unclear" and not n else " (RLS only enabled dynamically)" if res == "unclear" else "")); return res, gaps, hints
def selftest():
    fx = os.path.dirname(os.path.abspath(__file__)) + "/fixtures/"; bad = []
    for d, want, n in (("rls_bad", "gap", 5), ("rls_good", "ok", 0), ("rls_prisma_bad", "gap", 4), ("rls_prisma_good", "ok", 0)):
        print("---", d); res, gaps, _ = check(fx + d)
        if (res, len(gaps)) != (want, n): bad.append(f"{d}: {res}/{len(gaps)} instead of {want}/{n}")
    T = "create table t (id int); alter table t enable row level security; "
    cases = [("no SQL", "", "unclear", ""), ('"User" without RLS', 'CREATE TABLE "User" (id int);', "gap", ""), ("spaces/line break", "CREATE   TABLE\n  public.a (id int);", "gap", ""),
        ("different case", 'create table "User" (id int); alter table "user" enable row level security;', "gap", ""), ("only commented out", "create table a (id int); -- alter table a enable row level security;", "gap", ""),
        ("disabled again", T + "alter table t disable row level security;", "gap", ""), ("to public", T + "create policy p on t for all to public using (true);", "gap", ""), ("without to", T + "create policy p on t using (true);", "gap", ""),
        ("without with check", T + "create policy p on t for update to authenticated using (owner = 1);", "ok", "with check"), ("without FORCE", T, "ok", "FORCE"), ("View invoker=false", T + "create view v with (security_invoker = false) as select 1;", "gap", ""),
        ("insert to anon check true", T + "create policy p on t for insert to anon with check (true);", "gap", ""), ("check true without to", T + "create policy p on t for update using (owner = 1) with check ((true));", "gap", ""),
        ("check true authenticated", T + "create policy p on t for insert to authenticated with check (true);", "ok", "with check (true)"), ("using 1=1", T + "create policy p on t using (1 = 1);", "gap", ""),
        ("true and condition", T + "create policy p on t for select using (true and owner = 1);", "ok", ""), ("alter policy opens", T + "create policy p on t for select using (owner = 1); alter policy p on t using (true);", "gap", ""),
        ("alter policy closes", T + "create policy p on t for select using (true); alter policy p on t to authenticated using (owner = 1);", "ok", ""), ("policy dropped", T + "create policy P on t using (true); drop policy if exists p on public.t;", "ok", ""),
        ("policy dropped and recreated", T + "create policy p on t using (true); drop policy p on t; create policy p on t using (true);", "gap", ""), ("view dropped", T + "create view v as select 1; create view w as select 1; drop view if exists v, w cascade;", "ok", ""),
        ("Supabase dump auth.uid", T + 'create policy "p" on "public"."t" to "authenticated" using ((("auth"."uid"())::text = \'x\'));', "gap", ""),
        ("Supabase dump auth.uid with select", T + 'create policy "p" on "public"."t" to "authenticated" using ((( SELECT "auth"."uid"() AS "uid") = owner));', "ok", ""),
        ("Supabase dump View", T + """create or replace view "public"."v" WITH ("security_invoker"='true') AS select 1;""", "ok", ""), ("Supabase dump View false", T + """create view "public"."v" WITH ("security_invoker"='false') AS select 1;""", "gap", ""),
        ("several actions, off", T + "alter table t add column x int, disable row level security;", "gap", ""), ("several actions, on", "create table t (id int); alter table t add column x int, enable row level security;", "ok", ""),
        ("View reset", T + "create view v with (security_invoker) as select 1; alter view v reset (security_invoker);", "gap", ""), ("SQL in comment text", "create table t (id int); comment on table t is 'alter table t enable row level security';", "gap", ""),
        ("create table in text", T + "comment on table t is 'like create table old (id int)';", "ok", ""), ("nested comment", "create table t (id int); /* a /* b */ alter table t enable row level security; */", "gap", ""),
        ("apostrophe in comment", "/* it's */ " + T + "/* don't */", "ok", ""), ("foreign table", T + "create foreign table f (id int) server s;", "gap", ""), ("schema dropped", "create table a (id int); drop schema public cascade; create schema public; " + T, "ok", ""),
        ("dbmate down", "-- migrate:up\ncreate table a (id int);\n-- migrate:down\ndrop table a;", "gap", ""),
        ("function enables, uncertain", "create table a (id int); create function f() returns void language plpgsql as $$ begin alter table a enable row level security; end $$;", "unclear", "pg_class"),
        ("function only disables", T + "create function f() returns void as $x$ begin alter table t disable row level security; end $x$ language plpgsql;", "ok", ""), ("table only in function", T + "create function f() returns void as $$ create table old (id int); $$ language sql;", "ok", ""),
        ("do block enables", "create table a (id int); do $$ begin alter table a enable row level security; end $$;", "ok", ""), ("do block creates open policy", T + "do $$ begin create policy p on t using (true); exception when duplicate_object then null; end $$;", "gap", ""),
        ("do block, static execute", "create table a (id int); do $$ begin execute 'alter table a enable row level security'; end $$;", "ok", ""), ("do block, execute format", "create table a (id int); do $$ declare r record; begin for r in select 1 loop execute format('alter table %I enable row level security', r.n); end loop; end $$;", "unclear", "pg_class"),
        ("do block, variable", T + "do $$ declare n int; begin select count(*) into n from t; end $$;", "ok", ""), ("dynamic and open policy", "create table a (id int); create policy p on a using (true); create function f() returns void as $$ alter table a enable row level security $$ language sql;", "gap", ""),
        ("E string with apostrophe", "create table a (id int); comment on table a is E'it\\'s; alter table a enable row level security; --';", "gap", ""), ("E string, SQL continues", T + "select E'it\\'s'; create table b (id int); select 'x';", "gap", ""),
        ("begin rollback", "create table a (id int); begin; alter table a enable row level security; rollback;", "gap", ""), ("begin commit", "begin; create table a (id int); alter table a enable row level security; commit;", "ok", ""), ("table only in rollback", T + "begin; create table b (id int); rollback;", "ok", ""),
        ("commit, then rollback", "create table a (id int); begin; alter table a enable row level security; commit; begin; select 1; rollback;", "ok", ""), ("rollback to savepoint", "begin; create table a (id int); savepoint s; rollback to savepoint s; commit;", "gap", ""),
        ("select into", T + "select * into snapshot from t;", "gap", ""), ("select into temp", T + "select * into temp snapshot from t;", "ok", ""), ("with and insert into", T + "with a as (select 1) insert into others select * from a;", "ok", ""),
        ("moved to public", T + "create table internal.a (id int); alter table internal.a set schema public;", "gap", ""), ("moved out of public", T + "create table a (id int); alter table a set schema internal;", "ok", "internal.a"),
        ("renamed, then protected", "create table a (id int); alter table a rename to b; alter table b enable row level security;", "ok", ""), ("renamed with open policy", T + "create policy p on t using (true); alter table t rename to u;", "gap", ""),
        ("alter table on view", T + "create view v as select 1; alter table v set (security_invoker = true);", "ok", ""), ("search_path", T + "set search_path to app; ", "ok", "search_path"),
        ("tables dropped", T + "create table a (id int); create table b (id int); drop table a, b;", "ok", "")]
    print("--- single cases")
    for name, sql, want, hint in cases:
        with tempfile.TemporaryDirectory() as d:
            if sql: open(d + "/m.sql", "w").write(sql)
            res, _, hints, _ = scan(d); ok = res == want and (not hint or any(hint in h for h in hints)); print(f"{'ok    ' if ok else 'FAILED'} | {name} -> {res}")
            if not ok: bad.append(name)
    for name, contents, want in (("V2 before V10", {"V2__a.sql": T, "V10__b.sql": "alter table t disable row level security;"}, "gap"), ("rollback file", {"1_a.sql": "create table a (id int);", "1_a_rollback.sql": "drop table a;"}, "gap")):
        with tempfile.TemporaryDirectory() as d:
            for f, sql in contents.items(): open(f"{d}/{f}", "w").write(sql)
            res = scan(d)[0]; print(f"{'ok    ' if res == want else 'FAILED'} | {name} -> {res}")
            if res != want: bad.append(name)
    print("SELFTEST:", "FAILED " + "; ".join(bad) if bad else "ok (bad detected, good clean, single cases match)"); return not bad
if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit("Usage: python3 rls-static.py PROJECT_DIR | selftest")
    if sys.argv[1] == "selftest": sys.exit(0 if selftest() else 1)
    sys.exit({"ok": 0, "gap": 1, "unclear": 2}[check(sys.argv[1])[0]])
