# Fixture for tenant quotas. Usage: python3 quota_server.py bad|good PORT   (local only)
# GET /work (Header X-Tenant) takes one of 4 shared work slots for 0.3 s.
# bad : no limit per tenant -> one tenant can take all slots, others wait and run into a timeout (503 after 1 s of waiting).
# good: at most 2 at the same time per tenant (otherwise 429 + Retry-After at once) -> slots always remain for others.
import http.server, sys, json, threading, time
mode, port = sys.argv[1], int(sys.argv[2])
slots = threading.Semaphore(4); per = {}; lock = threading.Lock()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, hdr=None):
        self.send_response(code); [self.send_header(k, v) for k, v in (hdr or {}).items()]; self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")
    def do_GET(self):
        t = self.headers.get("X-Tenant", "?")
        if mode == "good":
            with lock:
                if per.get(t, 0) >= 2: return self.r(429, {"Retry-After": "1"})
                per[t] = per.get(t, 0) + 1
        try:
            if not slots.acquire(timeout=1.0): return self.r(503)
            try: time.sleep(0.3); return self.r(200)
            finally: slots.release()
        finally:
            if mode == "good":
                with lock: per[t] -= 1
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
