# Fixture for a ledger. Usage: python3 ledger_server.py bad|good PORT   (local only)
# POST /journal {"id","lines":[{"account","amount"}]}  (amount in cents, + = debit, - = credit, sum must be 0)
# GET /trial -> sum of all lines (must be 0) and balances. PUT/DELETE /journal/<id> = change afterwards.
# bad : accepts unbalanced bookings, allows PUT/DELETE, books a duplicate id twice.
# good: 422 if sum != 0, 405 on PUT/DELETE (correction only via reversing entry), duplicate id -> 200 without a new booking.
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2])
journal = {}; order = []
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)) or b"{}")
    def do_POST(self):
        if self.path != "/journal": return self.r(404, {})
        d = self.body(); lines = d.get("lines", []); jid = d.get("id")
        if mode == "good":
            if sum(l["amount"] for l in lines) != 0 or len(lines) < 2: return self.r(422, {"error": "unbalanced"})
            if jid in journal: return self.r(200, {"dup": True})
        key = jid if (mode == "good") else f"{jid}#{len(order)}"
        journal[key] = lines; order.append(key); self.r(201, {"ok": True})
    def do_PUT(self):
        if mode == "good": return self.r(405, {"error": "immutable"})
        jid = self.path.rsplit("/", 1)[1]; d = self.body()
        for k in list(journal):
            if k.split("#")[0] == jid: journal[k] = d.get("lines", [])
        self.r(200, {"changed": True})
    def do_DELETE(self):
        if mode == "good": return self.r(405, {"error": "immutable"})
        jid = self.path.rsplit("/", 1)[1]
        for k in list(journal):
            if k.split("#")[0] == jid: del journal[k]
        self.r(200, {"deleted": True})
    def do_GET(self):
        if self.path == "/trial":
            bal = {}
            for k in journal:
                for l in journal[k]: bal[l["account"]] = bal.get(l["account"], 0) + l["amount"]
            return self.r(200, {"sum": sum(bal.values()), "balances": bal, "entries": len(journal)})
        self.r(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
