# Fixture: webhook receiver for delivery status (pattern: Twilio status callbacks). Local only!
# Usage: python3 tests/fixtures/webhook_receiver_server.py bad|good PORT
# POST /status  (form: MessageSid, MessageStatus, optionally more fields; Header I-Twilio-Idempotency-Token)
# GET /state?sid=...  -> {"status":..., "side_effects": n}      POST /reset
# bad  = processes every delivery inline (1.5 s), a retry counts twice, last arrival wins (order ignored),
#        unknown extra fields -> 500
# good = acknowledges at once with 200, deduplicates via idempotency token, status only moves forward (rank), ignores unknown fields
import http.server, sys, json, time, threading, urllib.parse
mode, port = sys.argv[1], int(sys.argv[2])
RANK = {"queued": 1, "sending": 2, "sent": 3, "delivered": 4, "undelivered": 4, "failed": 4}
st = {}; seen = set(); lock = threading.Lock()
def apply(sid, status):
    with lock:
        cur = st.setdefault(sid, {"status": None, "side_effects": 0})
        if mode == "good" and RANK.get(status, 0) < RANK.get(cur["status"], 0): return   # old status overwrites nothing
        cur["status"] = status
        if status in ("delivered", "undelivered", "failed"): cur["side_effects"] += 1     # e.g. notify the customer, bill
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def reply(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path.startswith("/state"):
            sid = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("sid", [""])[0]
            return self.reply(200, st.get(sid, {"status": None, "side_effects": 0}))
        self.reply(404, {})
    def do_POST(self):
        if self.path == "/reset": st.clear(); seen.clear(); return self.reply(200, {})
        if self.path != "/status": return self.reply(404, {})
        f = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)).decode()).items()}
        if mode == "bad":
            if set(f) - {"MessageSid", "MessageStatus"}: return self.reply(500, {"error": "unexpected field"})   # strict parser
            time.sleep(1.5); apply(f["MessageSid"], f["MessageStatus"]); return self.reply(200, {})              # work before the acknowledgement
        tok = self.headers.get("I-Twilio-Idempotency-Token")
        with lock:
            dup = tok is not None and (tok, f.get("MessageSid"), f.get("MessageStatus")) in seen
            if tok is not None: seen.add((tok, f.get("MessageSid"), f.get("MessageStatus")))
        if not dup: apply(f["MessageSid"], f["MessageStatus"])        # (in real life: put it in a queue and acknowledge at once)
        self.reply(200, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
