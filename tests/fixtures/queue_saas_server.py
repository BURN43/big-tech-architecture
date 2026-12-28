# Fixture for background jobs in operation. Usage: python3 queue_saas_server.py bad|good PORT   (local only, Python standard library)
# POST /jobs?type=ok|slow|poison&id=ID creates a job. GET /jobs/ID shows attempts (timestamps), state, effects.
# GET /stats shows counters and backlog metrics. Two workers, visibility timeout 0.5 s (as in SQS/Sidekiq-like queues).
# Job types: ok = effect at once; slow = needs 1.0 s (longer than the visibility timeout -> second delivery);
#            poison = always throws an error.
# bad : failed jobs are repeated at once and without limit at the head of the queue (no backoff, no upper limit,
#       no dead letter store), effect without idempotency protection, no backlog metric.
# good: backoff 0.2 s * 2^(n-1) with a random share (jitter), at most 5 attempts, then dead letter store; effect idempotent
#       (at most once per job ID); /stats with depth and oldest_age_s.
import http.server, sys, json, time, threading, random
mode, port = sys.argv[1], int(sys.argv[2]); GOOD = mode == "good"
VIS, MAXTRY, BASE = 0.5, 5, 0.2
lock = threading.Lock(); jobs = {}; seq = [0]
def now(): return time.time()
def due_job():
    with lock:
        t = now(); c = [j for j in jobs.values() if j["state"] in ("queued", "retry") and j["run_at"] <= t]
        for j in jobs.values():                                   # visibility timeout: job counts as lost and becomes visible again
            if j["state"] == "inflight" and j["deadline"] < t: j["state"] = "queued"; j["run_at"] = t; c.append(j)
        if not c: return None
        j = min(c, key=lambda x: x["seq"]); j["state"] = "inflight"; j["deadline"] = t + VIS; j["attempts"].append(round(t, 3)); return j
def work():
    while True:
        j = due_job()
        if not j: time.sleep(0.01); continue
        try:
            if j["type"] == "poison": raise RuntimeError("broken message")
            if j["type"] == "slow": time.sleep(1.0)
            with lock:
                if GOOD and j["effects"] >= 1: j["state"] = "done"; continue          # idempotent: effect only once
                j["effects"] += 1; j["state"] = "done"
        except Exception:
            with lock:
                n = len(j["attempts"])
                if not GOOD: j["state"] = "retry"; j["run_at"] = now(); time.sleep(0.001)   # bad: again at once, without end
                elif n >= MAXTRY: j["state"] = "dead"
                else: j["state"] = "retry"; j["run_at"] = now() + BASE * 2 ** (n - 1) * random.uniform(0.5, 1.0)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        p, _, q = self.path.partition("?"); qs = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
        if p == "/jobs":
            with lock:
                seq[0] += 1; jobs[qs["id"]] = {"id": qs["id"], "type": qs.get("type", "ok"), "state": "queued", "run_at": now(), "seq": seq[0], "attempts": [], "effects": 0, "enq": now()}
            return self.send(202, {"ok": True})
        self.send(404, {})
    def do_GET(self):
        if self.path.startswith("/jobs/"):
            j = jobs.get(self.path[6:]); return self.send(200, {k: j[k] for k in ("state", "attempts", "effects")}) if j else self.send(404, {})
        if self.path == "/stats":
            with lock:
                t = now(); w = [j for j in jobs.values() if j["state"] in ("queued", "retry")]
                s = {"processed": sum(1 for j in jobs.values() if j["state"] == "done")}
                if GOOD: s.update(depth=len(w), oldest_age_s=round(max([t - j["enq"] for j in w] or [0]), 2), dead=sum(1 for j in jobs.values() if j["state"] == "dead"))
            return self.send(200, s)
        self.send(404, {})
class S(http.server.ThreadingHTTPServer): daemon_threads = True
for _ in range(2): threading.Thread(target=work, daemon=True).start()
S(("127.0.0.1", port), H).serve_forever()
