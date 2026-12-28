#!/usr/bin/env python3
# Secrets test (local only). Usage: python3 secrets-config.py URL        (your own test app, endpoints see entry)
#                                or: python3 secrets-config.py selftest  (starts fixture bad and good itself)
# Checks: (1) secrets in the client bundle/log (gitleaks + own patterns), (2) /.env reachable,
#        (3) rotation without outage (old key still valid after /rotate, invalid after /revoke-old),
#        (4) least privilege (integration key must not reach /admin).
import sys, os, socket, random, re, json, subprocess, tempfile, shutil, time, urllib.request, urllib.error
def call(base, method, path, hdr=None):
    req = urllib.request.Request(base + path, method=method, headers=hdr or {}, data=b"" if method == "POST" else None)
    try:
        r = urllib.request.urlopen(req, timeout=3); return r.status, r.read().decode()
    except urllib.error.HTTPError as e: return e.code, ""
PATTERNS = [r"sk_live_[0-9A-Za-z]{10,}", r"ghp_[0-9A-Za-z]{30,}", r"AKIA[0-9A-Z]{16}", r"://[^/\s:@]+:(?!\[REDACTED\])[^/\s@]{4,}@",
            r"[Bb]earer\s+(?!\[REDACTED\])[A-Za-z0-9._-]{20,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"]
def scan(base):
    d = tempfile.mkdtemp(); hits = []
    for name, path in (("bundle.js", "/static/app.js"), ("app.log", "/app.log")):
        s, body = call(base, "GET", path)
        open(os.path.join(d, name), "w").write(body)
        for p in PATTERNS:
            if re.search(p, body): hits.append(f"{name}: pattern {p[:18]}")
    if shutil.which("gitleaks"):
        r = subprocess.run(["gitleaks", "dir", d, "--no-banner", "--redact", "-f", "json", "-r", "-"], capture_output=True, text=True)
        try:
            for f in json.loads(r.stdout or "[]"): hits.append(f"gitleaks {f['RuleID']} in {os.path.basename(f['File'])}")
        except ValueError: pass
    shutil.rmtree(d); return hits
def check(base):
    gaps = []
    h = scan(base)
    if h: gaps.append("secret in bundle/log: " + "; ".join(sorted(set(h))))
    s, _ = call(base, "GET", "/.env")
    if s == 200: gaps.append("/.env publicly readable")
    s, _ = call(base, "GET", "/admin", {"X-Key": "key-v1"})
    if s == 200: gaps.append("integration key reaches /admin (rights too broad)")
    call(base, "POST", "/rotate")
    s, _ = call(base, "GET", "/read", {"X-Key": "key-v1"})
    if s != 200: gaps.append("immediate 401 for the old key after rotation (no overlap window, running callers fail)")
    s, _ = call(base, "GET", "/read", {"X-Key": "key-v2"})
    if s != 200: gaps.append("new key does not work")
    call(base, "POST", "/revoke-old")
    s, _ = call(base, "GET", "/read", {"X-Key": "key-v1"})
    if s == 200: gaps.append("old key still valid after revocation")
    print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); return not gaps
def start(fixture, mode, n=1):
    """Start the fixture on a random free port (n consecutive ports) so that parallel runs do not collide."""
    for _ in range(10):
        port = random.randrange(20000, 48000); ports = range(port, port + n)
        if any(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in ports): continue
        proc = subprocess.Popen([sys.executable, f"{os.path.dirname(os.path.abspath(__file__))}/fixtures/{fixture}", mode, str(port)], stderr=subprocess.DEVNULL)
        for _ in range(100):
            time.sleep(0.1)
            if proc.poll() is not None: break   # port taken in the meantime: try again
            if all(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in ports): return proc, port
        proc.kill()
    raise SystemExit("Fixture does not start")
if sys.argv[1] == "selftest":
    res = {}
    for m in ("bad", "good"):
        p, port = start("secrets_server.py", m); print(f"--- {m}")
        try: res[m] = check(f"http://127.0.0.1:{port}")
        finally: p.kill()
    ok = (not res["bad"]) and res["good"]
    print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 1)
sys.exit(0 if check(sys.argv[1].rstrip("/")) else 1)
