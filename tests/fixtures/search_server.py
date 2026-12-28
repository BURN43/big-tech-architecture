# Fixture for tenant search + reindex. Usage: python3 search_server.py bad|good PORT   (local only)
# Tenant from header X-Tenant (= logged-in tenant). GET /search?q=..[&tenant=..]  GET /count?q=..  GET /doc/<id>  POST /reindex (takes about 1.2 s)
# bad : no tenant filter (hits, counter, document by ID), trusts ?tenant= from the URL, empty query returns everything,
#       reindex empties the index and rebuilds it (search is empty meanwhile).
# good: filter from the login in EVERY query (also /count, /doc), ?tenant= is ignored, reindex builds a new index in the background and swaps atomically.
import http.server, sys, json, threading, time, urllib.parse
mode, port = sys.argv[1], int(sys.argv[2])
DOCS = [{"id": 1, "tenant": "A", "text": "invoice acme"}, {"id": 2, "tenant": "A", "text": "contract acme"},
        {"id": 3, "tenant": "B", "text": "invoice beta secret"}, {"id": 4, "tenant": "B", "text": "invoice beta plan"}]
INDEX = {"cur": list(DOCS)}; lock = threading.Lock()
def reindex():
    if mode == "bad":
        INDEX["cur"] = []; time.sleep(1.2); INDEX["cur"] = list(DOCS)
    else:
        new = []; time.sleep(1.2); new = list(DOCS)
        with lock: INDEX["cur"] = new
def hits(q, tenant, qs_tenant):
    t = (qs_tenant or tenant) if mode == "bad" else tenant
    out = [d for d in INDEX["cur"] if (not q or q in d["text"])]
    if mode == "good" or qs_tenant: out = [d for d in out if d["tenant"] == t]
    return out
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        if self.path == "/reindex": threading.Thread(target=reindex, daemon=True).start(); return self.r(202, {})
        self.r(404, {})
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query)); t = self.headers.get("X-Tenant", "")
        if u.path == "/search": return self.r(200, hits(q.get("q", ""), t, q.get("tenant")))
        if u.path == "/count": return self.r(200, {"count": len(hits(q.get("q", ""), t, q.get("tenant")))})
        if u.path.startswith("/doc/"):
            d = next((d for d in INDEX["cur"] if str(d["id"]) == u.path[5:]), None)
            if d and (mode == "bad" or d["tenant"] == t): return self.r(200, d)
            return self.r(404, {})
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
