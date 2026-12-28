# Fixture for a cell architecture. Usage: python3 cells_server.py bad|good PORT   (local only)
# Tenants a1,a2 are in cell 1, b1 in cell 2. POST /admin/fail?cell=2 makes cell 2 fail.
# bad : all cells share a common dependency (global state) -> failure of one cell hits all.
# good: routing table tenant->cell, each cell only checks its own state -> failure stays in the cell.
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2])
ROUTE = {"a1": 1, "a2": 1, "b1": 2}
failed = set()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        if self.path.startswith("/admin/fail"):
            failed.add(int(self.path.split("cell=")[1])); return self.r(200, {"failed": sorted(failed)})
        self.r(404, {})
    def do_GET(self):
        if self.path.startswith("/t/"):
            t = self.path.split("/")[2]; cell = ROUTE.get(t)
            if cell is None: return self.r(404, {})
            if mode == "bad" and failed: return self.r(503, {"cell": cell, "why": "shared dependency down"})
            if cell in failed: return self.r(503, {"cell": cell})
            return self.r(200, {"tenant": t, "cell": cell})
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
