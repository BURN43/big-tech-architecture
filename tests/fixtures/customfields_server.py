# Fixture for custom fields (metadata platform). Usage: python3 customfields_server.py bad|good PORT   (local only)
# POST /t/<t>/fields {"name","type":"text|number"}; PUT /t/<t>/records/<id> {"fields":{...}}; GET /t/<t>/fields
# bad : every field is created at once without a limit, names are global (tenant B sees fields of A), type is not checked, unknown fields are stored silently.
# good: at most 3 fields per tenant (otherwise 409), fields per tenant, type check, unknown field -> 422, field name only [a-z_]{1,30}.
import http.server, sys, json, re
mode, port = sys.argv[1], int(sys.argv[2])
fields = {}; GLOBAL = {}; records = {}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def reg(self, t): return GLOBAL if mode == "bad" else fields.setdefault(t, {})
    def do_POST(self):
        p = self.path.split("/"); t = p[2]; d = self.body()
        if p[3] == "fields":
            n = d.get("name", "")
            if mode == "good":
                if not re.fullmatch(r"[a-z_]{1,30}", n) or d.get("type") not in ("text", "number"): return self.r(422, {})
                if len(self.reg(t)) >= 3: return self.r(409, {"error": "field limit"})
            self.reg(t)[n] = d.get("type"); return self.r(201, {})
        self.r(404, {})
    def do_PUT(self):
        p = self.path.split("/"); t = p[2]; d = self.body().get("fields", {})
        if mode == "good":
            for k, v in d.items():
                ty = self.reg(t).get(k)
                if ty is None: return self.r(422, {"error": "unknown field " + k})
                if (ty == "number") != isinstance(v, (int, float)): return self.r(422, {"error": "type"})
        records[(t, p[4])] = d; self.r(200, {})
    def do_GET(self):
        p = self.path.split("/")
        if len(p) > 3 and p[3] == "fields": return self.r(200, self.reg(p[2]))
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
