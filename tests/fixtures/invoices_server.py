"""Fixture: small invoicing service with number series, frozen invoices, credit notes and a structured export.
Usage: python3 invoices_server.py good|bad|FLAW[,FLAW] PORT   (PORT 0 = free port; 127.0.0.1 only). Names, rates and amounts are invented.

Contract (JSON; amounts are whole cents, rates are parts per million, 190000 = 19 percent):
  POST   /customers {"name", "address"}                           201 {"id", ...}      PATCH /customers/ID {...}  200
  POST   /invoices {"series", "customer_id", "lines": [{"text", "quantity", "unit_cents", "rate_ppm"}]}
                                                                  201 {"id", "status": "draft", "number": null, ...}
  GET    /invoices/ID                                             200 the invoice; also works with the id of a credit note
  PATCH  /invoices/ID {"lines"}    DELETE /invoices/ID            200 for a draft, 409 once it is final
  POST   /invoices/ID/finalize                                    200 {"status": "final", "number": "SERIES-0001", ...}
         A repeat gives 200 and the same number. Customer without address: 422, and no number is used.
  POST   /invoices/ID/credit-notes {"line": 0, "net_cents": 100}  201 {"id", "number", "credit_for": NUMBER, ...}
         409 for a draft, for a credit note, or if the line would be credited with more than it has. 422 if net_cents is not above 0.
         A refusal uses no number. A credit note is final from the start and frozen like an invoice, with the customer data of the invoice.
  GET    /invoices/ID/e-invoice                                   200 XML (UBL names, NOT a complete XRechnung)
Every invoice and credit note has: number, series, customer, lines [{..., "net_cents"}], net_cents, tax_cents, total_cents, credit_for.
Numbers end in digits and count up by one within the text before these digits. A series name that was never used starts at 1.

Flaws (bad = all that can live together; each also works alone):"""
import contextlib, copy, json, os, sys, threading, time
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

FLAWS = {
    "draft_number": "a draft already takes a number",
    "race": "read the counter, then write it, without a lock",
    "sequence": "number is drawn before the check and lost when the check fails, like a database sequence",
    "one_counter": "all series share one counter",
    "renumber": "a second finalize gives a new number",
    "no_check": "an invoice without the customer's address becomes final",
    "edit": "a final invoice can be edited",
    "delete": "a final invoice can be deleted",
    "live_customer": "a final invoice shows today's customer data",
    "float": "amounts go through float and lose a cent",
    "note_no_ref": "credit note does not name its invoice",
    "note_on_draft": "a draft can be credited",
    "note_cap_total": "credit is limited by the invoice, not by the line",
    "note_no_cap": "credit is not limited",
    "note_race": "limit is checked without a lock",
    "note_rounding": "tax is rounded again for each partial credit note",
    "pdf_only": "the e-invoice is only a PDF",
    "xml_differs": "the structured data are built from other amounts than the invoice",
    "start_at_5": "a new series starts at 5",
    "repeat_error": "a repeated finalize fails with 500",
    "note_edit": "a credit note can be edited",
    "note_delete": "a credit note can be deleted",
    "note_live_customer": "a stored credit note shows today's customer data",
    "note_new_customer": "a new credit note takes today's customer data instead of those of the invoice",
    "note_sequence": "a refused credit note uses up a number",
    "note_chain": "a credit note can be credited",
    "note_negative": "a credit note can be negative",
    "note_second_refused": "only one credit note per invoice is possible",
    "note_tax_cap": "tax is rounded per note, so the last partial credit note is refused",
    "note_xml_differs": "the structured data of a credit note have other amounts",
    "finalize_race": "finalize checks the status without a lock, so parallel calls give one draft several numbers",
    "note_first_rate": "a credit note always takes the tax rate of the first line",
    "note_first_only": "only the first line can be credited",
}
NOT_IN_BAD = {"sequence", "note_no_cap", "xml_differs", "note_xml_differs", "repeat_error", "note_second_refused", "note_tax_cap",
              "note_live_customer", "finalize_race", "note_first_rate", "note_first_only"}                           # hidden by, or hiding, another flaw

customers, docs, counters = {}, {}, {}
STORE, COUNTER = threading.Lock(), threading.Lock()
ids = iter(range(1, 10 ** 9))


def flaw(name):
    return name in ACTIVE


class Refused(Exception):
    def __init__(self, status, text):
        self.status, self.text = status, text


def is_note(d):
    return "_line" in d


def half_up(net, rate):
    return (net * rate + 500000) // 1000000                   # whole cents only, no float


def take_number(series):
    key = "all" if flaw("one_counter") else series
    if flaw("race"):
        n = counters.get(key, 5 if flaw("start_at_5") else 1)
        time.sleep(0.004)
        counters[key] = n + 1
    else:
        with COUNTER:                                         # stands for the locked counter row
            n = counters.get(key, 5 if flaw("start_at_5") else 1)
            counters[key] = n + 1
    return "%s-%04d" % (series, n)


def totals(d):
    """Net per line, tax per rate, total. Rounded once per rate."""
    per_rate = {}
    for x in d["lines"]:
        x["net_cents"] = x["quantity"] * x["unit_cents"]
        per_rate[x["rate_ppm"]] = per_rate.get(x["rate_ppm"], 0) + x["net_cents"]
    d["net_cents"] = sum(per_rate.values())
    if flaw("float"):
        d["net_cents"] = sum(int(x["net_cents"] / 100 * 100) for x in d["lines"])       # 1.15 * 100 = 114.99...
    d["tax_cents"] = sum(half_up(net, rate) for rate, net in per_rate.items())
    d["total_cents"] = d["net_cents"] + d["tax_cents"]


def view(d):
    out = {k: v for k, v in d.items() if not k.startswith("_")}
    if d["status"] == "draft" or flaw("note_live_customer" if is_note(d) else "live_customer"):
        out["customer"] = customers[d["_customer"]]
    return out


def lines_from(body):
    lines = [{k: x[k] for k in ("text", "quantity", "unit_cents", "rate_ppm")} for x in body["lines"]]
    if not lines or any(type(x[k]) is not int or x[k] < 0 for x in lines for k in ("quantity", "unit_cents", "rate_ppm")):
        raise Refused(422, "lines need whole numbers")
    return lines


def create(body):
    d = {"id": next(ids), "status": "draft", "series": body["series"], "number": None, "customer": None, "credit_for": None,
         "lines": lines_from(body), "_customer": body["customer_id"], "_lock": threading.Lock(), "_notes": []}
    customers[body["customer_id"]]                            # unknown customer: KeyError, 404
    totals(d)
    if flaw("draft_number"):
        d["number"] = take_number(d["series"])
    with STORE:
        docs[d["id"]] = d
    return 201, view(d)


def finalize(d):
    with contextlib.nullcontext() if flaw("finalize_race") else d["_lock"]:   # stands for SELECT ... FOR UPDATE on the invoice
        if d["status"] == "final" and flaw("repeat_error"):
            raise Refused(500, "already final")
        if d["status"] == "final" and not flaw("renumber"):
            return 200, view(d)
        if flaw("finalize_race"):
            time.sleep(0.05)
        number = take_number(d["series"]) if flaw("sequence") else None
        customer = copy.deepcopy(customers[d["_customer"]])
        if not customer.get("address") and not flaw("no_check"):
            raise Refused(422, "customer address missing")
        if not (flaw("draft_number") and d["number"] and d["status"] == "draft"):
            d["number"] = number or take_number(d["series"])   # last step before the commit
        d["customer"], d["status"] = customer, "final"
        return 200, view(d)


def change(d, body):
    with d["_lock"]:
        if d["status"] == "final" and not flaw("note_edit" if is_note(d) else "edit"):
            raise Refused(409, "final invoices are frozen, use a credit note")
        d["lines"] = lines_from(body)
        totals(d)
        return 200, view(d)


def delete(d):
    with d["_lock"]:
        if d["status"] == "final" and not flaw("note_delete" if is_note(d) else "delete"):
            raise Refused(409, "final invoices are kept")
        with STORE:
            docs.pop(d["id"], None)
        return 200, {}


def credit(d, body):
    if flaw("note_race"):
        return credit_locked(d, body)
    with d["_lock"]:                                          # limit and new note belong together
        return credit_locked(d, body)


def credit_locked(d, body):
    if (is_note(d) and not flaw("note_chain")) or (d["status"] != "final" and not flaw("note_on_draft")):
        raise Refused(409, "only a final invoice can be credited")
    index, net = body["line"], body["net_cents"]
    if type(index) is not int or type(net) is not int or (net <= 0 and not flaw("note_negative")) or not 0 <= index < len(d["lines"]):
        raise Refused(422, "line or amount wrong")
    line = d["lines"][index]
    if flaw("note_cap_total"):
        used, limit = sum(n["net_cents"] for n in d["_notes"]), d["net_cents"]
    else:
        used, limit = sum(n["net_cents"] for n in d["_notes"] if n["_line"] == index), line["net_cents"]
    if flaw("note_second_refused") and d["_notes"]:
        raise Refused(409, "already credited")
    if flaw("note_first_only") and index:
        raise Refused(409, "only the first line")
    number = take_number("CN-" + d["series"]) if flaw("note_sequence") else None
    if used + net > limit and not flaw("note_no_cap"):
        raise Refused(409, "more than the invoice has")
    if flaw("note_race"):
        time.sleep(0.05)
    rate = d["lines"][0 if flaw("note_first_rate") else index]["rate_ppm"]
    same_rate = [n for n in d["_notes"] if n["lines"][0]["rate_ppm"] == rate]
    before = sum(n["net_cents"] for n in same_rate)           # tax of all notes together is rounded once
    tax = half_up(before + net, rate) - sum(n["tax_cents"] for n in same_rate)
    if flaw("note_rounding") or flaw("note_tax_cap"):
        tax = half_up(net, rate)
    if flaw("note_tax_cap") and sum(n["total_cents"] for n in d["_notes"]) + net + tax > d["total_cents"]:
        raise Refused(409, "more than the invoice has")
    note = {"id": next(ids), "status": "final", "series": "CN-" + d["series"], "customer": copy.deepcopy(customers[d["_customer"]]) if flaw("note_new_customer") else d["customer"],
            "number": number or take_number("CN-" + d["series"]), "credit_for": None if flaw("note_no_ref") else d["number"],
            "lines": [{"text": line["text"], "quantity": 1, "unit_cents": net, "rate_ppm": rate, "net_cents": net}],
            "net_cents": net, "tax_cents": tax, "total_cents": net + tax, "_line": index, "_customer": d["_customer"],
            "_lock": threading.Lock(), "_notes": []}
    d["_notes"].append(note)
    with STORE:
        docs[note["id"]] = note
    return 201, view(note)


def e_invoice(d):
    if d["status"] != "final":
        raise Refused(409, "a draft has no e-invoice")
    if flaw("pdf_only"):
        return 200, b"%PDF-1.7\n% picture of an invoice\n", "application/pdf"
    kind = "CreditNote" if is_note(d) else "Invoice"

    def money(cents):
        return "%.2f" % (Decimal(cents) / 100)
    total = d["total_cents"] + (1 if flaw("note_xml_differs" if is_note(d) else "xml_differs") else 0)
    ref = ("<cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>%s</cbc:ID></cac:InvoiceDocumentReference></cac:BillingReference>"
           % escape(d["credit_for"])) if d["credit_for"] else ""
    xml = ('<?xml version="1.0" encoding="UTF-8"?><{k} xmlns="urn:oasis:names:specification:ubl:schema:xsd:{k}-2" '
           'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
           'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"><cbc:ID>{n}</cbc:ID>{r}'
           '<cac:TaxTotal><cbc:TaxAmount currencyID="EUR">{t}</cbc:TaxAmount></cac:TaxTotal><cac:LegalMonetaryTotal>'
           '<cbc:TaxExclusiveAmount currencyID="EUR">{e}</cbc:TaxExclusiveAmount><cbc:PayableAmount currencyID="EUR">{p}</cbc:PayableAmount>'
           '</cac:LegalMonetaryTotal></{k}>').format(k=kind, n=escape(d["number"]), r=ref, t=money(d["tax_cents"]), e=money(d["net_cents"]), p=money(total))
    return 200, xml.encode(), "application/xml"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def handle_all(self):
        size = int(self.headers.get("Content-Length") or 0)
        try:
            result = self.route(json.loads(self.rfile.read(size) or b"{}"))
        except Refused as e:
            result = e.status, {"error": e.text}
        except KeyError:
            result = 404, {"error": "not found"}
        status, data = result[:2]
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", result[2] if len(result) > 2 else "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PATCH = do_DELETE = handle_all

    def route(self, body):
        p, m = self.path.strip("/").split("/"), self.command
        if p[0] == "customers":
            if m == "POST" and len(p) == 1:
                c = {"id": next(ids), "name": body["name"], "address": body.get("address")}
                customers[c["id"]] = c
                return 201, c
            if m == "PATCH" and len(p) == 2:
                customers[int(p[1])].update({k: body[k] for k in ("name", "address") if k in body})
                return 200, customers[int(p[1])]
        if p == ["invoices"] and m == "POST":
            return create(body)
        if p[0] == "invoices" and len(p) in (2, 3) and p[1].isdigit():
            d, action = docs[int(p[1])], (m,) + tuple(p[2:])
            if action == ("GET",):
                return 200, view(d)
            if action == ("PATCH",):
                return change(d, body)
            if action == ("DELETE",):
                return delete(d)
            if action == ("POST", "finalize"):
                return finalize(d)
            if action == ("POST", "credit-notes"):
                return credit(d, body)
            if action == ("GET", "e-invoice"):
                return e_invoice(d)
        raise KeyError(self.path)


class Server(ThreadingHTTPServer):
    request_queue_size, daemon_threads = 128, True


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__ + "".join("\n  %-15s %s" % f for f in FLAWS.items()))
    mode = sys.argv[1]
    ACTIVE = set() if mode == "good" else set(FLAWS) - NOT_IN_BAD if mode == "bad" else set(mode.split(","))
    if ACTIVE - set(FLAWS):
        sys.exit("unknown flaw: " + ", ".join(ACTIVE - set(FLAWS)))
    server = Server(("127.0.0.1", int(sys.argv[2])), Handler)
    print("READY %d" % server.server_address[1], flush=True)
    if sys.argv[2] == "0":                                    # started by a test: end when the test closes stdin
        threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
    server.serve_forever()
