# Fixture for authentication in SaaS. Usage: python3 auth_saas_server.py bad|good PORT   (local only, Python standard library only)
# Endpoints: POST /login, POST /mfa, POST /reset/request, POST /reset/confirm, GET /session, GET /me,
#            test helpers: GET /_test/dump?email=, GET /_test/mail?email=, POST /_test/advance?s=SECONDS
# bad : account enumeration (different message/timing for an unknown user, timing difference SIMULATED with sleep),
#       unsalted SHA-256, no limit on login/MFA/reset, TOTP code reusable, reset token 6 digits,
#       usable several times, no expiry, session ID is not renewed at login (fixation).
# good: same response + same computing work (PBKDF2-HMAC-SHA256 600000 iterations) for known/unknown users, lockout per account
#       after 5 failed attempts (429), TOTP code single use + limit, reset token 256 bits, single use, valid for 900 s, 3 requests
#       per account and hour, new session ID after login.
import http.server, sys, json, time, hashlib, hmac, os, secrets, struct, base64, threading
mode, port = sys.argv[1], int(sys.argv[2])
GOOD = mode == "good"; lock = threading.Lock(); offset = [0]
def now(): return time.time() + offset[0]
ITER = 600000   # OWASP minimum for PBKDF2-HMAC-SHA256 (Python 3.9 of macOS has no hashlib.scrypt)
def hash_pw(pw, salt=None):
    if not GOOD: return "sha256$" + hashlib.sha256(pw.encode()).hexdigest()
    salt = salt or os.urandom(16)
    return "pbkdf2$%d$%s$%s" % (ITER, salt.hex(), hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ITER).hex())
def check_pw(stored, pw):
    if stored.startswith("sha256$"): return hmac.compare_digest(stored, hash_pw(pw))
    _, n, salt, h = stored.split("$")
    return hmac.compare_digest(h, hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(n)).hex())
PW = "correct-horse-battery"
USERS = {u + "@example.com": hash_pw(PW) for u in ("alice", "bob", "carol", "dave", "erin")}
DUMMY = hash_pw("dummy-never-used")
TOTP_SECRET = b"12345678901234567890"          # test only, RFC 6238 test key
def totp(t):
    h = hmac.new(TOTP_SECRET, struct.pack(">Q", int(t // 30)), hashlib.sha1).digest(); o = h[-1] & 15
    return "%06d" % ((struct.unpack(">I", h[o:o+4])[0] & 0x7fffffff) % 10**6)
fails = {}; mfa_fails = {}; used_codes = set(); tokens = {}; mails = {}; reset_req = {}; sessions = {}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj, cookie=None):
        b = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        if cookie: self.send_header("Set-Cookie", "sid=%s; HttpOnly; Path=/" % cookie)
        self.end_headers(); self.wfile.write(b)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try: return json.loads(self.rfile.read(n) or b"{}")
        except Exception: return {}
    def sid(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sid": return v
    def do_GET(self):
        path, _, q = self.path.partition("?"); qs = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
        if path == "/session":
            s = secrets.token_hex(16); sessions[s] = None; return self.send(200, {"ok": True}, s)
        if path == "/me":
            u = sessions.get(self.sid()); return self.send(200, {"user": u}) if u else self.send(401, {"error": "not logged in"})
        if path == "/_test/dump": return self.send(200, {"stored": USERS.get(qs.get("email", ""))})
        if path == "/_test/mail":
            t = mails.get(qs.get("email", "").replace("%40", "@")); return self.send(200 if t else 404, {"token": t})
        self.send(404, {})
    def do_POST(self):
        path, _, q = self.path.partition("?"); qs = dict(x.split("=", 1) for x in q.split("&") if "=" in x); d = self.body()
        email = str(d.get("email", "")).lower()
        if path == "/_test/advance": offset[0] += float(qs.get("s", 0)); return self.send(200, {"offset": offset[0]})
        if path == "/login":
            known = email in USERS
            with lock:
                if GOOD and fails.get(email, 0) >= 5: return self.send(429, {"error": "Too many attempts"})
            if not GOOD:
                if not known: return self.send(404, {"error": "Unknown user"})
                time.sleep(0.08)                                   # simulated: the expensive check only runs for a known user
                ok = check_pw(USERS[email], str(d.get("password", "")))
            else:
                ok = check_pw(USERS[email] if known else DUMMY, str(d.get("password", ""))) and known
            if not ok:
                with lock: fails[email] = fails.get(email, 0) + 1
                return self.send(401, {"error": "Wrong password" if not GOOD else "Email or password wrong"})
            fails[email] = 0
            sid = self.sid()
            if GOOD or not sid or sid not in sessions:             # bad: takes over an existing session ID (fixation)
                sid = secrets.token_hex(16)
                sessions[sid] = email; return self.send(200, {"ok": True}, sid)
            sessions[sid] = email; return self.send(200, {"ok": True})
        if path == "/mfa":
            code = str(d.get("code", ""))
            with lock:
                if GOOD and mfa_fails.get(email, 0) >= 5: return self.send(429, {"error": "Too many attempts"})
                valid = any(hmac.compare_digest(code, totp(now() + k * 30)) for k in (-1, 0))
                if valid and GOOD:
                    if (email, code) in used_codes: valid = False
                    else: used_codes.add((email, code))
                if not valid: mfa_fails[email] = mfa_fails.get(email, 0) + 1
            return self.send(200 if valid else 401, {"ok": valid})
        if path == "/reset/request":
            known = email in USERS
            if not known and not GOOD: return self.send(404, {"error": "Unknown email"})
            if GOOD:
                with lock:
                    recent = [t for t in reset_req.get(email, []) if now() - t < 3600]
                    if len(recent) >= 3: return self.send(429, {"error": "Too many requests"})
                    reset_req[email] = recent + [now()]
            if known:
                tok = secrets.token_urlsafe(32) if GOOD else "%06d" % (secrets.randbelow(10**6))
                tokens[tok] = (email, now(), False); mails[email] = tok
            return self.send(200, {"message": "If the account exists, an email has been sent."})
        if path == "/reset/confirm":
            t = tokens.get(str(d.get("token", "")))
            if not t: return self.send(400, {"error": "Token invalid"})
            em, ts, used = t
            if GOOD and (used or now() - ts > 900): return self.send(400, {"error": "Token invalid"})
            tokens[d["token"]] = (em, ts, True); USERS[em] = hash_pw(str(d.get("password", "x" * 12)))
            return self.send(200, {"ok": True})
        self.send(404, {})
class S(http.server.ThreadingHTTPServer): daemon_threads = True
S(("127.0.0.1", port), H).serve_forever()
