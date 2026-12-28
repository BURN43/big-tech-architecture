# Fixture: own app (PORT) plus fake external API (PORT+1). Local only!
# Usage: python3 tests/fixtures/integration_server.py bad|good PORT
# bad  = app without timeout, immediate retry x5, no degradation, drops jobs during an outage
# good = timeout 1 s, at most 2 attempts with jitter, breaker, degradation with cached value, dead-letter list + /drain
# External API (PORT+1): /mode?set=ok|hang|500, /reset, /stats, /rate (GET), /receive (POST)
import http.server, sys, json, time, random, threading, urllib.request, urllib.error
mode, port = sys.argv[1], int(sys.argv[2]); EXT = f"http://127.0.0.1:{port+1}"
ext = {"mode": "ok", "calls": 0, "received": []}
app = {"fails": 0, "open_until": 0.0, "last_rate": 1.0, "dlq": []}
class Base(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def reply(self, code, obj=None, hdr=None):
        b = json.dumps(obj if obj is not None else {}).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        for k, v in (hdr or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
class Ext(Base):
    def do_GET(self):
        if self.path.startswith("/mode"): ext["mode"] = self.path.split("set=")[1]; return self.reply(200, ext["mode"])
        if self.path == "/reset": ext["calls"] = 0; ext["received"].clear(); return self.reply(200)
        if self.path == "/stats": return self.reply(200, {"calls": ext["calls"], "received": ext["received"], "mode": ext["mode"]})
        if self.path == "/rate":
            ext["calls"] += 1
            if ext["mode"] == "hang": time.sleep(6)
            if ext["mode"] == "500": return self.reply(500, {"error": "boom"})
            return self.reply(200, {"rate": 1.1})
        self.reply(404)
    def do_POST(self):
        d = self.body(); ext["calls"] += 1
        if ext["mode"] == "500": return self.reply(500)
        ext["received"].append(d.get("id")); self.reply(200, {"ok": True})
def call(path, data=None):
    t = 30 if mode == "bad" else 1   # bad: practically no timeout
    req = urllib.request.Request(EXT + path, data=json.dumps(data).encode() if data is not None else None)
    return json.loads(urllib.request.urlopen(req, timeout=t).read() or b"{}")
class App(Base):
    def do_GET(self):
        if self.path == "/rates":
            if mode == "bad":
                for _ in range(5):                       # bug: immediate retry, no jitter, no limit on the waiting time
                    try: return self.reply(200, call("/rate"))
                    except Exception: pass
                return self.reply(502, {"error": "upstream"})   # bug: no fallback
            if time.time() < app["open_until"]: return self.reply(200, {"rate": app["last_rate"], "degraded": True}, {"X-Degraded": "1"})
            for i in range(2):
                try:
                    r = call("/rate"); app["fails"] = 0; app["last_rate"] = r["rate"]; return self.reply(200, r)
                except Exception: time.sleep(random.uniform(0.05, 0.2))
            app["fails"] += 1
            if app["fails"] >= 3: app["open_until"] = time.time() + 5
            return self.reply(200, {"rate": app["last_rate"], "degraded": True}, {"X-Degraded": "1"})
        if self.path == "/dlq": return self.reply(200, app["dlq"])
        self.reply(404)
    def do_POST(self):
        if self.path == "/sync":
            d = self.body()
            try: call("/receive", d); return self.reply(200, {"synced": True})
            except Exception:
                if mode == "good": app["dlq"].append(d); return self.reply(202, {"queued": True})
                return self.reply(200, {"synced": True})   # bug: reports success, job gets lost
        if self.path == "/drain" and mode == "good":
            left = []
            for d in app["dlq"]:
                try: call("/receive", d)
                except Exception: left.append(d)
            app["dlq"][:] = left; return self.reply(200, {"left": len(left)})
        self.reply(404)
S = http.server.ThreadingHTTPServer
threading.Thread(target=S(("127.0.0.1", port+1), Ext).serve_forever, daemon=True).start()
S(("127.0.0.1", port), App).serve_forever()
