# Fixture for uploads + signed URLs. Usage: python3 uploads_server.py bad|good PORT   (local only)
# Tenant comes from header X-Tenant (stands for the login).
# PUT /upload  (Header X-Filename, Content-Type)  -> {"key":...}
# GET /sign?key=K[&ttl=S]                         -> {"url":"/dl?key=..&exp=..&sig=.."}
# GET /dl?key&exp&sig                             -> file content
# GET /public/<key>                               -> without signature (bad: publicly readable, good: 404)
# GET /debug/keys                                 -> stored keys
# bad : no type/size check, file name from the client becomes part of the key (../ possible), signature does not cover exp,
#       no expiry check, expiry 1 year, also signs foreign tenant prefixes, /public serves files, no scan.
# good: extension allowlist + magic bytes + max 2048 bytes, name = uuid, key always <tenant>/<uuid>.<ext>,
#       signature over key+exp, expiry 300 s, prefix check when signing, scan marker is rejected.
import http.server, sys, json, hmac, hashlib, time, uuid, posixpath, urllib.parse
mode, port = sys.argv[1], int(sys.argv[2])
SECRET = b"fixture-secret"; MAXB = 2048; STORE = {}
MAGIC = {"png": b"\x89PNG", "jpg": b"\xff\xd8\xff", "pdf": b"%PDF"}
SCAN_MARKER = b"FAKE-VIRUS-TEST-MARKER"
def sig(key, exp): return hmac.new(SECRET, (key if mode == "bad" else f"{key}|{exp}").encode(), hashlib.sha256).hexdigest()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj=None, raw=None):
        b = raw if raw is not None else json.dumps(obj or {}).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_PUT(self):
        t = self.headers.get("X-Tenant", ""); name = self.headers.get("X-Filename", "x.bin")
        body = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        if mode == "bad":
            key = posixpath.normpath(f"{t}/{name}"); STORE[key] = body; return self.r(200, {"key": key})
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in MAGIC: return self.r(415, {"error": "type"})
        if len(body) > MAXB: return self.r(413, {"error": "size"})
        if not body.startswith(MAGIC[ext]): return self.r(415, {"error": "magic"})
        if SCAN_MARKER in body: return self.r(422, {"error": "scan"})
        key = f"{t}/{uuid.uuid4().hex}.{ext}"; STORE[key] = body; self.r(200, {"key": key})
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query)); t = self.headers.get("X-Tenant", "")
        if u.path == "/debug/keys": return self.r(200, sorted(STORE))
        if u.path == "/sign":
            key = q.get("key", "")
            if mode == "good" and not key.startswith(t + "/"): return self.r(403)
            if key not in STORE: return self.r(404)
            ttl = int(q.get("ttl", 300)) if mode == "good" else 31536000
            exp = int(time.time()) + min(ttl, 300) if mode == "good" else int(time.time()) + ttl
            return self.r(200, {"url": f"/dl?key={urllib.parse.quote(key)}&exp={exp}&sig={sig(key, exp)}"})
        if u.path == "/dl":
            key, exp, s = q.get("key", ""), q.get("exp", "0"), q.get("sig", "")
            if mode == "good" and int(exp) < time.time(): return self.r(403, {"error": "expired"})
            if not hmac.compare_digest(s, sig(key, exp)) or key not in STORE: return self.r(403)
            return self.r(200, raw=STORE[key])
        if u.path.startswith("/public/"):
            key = urllib.parse.unquote(u.path[8:])
            if mode == "bad" and key in STORE: return self.r(200, raw=STORE[key])
            return self.r(404)
        self.r(404)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
