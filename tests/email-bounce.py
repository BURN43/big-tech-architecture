#!/usr/bin/env python3
# Test of the sending logic: idempotency, bounce/complaint suppression, unsubscribe headers. ONLY against your own test server (fixtures/mail_server.py).
# Usage: python3 email-bounce.py http://127.0.0.1:PORT   |   python3 email-bounce.py selftest
import sys, os, socket, json, time, subprocess, urllib.request
def run(base):
    def call(method, path, obj=None):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else None)
        r = urllib.request.urlopen(req, timeout=3); return json.loads(r.read() or b"{}")
    sent = lambda to: [m for m in call("GET", "/debug/sent") if m["to"] == to]
    gaps = []
    call("POST", "/send", {"to": "a@example.test", "key": "order-1-confirm", "subject": "x"}); call("POST", "/send", {"to": "a@example.test", "key": "order-1-confirm", "subject": "x"})
    if len(sent("a@example.test")) != 1: gaps.append("same idempotency key twice -> %d emails (retry sends twice)" % len(sent("a@example.test")))
    call("POST", "/send", {"to": "h@example.test", "key": "k1"}); call("POST", "/webhook/bounce", {"type": "hard", "email": "h@example.test"})
    call("POST", "/send", {"to": "h@example.test", "key": "k2"})
    if len(sent("h@example.test")) != 1: gaps.append("sent to the same address again after a hard bounce")
    call("POST", "/send", {"to": "c@example.test", "key": "k3"}); call("POST", "/webhook/bounce", {"type": "complaint", "email": "C@example.test"})
    call("POST", "/send", {"to": "c@example.test", "key": "k4"})
    if len(sent("c@example.test")) != 1: gaps.append("sent again after a spam complaint (also mind upper/lower case)")
    call("POST", "/send", {"to": "s@example.test", "key": "k5"}); call("POST", "/webhook/bounce", {"type": "soft", "email": "s@example.test"})
    call("POST", "/send", {"to": "s@example.test", "key": "k6"})
    if len(sent("s@example.test")) != 2: gaps.append("soft bounce blocks the address at once (too strict: mailbox is only full)")
    call("POST", "/send", {"to": "m@example.test", "key": "k7", "marketing": True})
    m = sent("m@example.test")[0]["headers"]
    if "List-Unsubscribe" not in m or "List-Unsubscribe-Post" not in m: gaps.append("marketing email without List-Unsubscribe + List-Unsubscribe-Post (One-Click)")
    print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); return not gaps
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
def wait_port(port):
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); return
        except OSError: time.sleep(0.05)
    sys.exit("Fixture does not start")
def selftest():
    here = os.path.dirname(os.path.abspath(__file__)); res = {}
    for m in ("bad", "good"):
        p = free_port(); srv = subprocess.Popen([sys.executable, here + "/fixtures/mail_server.py", m, str(p)])
        try: wait_port(p); print("==", m); res[m] = run(f"http://127.0.0.1:{p}")
        finally: srv.terminate()
    ok = (not res["bad"]) and res["good"]; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 2)
if __name__ == "__main__":
    if sys.argv[1] == "selftest": selftest()
    else: sys.exit(0 if run(sys.argv[1].rstrip("/")) else 1)
