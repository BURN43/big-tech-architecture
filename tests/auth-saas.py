#!/usr/bin/env python3
# Auth test (only your own test server, never live). Usage: python3 auth-saas.py http://127.0.0.1:PORT
#   or selftest with fixture bad and good: python3 auth-saas.py selftest
# Expected endpoints (adjustable above): /login /mfa /reset/request /reset/confirm /session /me (see fixtures/auth_saas_server.py).
# Checks: enumeration (message + timing), login limit, password hash format, TOTP reuse + limit,
# reset token (single use, expiry, length, request limit), session fixation.
import socket, sys, json, time, statistics, urllib.request, urllib.error, hmac, hashlib, struct, subprocess, os, re
from wait_port import wait_port as wait_until_up
PW = "correct-horse-battery"; TOTP_SECRET = b"12345678901234567890"
def totp(t): h = hmac.new(TOTP_SECRET, struct.pack(">Q", int(t // 30)), hashlib.sha1).digest(); o = h[-1] & 15; return "%06d" % ((struct.unpack(">I", h[o:o+4])[0] & 0x7fffffff) % 10**6)
def run(base):
    def call(method, path, body=None, cookie=None):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **({"Cookie": "sid=" + cookie} if cookie else {})})
        t0 = time.time()
        try: r = urllib.request.urlopen(req, timeout=15); code, raw, hdr = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e: code, raw, hdr = e.code, e.read(), e.headers
        try: j = json.loads(raw)
        except Exception: j = {}
        m = re.search(r"sid=([0-9a-f]+)", hdr.get("Set-Cookie") or "")
        return code, j, time.time() - t0, (m.group(1) if m else None)
    res = []
    def rec(name, ok, evidence): ok = bool(ok); res.append(ok); print(f"{'ok   ' if ok else 'GAP  '} | {name} | {evidence}")
    # 1. Enumeration: message and status code
    a = call("POST", "/login", {"email": "alice@example.com", "password": "wrong"}); g = call("POST", "/login", {"email": "ghost@example.com", "password": "wrong"})
    rec("Login: same response for known/unknown account", a[0] == g[0] and a[1] == g[1], f"known {a[0]} {a[1]}; unknown {g[0]} {g[1]}")
    ra = call("POST", "/reset/request", {"email": "alice@example.com"}); rg = call("POST", "/reset/request", {"email": "ghost@example.com"})
    rec("Reset request: same response for known/unknown account", ra[0] == rg[0] and ra[1] == rg[1], f"known {ra[0]}; unknown {rg[0]}")
    # 2. Enumeration: timing (warm-up, then 7 alternating pairs, median)
    call("POST", "/login", {"email": "warmup@example.com", "password": "warmup"})
    tk, tu = [], []
    for i in range(7):
        tk.append(call("POST", "/login", {"email": "alice@example.com", "password": "wrong%d" % i})[2])
        tu.append(call("POST", "/login", {"email": "ghost%d@example.com" % i, "password": "wrong"})[2])
    tk, tu = statistics.median(tk), statistics.median(tu)
    rec("Login: response time independent of account existence", abs(tk - tu) < 0.05 + 0.25 * max(tk, tu), f"median known {tk:.3f}s, unknown {tu:.3f}s")
    # 3. Password hash format
    st = call("GET", "/_test/dump?email=bob@example.com")[1].get("stored", "")
    parts = st.split("$"); strong = parts[0] in ("argon2id", "bcrypt", "scrypt") or (parts[0] == "pbkdf2" and int(parts[1]) >= 600000)
    rec("Password stored with a slow, salted hash", strong, f"format: {parts[0]}" + (f" iterations={parts[1]}" if parts[0] == "pbkdf2" else ""))
    # 4. Brute force limit per account
    codes = [call("POST", "/login", {"email": "carol@example.com", "password": "wrong%d" % i})[0] for i in range(10)]
    rec("Login: lockout/limit after repeated failed attempts", 429 in codes, f"codes {codes}")
    # 5. TOTP
    c = totp(time.time()); first = call("POST", "/mfa", {"email": "bob@example.com", "code": c})[0]; second = call("POST", "/mfa", {"email": "bob@example.com", "code": c})[0]
    rec("TOTP: same code valid only once", first == 200 and second != 200, f"first {first}, second {second}")
    mc = [call("POST", "/mfa", {"email": "erin@example.com", "code": "%06d" % (i * 7919 % 10**6)})[0] for i in range(10)]
    rec("TOTP: limit on wrong codes", 429 in mc, f"codes {mc}")
    # 6. Reset token
    call("POST", "/reset/request", {"email": "dave@example.com"}); tok = call("GET", "/_test/mail?email=dave@example.com")[1].get("token", "")
    rec("Reset token long/random enough (at least 128 bits, so 22 characters or more)", len(tok) >= 22, f"length {len(tok)}")
    c1 = call("POST", "/reset/confirm", {"token": tok, "password": "new-password-123"})[0]; c2 = call("POST", "/reset/confirm", {"token": tok, "password": "attacker-password"})[0]
    rec("Reset token usable only once", c1 == 200 and c2 != 200, f"first use {c1}, second {c2}")
    call("POST", "/reset/request", {"email": "dave@example.com"}); tok2 = call("GET", "/_test/mail?email=dave@example.com")[1].get("token", "")
    call("POST", "/_test/advance?s=3600"); c3 = call("POST", "/reset/confirm", {"token": tok2, "password": "late-password-123"})[0]
    rec("Reset token expires (test: after 1 hour)", c3 != 200, f"use after 3600 s: {c3}")
    rc = [call("POST", "/reset/request", {"email": "erin@example.com"})[0] for _ in range(6)]
    rec("Reset requests limited per account", 429 in rc, f"codes {rc}")
    # 7. Session fixation
    sid0 = call("GET", "/session")[3]
    lg = call("POST", "/login", {"email": "bob@example.com", "password": PW}, cookie=sid0)
    old = call("GET", "/me", cookie=sid0)[0]
    rec("Session ID renewed after login (fixation)", lg[0] == 200 and lg[3] and lg[3] != sid0 and old == 401, f"login {lg[0]}, new ID {'yes' if lg[3] and lg[3] != sid0 else 'no'}, old ID afterwards /me = {old}")
    print("RESULT: ok" if all(res) else f"RESULT: gap ({res.count(False)} of {len(res)} checks)")
    return all(res)
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
def wait_port(port):
    # The good fixture computes PBKDF2 hashes at startup; 30 s avoids flakes on a busy machine.
    if not wait_until_up(port, 30): raise SystemExit("Fixture does not start")
def selftest():
    d = os.path.dirname(os.path.abspath(__file__)); out = {}
    for mode, port in (("bad", free_port()), ("good", free_port())):
        p = subprocess.Popen([sys.executable, d + "/fixtures/auth_saas_server.py", mode, str(port)])
        try:
            wait_port(port); print(f"--- Fixture {mode} (Port {port})"); out[mode] = run(f"http://127.0.0.1:{port}")
        finally: p.terminate()
    ok = (not out["bad"]) and out["good"]
    print("SELFTEST:", "ok (bad = gap, good = ok)" if ok else "FAILED"); sys.exit(0 if ok else 1)
if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest": selftest()
    elif len(sys.argv) > 1: sys.exit(0 if run(sys.argv[1].rstrip("/")) else 1)
    else: print(__doc__); sys.exit(2)
