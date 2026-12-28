"""API key fixture (127.0.0.1 only): apikeys_server.py good|bad|FLAW PORT. bad = all flaws, FLAW = exactly one name from FLAWS.
Reports 'READY port' and ends when stdin closes. All people, tenants and keys are made up and created at run time.

CONTRACT (JSON everywhere, times are epoch seconds)
Test hooks, never ship them:
  POST /test/tenant                -> 201 {"tenant", "owner_id", "session"}         fresh tenant with one owner
  POST /test/user {tenant, role}   -> 201 {"id", "session"}                         role: owner, editor, member, viewer
  GET  /test/storage               -> 200 what the database holds about keys        404 = not offered, the test says unclear
Management, signed in as a person with the header X-Session (never with an API key):
  POST   /keys {name, scopes, mode, owner, expires_in?, allowed_ips?, rate_per_minute?} -> 201 {"id", "key", ...}   key: only here and on rotate
         mode: live | test. owner: user (dies with the person) | service (belongs to the tenant, only for the role owner)
         no scope or an unknown one = 400, more than the person has = 403
  GET    /keys                     -> 200 {"keys": [{id, name, start, scopes, mode, owner, last_used_at, expires_at, revoked_at, needs_rotation}]}
  GET    /keys/ID                  -> 200 one of these, 404 for another tenant
         start: prefix and 3 random characters, never more of the key
  PATCH  /keys/ID {scopes}         -> 200, 400 and 403 as on creation
  POST   /keys/ID/rotate {overlap_seconds} -> 201 {"id", "key", ...}                old key stays valid for that long, 400 above 7 days
         the new key has the same scopes, address list and end date. Whoever rotates receives a working key, so: a service key only by the
         role owner, a personal key only by its person and only while the role still covers its scopes. Otherwise 403, also for the role owner
  DELETE /keys/ID                  -> 204                                           revoke
         PATCH and DELETE: own personal keys, the role owner every key of the tenant
  GET    /audit                    -> 200 {"entries": [{action, key_id, actor, at}]} action: key.created, key.rotated, key.revoked
  PATCH  /users/ID {role}, DELETE /users/ID, DELETE /tenant                         only for the role owner
Customer API, header 'Authorization: Bearer KEY':
  GET  /v1/invoices                -> 200 {"items": [names]}   scope invoices:read
  POST /v1/invoices {name}         -> 201                      scope invoices:write
  401 = no, unknown, expired or revoked key; 403 = valid key without the right or from a wrong address; 429 with Retry-After
Leak report, body as in GitHub's partner program [{"token", "type", "url", "source"}]:
  POST /secret-scanning/alerts     -> 200, 401 without a valid signature
  GitHub signs with ECDSA. Python's standard library cannot do that, so the fixture takes X-Test-Signature = HMAC-SHA256(b"local-test-only", raw body).
Key form: kbfix_<mode>_ + 30 random base62 characters + 6 base62 characters CRC32 over everything before."""
import hashlib, hmac, ipaddress, json, secrets, string, sys, threading, time, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

FLAWS = """short-key counter-key no-prefix no-checksum plaintext-storage shown-again viewer-creates escalation-create escalation-update
escalation-rotate empty-scopes key-mints-key scopes-ignored tenant-from-request foreign-manage test-reads-live ip-ignored ip-from-header
expiry-ignored rotate-no-overlap rotate-never-ends rotate-widens rotate-revives revoke-cached no-last-used no-rate-limit rate-shared no-audit
audit-leaks-key leak-unsigned leak-ignored user-leaves demotion-ignored tenant-deleted service-unflagged key-in-url wrong-key-200
rotate-after-demotion rotate-others-key rotate-long-overlap rotate-drops-ip rotate-drops-expiry empty-scopes-update foreign-update foreign-list
key-changes-keys shown-in-part""".split()
ROLES = {"owner": {"invoices:read", "invoices:write"}, "editor": {"invoices:read", "invoices:write"}, "member": {"invoices:read"}, "viewer": set()}
SCOPES, B62 = {"invoices:read", "invoices:write"}, string.digits + string.ascii_letters
PUBLIC = ("id", "name", "start", "scopes", "mode", "owner", "expires_at", "revoked_at", "needs_rotation")
TENANTS, USERS, KEYS, INVOICES, AUDIT, CACHE, RATE, SHOWN = {}, {}, {}, {}, [], {}, {}, {}
LOCK, MODE = threading.RLock(), sys.argv[1]
if MODE not in ("good", "bad") and MODE not in FLAWS:
    sys.exit("unknown mode " + MODE)


def flaw(name):
    assert name in FLAWS, name
    return MODE in ("bad", name)


def digest(key):                                 # fast hash is enough: the key is random, not a human password
    return hashlib.sha256(key.encode()).hexdigest()


def new_secret(mode):
    if flaw("counter-key"): body = str(1700000000 + len(KEYS)).rjust(30, "0")
    else: body = "".join(secrets.choice(B62) for _ in range(6 if flaw("short-key") else 30))
    head = ("" if flaw("no-prefix") else "kbfix_%s_" % mode) + body
    if flaw("no-checksum"): return head + "".join(secrets.choice(B62) for _ in range(6))
    n, tail = zlib.crc32(head.encode()), ""
    for _ in range(6): n, r = divmod(n, 62); tail = B62[r] + tail
    return head + tail


def log(action, k, actor, key=None):
    if flaw("no-audit"): return
    e = {"tenant": k["tenant"], "action": action, "key_id": k["id"], "actor": actor, "at": time.time()}
    if key and flaw("audit-leaks-key"): e["detail"] = "created " + key
    AUDIT.append(e)


def store(tenant, creator, **f):
    key = new_secret(f["mode"])
    k = {"id": "key-" + secrets.token_hex(6), "tenant": tenant, "creator": creator, "hash": digest(key), "start": key[:key.rfind("_") + 4], "revoked_at": None,
         "last_used_at": None, "needs_rotation": False, **f}
    if flaw("plaintext-storage"): k["value"] = key
    if flaw("shown-again"): SHOWN[k["id"]] = key
    elif flaw("shown-in-part"): SHOWN[k["id"]] = key[:-3]
    KEYS[k["id"]] = k
    return k, key


def view(k):
    d = {n: k[n] for n in PUBLIC}
    if not flaw("no-last-used"): d["last_used_at"] = k["last_used_at"]
    if k["id"] in SHOWN: d["key"] = SHOWN[k["id"]]
    return d


def revoke(k, actor):
    if not k["revoked_at"]:
        k["revoked_at"] = time.time(); log("key.revoked", k, actor)


def rights(k):
    """Rights right now, None = key is dead. A personal key never has more rights than its person has today."""
    if k["revoked_at"] or (TENANTS[k["tenant"]]["deleted"] and not flaw("tenant-deleted")): return None
    r = set(k["scopes"])
    if flaw("empty-scopes") and not r: r = set(SCOPES)
    if k["owner"] == "user":
        u = USERS[k["creator"]]
        if u["gone"] and not flaw("user-leaves"): return None
        if not u["gone"] and not flaw("demotion-ignored"): r &= ROLES[u["role"]]
    return r


class H(BaseHTTPRequestHandler):
    protocol_version, wbufsize = "HTTP/1.1", -1  # reused connections, header and body in one packet

    def log_message(self, *_): pass

    def respond(self, status, d=None, **headers):
        t = b"" if status == 204 else json.dumps(d if d is not None else {"error": status}).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(t)))
        for n, w in headers.items(): self.send_header(n.replace("_", "-"), w)
        self.end_headers(); self.wfile.write(t)

    def find_key(self, q):
        """Bearer key -> (key, rights) or None. Good and dead keys come from a cache that every change empties."""
        key = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if not key and flaw("key-in-url"): key = q.get("api_key", [""])[0]
        h, now = digest(key), time.time()
        if h not in CACHE or CACHE[h][2] < now:
            k = next((k for k in KEYS.values() if hmac.compare_digest(k["hash"], h)), None)
            CACHE[h] = (k, rights(k) if k else None, now + 60)
        k, r, _ = CACHE[h]
        if r is None or (k["expires_at"] and k["expires_at"] <= now and not flaw("expiry-ignored")): return None    # expiry is checked behind the cache
        return k, r

    def customer_api(self, method, q, f):
        found = self.find_key(q)
        if not found: return self.respond(200, {"items": []}) if flaw("wrong-key-200") else self.respond(401)
        k, r = found; now = time.time()
        address = self.client_address[0]
        if flaw("ip-from-header"): address = self.headers.get("X-Forwarded-For") or address
        if k["allowed_ips"] and not flaw("ip-ignored") and not any(ipaddress.ip_address(address) in ipaddress.ip_network(n) for n in k["allowed_ips"]): return self.respond(403)
        bucket = k["tenant"] if flaw("rate-shared") else k["id"]
        used = RATE[bucket] = [t for t in RATE.get(bucket, []) if t > now - 60]
        if len(used) >= k["rate_per_minute"] and not flaw("no-rate-limit"): return self.respond(429, None, Retry_After=str(int(used[0] + 61 - now)))
        used.append(now); k["last_used_at"] = now
        need = "invoices:read" if method == "GET" else "invoices:write"
        if need not in r and not flaw("scopes-ignored"): return self.respond(403)
        tenant = k["tenant"]
        if flaw("tenant-from-request"): tenant = self.headers.get("X-Tenant") or q.get("tenant", [tenant])[0]
        rows = INVOICES.setdefault((tenant, "live" if flaw("test-reads-live") else k["mode"]), [])
        if method == "GET": return self.respond(200, {"items": rows})
        rows.append(f["name"]); self.respond(201, {"name": f["name"]})

    def alerts(self, raw):
        good = hmac.new(b"local-test-only", raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(self.headers.get("X-Test-Signature") or "", good) and not flaw("leak-unsigned"): return self.respond(401)
        for hit in json.loads(raw):
            k = next((k for k in KEYS.values() if k["hash"] == digest(hit["token"])), None)
            if k and not flaw("leak-ignored"): revoke(k, "secret-scanning"); CACHE.clear()
        self.respond(200, {})

    def signed_in(self, path):
        s = self.headers.get("X-Session") or ""
        u = next((u for u in USERS.values() if u["session"] == s), None)
        if not u and path[0] == "keys" and flaw("key-mints-key" if len(path) == 1 else "key-changes-keys"):
            found = self.find_key({}); u = USERS[found[0]["creator"]] if found else None
        return u if u and not u["gone"] and not TENANTS[u["tenant"]]["deleted"] else None

    def manage(self, method, path, f, u):
        boss, mine = u["role"] == "owner", ROLES[u["role"]]
        if path == ["audit"]: return self.respond(200, {"entries": [e for e in AUDIT if e["tenant"] == u["tenant"]]}) if boss else self.respond(403)
        if path == ["tenant"] and method == "DELETE" and boss:
            TENANTS[u["tenant"]]["deleted"] = True; CACHE.clear(); return self.respond(204)
        if path[0] == "users" and boss and len(path) == 2:
            v = USERS.get(path[1])
            if not v or v["tenant"] != u["tenant"]: return self.respond(404)
            if method == "PATCH": v["role"] = f["role"]
            else:
                v["gone"] = True
                for k in KEYS.values():
                    if k["creator"] == v["id"] and k["owner"] == "service" and not flaw("service-unflagged"): k["needs_rotation"] = True
                    if k["creator"] == v["id"] and k["owner"] == "user" and not flaw("user-leaves"): revoke(k, u["id"])
            CACHE.clear(); return self.respond(200 if method == "PATCH" else 204, {})
        if path[0] != "keys": return self.respond(404)
        if len(path) == 1:
            if method == "GET": return self.respond(200, {"keys": [view(k) for k in KEYS.values() if (k["tenant"] == u["tenant"] or flaw("foreign-list")) and (boss or (k["owner"] == "user" and k["creator"] == u["id"]))]})
            wanted, kind = f.get("scopes") or [], f.get("owner", "user")
            if u["role"] == "viewer" and not flaw("viewer-creates"): return self.respond(403)
            if kind == "service" and not boss: return self.respond(403)
            if not set(wanted) <= SCOPES or f["mode"] not in ("live", "test") or (not wanted and not flaw("empty-scopes")): return self.respond(400)
            if not set(wanted) <= mine and not flaw("escalation-create") and not (u["role"] == "viewer" and flaw("viewer-creates")): return self.respond(403)
            k, key = store(u["tenant"], u["id"], name=f["name"], scopes=wanted, mode=f["mode"], owner=kind, allowed_ips=f.get("allowed_ips") or [],
                           expires_at=time.time() + f["expires_in"] if f.get("expires_in") else None, rate_per_minute=f.get("rate_per_minute") or 1000)
            log("key.created", k, u["id"], key); return self.respond(201, {**view(k), "key": key})
        k = KEYS.get(path[1])
        if not k or (k["tenant"] != u["tenant"] and not flaw("foreign-update" if method == "PATCH" else "foreign-manage")): return self.respond(404)
        same, own, rotate = k["tenant"] == u["tenant"], k["owner"] == "user" and k["creator"] == u["id"], path[2:] == ["rotate"]
        if same and not rotate and not boss and not own: return self.respond(403)
        if method == "GET": return self.respond(200, view(k))
        if method == "DELETE":
            revoke(k, u["id"])
            if not flaw("revoke-cached"): CACHE.clear()
            return self.respond(204)
        if method == "PATCH":
            if (not f["scopes"] or not set(f["scopes"]) <= SCOPES) and not flaw("empty-scopes-update"): return self.respond(400)
            if not set(f["scopes"]) & SCOPES <= mine and not flaw("escalation-update"): return self.respond(403)
            k["scopes"] = f["scopes"]; CACHE.clear(); return self.respond(200, view(k))
        if rotate:
            now, overlap = time.time(), f.get("overlap_seconds", 86400)
            # who rotates gets a working key: only what this person could create today
            allowed = boss if k["owner"] == "service" else own and u["role"] != "viewer" and set(k["scopes"]) <= mine
            hole = "rotate-after-demotion" if k["creator"] == u["id"] else "rotate-others-key" if boss else "escalation-rotate"
            if same and not allowed and not flaw(hole): return self.respond(403)
            if not 0 <= overlap <= 7 * 86400 and not flaw("rotate-long-overlap"): return self.respond(400)
            if (k["revoked_at"] or (k["expires_at"] and k["expires_at"] <= now)) and not flaw("rotate-revives"): return self.respond(409)
            n, key = store(k["tenant"], k["creator"] if k["owner"] == "user" else u["id"], **{x: k[x] for x in ("name", "scopes", "mode", "owner", "allowed_ips", "expires_at", "rate_per_minute")})
            if flaw("rotate-widens"): n["scopes"] = sorted(SCOPES)
            if flaw("rotate-drops-ip"): n["allowed_ips"] = []
            if flaw("rotate-drops-expiry"): n["expires_at"] = None
            end = now + (0 if flaw("rotate-no-overlap") else overlap)
            if not flaw("rotate-never-ends"): k["expires_at"] = min(end, k["expires_at"] or end)     # never extends a key
            CACHE.clear(); log("key.rotated", k, u["id"], key); return self.respond(201, {**view(n), "key": key})
        self.respond(405)

    def process(self, method):
        u = urlsplit(self.path); q, path = parse_qs(u.query), u.path.strip("/").split("/")
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == ["secret-scanning", "alerts"]: return self.alerts(raw)
        f = json.loads(raw) if raw else {}
        if path in (["test", "tenant"], ["test", "user"]):
            t = f.get("tenant") or "t-" + secrets.token_hex(4); TENANTS.setdefault(t, {"deleted": False})
            i = "u-" + secrets.token_hex(4)
            USERS[i] = {"id": i, "tenant": t, "role": f.get("role", "owner"), "session": secrets.token_hex(16), "gone": False}
            return self.respond(201, {"tenant": t, "id": i, "owner_id": i, "session": USERS[i]["session"]})
        if path == ["test", "storage"]: return self.respond(200, {"keys": list(KEYS.values())})
        if path == ["v1", "invoices"]: return self.customer_api(method, q, f)
        person = self.signed_in(path)
        self.manage(method, path, f, person) if person else self.respond(401)

    def handle_method(self):
        with LOCK: self.process(self.command)
    do_GET = do_POST = do_PATCH = do_DELETE = handle_method


if __name__ == "__main__":
    S = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H); S.daemon_threads = True
    threading.Thread(target=S.serve_forever, daemon=True).start()
    print("READY", S.server_port, flush=True)
    sys.stdin.read()
