# Local test server for health/readiness/metrics. Usage: python3 tests/fixtures/ops_server.py bad|good PORT
# Controls (test only): POST /_test/db/down and /_test/db/up simulate the database outage. GET /boom returns 500. For the first 2 s after start the app is "warming up".
# good: /healthz (liveness) only checks the process, /readyz (readiness) checks database and warm-up phase, /metrics shows requests, errors, latency, saturation.
# bad: /healthz depends on the database (restart loop during a DB outage), /readyz always reports 200, no /metrics.
import http.server, sys, time, threading
mode, port = sys.argv[1], int(sys.argv[2])
START = time.time(); st = {"db": True, "req": 0, "err": 0, "inflight": 0, "dur_sum": 0.0}; lock = threading.Lock()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, code, body=b"ok"):
        self.send_response(code); self.end_headers(); self.wfile.write(body if isinstance(body, bytes) else body.encode())
    def do_POST(self):
        if self.path == "/_test/db/down": st["db"] = False
        elif self.path == "/_test/db/up": st["db"] = True
        else: return self.reply(404)
        self.reply(200)
    def do_GET(self):
        t0 = time.time()
        with lock: st["inflight"] += 1
        try:
            if self.path == "/healthz":
                return self.reply(200 if (mode == "good" or st["db"]) else 503)
            if self.path == "/readyz":
                if mode == "bad": return self.reply(200)
                return self.reply(200 if st["db"] and time.time() - START > 2 else 503)
            if self.path == "/metrics" and mode == "good":
                with lock:
                    return self.reply(200, "http_requests_total %d\nhttp_requests_errors_total %d\nhttp_request_duration_seconds_sum %.4f\nhttp_requests_in_flight %d\n" % (st["req"], st["err"], st["dur_sum"], st["inflight"]))
            code = 500 if self.path == "/boom" else (200 if self.path == "/" else 404)
            with lock:
                if self.path in ("/", "/boom"):
                    st["req"] += 1; st["err"] += code >= 500
            return self.reply(code)
        finally:
            with lock: st["inflight"] -= 1; st["dur_sum"] += time.time() - t0
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
