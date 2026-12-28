"""SCIM fixture (127.0.0.1 only): scim_server.py bad|good PORT. Two made-up tenants, test tokens 'scim-a' and 'scim-b'.
/scim/v2/Users… is for the login provider; /test/login and /api/me stand for your own app.
Reports 'READY port' and ends when stdin closes."""
import json, re, sys, threading, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

GOOD = sys.argv[1] == "good"
TOKEN = {"scim-a": "a", "scim-b": "b"}
USERS, SESSION, LOCK = {}, {}, threading.Lock()
ERROR, LIST = "urn:ietf:params:scim:api:messages:2.0:Error", "urn:ietf:params:scim:api:messages:2.0:ListResponse"


def view(n):
    return {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "id": n["id"], "userName": n["userName"],
            "active": n["active"], "roles": [{"value": r} for r in n["roles"]]}


class H(BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def respond(self, s, d=None, kind=None):
        if s >= 400 and d is None:
            d = {"schemas": [ERROR], "status": str(s)}
            if kind: d["scimType"] = kind
        t = b"" if d is None else json.dumps(d).encode()
        self.send_response(s); self.send_header("Content-Type", "application/scim+json")
        self.send_header("Content-Length", str(len(t))); self.end_headers(); self.wfile.write(t)

    def assign(self, n, field, value):
        field = field.lower()
        if re.fullmatch(r'roles\[value eq "[^"]*"\](\.value)?', field): field = "roles"     # filter path
        if field == "active":
            if GOOD and isinstance(value, str): value = value.lower() == "true"
            n["active"] = value
            if GOOD and not value:
                for s in [s for s, i in SESSION.items() if i == n["id"]]: del SESSION[s]
        elif field == "username":
            if GOOD and any(x is not n and x["tenant"] == n["tenant"] and x["userName"].lower() == str(value).lower() for x in USERS.values()): return False
            n["userName"] = value
        elif field == "roles":
            roles = [r.get("value") if isinstance(r, dict) else r for r in (value if isinstance(value, list) else [value])]
            if GOOD and any(r not in ("member", "admin") for r in roles): return False
            if roles: n["roles"] = roles
        return True

    def process(self, method):
        u = urlsplit(self.path); q = parse_qs(u.query)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        f = json.loads(raw) if raw else {}
        if u.path == "/test/login":
            n = USERS.get(f["id"])
            if not n or not n["active"]: return self.respond(403)
            s = uuid.uuid4().hex; SESSION[s] = n["id"]; return self.respond(200, {"session": s})
        if u.path == "/api/me":
            i = SESSION.get(self.headers.get("X-Session"))
            return self.respond(200, {"id": i}) if i else self.respond(401)
        m = TOKEN.get((self.headers.get("Authorization") or "").removeprefix("Bearer "))
        if not m: return self.respond(401)
        if GOOD: own = [n for n in USERS.values() if n["tenant"] == m]
        else: own = list(USERS.values())         # tenant ignored
        if u.path == "/scim/v2/Users" and method == "GET":
            t = re.fullmatch(r'userName eq "([^"]*)"', unquote(q.get("filter", [""])[0]), re.I)
            if q.get("filter") and not t: return self.respond(400, None, "invalidFilter")
            if t: own = [n for n in own if n["userName"].lower() == t[1].lower()]
            if not GOOD:
                own = [n for n in own if n["active"]]
                if t and not own: return self.respond(404)
            return self.respond(200, {"schemas": [LIST], "totalResults": len(own), "Resources": [view(n) for n in own]})
        if u.path == "/scim/v2/Users" and method == "POST":
            if GOOD and any(n["userName"].lower() == f["userName"].lower() for n in own): return self.respond(409, None, "uniqueness")
            n = {"id": uuid.uuid4().hex, "tenant": m, "userName": f["userName"], "active": f.get("active", True), "roles": ["member"]}
            if "roles" in f and not self.assign(n, "roles", f["roles"]): return self.respond(400, None, "invalidValue")
            USERS[n["id"]] = n; return self.respond(201, view(n))
        n = next((n for n in own if u.path == "/scim/v2/Users/" + n["id"]), None)
        if not n: return self.respond(404)
        if method == "GET": return self.respond(200, view(n))
        if method == "DELETE":
            if GOOD:
                del USERS[n["id"]]
                for s in [s for s, i in SESSION.items() if i == n["id"]]: del SESSION[s]
            else: n["active"] = False
            return self.respond(204)
        if method == "PUT":                      # whole user, this is how Okta sends it for self-created connections
            for k in ("roles", "userName", "active") if GOOD else ("roles", "userName"):     # bad skips active
                if k in f and not self.assign(n, k, f[k]): return self.respond(400, None, "invalidValue")
            return self.respond(200, view(n))
        if method == "PATCH":
            for o in f.get("Operations", []):
                op = o.get("op", "")
                if (op.lower() if GOOD else op) not in ("add", "replace"): continue
                fields = {o["path"]: o.get("value")} if o.get("path") else o.get("value") or {}
                for k, w in fields.items():
                    if not self.assign(n, k, w): return self.respond(400, None, "invalidValue")
            return self.respond(200, view(n))
        self.respond(405)

    def do_GET(self):
        with LOCK: self.process("GET")

    def do_POST(self):
        with LOCK: self.process("POST")

    def do_PATCH(self):
        with LOCK: self.process("PATCH")

    def do_PUT(self):
        with LOCK: self.process("PUT")

    def do_DELETE(self):
        with LOCK: self.process("DELETE")


S = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H); S.daemon_threads = True
threading.Thread(target=S.serve_forever, daemon=True).start()
print("READY", S.server_port, flush=True)
sys.stdin.read()
