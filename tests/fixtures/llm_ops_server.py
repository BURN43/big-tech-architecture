# Fixture: AI feature in operation. App on PORT, fake LLM on PORT+1. Local only, no real provider, no costs!
# Usage: python3 tests/fixtures/llm_ops_server.py bad|good PORT
# App:  POST /ask {"tenant","prompt","max_tokens"?} -> {"answer":...}   POST /admin/reset
# LLM:  POST /v1 | GET /mode?set=ok|slow|garbage | GET /stats | GET /reset
# bad  = no tenant budget, max_tokens passed through from the client, no input limit, no timeout, raw output without validation, no cache
# good = daily budget per tenant (429), max_tokens capped, input limited, timeout 1 s with fallback, output validated against a schema, cache
import http.server, sys, json, time, threading, urllib.request, hashlib
mode, port = sys.argv[1], int(sys.argv[2]); LPORT = port + 1
BUDGET, MAX_OUT, MAX_IN, TIMEOUT = 1000, 200, 2000, 1.0
llm = {"mode": "ok", "calls": 0, "tokens": {}, "max_seen": 0}
app = {"used": {}, "cache": {}}
class Base(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def reply(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
class LLM(Base):
    def do_GET(self):
        if self.path.startswith("/mode"): llm["mode"] = self.path.split("set=")[1]; return self.reply(200, llm["mode"])
        if self.path == "/reset": llm.update(calls=0, tokens={}, max_seen=0); return self.reply(200, {})
        if self.path == "/stats": return self.reply(200, llm)
        self.reply(404, {})
    def do_POST(self):
        d = self.body(); llm["calls"] += 1
        out = min(int(d.get("max_tokens", 1024)), 300); inp = len(d.get("prompt", "")) // 4 + 1
        llm["max_seen"] = max(llm["max_seen"], int(d.get("max_tokens", 1024)))
        llm["tokens"][d.get("tenant", "?")] = llm["tokens"].get(d.get("tenant", "?"), 0) + inp + out
        if llm["mode"] == "slow": time.sleep(5)
        text = "<<broken: not JSON>>" if llm["mode"] == "garbage" else json.dumps({"answer": "Answer"})
        self.reply(200, {"text": text, "usage": {"input_tokens": inp, "output_tokens": out}})
def call_llm(d, timeout):
    r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{LPORT}/v1", data=json.dumps(d).encode()), timeout=timeout)
    return json.loads(r.read())
class App(Base):
    def do_POST(self):
        if self.path == "/admin/reset": app["used"].clear(); app["cache"].clear(); return self.reply(200, {})
        d = self.body(); t = d.get("tenant", "anon"); prompt = d.get("prompt", "")
        if mode == "bad":
            r = call_llm({"tenant": t, "prompt": prompt, "max_tokens": d.get("max_tokens", 1024)}, 30)
            return self.reply(200, {"answer": r["text"]})                      # raw output without validation
        if len(prompt) > MAX_IN: return self.reply(413, {"error": "Input too long"})
        key = hashlib.sha256((t + prompt).encode()).hexdigest()
        if key in app["cache"]: return self.reply(200, {"answer": app["cache"][key], "cached": True})
        if app["used"].get(t, 0) >= BUDGET: return self.reply(429, {"error": "Daily budget reached"})
        try: r = call_llm({"tenant": t, "prompt": prompt, "max_tokens": min(int(d.get("max_tokens", MAX_OUT)), MAX_OUT)}, TIMEOUT)
        except Exception: return self.reply(200, {"answer": "Not available right now.", "degraded": True})
        app["used"][t] = app["used"].get(t, 0) + r["usage"]["input_tokens"] + r["usage"]["output_tokens"]
        try: ans = json.loads(r["text"])["answer"]; assert isinstance(ans, str)
        except Exception: return self.reply(200, {"answer": "Response not usable.", "degraded": True})
        app["cache"][key] = ans; self.reply(200, {"answer": ans})
for cls, p in ((LLM, LPORT), (App, port)):
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", p), cls).serve_forever, daemon=True).start()
while True: time.sleep(3600)
