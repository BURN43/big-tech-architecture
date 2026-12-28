# Fixture for multi-region failover. Usage: python3 failover_server.py bad|good PORT   (local only)
# Two regions r1 (primary), r2 (standby). POST /write {"k","v"} -> writes to the active primary region, replication to r2 is delayed (lag 3 writes).
# POST /failover[?force=1] -> r2 becomes primary. GET /state -> primary, rows per region, lost writes. POST /write?region=r1 writes specifically to r1.
# bad : failover always at once, old primary region still accepts writes (split brain), lost writes are not reported.
# good: failover without force only if lag <= RPO (0); otherwise 409 with lag; with force, what is missing is counted/reported; old primary region is blocked (fencing, 409 on write).
import http.server, sys, json, urllib.parse
mode, port = sys.argv[1], int(sys.argv[2])
data = {"r1": [], "r2": []}; primary = ["r1"]; pending = []; lost = []; fenced = set()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def do_POST(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        if u.path == "/write":
            d = self.body(); reg = q.get("region", [primary[0]])[0]
            if reg in fenced: return self.r(409, {"error": "fenced"})
            data[reg].append(d["k"])
            if reg == "r1" and primary[0] == "r1":
                pending.append(d["k"])
                while len(pending) > 3: data["r2"].append(pending.pop(0))   # replication lags 3 behind
            return self.r(200, {"region": reg})
        if u.path == "/failover":
            if mode == "good" and pending and "force" not in q: return self.r(409, {"error": "replication lag", "lag": len(pending)})
            lost.extend(pending); pending.clear(); old = primary[0]; primary[0] = "r2"
            if mode == "good": fenced.add(old)
            return self.r(200, {"primary": "r2", "lost": list(lost) if mode == "good" else None})
        self.r(404, {})
    def do_GET(self):
        if self.path == "/state": return self.r(200, {"primary": primary[0], "r1": data["r1"], "r2": data["r2"], "lost": lost if mode == "good" else None})
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
