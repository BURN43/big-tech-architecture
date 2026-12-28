"""Fixture: small invoicing service with its own tax logic and a fake VAT ID register.
Usage: python3 saas_tax_server.py bad|good PORT   (PORT 0 = free port; 127.0.0.1 only)
Seller sits in DE. ALL RATES, IDs, names and thresholds are invented and must not be used for real invoices.
bad : register outage counts as valid, any ID gives zero tax, home rate for consumers, conflicts ignored, silent zero in the US,
      only taxed sales count for the threshold, tax rounded twice, invoice computed from today's rate, invoices can be edited.
good: the opposite. An unconfirmed ID is charged with VAT and corrected by credit note plus new invoice after confirmation."""
import json, os, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = sys.argv[1] == "good"
LOCK = threading.RLock()
RATES = {"DE": 170000, "FR": 210000, "ES": 150000, "PL": 130000, "US-TX": 70000, "US-SD": 40000}   # parts per million, invented
EU, REGISTERED_US, THRESHOLD = {"DE", "FR", "ES", "PL"}, {"US-TX"}, 100000 * 100
REGISTER = {"FR000000000": "Atelier Demo", "DE000000000": "Werkstatt Demo"}              # every other ID is invalid
register = {"down": False}
invoices = []


def half_up(net, rate):
    return (net * rate + 500000) // 1000000                 # whole cents only, no float


def look_up(vat_id, name):
    if not vat_id:
        return {"status": "none"}
    if register["down"]:
        return {"status": "pending" if GOOD else "verified"}
    if vat_id not in REGISTER:
        return {"status": "invalid"}
    if REGISTER[vat_id].lower() != (name or "").lower():
        return {"status": "name_mismatch" if GOOD else "verified"}
    return {"status": "verified"}


def decide(c):
    """Returns rate, tax country, reason, result of the ID check, state of the location evidence."""
    country, check, items = c["country"], look_up(c.get("vat_id"), c.get("name")), c.get("evidence", {})
    if country == "US":
        place = "US-" + (c.get("region") or "?")
        if place in REGISTERED_US:
            return RATES[place], place, "standard", check, "not_needed"
        return 0, place, "not_registered" if GOOD else None, check, "not_needed"
    if GOOD and country != "DE" and country in EU and check["status"] == "verified":
        return 0, country, "reverse_charge", check, "not_needed"
    if not GOOD and c.get("vat_id"):
        return 0, country, "reverse_charge", check, "not_needed"
    state = "ok" if sum(v == country for v in items.values()) >= 2 else "conflict"
    return RATES[country if GOOD else "DE"], country if GOOD else "DE", "standard", check, state if GOOD else "ok"


def build(customer, lines, credit_for=None, fixed=None):
    rate, place, reason, check, state = fixed or decide(customer)
    net = sum(x["net_cents"] for x in lines)
    tax = half_up(net, rate)
    inv = {"number": "R-%d" % (len(invoices) + 1), "date": "2026-12-28", "currency": "EUR", "seller_country": "DE",
           "seller_vat_id": "DE999999999", "customer": {k: customer.get(k) for k in ("name", "country", "region", "vat_id")},
           "lines": [{"text": x.get("text", "Plan"), "net_cents": x["net_cents"], "rate_ppm": rate} for x in lines],
           "net_cents": net, "tax_cents": tax, "total_cents": net + tax, "tax_country": place, "tax_reason": reason,
           "note": "Reverse charge" if reason == "reverse_charge" and GOOD else "", "vat_check": check,
           "evidence": customer.get("evidence", {}) if GOOD else {}, "evidence_state": state, "credit_for": credit_for}
    if not GOOD:                                        # tax rounded per line, total rounded once: one cent apart
        inv["tax_cents"] = sum(half_up(x["net_cents"], rate) for x in lines)
    invoices.append(inv)
    return inv


def shown(inv):
    if GOOD or inv["tax_country"] not in RATES or not inv["tax_cents"]:
        return inv
    rate = RATES[inv["tax_country"]]                    # bad: old invoice computed with today's rate
    tax = half_up(inv["net_cents"], rate)
    return dict(inv, tax_cents=tax, total_cents=inv["net_cents"] + tax, lines=[dict(x, rate_ppm=rate) for x in inv["lines"]])


def credit(inv, net):
    rate = inv["lines"][0]["rate_ppm"] if GOOD else RATES.get(inv["tax_country"], 0)
    used = sum(x["net_cents"] for x in invoices if x["credit_for"] == inv["number"])
    if GOOD and (net <= 0 or used + net > inv["net_cents"]):
        return None
    fixed = (rate, inv["tax_country"], inv["tax_reason"], inv["vat_check"], inv["evidence_state"])
    return build(dict(inv["customer"], evidence=inv["evidence"]), [{"text": "Credit", "net_cents": net}],
                 inv["number"] if GOOD else None, fixed)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def find(self):
        parts = self.path.split("/")
        return next((x for x in invoices if len(parts) > 2 and x["number"] == parts[2]), None)

    def do_GET(self):
        with LOCK:
            if self.path == "/invoices":
                return self.send(200, [shown(x) for x in invoices])
            if self.path == "/rates":
                return self.send(200, RATES)
            if self.path == "/nexus":
                out = {}
                for place in ("US-TX", "US-SD"):
                    sales = sum(x["net_cents"] for x in invoices if x["tax_country"] == place and (GOOD or x["tax_cents"]))
                    out[place] = {"sales_cents": sales, "registered": place in REGISTERED_US,
                                  "action_needed": sales > THRESHOLD and place not in REGISTERED_US}
                return self.send(200, out)
            inv = self.find()
            self.send(200, shown(inv)) if inv else self.send(404, {})

    def do_PATCH(self):
        d = self.body()
        with LOCK:
            inv = self.find()
            if not inv:
                return self.send(404, {})
            if GOOD:
                return self.send(409, {"error": "issued invoice cannot change, use a credit note"})
            inv.update(d)
            self.send(200, inv)

    def do_POST(self):
        d = self.body()
        with LOCK:
            if self.path == "/invoices":
                c = d["customer"]
                if GOOD and c["country"] == "US" and not c.get("region"):
                    return self.send(422, {"error": "state missing"})
                return self.send(201, build(c, d["lines"]))
            if self.path.endswith("/credit-notes"):
                inv = self.find()
                note = credit(inv, d["net_cents"]) if inv else None
                return self.send(201, note) if note else self.send(422, {"error": "more than the invoice"})
            if self.path == "/vat-checks/retry":
                for inv in list(invoices):
                    c = inv["customer"]
                    done = any(x["credit_for"] == inv["number"] for x in invoices)
                    if inv["vat_check"]["status"] == "pending" and not inv["credit_for"] and not done:
                        if look_up(c["vat_id"], c["name"])["status"] == "verified":
                            credit(inv, inv["net_cents"])
                            build(c, inv["lines"])
                return self.send(200, {})
            if self.path == "/test/set":                # {"register_down": bool, "rates": {...}}
                register["down"] = d.get("register_down", register["down"])
                RATES.update(d.get("rates", {}))
                return self.send(200, {})
        self.send(404, {})


srv = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H)
print("READY %d" % srv.server_port, flush=True)
if not sys.stdin.isatty() and sys.argv[2] == "0":       # started by the test: end when the test closes stdin
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
srv.serve_forever()
