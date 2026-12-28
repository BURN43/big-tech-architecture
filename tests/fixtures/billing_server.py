# Fixture for a subscription state machine via webhook. Usage: python3 billing_server.py bad|lost|good PORT   (local only, no real payment provider)
# POST /provider/set {"sub","status","cancel_at_period_end","period_end"}  = "truth" at the provider (state of the provider API)
# POST /webhook {"id","type","sub","snapshot":{"status",...}}   types: subscription.updated, subscription.deleted, invoice.paid, invoice.payment_failed
# GET /sub/<id>   GET /access/<id>?at=TIME   GET /preview?old=&new=&days_left=&period=   (proration in whole cents)
# bad : takes the snapshot of the event that ARRIVED last (old events overwrite newer ones), counts duplicate event IDs twice,
#       ignores invoice.paid for an unknown subscription, removes access at once on cancel_at_period_end, still allows "unpaid",
#       proration charges the full new price.
# lost: like good, but marks the event ID as done BEFORE the subscription could be loaded. If the provider does not know it yet, the event is
#       answered with 200 and never processed, and a redelivery counts as a duplicate.
# good: event is stored as "open" first, answered with 200, and marked as done only after it was processed. A worker retries open events
#       (a real one needs a database table instead of memory, growing pauses and an alert for old open events). Duplicate = do nothing. State is reloaded from the provider instead of trusting the event content
#       (Stripe advises event IDs plus retrieval via API), unknown subscription is reloaded, access until period_end, access only for active/trialing/past_due,
#       "canceled" is a final state, proration = difference * days left / period, rounded half up.
import http.server, sys, json, threading, time, urllib.parse
mode, port = sys.argv[1], int(sys.argv[2]); TRUTH = {}; SUBS = {}; DONE = set(); OPEN = {}; LOCK = threading.Lock()
def now_state(sub):
    return SUBS.setdefault(sub, {"status": "none", "paid_count": 0, "cancel_at_period_end": False, "period_end": 0})
def sync(sub):
    t = TRUTH.get(sub)
    if t:
        s = now_state(sub)
        if s["status"] == "canceled": return
        s.update({k: t[k] for k in ("status", "cancel_at_period_end", "period_end") if k in t})
def process(d):   # True = done, False = the provider does not know the subscription yet, keep the event open
    sub = d["sub"]
    if sub not in TRUTH: return False
    sync(sub)
    if d["type"] == "invoice.paid" and now_state(sub)["status"] == "active": now_state(sub)["paid_count"] += 1
    return True
def work_off(event_id):   # call with LOCK held, so the worker and a redelivery never process the same event twice
    if event_id in OPEN and process(OPEN[event_id]): DONE.add(event_id); del OPEN[event_id]
def worker():
    while True:
        time.sleep(0.1)
        with LOCK:
            for i in list(OPEN): work_off(i)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def do_POST(self):
        d = self.body()
        if self.path == "/provider/set": TRUTH[d["sub"]] = d; return self.r(200, {})
        if self.path == "/webhook":
            sub = d["sub"]
            if mode in ("good", "lost"):
                with LOCK:
                    if d["id"] in DONE: return self.r(200, {"dup": True})
                    if mode == "lost": DONE.add(d["id"]); process(d)
                    else: OPEN.setdefault(d["id"], d); work_off(d["id"])
                return self.r(200, {})
            if d["type"] == "invoice.paid":
                if sub in SUBS: SUBS[sub]["paid_count"] += 1
                return self.r(200, {})
            s = now_state(sub); snap = d.get("snapshot", {}); s.update(snap); return self.r(200, {})
        self.r(404, {})
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        if u.path.startswith("/sub/"):
            s = SUBS.get(u.path[5:]); return self.r(200 if s else 404, s or {})
        if u.path.startswith("/access/"):
            s = SUBS.get(u.path[8:]); at = float(q.get("at", 0))
            if not s: return self.r(200, {"access": False})
            if mode == "bad":
                return self.r(200, {"access": s["status"] in ("active", "trialing", "past_due", "unpaid") and not s["cancel_at_period_end"]})
            if s["status"] in ("active", "trialing", "past_due"): return self.r(200, {"access": (not s["cancel_at_period_end"]) or at < s["period_end"]})
            return self.r(200, {"access": False})
        if u.path == "/preview":
            o, n, dl, p = int(q["old"]), int(q["new"]), int(q["days_left"]), int(q["period"])
            if mode == "bad": return self.r(200, {"charge_cents": n})
            num = (n - o) * dl; return self.r(200, {"charge_cents": (2 * num + p) // (2 * p) if num >= 0 else -((2 * -num + p) // (2 * p))})
        self.r(404, {})
if mode == "good": threading.Thread(target=worker, daemon=True).start()
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
