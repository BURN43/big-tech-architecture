#!/usr/bin/env python3
"""Tenant lifecycle: signup in steps, plan features and limits, customer exceptions, billing outage, downgrade and way back.
  saas-entitlements.py selftest
  saas-entitlements.py http://127.0.0.1:PORT     (test system with the contract at the top of tests/fixtures/entitlements_server.py)
Server not reachable or other response form: result 'unclear', exit 2. Exit 0 ok, 1 gap.
The run creates tenants, moves the test clock and publishes catalogue versions: use a throwaway test system only.
A changed plan may take up to MAX_DELAY seconds to arrive."""
import http.client, json, subprocess, sys, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from sec_helpers import Check, Fixture, against_server, local_only

MAX_DELAY = 1.0


def check(url):
    p = Check(); u = urlsplit(url); run_id = uuid.uuid4().hex[:8]

    def call(method, path, data=None, token=None, **headers):
        v = http.client.HTTPConnection(u.hostname, u.port, timeout=8)
        try:
            v.request(method, (u.path.rstrip("/") + path), None if data is None else json.dumps(data),
                      {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {}),
                       **{k.replace("_", "-"): w for k, w in headers.items()}})
            r = v.getresponse(); t = r.read()
            try:
                d = json.loads(t) if t else {}
            except ValueError:                   # e.g. an HTML error page
                d = {}
            return r.status, d if isinstance(d, dict) else {}
        finally:
            v.close()

    def hook(path, **data):
        st, _ = call("POST", "/test/" + path, data)
        if st != 200: raise OSError("test hook %s returns %s" % (path, st))

    def together(jobs):
        """Starts all jobs at the same moment."""
        gate = threading.Barrier(len(jobs))
        def one(job):
            gate.wait(); return job()
        with ThreadPoolExecutor(len(jobs)) as ex:
            return list(ex.map(one, jobs))

    def soon(condition):
        end = time.monotonic() + MAX_DELAY
        while not condition():
            if time.monotonic() > end: return False
            time.sleep(0.05)
        return True
    refused = lambda st: 400 <= st < 500
    slug = lambda n: "%s-%s" % (n, run_id)
    mail = lambda n: "%s.%s@test.invalid" % (n, run_id)
    body = lambda n, plan="free", region="eu", **k: {"name": n, "slug": slug(n), "owner": mail("owner-" + n), "region": region, "plan": plan, **k}
    signup = lambda f, key=None: call("POST", "/signup", f, Idempotency_Key=key or uuid.uuid4().hex)
    records = lambda s: call("GET", "/test/tenants?slug=" + s)[1]["items"]
    feature = lambda t, path="/reports", **h: call("GET", path, None, t, **h)[0]
    projects = lambda t: call("GET", "/projects", None, t)[1].get("items", [])
    add = lambda t, text="x", **h: call("POST", "/projects", {"text": text}, t, **h)[0]

    def full(t):
        """True if a new project is refused; an accepted one is removed again, so this can be asked repeatedly."""
        st, d = call("POST", "/projects", {"text": "probe"}, t)
        if st == 201: call("DELETE", "/projects/" + d["id"], None, t)
        return refused(st)
    members = lambda t: call("GET", "/members", None, t)[1].get("items", [])
    invite = lambda t, n: call("POST", "/invitations", {"email": mail(n)}, t)
    accept = lambda k, n: call("POST", "/invitations/accept", {"token": k, "email": mail(n)})
    change = lambda t, to: call("POST", "/plan-change", {"to": to}, t)[0]

    def tenant(n, plan="free"):
        st, d = signup(body(n, plan))
        if st != 201 or not d.get("token"): raise OSError("signup of a test tenant returns %s instead of 201" % st)
        return d["token"], d["id"]

    hook("billing", up=True)
    plans = call("GET", "/plans")[1]
    free, pro = plans["free"]["limits"], plans["pro"]["limits"]
    if "reports" not in plans["pro"]["features"] or "reports" in plans["free"]["features"] or not (1 < free["projects"] < pro["projects"] <= 20 and 1 < free["seats"] < pro["seats"] - 1 <= 20):
        raise ValueError("the test needs plans like the fixture: small limits, 'reports' only in pro, pro at least 2 seats above free")

    # --- signup ---
    key, f = uuid.uuid4().hex, body("first")
    st, d = signup(f, key)
    if st != 201 or not d.get("token"): raise OSError("signup returns %s instead of 201" % st)
    p.expect(d["state"] == "active" and [m["role"] for m in members(d["token"])] == ["owner"], "control check: new tenant is not active with exactly one owner")
    p.expect(d["region"] == "eu" and d["shard"].startswith("eu"), "tenant lands on a shard outside its region")
    st, again = signup(f, key)
    p.expect(st in (200, 201) and again.get("id") == d["id"] and len(records(f["slug"])) == 1, "retry with the same key does not return the same tenant")
    p.expect(refused(signup(body("other"), key)[0]) and not records(slug("other")), "same key with other data is reported as success")
    st, _ = signup({**body("first2"), "slug": f["slug"].upper()})
    p.expect(refused(st) and len(records(f["slug"])) == 1, "name taken twice with different capitalization")
    p.expect(refused(signup({**body("res"), "slug": "admin"})[0]), "reserved name accepted")
    p.expect(refused(signup(body("mars", region="mars"))[0]) and not records(slug("mars")), "unknown region is silently replaced")
    out = together([lambda i=i: signup({**body("race"), "owner": mail("racer%d" % i)})[0] for i in range(6)])
    p.expect(1 in (out.count(201), out.count(200)) and len(records(slug("race"))) == 1, "same name taken several times at once")
    for step in ("data", "owner"):
        key, f = uuid.uuid4().hex, body("fail-" + step)
        hook("fail-step", slug=f["slug"], step=step)
        st, d = signup(f, key); r = records(f["slug"])
        p.expect(st >= 500 or d.get("state") in ("failed", "pending"), "failed step '%s' is reported as success" % step)
        p.expect(all(x["state"] != "active" for x in r), "half tenant: state active although step '%s' failed" % step)
        p.expect(not d.get("token") or add(d["token"]) != 201, "unfinished tenant accepts work (step '%s')" % step)
        st, d = signup(f, key); r2 = records(f["slug"])
        p.expect(st in (200, 201) and d.get("state") == "active" and bool(d.get("token")), "retry after failed step '%s' does not finish the tenant" % step)
        p.expect(len(r2) == 1 and (not r or r2[0]["id"] == r[0]["id"]) and r2[0]["stores"] == 1 and r2[0]["owners"] == 1,
                 "retry after failed step '%s' leaves duplicates" % step)

    # --- features and limits ---
    a, a_id = tenant("free-a"); b, _ = tenant("free-b"); c, _ = tenant("pro-c", "pro")
    p.expect(feature(c) == 200 and feature(c, "/reports.csv") == 200, "control check: paid feature missing in the paid plan")
    p.expect(refused(feature(a)), "control check: paid feature open in the free plan")
    p.expect(refused(feature(a, "/reports.csv")), "second route to the paid feature is not checked")
    p.expect(refused(feature(a, X_Plan="pro")), "plan is taken from the request")
    together([lambda: add(a)] * (free["projects"] + 6))
    p.expect(len(projects(a)) <= free["projects"], "project limit exceeded by simultaneous requests")
    p.expect(len(projects(a)) >= free["projects"], "control check: project limit cannot be used up")
    mine = projects(a)[:1]
    p.expect(bool(mine) and refused(call("DELETE", "/projects/" + mine[0]["id"], None, b)[0]) and mine[0] in projects(a), "another tenant can delete a project")
    names = ["s%d" % i for i in range(free["seats"] + 4)]
    keys = [(d["token"], n) for n, (st, d) in zip(names, together([lambda n=n: invite(b, n) for n in names])) if st == 201]
    if len(keys) > 1: together([lambda k=k, n=n: accept(k, n) for k, n in keys])
    p.expect(len(members(b)) <= free["seats"], "seat limit exceeded by simultaneous invitations")
    p.expect(len(members(b)) >= free["seats"], "control check: seats cannot be used up")

    st, d = invite(c, "guest")
    p.expect(refused(accept(d["token"], "stranger")[0]), "invitation works for another address")
    st, g = accept(d["token"], "guest"); guest = g.get("token")
    p.expect(st == 201 and feature(guest) == 200, "control check: invited member cannot use the plan of the tenant")
    p.expect([m["email"] for m in members(c) if m["role"] == "owner"] == [mail("owner-pro-c")], "control check: invitation makes an owner")
    p.expect(refused(accept(d["token"], "guest")[0]), "invitation works twice")
    st, late = invite(c, "late")
    hook("advance", days=8)
    p.expect(refused(accept(late["token"], "late")[0]), "expired invitation still works")
    st, d = invite(c, "Owner-Pro-C")             # the owner invites the own address in other capitals; refusing this at once is fine too
    if d.get("token"): accept(d["token"], "owner-pro-c")
    p.expect([m["email"] for m in members(c) if m["role"] == "owner"] == [mail("owner-pro-c")], "invitation changes the role of an existing member, the last owner is lost")

    # --- exception for one customer ---
    x, x_id = tenant("deal"); y, _ = tenant("nodeal")
    hook("override", tenant=x_id, limits={"projects": free["projects"] + 1}, days=10)
    p.expect(soon(lambda: sum(add(x) == 201 for _ in range(free["projects"] + 2)) and len(projects(x)) == free["projects"] + 1), "control check: customer exception has no effect")
    for _ in range(free["projects"] + 2): add(y)
    p.expect(len(projects(y)) == free["projects"], "exception for one customer changes others")
    hook("advance", days=11)
    for i in projects(x)[:1]: call("DELETE", "/projects/" + i["id"], None, x)
    p.expect(soon(lambda: full(x)), "customer exception does not end")

    # --- upgrade arrives, catalogue versions ---
    feature(b)                                   # fills a possible cache
    p.expect(change(b, "pro") == 200 and soon(lambda: feature(b) == 200), "upgrade does not arrive within %.0f s" % MAX_DELAY)
    old = plans["pro"]
    try:
        hook("catalogue", plan="pro", features=[], limits={**pro, "projects": pro["projects"] - 1})
        time.sleep(0.05)
        n, _ = tenant("pro-new", "pro")
        p.expect(refused(feature(n)), "control check: new customer does not get the new catalogue version")
        p.expect(feature(c) == 200, "new catalogue version changes existing customers")
        hook("advance", days=31)
        p.expect(feature(c) == 200, "renewal moves old customers to the new catalogue version")
    finally:
        hook("catalogue", plan="pro", features=old["features"], limits=old["limits"])

    # --- billing unreachable ---
    q, _ = tenant("outage", "pro"); add(q, "keep"); z, _ = tenant("outage-free")
    try:
        hook("billing", up=False)
        p.expect(feature(q) == 200 and add(q) == 201, "billing outage blocks a paying customer")
        p.expect(refused(feature(z)), "billing outage unlocks paid features")
        hook("advance", days=31)                 # 1 day after the paid period, inside the 7 days of grace
        p.expect(feature(q) == 200, "no grace period during a billing outage")
        hook("advance", days=29)
        p.expect(soon(lambda: refused(feature(q))), "last known plan has no end during a billing outage")
        p.expect("keep" in [i["text"] for i in projects(q)], "customer data not readable during a billing outage")
    finally:
        hook("billing", up=True)
    p.expect(soon(lambda: feature(q) == 200), "control check: plan does not come back after the billing outage")

    # --- downgrade and back ---
    t, _ = tenant("down", "pro")
    texts = ["project %d" % i for i in range(pro["projects"])]
    for x in texts: add(t, x)
    call("PUT", "/reports", {"text": "my report"}, t)
    team = ["m%d" % i for i in range(free["seats"])]          # with the owner one above the free limit
    tokens = [accept(invite(t, n)[1]["token"], n)[1].get("token") for n in team]
    everyone = sorted(m["email"] for m in members(t))
    p.expect(len(projects(t)) == pro["projects"] and len(everyone) == free["seats"] + 1, "control check: test data for the downgrade missing")
    st, d = call("GET", "/plan-change?to=free", None, t); over = d.get("over") or {}
    p.expect(over.get("projects") == {"used": pro["projects"], "limit": free["projects"]} and over.get("seats") == {"used": len(everyone), "limit": free["seats"]}
             and "reports" in (d.get("lost_features") or []), "preview does not show what is above the new limit")
    p.expect((d.get("effective_at") or 0) > (d.get("now") or 0), "control check: preview without a later date")
    p.expect(call("GET", "/tenant", None, t)[1].get("pending") is None and feature(t) == 200, "preview already changes the plan")
    p.expect(refused(change(tokens[0], "free")), "member without the owner role changes the plan")
    call("POST", "/plan-change", {"to": "pro"}, t)            # clean start, whatever the member did
    p.expect(change(t, "free") == 200, "control check: owner cannot downgrade")
    time.sleep(0.05)
    p.expect(feature(t) == 200, "downgrade takes effect before the period end")
    change(t, "pro"); hook("advance", days=31)
    p.expect(call("GET", "/tenant", None, t)[1].get("plan") == "pro" and feature(t) == 200, "cancelled downgrade still happens")
    change(t, "free"); hook("advance", days=25)
    waiting = invite(t, "waiting")[1].get("token")             # 7 days: still valid shortly after the period end
    hook("advance", days=6)
    p.expect(soon(lambda: refused(feature(t))), "downgrade has no effect after the period end")
    p.expect(sorted(i["text"] for i in projects(t)) == texts, "customer data above the limit is gone or not readable")
    p.expect(sorted(m["email"] for m in members(t)) == everyone, "members above the limit are removed or the owner is locked out")
    p.expect(refused(add(t)), "new project accepted above the limit")
    p.expect(not waiting or refused(accept(waiting, "waiting")[0]), "old invitation accepted above the seat limit")
    p.expect(refused(invite(t, "extra")[0]), "control check: new invitation accepted above the seat limit")
    now = projects(t)
    done = [call("DELETE", "/projects/" + i["id"], None, t)[0] in (200, 204) for i in now[free["projects"] - 1:]]
    p.expect(bool(done) and all(done) and add(t, "after") == 201, "customer cannot get back below the limit by deleting")
    p.expect(change(t, "pro") == 200 and soon(lambda: feature(t) == 200), "upgrade after a downgrade is not effective at once")
    p.expect(call("GET", "/reports", None, t)[1].get("text") == "my report", "data of the paid feature is lost after the way back")
    p.expect(add(t, "more") == 201, "control check: no new projects after the way back")
    p.expect(sorted(m["email"] for m in members(t)) == everyone, "upgrade removes members")
    if not waiting and not p.findings:           # nothing found, but one check could not run: unclear, not ok
        raise ValueError("no open invitation before the period end, seat check on accept not possible")
    return p


EXPECTED = {
    "no-idempotency": "the same tenant", "key-reuse": "same key with other data", "slug-race": "several times at once", "slug-case": "different capitalization",
    "reserved": "reserved name", "half-active": "half tenant", "retry-stuck": "does not finish the tenant", "orphan-store": "leaves duplicates",
    "unfinished-usable": "unfinished tenant accepts work", "region-default": "unknown region", "shard-any": "outside its region", "client-plan": "taken from the request",
    "second-route": "second route", "no-versions": "changes existing customers", "stale-cache": "upgrade does not arrive", "override-global": "changes others",
    "override-forever": "exception does not end", "limit-race": "project limit exceeded", "seat-race": "seat limit exceeded", "invite-reuse": "works twice",
    "invite-anyone": "another address", "invite-forever": "expired invitation", "permission": "without the owner role", "fail-closed": "blocks a paying customer",
    "fail-open": "unlocks paid features", "stale-forever": "has no end", "preview-empty": "preview does not show", "preview-applies": "preview already changes",
    "immediate": "before the period end", "never-applied": "no effect after the period end", "pending-stays": "cancelled downgrade", "delete-data": "customer data above the limit",
    "feature-data": "data of the paid feature", "drop-members": "members above the limit", "lockout": "by deleting", "equals": "new project accepted above",
    "accept-unchecked": "old invitation accepted", "upgrade-late": "not effective at once", "invite-demotes": "role of an existing member",
    "versions-at-renewal": "renewal moves old customers", "no-grace": "no grace period", "foreign-delete": "another tenant can delete", "upgrade-drops-members": "upgrade removes members"}


def selftest():
    """Every flaw runs alone and must be found by its own check; the good server must be clean."""
    start = time.monotonic()
    def run(mode):
        try:
            with Fixture("entitlements_server.py", mode) as f:
                return check("http://127.0.0.1:%d" % f.port)
        except Exception as e:                   # an aborted run is a failed selftest, not a finding
            return e
    flaws = subprocess.run([sys.executable, Fixture("entitlements_server.py", "").path, "flaws"], capture_output=True, text=True).stdout.split()
    with ThreadPoolExecutor(8) as ex:
        good, *bad = ex.map(run, ["good"] + ["bad:" + f for f in flaws])
    errors = [] if set(flaws) == set(EXPECTED) else ["flaw list and expectations differ"]
    if isinstance(good, Exception): errors.append("good aborted: %r" % good)
    else:
        good.report("good")
        errors += ["good has findings"] if good.findings else []
    for name, r in zip(flaws, bad):
        if isinstance(r, Exception): errors.append("%s aborted: %r" % (name, r)); continue
        hit = [f for f in r.findings if EXPECTED.get(name, "?") in f]
        print("bad:%-18s %s" % (name, "found: " + hit[0] if hit else "NOT FOUND, only: %s" % r.findings))
        if not hit: errors.append(name + " not found")
        elif not isinstance(good, Exception) and r.count != good.count: errors.append(name + ": other number of checks")
    print("Flaws: %d, time: %.1f s" % (len(flaws), time.monotonic() - start))
    for e in errors: print("  - " + e)
    print("SELFTEST: " + ("FAILED" if errors else "ok"))
    return 1 if errors else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]: sys.exit(selftest())
    if len(sys.argv) == 2:
        target = local_only(sys.argv[1]); sys.exit(against_server(lambda: check(target)))
    sys.exit(__doc__)
