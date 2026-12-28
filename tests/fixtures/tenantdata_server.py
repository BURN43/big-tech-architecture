# Fixture for data residency, export, deletion, tenant move. Usage: python3 tenantdata_server.py bad|good PORT   (local only)
# POST /t/<t>/region {"region":"eu"}; PUT /t/<t>/doc/<id> {"v":..}; GET /t/<t>/export; DELETE /t/<t>; POST /t/<t>/move {"to":"shard2"}
# GET /debug/stores -> content of all stores (primary-eu, primary-us, search, backup, shard1, shard2).
# bad : document is also mirrored to primary-us (residency violated), export contains foreign tenants,
#       DELETE only removes primary (leftovers in search/backup), move only copies and never deletes the source / loses write access during the move.
# good: region strict, export only the own tenant, DELETE removes from all stores except backup (there a deletion marker + reported expiry period), move: copy, switch over, clean up the source.
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2])
S = {"primary-eu": {}, "primary-us": {}, "search": {}, "backup": {}, "shard1": {}, "shard2": {}}
region = {}; shard = {}; tomb = {}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def do_PUT(self):
        p = self.path.split("/"); t, doc = p[2], p[4]; d = self.body()
        reg = region.get(t, "eu"); key = f"{t}/{doc}"
        S["primary-" + reg][key] = d; S["search"][key] = d; S["backup"][key] = d
        S[shard.get(t, "shard1")][key] = d
        if mode == "bad" and reg == "eu": S["primary-us"][key] = d
        self.r(200, {})
    def do_POST(self):
        p = self.path.split("/"); t = p[2]; d = self.body()
        if p[3] == "region": region[t] = d["region"]; return self.r(200, {})
        if p[3] == "move":
            src, dst = shard.get(t, "shard1"), d["to"]
            for k, v in list(S[src].items()):
                if k.startswith(t + "/"): S[dst][k] = v
            shard[t] = dst
            if mode == "good":
                for k in [k for k in S[src] if k.startswith(t + "/")]: del S[src][k]
            return self.r(200, {})
        self.r(404, {})
    def do_GET(self):
        p = self.path.split("/")
        if self.path == "/debug/tomb": return self.r(200, tomb)
        if self.path == "/debug/stores": return self.r(200, {k: sorted(v) for k, v in S.items()})
        if len(p) > 3 and p[3] == "export":
            t = p[2]; src = S["primary-" + region.get(t, "eu")]
            if mode == "bad": return self.r(200, {"docs": {k: v for k, v in src.items()}})
            return self.r(200, {"docs": {k: v for k, v in src.items() if k.startswith(t + "/")}})
        self.r(404, {})
    def do_DELETE(self):
        t = self.path.split("/")[2]
        for name, st in S.items():
            if mode == "bad" and name not in ("primary-eu", "primary-us"): continue
            if mode == "good" and name == "backup": continue   # backups are immutable: deletion marker + expiry instead of intervention
            for k in [k for k in st if k.startswith(t + "/")]: del st[k]
        tomb[t] = {"backup_expires_days": 35} if mode == "good" else True; self.r(200, {"deleted": t})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
