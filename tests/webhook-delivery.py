#!/usr/bin/env python3
# Webhook receiver test (local only). Plays the sender (pattern: Twilio): short read timeout, retry with the same
# idempotency token, unordered status callbacks, unknown extra field.
# Usage: python3 webhook-delivery.py URL_UP_TO_THE_FOLDER (…/status lies below it) | selftest
# Checks: (1) fast acknowledgement (<= 1 s), (2) retry after a timeout triggers the side effect only once,
# (3) "delivered" arrived before "sent" -> final state stays delivered, (4) extra field does not lead to 5xx.
import sys, os, socket, random, json, subprocess, time, urllib.request, urllib.parse, urllib.error
def send(base, sid, status, token, extra=None, timeout=1.0):
    d = {"MessageSid": sid, "MessageStatus": status, **(extra or {})}
    req = urllib.request.Request(base + "/status", data=urllib.parse.urlencode(d).encode(), headers={"I-Twilio-Idempotency-Token": token})
    t = time.time()
    try: return urllib.request.urlopen(req, timeout=timeout).status, time.time() - t
    except urllib.error.HTTPError as e: return e.code, time.time() - t
    except Exception: return 0, time.time() - t     # timeout = sender sees a failure and retries
def state(base, sid): return json.loads(urllib.request.urlopen(f"{base}/state?sid={sid}", timeout=5).read())
def check(base):
    gaps = []; urllib.request.urlopen(urllib.request.Request(base + "/reset", data=b"", method="POST"), timeout=3)
    c, dt = send(base, "SM1", "delivered", "tok-1")
    if c == 0 or dt > 1.0: gaps.append(f"no acknowledgement within 1 s (status {c}, {dt:.1f}s): work runs before the response, sender retries")
    if c == 0: send(base, "SM1", "delivered", "tok-1", timeout=5)      # retry with the same token
    time.sleep(2); n = state(base, "SM1")["side_effects"]
    if n != 1: gaps.append(f"side effect {n}x instead of 1x after a retry (no deduplication via idempotency token)")
    send(base, "SM2", "delivered", "tok-2", timeout=5); send(base, "SM2", "sent", "tok-3", timeout=5); time.sleep(1.5)
    s = state(base, "SM2")["status"]
    if s != "delivered": gaps.append(f"order: final state '{s}' instead of 'delivered' (older status that arrived later overwrites)")
    c, _ = send(base, "SM3", "sent", "tok-4", {"NewField": "1"}, timeout=5)
    if c >= 500 or c == 0: gaps.append(f"unknown extra field -> status {c} (sender may add fields)")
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
        p, port = start("webhook_receiver_server.py", m); print(f"--- {m}")
        try: res[m] = check(f"http://127.0.0.1:{port}")
        finally: p.kill()
    ok = (not res["bad"]) and res["good"]; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 1)
sys.exit(0 if check(sys.argv[1].rstrip("/")) else 1)
