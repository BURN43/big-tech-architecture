#!/usr/bin/env python3
# Test of the subscription state machine (webhooks out of order, duplicates, event before the data, period end, dunning, proration) against YOUR OWN test server
# (contract: fixtures/billing_server.py). Usage: python3 billing-webhooks.py http://127.0.0.1:PORT   |   python3 billing-webhooks.py selftest
import sys, os, socket, json, time, subprocess, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
def check(base, wait=10):   # wait: seconds the server gets to catch up on an open event
    def call(method, path, obj=None):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else None)
        try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e: return e.code, {}
    ev = lambda i, t, sub, status=None: call("POST", "/webhook", {"id": i, "type": t, "sub": sub, "snapshot": {"status": status} if status else {}})
    gaps = []
    # 1. Order: provider truth = canceled; "past_due" event (older) arrives AFTER the "canceled" event
    call("POST", "/provider/set", {"sub": "s1", "status": "canceled", "cancel_at_period_end": False, "period_end": 0})
    ev("e2", "subscription.deleted", "s1", "canceled"); ev("e1", "subscription.updated", "s1", "past_due")
    if call("GET", "/sub/s1")[1].get("status") != "canceled": gaps.append("status falls back from canceled when an older event arrives later")
    # 2. Duplicate: same event ID twice
    call("POST", "/provider/set", {"sub": "s2", "status": "active", "cancel_at_period_end": False, "period_end": 2000})
    ev("e3", "subscription.updated", "s2", "active"); ev("e4", "invoice.paid", "s2"); ev("e4", "invoice.paid", "s2")
    if call("GET", "/sub/s2")[1].get("paid_count") != 1: gaps.append("invoice.paid delivered twice counts twice (event ID is not stored)")
    # 3. invoice.paid before subscription.created
    call("POST", "/provider/set", {"sub": "s3", "status": "active", "cancel_at_period_end": False, "period_end": 2000})
    ev("e5", "invoice.paid", "s3")
    if call("GET", "/sub/s3")[0] != 200: gaps.append("invoice.paid for a still unknown subscription is lost (no reload from the provider)")
    # 3b. The event arrives before the provider API knows the subscription. After a 2xx answer the provider does not send it again,
    #     so the server must catch up on its own (up to `wait` seconds). After an error answer the test delivers the same event again, as a provider does.
    code = ev("e9", "invoice.paid", "s6")[0]
    call("POST", "/provider/set", {"sub": "s6", "status": "active", "cancel_at_period_end": False, "period_end": 2000})
    end = time.time() + wait
    while time.time() < end:
        if not 200 <= code < 300: code = ev("e9", "invoice.paid", "s6")[0]
        if call("GET", "/sub/s6")[1].get("status") == "active": break
        time.sleep(0.2)
    ev("e9", "invoice.paid", "s6")   # late duplicate: must neither help nor count twice
    s6 = call("GET", "/sub/s6")[1]
    if s6.get("status") != "active" or not call("GET", "/access/s6?at=1")[1].get("access"):
        gaps.append("event answered with 2xx before the provider knew the subscription is lost for good (customer paid, no access)")
    elif s6.get("paid_count") != 1: gaps.append(f"late processed invoice.paid counted {s6.get('paid_count')} times instead of once")
    # 4. Cancellation at period end: access until then
    call("POST", "/provider/set", {"sub": "s4", "status": "active", "cancel_at_period_end": True, "period_end": 1000})
    ev("e6", "subscription.updated", "s4", "active")
    if not call("GET", "/access/s4?at=900")[1].get("access"): gaps.append("access ends at once on cancellation at period end (paid time is forfeited)")
    if call("GET", "/access/s4?at=1100")[1].get("access"): gaps.append("access continues after the period end")
    # 5. Dunning: past_due keeps access (grace), unpaid does not
    call("POST", "/provider/set", {"sub": "s5", "status": "past_due", "cancel_at_period_end": False, "period_end": 2000}); ev("e7", "invoice.payment_failed", "s5", "past_due")
    if not call("GET", "/access/s5?at=1")[1].get("access"): gaps.append("past_due blocks at once (no grace period during retries)")
    call("POST", "/provider/set", {"sub": "s5", "status": "unpaid", "cancel_at_period_end": False, "period_end": 2000}); ev("e8", "subscription.updated", "s5", "unpaid")
    if call("GET", "/access/s5?at=1")[1].get("access"): gaps.append("unpaid (retries exhausted) still has access")
    # 6. Proration: 1000 -> 3000 cents, 15 of 30 days left -> 1000 cents; 1001->1002 at 1/3 -> rounding
    c = call("GET", "/preview?old=1000&new=3000&days_left=15&period=30")[1].get("charge_cents")
    if c != 1000: gaps.append(f"proration wrong: {c} cents instead of 1000")
    c = call("GET", "/preview?old=0&new=100&days_left=1&period=3")[1].get("charge_cents")
    if c != 33: gaps.append(f"rounding to whole cents wrong: {c} instead of 33")
    return gaps
def report(gaps):
    print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); return not gaps
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
def wait_port(port):
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); return
        except OSError: time.sleep(0.05)
    sys.exit("Fixture does not start")
def one(mode):
    p = free_port(); srv = subprocess.Popen([sys.executable, os.path.dirname(os.path.abspath(__file__)) + "/fixtures/billing_server.py", mode, str(p)])
    try: wait_port(p); return check(f"http://127.0.0.1:{p}", wait=4)   # the bundled worker runs every 0.1 s
    finally: srv.terminate()
def selftest():
    modes = ("bad", "lost", "good"); res = {}
    with ThreadPoolExecutor(3) as pool: found = list(pool.map(one, modes))
    for m, gaps in zip(modes, found): print("==", m); res[m] = report(gaps)
    # "lost" has exactly one flaw, so exactly one finding is expected
    if len(found[1]) != 1: res["lost"] = True
    ok = not res["bad"] and not res["lost"] and res["good"]; print("SELFTEST:", "ok (bad and lost detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 2)
if __name__ == "__main__":
    if sys.argv[1] == "selftest": selftest()
    else: sys.exit(0 if report(check(sys.argv[1].rstrip("/"))) else 1)
