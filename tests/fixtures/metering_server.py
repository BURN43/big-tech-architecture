# Fixture for metering. Usage: python3 metering_server.py bad|good PORT   (local only)
# POST /events {"id","customer","qty","ts"}; GET /usage?customer=c1 -> sum. POST /events/correct {"customer","qty","reason"} = correction entry.
# bad : counts every delivery (no dedup by id), accepts negative/invalid quantities, correction overwrites the sum.
# good: dedup by (customer,id), quantity must be a number >= 0, correction = new event with a reason (events are kept).
import http.server, sys, json, urllib.parse
mode, port = sys.argv[1], int(sys.argv[2])
events = []; seen = set(); override = {}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def do_POST(self):
        d = self.body()
        if self.path == "/events":
            q = d.get("qty")
            if mode == "good":
                if not isinstance(q, (int, float)) or isinstance(q, bool) or q < 0: return self.r(422, {"error": "qty"})
                k = (d.get("customer"), d.get("id"))
                if k in seen: return self.r(200, {"dup": True})
                seen.add(k)
            events.append({"customer": d.get("customer"), "qty": q, "kind": "usage"}); return self.r(202, {"accepted": True})
        if self.path == "/events/correct":
            if mode == "bad": override[d["customer"]] = d["qty"]; return self.r(200, {})
            if not d.get("reason"): return self.r(422, {"error": "reason"})
            events.append({"customer": d["customer"], "qty": d["qty"], "kind": "correction", "reason": d["reason"]}); return self.r(202, {})
        self.r(404, {})
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/usage":
            c = urllib.parse.parse_qs(u.query).get("customer", [""])[0]
            tot = override.get(c, sum(e["qty"] for e in events if e["customer"] == c and isinstance(e["qty"], (int, float))))
            return self.r(200, {"customer": c, "total": tot, "events": len([e for e in events if e["customer"] == c])})
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
