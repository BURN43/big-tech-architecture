#!/usr/bin/env python3
# Test of uploads/signed URLs against YOUR OWN local test server (contract: see fixtures/uploads_server.py).
# Usage: python3 uploads.py http://127.0.0.1:PORT   |   python3 uploads.py selftest
import sys, os, socket, random, json, time, subprocess, urllib.request, urllib.error, urllib.parse
def run(base):
    def call(method, path, tenant, data=None, headers=None):
        h = {"X-Tenant": tenant}; h.update(headers or {})
        req = urllib.request.Request(base + path, method=method, data=data, headers=h)
        try: r = urllib.request.urlopen(req, timeout=3); return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, b""
    up = lambda t, name, body: call("PUT", "/upload", t, body, {"X-Filename": name})
    gaps = []
    PNG = b"\x89PNG" + b"0" * 50
    s, b = up("A", "ok.png", PNG); keyA = json.loads(b)["key"] if s == 200 else None
    if not keyA: gaps.append("valid upload is rejected (test not meaningful)"); keyA = "A/none"
    if up("A", "evil.php", b"<?php ?>")[0] == 200: gaps.append("extension .php accepted")
    if up("A", "fake.png", b"MZ" + b"0" * 50)[0] == 200: gaps.append("content does not match the extension (magic bytes), accepted anyway")
    if up("A", "big.png", PNG + b"0" * 5000)[0] == 200: gaps.append("size limit missing (5 KB accepted, limit of the fixture 2 KB)")
    if up("A", "virus.png", PNG + b"FAKE-VIRUS-TEST-MARKER")[0] == 200: gaps.append("virus scan missing (test marker accepted)")
    up("B", "b.png", PNG)
    s, b = up("A", "../B/pwn.png", PNG)
    s, kb = call("GET", "/debug/keys", "A"); keys = json.loads(kb)
    if any(k.startswith("B/") and "pwn" in k for k in keys) or (s == 200 and any(".." in k for k in keys)): gaps.append("path traversal: file ends up in the prefix of another tenant")
    if any(not k.startswith(("A/", "B/")) for k in keys): gaps.append("keys outside the tenant prefixes")
    s, kb = call("GET", "/debug/keys", "A"); bkey = next((k for k in json.loads(kb) if k.startswith("B/")), None)
    if bkey:
        s, sb = call("GET", "/sign?key=" + urllib.parse.quote(bkey), "A")
        if s == 200: gaps.append("tenant A gets a signed URL for the prefix of tenant B")
    s, sb = call("GET", "/sign?key=" + urllib.parse.quote(keyA), "A")
    if s == 200:
        url = json.loads(sb)["url"]; q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        if int(q["exp"]) - time.time() > 900: gaps.append("signed URL is valid for longer than 15 minutes")
        if call("GET", url, "")[0] != 200: gaps.append("valid signed URL does not work (test not meaningful)")
        q2 = dict(q); q2["exp"] = str(int(q["exp"]) + 99999)
        if call("GET", "/dl?" + urllib.parse.urlencode(q2), "")[0] == 200: gaps.append("expiry can be extended without a new signature (exp not signed)")
    s, sb = call("GET", "/sign?key=" + urllib.parse.quote(keyA) + "&ttl=-5", "A")
    if s == 200 and call("GET", json.loads(sb)["url"], "")[0] == 200: gaps.append("expired signed URL is still served")
    if call("GET", "/public/" + urllib.parse.quote(keyA), "")[0] == 200: gaps.append("file publicly readable without a signature")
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
def selftest():
    res = {}
    for m in ("bad", "good"):
        srv, p = start("uploads_server.py", m)
        try: print("==", m); res[m] = run(f"http://127.0.0.1:{p}")
        finally: srv.terminate()
    ok = (not res["bad"]) and res["good"]; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 2)
if __name__ == "__main__":
    if sys.argv[1] == "selftest": selftest()
    else: sys.exit(0 if run(sys.argv[1].rstrip("/")) else 1)
