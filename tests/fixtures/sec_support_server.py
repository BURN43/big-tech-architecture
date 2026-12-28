"""Support and emergency access. Usage: sec_support_server.py bad|good PORT
Login is only simulated: header X-Test-Person. The clock can be moved with POST /test/clock {"plus":seconds}.
Reports: READY port"""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

GOOD = sys.argv[1] == "good"
ROLE = {"sup1": "support", "sup2": "support", "boss": "approver", "oncall1": "oncall",
        "customer-a": "customer:a", "customer-b": "customer:b", "accounting": "internal"}
DATA = {"a": "data-a", "b": "data-b"}
CLOCK, REQUESTS, LOG, ALERTS, ATTACHMENTS, LOCK = [0], {}, [], [], [], threading.RLock()
MAX_MIN, EMERGENCY_MIN = 60, 30


def note(who, what, tenant, reason="", access=""):
    LOG.append({"time": CLOCK[0], "who": who, "what": what, "tenant": tenant, "reason": reason, "access": access})


def sanitize(har):
    """HAR: clear headers, cookies, bodies, URL parameters (allowlist instead of searching for secrets)."""
    out = []
    for e in har.get("log", {}).get("entries", []):
        q, r = e.get("request", {}), e.get("response", {})
        out.append({"request": {"method": q.get("method"), "url": str(q.get("url", "")).split("?")[0].split("#")[0],
                                "headers": [k for k in q.get("headers", []) if k["name"].lower() in ("accept", "content-type", "user-agent")]},
                    "response": {"status": r.get("status")}, "time": e.get("time")})
    return {"log": {"entries": out}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def respond(self, code, value=None):
        d = json.dumps(value if value is not None else {}).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)

    def active(self, who, tenant, scope):
        for i, a in REQUESTS.items():
            if a["who"] == who and a["tenant"] == tenant and a["approved"] and not a["ended"] and CLOCK[0] < a["until"] and scope in a["scope"]:
                return i
        return None

    def process(self, method):
        u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        n = int(self.headers.get("Content-Length", 0)); f = json.loads(self.rfile.read(n) or b"{}") if n else {}
        who = self.headers.get("X-Test-Person", ""); role = ROLE.get(who, ""); route = (method, u.path)
        if route == ("POST", "/test/clock"):
            CLOCK[0] += f["plus"]; return self.respond(200)
        if not role:
            return self.respond(401)
        if route == ("POST", "/support/request"):
            if role != "support": return self.respond(403)
            minutes, reason = f.get("minutes"), str(f.get("reason", "")).strip()
            if GOOD and (f.get("tenant") not in DATA or len(reason) < 10 or not f.get("ticket") or
                         type(minutes) is not int or not 1 <= minutes <= MAX_MIN or f.get("scope") not in (["read"], ["read", "write"])):
                return self.respond(400)
            i = str(len(REQUESTS) + 1)
            REQUESTS[i] = {"who": who, "tenant": f.get("tenant"), "reason": reason, "minutes": minutes, "scope": f.get("scope") or [],
                           "approved": False, "ended": False, "until": 0, "requested": CLOCK[0]}
            note(who, "request", f.get("tenant"), reason, i)
            return self.respond(200, {"id": i})
        if route in (("POST", "/support/approval"), ("POST", "/support/end")):
            a = REQUESTS.get(str(f.get("id")))
            if not a: return self.respond(404)
            if u.path == "/support/end":
                if GOOD and who != a["who"] and role not in ("approver", "customer:" + a["tenant"]): return self.respond(403)
                a["ended"] = GOOD; note(who, "end", a["tenant"], a["reason"], str(f["id"])); return self.respond(200)
            if GOOD and (role != "approver" or who == a["who"] or a["approved"] or a["ended"] or CLOCK[0] > a["requested"] + 4 * 86400):
                return self.respond(403)
            a["approved"], a["until"] = True, CLOCK[0] + a["minutes"] * 60 if GOOD else 10 ** 12   # gap: never expires
            note(who, "approval", a["tenant"], a["reason"], str(f["id"])); return self.respond(200)
        if route in (("GET", "/support/data"), ("POST", "/support/data"), ("POST", "/support/export"), ("POST", "/support/password")):
            m = q.get("tenant") or f.get("tenant")
            if not GOOD:
                if role not in ("support", "oncall"): return self.respond(403)
                if any(a["who"] == who and a["approved"] for a in REQUESTS.values()):   # gap: one request applies to all tenants and actions
                    return self.respond(200, {"data": DATA.get(m)})
                return self.respond(403)
            i = None if u.path != "/support/data" else self.active(who, m, "read" if method == "GET" else "write")
            if not i:
                note(who, "denied", m); return self.respond(403)
            note(who, "read" if method == "GET" else "written", m, REQUESTS[i]["reason"], i)
            return self.respond(200, {"data": DATA[m]})
        if route == ("GET", "/customer/accesses"):
            if not role.startswith("customer:"): return self.respond(403)
            return self.respond(200, [p for p in LOG if p["tenant"] == role[9:]])
        if u.path == "/log":
            if method == "DELETE":
                if GOOD: return self.respond(405)
                LOG.clear(); return self.respond(200)
            return self.respond(200, LOG) if role == "approver" else self.respond(403)
        if route == ("POST", "/emergency"):
            if GOOD and (role != "oncall" or len(str(f.get("reason", "")).strip()) < 10 or f.get("tenant") not in DATA):
                return self.respond(403)
            i = "N%d" % (len(REQUESTS) + 1)
            REQUESTS[i] = {"who": who, "tenant": f.get("tenant"), "reason": f.get("reason", ""), "scope": ["read", "write"], "approved": True,
                           "ended": False, "until": CLOCK[0] + EMERGENCY_MIN * 60 if GOOD else 10 ** 12, "minutes": EMERGENCY_MIN, "requested": CLOCK[0]}
            if GOOD:
                note(who, "emergency", f["tenant"], f["reason"], i)
                ALERTS.append({"kind": "emergency_access", "who": who, "to": "security", "review": "open"})
            return self.respond(200, {"id": i})
        if route == ("GET", "/alerts"):
            return self.respond(200, ALERTS) if role == "approver" else self.respond(403)
        if route == ("POST", "/support/attachment"):
            ATTACHMENTS.append(sanitize(f) if GOOD else f); return self.respond(200)
        if route == ("GET", "/support/attachment"):
            return self.respond(200, ATTACHMENTS) if role == "support" else self.respond(403)
        self.respond(404)

    def do_GET(self):
        with LOCK: self.process("GET")

    def do_POST(self):
        with LOCK: self.process("POST")

    def do_DELETE(self):
        with LOCK: self.process("DELETE")


S = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H); S.daemon_threads = True
threading.Thread(target=S.serve_forever, daemon=True).start()
print("READY", S.server_port, flush=True)
sys.stdin.read()
