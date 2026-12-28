# Fixture for API versioning per account + events. Usage: python3 apiversion_server.py bad|good PORT   (local only)
# Accounts: acct_old (pinned to 2014-01-01, expects field "verified": bool), acct_new (pinned to 2017-05-24, field "status": "verified"/...).
# GET /v1/bank_account (Header X-Account, optional Stripe-Version). POST /admin/ship_new_default simulates a deploy of the newest shape.
# bad : after the deploy all accounts get the new shape (breaking change for acct_old), header is ignored,
#       event objects are rewritten to the current version on retrieval, events without id.
# good: response is translated backwards from the newest shape into the pinned/requested version; event keeps the version it was created with; event has a stable id.
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2])
PIN = {"acct_old": "2014-01-01", "acct_new": "2017-05-24"}
shipped = [False]
def render(version):
    if version >= "2017-05-24": return {"id": "ba_1", "status": "verified"}
    return {"id": "ba_1", "verified": True}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        if self.path == "/admin/ship_new_default": shipped[0] = True; return self.r(200, {})
        self.r(404, {})
    def do_GET(self):
        acct = self.headers.get("X-Account", ""); hv = self.headers.get("Stripe-Version")
        if self.path == "/v1/bank_account":
            if acct not in PIN: return self.r(401, {})
            if mode == "bad": return self.r(200, render("9999") if shipped[0] else render(PIN[acct]))
            return self.r(200, render(hv or PIN[acct]))
        if self.path == "/v1/events/evt_1":   # event was created under acct_old
            if mode == "bad": return self.r(200, {"type": "bank_account.verified", "data": render("9999")})
            return self.r(200, {"id": "evt_1", "api_version": PIN["acct_old"], "type": "bank_account.verified", "data": render(PIN["acct_old"])})
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
