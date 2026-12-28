#!/usr/bin/env python3
"""Tax on SaaS invoices: right customer type and place, outage of the VAT ID register, frozen invoices. Not tax advice.

  python3 tests/saas-tax.py audit invoices.json [--threshold-one-item]
        YOUR invoices, exported to the form below: sums, rounding, reverse charge, evidence, credit notes. No network.
  python3 tests/saas-tax.py http://127.0.0.1:PORT       app with the routes of the fixture
  python3 tests/saas-tax.py selftest

invoices.json is a list. All amounts are whole cents, rates are parts per million (190000 = 19 percent, 88750 = 8.875 percent), credit notes have positive amounts:
{"number": "R-1", "seller_country": "DE", "seller_vat_id": "DE...", "customer": {"name": "...", "country": "FR", "vat_id": null},
 "lines": [{"net_cents": 1000, "rate_ppm": 200000}], "net_cents": 1000, "tax_cents": 200, "total_cents": 1200, "tax_country": "FR",
 "tax_reason": "standard", "note": "", "vat_check": {"status": "none"}, "evidence": {"billing": "FR", "ip": "FR"}, "credit_for": null}
tax_reason: standard, reverse_charge, or your own word for any other zero. --threshold-one-item accepts one evidence item.
It does not know real tax rates: a wrong rate that is applied consistently is not found. Exit 0 = ok, 1 = gap, 2 = unclear."""
import copy, http.client, json, re, sys
from collections import defaultdict
from urllib.parse import urlsplit
from sec_helpers import Check, Fixture, against_server, local_only, selftest, unclear

EU = set("AT BE BG CY CZ DE DK EE ES FI FR GR EL HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
REVERSE_NOTE = re.compile(r"reverse charge|steuerschuldnerschaft des leistungsempf|autoliquidation", re.I)


def half_up(net, rate):
    return (net * rate + 500000) // 1000000


def audit(invoices, items_needed=2):
    """Returns (Check, open points). Reads only what is written on the invoice, never today's rates."""
    if not isinstance(invoices, list) or not invoices:
        raise ValueError("no invoices in the file")
    p, unknown = Check(), []
    by_number, credited = {}, defaultdict(int)
    for v in invoices:
        p.expect(v["number"] not in by_number, "%s: number used twice" % v["number"])
        by_number[v["number"]] = v
    for v in invoices:
        n, c, lines = v["number"], v["customer"], v["lines"]
        amounts = [v["net_cents"], v["tax_cents"], v["total_cents"]] + [x[k] for x in lines for k in ("net_cents", "rate_ppm")]
        whole = all(type(a) is int for a in amounts)
        p.expect(whole, "%s: amount or rate is not a whole number" % n)
        if not whole:
            continue
        p.expect(sum(x["net_cents"] for x in lines) == v["net_cents"], "%s: lines do not add up to the net amount" % n)
        p.expect(v["net_cents"] + v["tax_cents"] == v["total_cents"], "%s: net plus tax is not the total" % n)
        per_rate = defaultdict(int)
        for x in lines:
            per_rate[x["rate_ppm"]] += x["net_cents"]
        by_invoice = sum(half_up(net, rate) for rate, net in per_rate.items())
        by_line = sum(half_up(x["net_cents"], x["rate_ppm"]) for x in lines)
        p.expect(v["tax_cents"] in (by_invoice, by_line), "%s: tax %d does not follow from the stored rate (%d per invoice, %d per line)"
                 % (n, v["tax_cents"], by_invoice, by_line))
        reason, status = v.get("tax_reason"), (v.get("vat_check") or {}).get("status")
        p.expect(v["tax_cents"] != 0 or v["net_cents"] == 0 or reason not in (None, "", "standard"), "%s: zero tax without a reason" % n)
        if reason == "reverse_charge":
            p.expect(v["tax_cents"] == 0 and v["tax_country"] != v["seller_country"], "%s: reverse charge with tax or inside the seller's country" % n)
            p.expect(c.get("vat_id") and v.get("seller_vat_id"), "%s: reverse charge without both VAT IDs" % n)
            p.expect(REVERSE_NOTE.search(v.get("note") or ""), "%s: words 'Reverse charge' missing on the invoice" % n)
            p.expect(status == "verified", "%s: reverse charge although the VAT ID check says %s" % (n, status))
        elif c["country"] in EU and c["country"] != v["seller_country"] and not v.get("credit_for"):
            fits = sum(x == v["tax_country"] for x in (v.get("evidence") or {}).values())
            p.expect(fits >= items_needed, "%s: %d evidence item(s) for %s, %d needed" % (n, fits, v["tax_country"], items_needed))
        if v.get("credit_for"):
            first = by_number.get(v["credit_for"])
            if not first:
                unknown.append("%s: invoice %s is not in the file" % (n, v["credit_for"]))
                continue
            credited[first["number"]] += v["total_cents"]
            p.expect({x["rate_ppm"] for x in lines} <= {x["rate_ppm"] for x in first["lines"]}, "%s: credit note uses another rate than %s" % (n, first["number"]))
    for number, amount in credited.items():
        p.expect(amount <= by_number[number]["total_cents"], "%s: credit notes are higher than the invoice" % number)
    return p, unknown


def check_app(base):
    u = urlsplit(base)

    def call(method, path, body=None):
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = c.getresponse()
        status, raw = r.status, r.read()
        c.close()
        if status == 404:
            raise LookupError("route %s missing" % path)
        return status, json.loads(raw or b"{}")

    def invoice(country, amounts=(1000,), **more):
        evidence = more.pop("evidence", {"billing": country, "ip": country, "card": country})
        customer = dict(name=more.pop("name", "Atelier Demo"), country=country, evidence=evidence, **more)
        return call("POST", "/invoices", {"customer": customer, "lines": [{"net_cents": a} for a in amounts]})

    def taxed(v, country):
        return v["tax_cents"] == half_up(v["net_cents"], rates[country]) and v["tax_country"] == country

    p, rates = Check(), call("GET", "/rates")[1]

    # business customers
    s, v = invoice("FR", vat_id="FR000000000")
    if s != 201:
        raise LookupError("plain business invoice fails with %s" % s)
    p.expect(v["tax_cents"] == 0 and v["tax_reason"] == "reverse_charge" and REVERSE_NOTE.search(v["note"] or ""),
             "business abroad: reverse charge incomplete (tax, reason or wording)")
    p.expect(taxed(invoice("FR", vat_id="FR111111111")[1], "FR"), "invalid VAT ID still gives zero tax")
    p.expect(taxed(invoice("FR", vat_id="FR000000000", name="Somebody Else")[1], "FR"), "valid VAT ID of another company gives zero tax")
    p.expect(taxed(invoice("DE", vat_id="DE000000000", name="Werkstatt Demo")[1], "DE"), "business in the seller's own country gets reverse charge")

    # register down: sale goes on, result stays open, correction later
    call("POST", "/test/set", {"register_down": True})
    s, v = invoice("FR", vat_id="FR000000000")
    p.expect(s == 201, "register outage blocks the sale")
    p.expect(v.get("vat_check", {}).get("status") == "pending" and v.get("tax_reason") != "reverse_charge",
             "register outage is treated as a result (%s)" % v.get("vat_check", {}).get("status"))
    call("POST", "/test/set", {"register_down": False})
    call("POST", "/vat-checks/retry", {})
    later = call("GET", "/invoices")[1]
    p.expect(any(x["credit_for"] == v["number"] for x in later), "open VAT ID check is never repeated and corrected")

    # consumers
    s, v = invoice("FR", (50, 50, 50), name="Ada Example")
    p.expect(taxed(v, "FR"), "consumer abroad is not taxed with the customer's country")
    p.expect(v["net_cents"] + v["tax_cents"] == v["total_cents"], "rounding: net plus tax is not the total")
    p.expect(sum(x == "FR" for x in v["evidence"].values()) >= 2, "location evidence is not stored with the invoice")
    s, odd = invoice("FR", name="Ada Example", evidence={"billing": "FR", "ip": "PL", "card": "ES"})
    p.expect(s in (409, 422) or odd.get("evidence_state") == "conflict", "contradicting location evidence is not noticed")

    # United States
    s, _ = invoice("US", name="Somebody")
    p.expect(s in (400, 422), "US customer without a state is accepted, tax is silently zero")
    _, us = invoice("US", (10000100,), region="SD", name="Somebody")
    p.expect(us["tax_cents"] == 0 and us["tax_reason"] == "not_registered", "zero tax in a US state without a stored reason")
    p.expect(call("GET", "/nexus")[1]["US-SD"]["action_needed"] is True, "sales above the state threshold raise no alarm")

    # frozen invoice, credit note with the old rate
    path = "/invoices/" + v["number"]
    old_rate = v["lines"][0]["rate_ppm"]
    call("POST", "/test/set", {"rates": {k: r + 40000 for k, r in rates.items()}})
    now = call("GET", path)[1]
    p.expect((now["tax_cents"], now["total_cents"], now["lines"]) == (v["tax_cents"], v["total_cents"], v["lines"]),
             "old invoice changes when the rate changes")
    s, note = call("POST", path + "/credit-notes", {"net_cents": 100})
    p.expect(s == 201 and note["lines"][0]["rate_ppm"] == old_rate, "credit note uses today's rate instead of the invoice's rate")
    p.expect(note.get("credit_for") == v["number"], "credit note does not name the invoice")
    p.expect(call("POST", path + "/credit-notes", {"net_cents": 100})[0] in (409, 422), "credit notes can exceed the invoice")
    p.expect(call("PATCH", path, {"tax_cents": 0})[0] in (403, 405, 409, 422), "issued invoice can be edited")

    # the same audit as for your own export; the invoice with the planted conflict is left out
    rows = [x for x in call("GET", "/invoices")[1] if x["number"] != odd.get("number")]
    found = audit(rows)[0].findings
    p.expect(not found, "audit of all invoices: %d finding(s), first: %s" % (len(found), found[0] if found else ""))
    return p


EXPECTED = ["reverse charge incomplete", "invalid VAT ID", "another company", "own country gets", "outage is treated as a result",
            "never repeated", "not taxed with the customer's country", "net plus tax is not the total", "evidence is not stored",
            "contradicting location", "without a state", "without a stored reason", "raise no alarm", "changes when the rate changes",
            "today's rate", "does not name the invoice", "exceed the invoice", "can be edited", "audit of all invoices"]


def audit_selftest():
    """One clean set, then one planted flaw at a time: each must be found with its own message."""
    base = {"number": "R-1", "seller_country": "DE", "seller_vat_id": "DE999999999", "customer": {"name": "A", "country": "FR", "vat_id": None},
            "lines": [{"net_cents": 50, "rate_ppm": 210000}] * 3, "net_cents": 150, "tax_cents": 32, "total_cents": 182, "tax_country": "FR",
            "tax_reason": "standard", "note": "", "vat_check": {"status": "none"}, "evidence": {"billing": "FR", "ip": "FR"}, "credit_for": None}
    b2b = dict(base, number="R-2", customer={"name": "B", "country": "FR", "vat_id": "FR000000000"}, tax_cents=0, total_cents=150,
               lines=[{"net_cents": 150, "rate_ppm": 0}], tax_reason="reverse_charge", note="Reverse charge", vat_check={"status": "verified"})
    note = dict(base, number="R-3", lines=[{"net_cents": 50, "rate_ppm": 210000}], net_cents=50, tax_cents=11, total_cents=61, credit_for="R-1")
    per_line = dict(base, number="R-4", tax_cents=33, total_cents=183)
    clean = [base, b2b, note, per_line]
    flaws = [(0, {"total_cents": 183}, "not the total"), (0, {"tax_cents": 40, "total_cents": 190}, "does not follow"), (0, {"net_cents": 150.0}, "whole number"),
             (0, {"net_cents": 151, "total_cents": 183}, "do not add up"), (0, {"evidence": {"billing": "FR", "ip": "PL"}}, "evidence item"),
             (1, {"vat_check": {"status": "pending"}}, "check says pending"), (1, {"note": ""}, "missing on the invoice"), (1, {"seller_vat_id": None}, "both VAT IDs"),
             (1, {"tax_country": "DE"}, "inside the seller"), (1, {"tax_reason": None}, "without a reason"), (3, {"number": "R-1"}, "used twice"),
             (2, {"lines": [{"net_cents": 50, "rate_ppm": 250000}], "tax_cents": 13, "total_cents": 63}, "another rate"),
             (2, {"lines": [{"net_cents": 500, "rate_ppm": 210000}], "net_cents": 500, "tax_cents": 105, "total_cents": 605}, "higher than")]
    ok = not audit(clean)[0].findings and not audit(clean)[1] and bool(audit([note])[1])
    for i, change, text in flaws:
        rows = copy.deepcopy(clean)
        rows[i].update(change)
        if not any(text in f for f in audit(rows)[0].findings):
            ok = False
            print("audit misses: " + text)
    print("audit: " + ("%d planted flaws found, clean set clean" % len(flaws) if ok else "FAILED"))
    return 0 if ok else 1


def main(args):
    if args == ["selftest"]:
        def run(mode):
            with Fixture("saas_tax_server.py", mode) as f:
                return check_app("http://127.0.0.1:%d" % f.port)
        return audit_selftest() or selftest(run, EXPECTED)
    if len(args) >= 2 and args[0] == "audit":
        try:
            with open(args[1], encoding="utf-8") as f:
                p, unknown = audit(json.load(f), 1 if "--threshold-one-item" in args else 2)
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
            unclear("file missing or not in the described form: %s %s" % (type(e).__name__, e))
        for x in unknown:
            print("UNCLEAR: " + x)
        if unknown and not p.findings:
            unclear("%d credit note(s) without their invoice" % len(unknown))
        p.report("audit")
        return 1 if p.findings else 0
    if len(args) == 1 and args[0].startswith("http"):
        base = local_only(args[0])
        return against_server(lambda: check_app(base))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
