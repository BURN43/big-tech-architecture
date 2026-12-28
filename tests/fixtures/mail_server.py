# Fixture for sending email + bounce handling. Usage: python3 mail_server.py bad|good PORT   (local only, nothing is EVER really sent)
# POST /send {"to","key","subject","marketing":bool}  -> {"status":"sent|suppressed|duplicate"}
# POST /webhook/bounce {"type":"hard|soft|complaint","email"}   GET /debug/sent -> list of sent emails (with headers)
# bad : always sends, no idempotency key, hard bounce/complaint is ignored, no List-Unsubscribe headers.
# good: key is stored (second call = duplicate), hard bounce and complaint -> suppression list, soft bounce not,
#       marketing emails carry List-Unsubscribe + List-Unsubscribe-Post (One-Click).
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2]); SENT = []; KEYS = set(); SUPP = set()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def do_POST(self):
        d = self.body()
        if self.path == "/send":
            to = d["to"].lower()
            if mode == "good":
                if d.get("key") in KEYS: return self.r(200, {"status": "duplicate"})
                if to in SUPP: return self.r(200, {"status": "suppressed"})
                KEYS.add(d.get("key"))
            h = {}
            if mode == "good" and d.get("marketing"):
                h = {"List-Unsubscribe": "<https://example.test/u/abc>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
            SENT.append({"to": to, "headers": h, "marketing": bool(d.get("marketing"))}); return self.r(200, {"status": "sent"})
        if self.path == "/webhook/bounce":
            if mode == "good" and d["type"] in ("hard", "complaint"): SUPP.add(d["email"].lower())
            return self.r(200, {})
        self.r(404, {})
    def do_GET(self):
        if self.path == "/debug/sent": return self.r(200, SENT)
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
