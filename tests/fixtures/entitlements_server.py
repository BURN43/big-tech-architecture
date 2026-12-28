"""Tenant lifecycle fixture (127.0.0.1 only): entitlements_server.py good|bad|bad:FLAW[,FLAW] PORT. Everything is made up.
Reports 'READY port' and ends when stdin closes. 'bad' has all flaws, 'bad:NAME' only one, 'flaws' instead of a mode lists them.

CONTRACT (JSON; "refused" = any 4xx; the caller is the bearer token, which stands for one user in one tenant)
  POST /signup          header Idempotency-Key, {name, slug, owner, region, plan} -> 201 {id, slug, state, region, shard, plan, token}
                        A failed step -> 5xx or state "failed". The same key continues the same tenant. Same key, other data: refused.
                        Slug taken (any capitalization), reserved (www, api, admin) or unknown region: refused, no tenant left.
  GET  /tenant          {id, state, plan, plan_version, pending: null | {to, at}}
  GET  /plans           {plan: {version, features: [...], limits: {seats, projects}}}   catalogue for new customers
  GET|PUT /reports      paid feature "reports", {text}; GET /reports.csv is a second way to the same feature
  GET|POST /projects    {items: [{id, text}]} | {text} -> 201 {id};  DELETE /projects/ID (project of another tenant: refused)
  GET  /members         {items: [{email, role}]}
  POST /invitations     {email} -> 201 {token};  POST /invitations/accept {token, email} -> 201 {token} (no login; once, 7 days)
                        Never changes the role of somebody who is already a member (here: refused).
  GET  /plan-change?to=PLAN   preview, changes nothing: {effective_at, now, lost_features, over: {projects|seats: {used, limit}}}
  POST /plan-change     {to}, owner only. Upgrade: at once. Downgrade: at period end (30 days). Current plan: cancels the open change.
Above a limit: reading and deleting work, new items are refused, nobody and nothing is removed.
Billing unreachable: last known plan stays valid until paid period + 7 days, then the free plan. Never more than was bought.
TEST HOOKS (test system only, never in production)
  POST /test/fail-step  {slug, step: "data" | "owner"}      the next signup for this slug fails once at this step
  GET  /test/tenants?slug=S   {items: [{id, state, stores, owners}]}      all records for this name, finished or not
  POST /test/advance    {days}      POST /test/billing {up: true|false}
  POST /test/catalogue  {plan, features, limits}            publishes a new version
  POST /test/override   {tenant, limits, days}              exception for one customer"""
import json, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

FLAWS = {
    "no-idempotency": "the key is ignored", "key-reuse": "same key with other data returns the old tenant",
    "slug-race": "name: check, then insert", "slug-case": "name compared with capitalization", "reserved": "reserved names allowed",
    "half-active": "active before all steps are done", "retry-stuck": "the failure is stored as the final answer",
    "orphan-store": "a retry creates the data store again", "unfinished-usable": "unfinished tenant accepts work",
    "region-default": "unknown region becomes us", "shard-any": "shard outside the region",
    "client-plan": "plan from a request header", "second-route": "one route without the check", "no-versions": "new catalogue changes old customers",
    "stale-cache": "cache is not cleared on a change", "override-global": "exception applies to everyone", "override-forever": "exception never ends",
    "limit-race": "projects: count, then insert", "seat-race": "seats: count, then insert", "invite-reuse": "invitation works several times",
    "invite-anyone": "invitation works for other addresses", "invite-forever": "invitation never expires",
    "permission": "plan right treated as a user right", "fail-closed": "billing down blocks customers", "fail-open": "billing down unlocks everything",
    "stale-forever": "last known plan without an end", "preview-empty": "preview hides what is above the limit", "preview-applies": "preview already changes something",
    "immediate": "downgrade at once", "never-applied": "downgrade never happens", "pending-stays": "cancelled downgrade still happens",
    "delete-data": "projects above the limit are deleted", "feature-data": "data of the lost feature is deleted", "drop-members": "members above the limit are removed",
    "lockout": "above the limit nothing works", "equals": "limit compared with == instead of >=", "accept-unchecked": "accepting an old invitation ignores the limit",
    "upgrade-late": "upgrade only at period end", "invite-demotes": "an invitation overwrites the role of a member, even of the last owner",
    "versions-at-renewal": "old customers get the new catalogue version at renewal", "no-grace": "no grace period when billing is down",
    "foreign-delete": "a project of another tenant can be deleted", "upgrade-drops-members": "an upgrade removes the members"}
if sys.argv[1] == "flaws":
    sys.exit(print(*FLAWS))
MODE = sys.argv[1]
ON = set() if MODE == "good" else set(FLAWS) if MODE == "bad" else set(MODE.split(":", 1)[1].split(","))
if ON - set(FLAWS):
    sys.exit("unknown flaw: %s" % ON)
bad = ON.__contains__

DAY, PERIOD, GRACE = 86400, 30 * 86400, 7 * 86400
SHARDS = {"eu": ["eu-1", "eu-2"], "us": ["us-1"]}
CATALOGUE = {"free": [{"features": [], "limits": {"projects": 2, "seats": 2}}],
             "pro": [{"features": ["reports"], "limits": {"projects": 5, "seats": 4}}]}
RANK = {"free": 0, "pro": 1}
TENANTS, KEYS, TOKENS, INVITES, FAIL, CACHE = {}, {}, {}, {}, {}, {}
LOCK, clock, billing_up = threading.RLock(), [0], [True]


class Refuse(Exception):
    def __init__(self, status, error, **more):
        self.status, self.body = status, {"error": error, **more}


def slow_gap(flaw):
    """The race: gives the lock away between check and insert."""
    if bad(flaw):
        LOCK.release(); time.sleep(0.04); LOCK.acquire()


# ---- one place decides about plan, features and limits ----
def apply_plan(t, plan):
    t["plan"], t["version"], t["pending"] = plan, len(CATALOGUE[plan]), None
    limits = CATALOGUE[plan][-1]["limits"]
    if bad("delete-data"): t["projects"] = dict(list(t["projects"].items())[:limits["projects"]])
    if bad("drop-members"): t["members"] = dict(list(t["members"].items())[-limits["seats"]:])
    if bad("feature-data") and not CATALOGUE[plan][-1]["features"]: t["report"] = ""


def settle(t):
    """Applies a due change and renews the paid period while billing answers."""
    while clock[0] >= t["paid_until"]:
        if t["pending"]:
            if bad("never-applied"): t["pending"] = None
            else: apply_plan(t, t["pending"]["to"])
        elif not billing_up[0]:
            return
        elif bad("versions-at-renewal"): t["version"] = len(CATALOGUE[t["plan"]])
        t["paid_until"] += PERIOD


def entitlements(t, headers):
    settle(t)
    if bad("stale-cache") and t["id"] in CACHE: return CACHE[t["id"]]
    plan, version = t["plan"], t["version"]
    if bad("client-plan") and headers.get("X-Plan") in CATALOGUE: plan, version = headers["X-Plan"], 1
    if not billing_up[0]:
        if bad("fail-closed"): raise Refuse(503, "billing_unavailable")
        if bad("fail-open"): plan, version = "pro", 1
        elif clock[0] >= t["paid_until"] + (0 if bad("no-grace") else GRACE) and not bad("stale-forever"): plan, version = "free", len(CATALOGUE["free"])
    d = CATALOGUE[plan][-1 if bad("no-versions") else version - 1]
    limits = dict(d["limits"])
    o = t["override"]
    if o and (clock[0] < o["until"] or bad("override-forever")): limits.update(o["limits"])
    CACHE[t["id"]] = {"features": list(d["features"]), "limits": limits}
    return CACHE[t["id"]]


def need_feature(t, headers, feature):
    if feature not in entitlements(t, headers)["features"]: raise Refuse(403, "not_in_plan", feature=feature)


def need_room(t, headers, kind):
    used, limit = len(t["projects" if kind == "projects" else "members"]), entitlements(t, headers)["limits"][kind]
    if (used == limit) if bad("equals") else (used >= limit): raise Refuse(403, "limit_reached", kind=kind, used=used, limit=limit)


# ---- signup as steps with a state ----
def signup(f, key):
    if not key: raise Refuse(400, "idempotency_key_missing")
    slug = str(f["slug"]) if bad("slug-case") else str(f["slug"]).lower()
    t = None if bad("no-idempotency") else TENANTS.get(KEYS.get(key))
    if t and t["request"] != f and not bad("key-reuse"): raise Refuse(422, "key_used_with_other_data")
    if not t:
        if slug.lower() in ("www", "api", "admin") and not bad("reserved"): raise Refuse(422, "slug_reserved")
        if f["plan"] not in CATALOGUE: raise Refuse(422, "plan_unknown")
        region = f["region"]
        if region not in SHARDS:
            if not bad("region-default"): raise Refuse(422, "region_unknown")
            region = "us"
        taken = any(x["slug"] == slug for x in TENANTS.values())
        slow_gap("slug-race")
        if taken: raise Refuse(409, "slug_taken")
        load = lambda s: sum(x["shard"] == s for x in TENANTS.values())
        t = {"id": uuid.uuid4().hex, "slug": slug, "request": f, "state": "pending", "region": region,
             "shard": "us-1" if bad("shard-any") else min(SHARDS[region], key=load), "stores": 0, "members": {}, "projects": {}, "report": "",
             "plan": f["plan"], "version": len(CATALOGUE[f["plan"]]), "pending": None, "override": None, "paid_until": clock[0] + PERIOD}
        TENANTS[t["id"]] = t; KEYS[key] = t["id"]
    if t["state"] != "active" and not (t["state"] == "failed" and bad("retry-stuck")):
        if bad("half-active"): t["state"] = "active"
        try:
            for step in ("data", "owner"):
                if FAIL.get(slug.lower()) == step:
                    del FAIL[slug.lower()]; raise RuntimeError(step)
                if step == "data" and (not t["stores"] or bad("orphan-store")): t["stores"] += 1
                if step == "owner": t["members"].setdefault(f["owner"], "owner")
            t["state"] = "active"
        except RuntimeError:
            if not bad("half-active"): t["state"] = "failed"
    answer = {k: t[k] for k in ("id", "slug", "state", "region", "shard", "plan")}
    if t["state"] == "active" or bad("unfinished-usable"): answer["token"] = new_token(t, f["owner"])
    done = t["state"] == "active" and t["members"]
    return (201 if done else 500), answer


def new_token(t, email):
    k = uuid.uuid4().hex; TOKENS[k] = (t["id"], email); return k


def accept(f, headers):
    i = INVITES.get(f.get("token"))
    if not i or (i["used"] and not bad("invite-reuse")): raise Refuse(404, "invitation_unknown")
    if clock[0] >= i["until"] and not bad("invite-forever"): raise Refuse(410, "invitation_expired")
    if f["email"].lower() != i["email"].lower() and not bad("invite-anyone"): raise Refuse(403, "other_address")
    t = TENANTS[i["tenant"]]
    known = f["email"].lower() in (m.lower() for m in t["members"])
    if known and not i["used"] and not bad("invite-demotes"): raise Refuse(409, "already_member")     # i["used"] is only true here with invite-reuse
    if not bad("accept-unchecked"): need_room(t, headers, "seats")
    slow_gap("seat-race")
    i["used"] = True; t["members"][f["email"]] = "member"
    return 201, {"token": new_token(t, f["email"])}


def change(t, method, to, headers):
    if to not in CATALOGUE: raise Refuse(422, "plan_unknown")
    settle(t)
    if method == "GET":
        if bad("preview-applies"): t["pending"] = {"to": to, "at": t["paid_until"]}
        new, have = CATALOGUE[to][-1], entitlements(t, headers)
        used = {"projects": len(t["projects"]), "seats": len(t["members"])}
        return 200, {"now": clock[0], "effective_at": t["paid_until"] if RANK[to] < RANK[t["plan"]] else clock[0],
                     "lost_features": [x for x in have["features"] if x not in new["features"]],
                     "over": {} if bad("preview-empty") else {k: {"used": n, "limit": new["limits"][k]} for k, n in used.items() if n > new["limits"][k]}}
    if to == t["plan"]:
        if not bad("pending-stays"): t["pending"] = None
    elif (RANK[to] > RANK[t["plan"]] and not bad("upgrade-late")) or bad("immediate"):
        apply_plan(t, to)
        if bad("upgrade-drops-members") and RANK[to]: t["members"] = {e: r for e, r in t["members"].items() if r == "owner"}
    else:
        t["pending"] = {"to": to, "at": t["paid_until"]}
    if not bad("stale-cache"): CACHE.pop(t["id"], None)
    return 200, {"plan": t["plan"], "pending": t["pending"]}


def hook(path, f, q):
    if path == "/test/fail-step": FAIL[f["slug"].lower()] = f["step"]
    elif path == "/test/advance":
        clock[0] += f["days"] * DAY
        for t in TENANTS.values(): settle(t)
    elif path == "/test/billing": billing_up[0] = f["up"]
    elif path == "/test/catalogue":
        CATALOGUE[f["plan"]].append({"features": f["features"], "limits": f["limits"]})
    elif path == "/test/override":
        if bad("override-global"):
            for v in CATALOGUE.values(): v[-1]["limits"].update(f["limits"])
        TENANTS[f["tenant"]]["override"] = {"limits": f["limits"], "until": clock[0] + f["days"] * DAY}
    elif path == "/test/tenants":
        return 200, {"items": [{"id": t["id"], "state": t["state"], "stores": t["stores"], "owners": list(t["members"].values()).count("owner")}
                               for t in TENANTS.values() if t["slug"].lower() == q["slug"][0].lower()]}
    else: raise Refuse(404, "not_found")
    return 200, {}


def handle(method, path, q, f, headers):
    if path.startswith("/test/"): return hook(path, f, q)
    if path == "/plans": return 200, {n: {"version": len(v), **v[-1]} for n, v in CATALOGUE.items()}
    if (method, path) == ("POST", "/signup"): return signup(f, headers.get("Idempotency-Key"))
    if (method, path) == ("POST", "/invitations/accept"): return accept(f, headers)
    tid, email = TOKENS.get((headers.get("Authorization") or "").removeprefix("Bearer "), (None, None))
    t = TENANTS.get(tid)
    if not t or (email not in t["members"] and not bad("unfinished-usable")): raise Refuse(401, "not_signed_in")
    if t["state"] != "active" and not bad("unfinished-usable"): raise Refuse(403, "tenant_not_active")
    settle(t)
    owner = t["members"].get(email) == "owner"
    if path == "/tenant":
        return 200, {"id": t["id"], "state": t["state"], "plan": t["plan"], "plan_version": t["version"], "pending": t["pending"]}
    if path in ("/reports", "/reports.csv"):
        if not (path == "/reports.csv" and bad("second-route")): need_feature(t, headers, "reports")
        if method == "PUT": t["report"] = f["text"]
        return 200, {"text": t["report"]}
    if path == "/members": return 200, {"items": [{"email": e, "role": r} for e, r in t["members"].items()]}
    if (method, path) == ("POST", "/invitations"):
        if not owner: raise Refuse(403, "owner_only")
        need_room(t, headers, "seats")
        k = uuid.uuid4().hex; INVITES[k] = {"tenant": tid, "email": f["email"], "used": False, "until": clock[0] + 7 * DAY}
        return 201, {"token": k}
    if path == "/plan-change":
        if method == "POST" and not owner and not bad("permission"): raise Refuse(403, "owner_only")
        return change(t, method, f["to"] if method == "POST" else q["to"][0], headers)
    if path.startswith("/projects"):
        if bad("lockout") and len(t["projects"]) > entitlements(t, headers)["limits"]["projects"]: raise Refuse(403, "over_limit")
        if method == "GET": return 200, {"items": [{"id": i, "text": x} for i, x in t["projects"].items()]}
        if method == "POST":
            need_room(t, headers, "projects")
            slow_gap("limit-race")
            i = uuid.uuid4().hex; t["projects"][i] = f["text"]
            return 201, {"id": i}
        if method == "DELETE":
            for x in (TENANTS.values() if bad("foreign-delete") else [t]):
                if x["projects"].pop(path.rsplit("/", 1)[1], None) is not None: return 200, {}
    raise Refuse(404, "not_found")


class H(BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def run(self):
        u = urlsplit(self.path); raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            with LOCK:
                status, d = handle(self.command, u.path, parse_qs(u.query), json.loads(raw) if raw else {}, self.headers)
        except Refuse as e:
            status, d = e.status, e.body
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            status, d = 400, {"error": "bad_request", "detail": repr(e)}
        t = json.dumps(d).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(t))); self.end_headers(); self.wfile.write(t)
    do_GET = do_POST = do_PUT = do_DELETE = run


class Server(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64


if __name__ == "__main__":
    s = Server(("127.0.0.1", int(sys.argv[2])), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    print("READY", s.server_port, flush=True)
    sys.stdin.read()
