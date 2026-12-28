#!/usr/bin/env python3
"""Capacity: Little's law, spare instances, connection limit, queue drain time, and a small load test with a fixed arrival rate.
  capacity-math.py selftest
  capacity-math.py plan [FILE.json] [key=value ...]     calculate with your own numbers, keys below
  capacity-math.py measure URL [--rates=10,20,40] [--seconds=3] [--p95=300]    GET against YOUR local app (127.0.0.1 only)
       requests start on a clock, not after the last answer; time counts from the planned start. At most 200 per second, 60 s in total.

Keys for plan (rates per second, times in seconds):
  peak_rps, growth (1.5 = 50 percent more), latency_s (mean, measured under load)
  instances, spare (how many may fail, default 1), slots (requests in parallel per instance), target (used share, default 0.7)
  break_rps (rate at which ONE instance broke in your load test)
  processes, pool, surge (extra instances during a deployment, default 0), max_instances (autoscaling limit, default instances),
  other_connections, max_connections, reserved (default 3)     database; use the pooler's limit if there is one
  db_time_s (how long one request holds a connection)
  backlog, arrive_rps, drain_rps, drain_limit_s                queue after an outage
Exit 0 = ok, 1 = gap, 2 = unclear (a number is missing or the measurement is not usable)."""
import http.client, json, math, os, socket, subprocess, sys, threading, time
from urllib.parse import urlsplit
from sec_helpers import LOCAL, Check, against_server, selftest, unclear

KEYS = {"peak_rps", "growth", "latency_s", "instances", "spare", "slots", "target", "break_rps", "processes", "pool", "surge", "max_instances",
        "other_connections", "max_connections", "reserved", "db_time_s", "backlog", "arrive_rps", "drain_rps", "drain_limit_s"}
MAY_BE_ZERO = {"spare", "surge", "other_connections", "reserved", "backlog", "arrive_rps"}


class Unclear(Exception):
    pass


def ceil(x):
    return math.ceil(x - 1e-9)                        # 0.1 + 0.2 must not cost an extra instance


def in_flight(rate, latency):
    """Little's law: mean number in the system = arrival rate x mean time in the system."""
    return rate * latency


def instances_needed(rate, per_instance, spare):
    return ceil(rate / per_instance) + spare


def plan(d):
    """-> (Check, lines, missing keys)"""
    for k, v in d.items():
        if k not in KEYS:
            raise Unclear("unknown key " + str(k))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or (v == 0 and k not in MAY_BE_ZERO):
            raise Unclear("%s must be a positive number" % k)
    p, lines, missing = Check(), [], []

    def has(*keys):
        m = [k for k in keys if k not in d]
        missing.extend(k for k in m if k not in missing)
        return not m

    spare, target = d.get("spare", 1), d.get("target", 0.7)
    if target > 1:
        raise Unclear("target is a share between 0 and 1")
    if has("peak_rps", "growth"):
        rate = d["peak_rps"] * d["growth"]
        if has("instances"):
            left = d["instances"] - spare
            if has("latency_s", "slots"):
                need = in_flight(rate, d["latency_s"])
                room = max(left, 0) * d["slots"] * target
                lines.append("in parallel: %.4g/s x %.4g s = %.4g; room after %g failed: %.4g" % (rate, d["latency_s"], need, spare, room))
                p.expect(need <= room + 1e-9, "too few slots: %.4g requests in parallel, room for %.4g after %g failed instances. Needed: %d instances"
                         % (need, room, spare, instances_needed(need, d["slots"] * target, spare)))
            if has("break_rps"):
                need = instances_needed(rate, d["break_rps"] * target, spare)
                lines.append("tested limit: %.4g/s at %.4g/s per instance x %.2g + %g spare = %d instances" % (rate, d["break_rps"], target, spare, need))
                p.expect(d["instances"] >= need, "tested limit: %d instances needed, %g planned" % (need, d["instances"]))
        if has("db_time_s", "instances", "pool"):
            left = max(d["instances"] - spare, 0) * d.get("processes", 1) * d["pool"]
            need = in_flight(rate, d["db_time_s"])
            lines.append("database pool: %.4g connections busy, %.4g available" % (need, left))
            p.expect(need <= left * target + 1e-9, "pool too small or queries too slow: %.4g connections busy on average, %.4g x %.2g usable" % (need, left, target))
    if has("instances", "processes", "pool", "max_connections"):
        most = max(d["instances"], d.get("max_instances", 0)) + d.get("surge", 0)
        total = most * d["processes"] * d["pool"] + d.get("other_connections", 0)
        limit = d["max_connections"] - d.get("reserved", 3)
        lines.append("connections: %g x %g x %g + %g = %g, limit %g" % (most, d["processes"], d["pool"], d.get("other_connections", 0), total, limit))
        p.expect(total <= limit, "connection limit: %g possible connections, only %g allowed" % (total, limit))
    if any(k in d for k in ("backlog", "drain_rps", "arrive_rps")) and has("backlog", "arrive_rps", "drain_rps", "drain_limit_s"):
        spare_rate = d["drain_rps"] - d["arrive_rps"]
        t = d["backlog"] / spare_rate if spare_rate > 0 else math.inf
        lines.append("backlog: %g jobs at %g/s spare = %.4g s" % (d["backlog"], spare_rate, t))
        p.expect(t <= d["drain_limit_s"], "backlog %s, limit %g s" % ("is empty after %.4g s" % t if t < math.inf else "never gets empty", d["drain_limit_s"]))
    return p, lines, missing


# ---------------------------------------------------------------- measure
def step(url, rate, seconds, timeout=5):
    """Open model: request i starts at i/rate, no matter how slow the answers are."""
    u, n = urlsplit(url), max(int(rate * seconds), 1)
    path = (u.path or "/") + ("?" + u.query if u.query else "")
    way = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    out, start = [None] * n, time.perf_counter() + 0.05

    def one(i):
        due = start + i / rate
        time.sleep(max(0, due - time.perf_counter()))
        late, code = time.perf_counter() - due, 0
        c = way(u.hostname, u.port, timeout=timeout)
        try:
            c.request("GET", path); r = c.getresponse(); r.read(); code = r.status
        except (OSError, http.client.HTTPException):
            pass
        finally:
            c.close()
        end = time.perf_counter()
        out[i] = (code, end - due, late, due - start, end - start)

    threads = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(n)]
    for t in threads: t.start()
    for t in threads: t.join()
    times = sorted(x[1] for x in out)
    span = max(x[4] for x in out)
    mean = sum(times) / n
    half = n // 2 or 1                                # a growing queue: the second half waits longer than the first
    first, second = (sum(x[1] for x in part) / len(part) for part in (out[:half], out[half:] or out))
    return dict(rate=rate, p95=times[ceil(0.95 * n) - 1], mean=mean, errors=sum(not 200 <= x[0] < 400 for x in out) / n, done=n / span,
                late=sorted(x[2] for x in out)[ceil(0.95 * n) - 1], parallel=in_flight(n / span, mean), grows=second > 2 * first and second - first > 0.05,
                refused=all(x[0] == 0 for x in out), codes={x[0] for x in out})


def measure(url, rates, seconds, p95, show=True):
    p, last_ok = Check(), None
    for rate in rates:
        r = step(url, rate, seconds)
        if r["refused"]:
            raise Unclear("server not reachable")
        if r["codes"] <= {401, 403, 404, 429}:
            raise Unclear("only HTTP %s: login, wrong path or rate limit, the work was not measured" % ", ".join(map(str, sorted(r["codes"]))))
        if r["late"] > max(0.05, p95 / 4):
            raise Unclear("this computer could not start %g requests per second on time (%.0f ms late)" % (rate, r["late"] * 1000))
        if show:
            print("%6g/s planned | %6.1f/s done | mean %5.0f ms | p95 %5.0f ms | errors %3.0f %% | in parallel (Little) %.1f"
                  % (rate, r["done"], r["mean"] * 1000, r["p95"] * 1000, r["errors"] * 100, r["parallel"]))
        fine = r["p95"] <= p95 and r["errors"] <= 0.01 and not r["grows"]
        p.expect(r["p95"] <= p95, "%g/s: p95 %.0f ms is above %.0f ms" % (rate, r["p95"] * 1000, p95 * 1000))
        p.expect(r["errors"] <= 0.01, "%g/s: %.0f %% errors" % (rate, r["errors"] * 100))
        p.expect(not r["grows"], "%g/s: waiting time keeps growing, the system is past its limit" % rate)
        if fine and last_ok == (rates[rates.index(rate) - 1] if rate != rates[0] else None):
            last_ok = rate
    if show:
        print("Highest rate that was fine: %s" % ("%g/s" % last_ok if last_ok else "none of the tested rates"))
        if not p.findings:
            print("Note: no limit found. Raise --rates until it breaks, otherwise break_rps is unknown")
    return p


# ---------------------------------------------------------------- selftest
def example_server(bad):
    """Every request works for 20 ms. good: in parallel. bad: one lock around everything, so the limit is 50 per second."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    lock = threading.Lock()

    class App(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if bad:
                with lock: time.sleep(0.02)
            else:
                time.sleep(0.02)
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")

    class Server(ThreadingHTTPServer):
        request_queue_size, daemon_threads = 128, True
        def server_bind(self):                        # without a slow reverse DNS lookup
            self.socket.bind(self.server_address); self.server_address = self.socket.getsockname()
            self.server_name, self.server_port = self.server_address[:2]
    s = Server(("127.0.0.1", 0), App)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


GOOD = dict(peak_rps=400, growth=1.5, latency_s=0.1, instances=6, spare=1, slots=20, target=0.7, break_rps=250, processes=1, pool=10, surge=2,
            max_instances=8, other_connections=5, max_connections=200, reserved=3, db_time_s=0.05, backlog=36000, arrive_rps=20, drain_rps=60, drain_limit_s=1800)
BAD = dict(GOOD, instances=4, processes=2, pool=12, db_time_s=0.2, drain_rps=20)


def sample(mode):
    p = plan(GOOD if mode == "good" else BAD)[0]
    s = example_server(mode == "bad")
    try:
        m = measure("http://127.0.0.1:%d/" % s.server_port, [20, 100], 1, 0.25, show=False)
    finally:
        s.shutdown(); s.server_close()
    p.count += m.count; p.findings += m.findings
    # known values, the same in both modes
    p.expect(abs(in_flight(10, 0.5) - 5) < 1e-9, "Little's law: 10 per hour x 0.5 hours must be 5")
    p.expect(instances_needed(19000, 5000, 2) == 6, "Google SRE example: 19,000 / 5,000 with two spare clusters must be 6")
    p.expect(plan(dict(GOOD, instances=1))[0].findings, "one instance with one spare must be too few")
    return p


def refusals():
    me, ok = [sys.executable, os.path.abspath(__file__)], True
    s = socket.socket(); s.bind(("127.0.0.1", 0)); free = s.getsockname()[1]; s.close()
    for name, args in [("server off", ["measure", "http://127.0.0.1:%d/" % free, "--rates=5", "--seconds=1"]), ("foreign host", ["measure", "http://203.0.113.7/"]),
                       ("numbers missing", ["plan", "peak_rps=100", "growth=2"]), ("not a number", ["plan", "peak_rps=nan", "growth=2"])]:
        r = subprocess.run(me + args, stdout=subprocess.DEVNULL, timeout=30)
        print("%s: exit %d (expected 2)" % (name.capitalize(), r.returncode))
        ok = ok and r.returncode == 2
    return ok


def main(a):
    if a == ["selftest"]:
        code = selftest(sample, ["too few slots", "tested limit", "pool too small", "connection limit", "backlog never", "100/s: p95", "100/s: waiting time"])
        return code if refusals() else 1
    try:
        if len(a) >= 2 and a[0] == "plan":
            d = {}
            for x in a[1:]:
                if "=" in x:
                    k, v = x.split("=", 1); d[k] = float(v)
                else:
                    with open(x, encoding="utf-8") as f:
                        d.update(json.load(f))
            p, lines, missing = plan(d)
            for z in lines: print(z)
            if p.findings: p.report()                 # with missing numbers there is no "ok"
            elif p.count and not missing: p.report()
            if missing: print("Not calculated, number missing: " + ", ".join(missing))
            if p.findings: return 1
            if missing or not p.count: unclear("incomplete numbers")
            return 0
        if len(a) >= 2 and a[0] == "measure":
            u = urlsplit(a[1])
            if u.scheme not in ("http", "https") or u.hostname not in LOCAL:
                raise Unclear("this load test runs only against your own local app (127.0.0.1)")
            o = dict(x[2:].split("=", 1) for x in a[2:])
            if set(o) - {"rates", "seconds", "p95"}:
                raise ValueError("unknown option")
            rates, seconds = [float(x) for x in o.get("rates", "10,20,40").split(",")], float(o.get("seconds", 3))
            p95 = float(o.get("p95", 300)) / 1000
            if rates != sorted(set(rates)) or not 0 < rates[0] <= rates[-1] <= 200 or not 0 < seconds * len(rates) <= 60 or not p95 > 0:
                raise Unclear("rates must rise, at most 200 per second and 60 seconds in total")
            return against_server(lambda: measure(a[1], rates, seconds, p95))
    except Unclear as e:
        unclear(str(e))
    except (OSError, ValueError, TypeError, AttributeError) as e:
        unclear("unreadable input: %s" % e)
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
