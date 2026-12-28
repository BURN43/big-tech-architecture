#!/usr/bin/env python3
"""Refunds, disputes and card data: is money given back only once, booked, visible, and is no card number kept?

  python3 tests/payments-refunds.py audit export.json     YOUR payments, refunds and disputes in the form below. No network.
  python3 tests/payments-refunds.py page checkout.html --provider HOST [--allow HOST]
        YOUR saved payment page: own card fields, scripts, frames and styles from other hosts. No network, sees no scripts added later.
  python3 tests/payments-refunds.py http://127.0.0.1:PORT  app with the routes of fixtures/refunds_server.py
  python3 tests/payments-refunds.py selftest

export.json, amounts in whole cents, times in seconds since 1970 (leave out names and mail addresses):
{"as_of": 1800000000,
 "payments": [{"id": "p1", "amount_cents": 5000, "invoice": "INV-1"}],
 "refunds": [{"id": "r1", "payment": "p1", "amount_cents": 1000, "status": "succeeded", "key": "k1", "actor": "support:a",
              "reason": "...", "created_at": 1799990000, "needs_action": false}],
 "disputes": [{"id": "d1", "payment": "p1", "amount_cents": 4000, "withdrawn_cents": 4000, "fee_cents": 0, "status": "needs_response",
               "opened_at": 1799990000, "closed_at": null, "due_at": 1800500000, "evidence_at": null, "access_decision": "..."}],
 "credit_notes": [{"number": "C1", "invoice": "INV-1", "refund": "r1", "total_cents": 1000}],
 "ledger": [{"tx": "t1", "ref": "p1", "account": "provider_balance", "amount_cents": 5000}]}
refunds: status pending|requires_action|succeeded|failed|canceled; needs_action = failed or canceled and not yet paid another way.
disputes: status as at Stripe, or open; warning_* = inquiry without money. due_at 0 = the bank allows no answer. withdrawn_cents = taken by the provider, without it the
full amount is assumed. opened_at = start of the real dispute, not of the inquiry.
credit_notes: a wrong one stays and gets a new document {"number", "invoice", "corrects": "C1", "total_cents"} that takes it back.
A credit note without any refund (goodwill, open invoice) carries "refund": null.
ledger: ref = ID of the payment, refund or dispute, null for other bookings such as payouts. The account with your money at the
provider must be called provider_balance. "ledger": null = not exported. Unknown statuses and references give unclear.
Never contacts a provider. Exit 0 = ok, 1 = gap, 2 = unclear."""
import copy, http.client, json, os, re, subprocess, sys, threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urlsplit
from sec_helpers import HERE, Check, Fixture, against_server, local_only, unclear

DAY = 86400
CARD_NAME = re.compile(r"(?<!gift)(?<!gift[ _-])(?<!post)card[ _-]?(number|no\b|num|cvc|cvv|csc|code|exp)|credit[ _-]?card|\bcc[ _-]?(number|num|csc|exp)|\bpan\b|\bcvv2?\b|\bcvc2?\b"
                       r"|security.?code", re.I)
OPEN_REFUND, DEBT = ("pending", "requires_action"), ("failed", "canceled")
OPEN_DISPUTE = ("open", "needs_response", "under_review", "appeal_needs_response", "appeal_under_review")
INQUIRY = ("warning_needs_response", "warning_under_review", "warning_closed")


def has_card(text):
    """13 to 19 digits that start like a payment card and have a valid check digit (Luhn); blank, dash, dot, underscore allowed."""
    for m in re.findall(r"(?<!\d)(?:[3-6]|2[ ._-]?[2-7])(?:[ ._-]?\d){11,18}(?!\d)", text):
        d = [int(c) for c in re.sub(r"\D", "", m)][::-1]
        if 13 <= len(d) <= 19 and sum(d[0::2] + [sum(divmod(2 * x, 10)) for x in d[1::2]]) % 10 == 0:
            return True
    return False


def demo_card(sep=""):
    """An invented number that only has a valid check digit; built here so that no card-like text stands in the file."""
    n = next(n for n in ("4" + "0" * 14 + str(i) for i in range(10)) if has_card(n))
    return sep.join(n[i:i + 4] for i in range(0, 16, 4))


def texts(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from texts(v, "%s.%s" % (path, k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from texts(v, "%s[%d]" % (path, i))
    elif isinstance(x, (str, int)) and not isinstance(x, bool):
        yield path.lstrip("."), str(x)


def held(d):
    return d["amount_cents"] if d.get("withdrawn_cents") is None else d["withdrawn_cents"] - d.get("reinstated_cents", 0)


def audit(e, pending_days=10):
    """Returns (Check, open points)."""
    p, unknown = Check(), []
    pay = {x["id"]: x for x in e["payments"]}
    refunds, disputes, notes = e["refunds"], e["disputes"], e["credit_notes"]
    if not pay:
        raise ValueError("no payments in the file")
    given, taken, keys, noted, by_invoice = (defaultdict(int) for _ in range(5))
    invoice_of = {r["id"]: pay[r["payment"]]["invoice"] for r in refunds if r["payment"] in pay}
    first, numbers = {n["number"]: n for n in notes}, [n["number"] for n in notes]
    p.expect(len(first) == len(numbers), "credit note number used twice: %s" % ", ".join(sorted({str(x) for x in numbers if numbers.count(x) > 1})))
    for n in notes:
        source, sign = n, 1
        if n.get("corrects"):
            source, sign = first.get(n["corrects"]), -1
            if not source:
                unknown.append("%s: corrects %s, which is not in the file" % (n["number"], n["corrects"]))
                continue
        p.expect(not n.get("void"), "%s: credit note voided after it was issued, write a new document instead" % n["number"])
        p.expect(type(n["total_cents"]) is int and n["total_cents"] > 0, "%s: credit note amount is not a whole positive number" % n["number"])
        by_invoice[n["invoice"]] += sign * n["total_cents"]
        if "refund" in source and source["refund"] is None:
            continue                               # credit without a payout, for example goodwill on an open invoice
        if source.get("refund") not in invoice_of:
            unknown.append("%s: refund %s is not in the file" % (n["number"], source.get("refund")))
            continue
        p.expect(n["invoice"] == invoice_of[source["refund"]], "%s: credit note names the wrong invoice" % n["number"])
        noted[source["refund"]] += sign * n["total_cents"]
    for d in disputes:
        n = d["id"]
        if d["payment"] not in pay:
            unknown.append("%s: payment %s is not in the file" % (n, d["payment"]))
        if d["status"] not in OPEN_DISPUTE + INQUIRY + ("won", "lost"):
            unknown.append("%s: dispute status %s is not known here" % (n, d["status"]))
        if d["status"] in OPEN_DISPUTE + ("lost",):
            taken[d["payment"]] += held(d)
        p.expect(d.get("due_at") is not None or not d["status"].endswith(("open", "needs_response")), "%s: no deadline stored" % n)
        sent = d.get("evidence_at") if (d.get("evidence_at") or 0) >= (d.get("opened_at") or 0) else None      # older = the answer to the inquiry
        late = d.get("due_at") and (sent or (e["as_of"] if d["status"] in ("open", "needs_response", "warning_needs_response") else 0)) > d["due_at"]
        p.expect(not late, "%s: deadline passed without evidence, or evidence sent too late" % n)
        p.expect(d["status"] in INQUIRY or d.get("access_decision"), "%s: no decision about access stored" % n)
    for r in refunds:
        n, status = r["id"], r["status"]
        if r["payment"] not in pay:
            unknown.append("%s: payment %s is not in the file" % (n, r["payment"]))
            continue
        if status not in OPEN_REFUND + DEBT + ("succeeded",):
            unknown.append("%s: refund status %s is not known here" % (n, status))
            continue
        a = r["amount_cents"]
        p.expect(type(a) is int and a > 0, "%s: amount is not a whole positive number" % n)
        given[r["payment"]] += a                   # a failed refund is still owed or was paid another way
        if noted[n] == 0 and status in DEBT:       # never credited, or the credit was taken back by a new document
            given[r["payment"]] -= a
        keys[r.get("key")] += 1
        p.expect(r.get("key"), "%s: no idempotency key" % n)
        p.expect(r.get("actor") and r.get("reason"), "%s: who refunded and why is not stored" % n)
        p.expect(status not in DEBT or r.get("needs_action") is not None, "%s: failed refund without a follow-up mark" % n)
        p.expect(not (status in DEBT and r.get("needs_action")), "%s: failed refund still open, the customer has no money" % n)
        p.expect(status not in OPEN_REFUND or e["as_of"] - r["created_at"] <= pending_days * DAY, "%s: pending for more than %d days" % (n, pending_days))
        p.expect(noted[n] == a or (noted[n] == 0 and status != "succeeded"), "%s: credit note and refund do not match" % n)
        during = [d["id"] for d in disputes if d["payment"] == r["payment"] and d["status"] not in INQUIRY
                  and d["opened_at"] < r["created_at"] < (d["closed_at"] or float("inf"))]
        p.expect(not during, "%s: refunded although dispute %s was open" % (n, ", ".join(during)))
    for k, n in keys.items():
        p.expect(not k or n == 1, "one idempotency key stands on %d refunds" % n)
    for i, x in pay.items():
        p.expect(given[i] <= x["amount_cents"], "%s: refunds %d are above the payment %d" % (i, given[i], x["amount_cents"]))
        p.expect(not taken[i] or given[i] + taken[i] <= x["amount_cents"], "%s: refunds %d and disputes %d together take more than the payment %d"
                 % (i, given[i], taken[i], x["amount_cents"]))
    for invoice in {x["invoice"] for x in pay.values()}:       # several payments can belong to one invoice
        p.expect(by_invoice[invoice] <= sum(x["amount_cents"] for x in pay.values() if x["invoice"] == invoice),
                 "%s: credit notes are above the invoice" % invoice)
    if e.get("ledger") is None:
        unknown.append("no ledger in the file, bookings not checked")
    else:
        tx, moved, refs = defaultdict(int), defaultdict(int), set()
        for row in e["ledger"]:
            tx[row["tx"]] += row["amount_cents"]
            moved[row["ref"]] += row["amount_cents"] if row["account"] == "provider_balance" else 0
            refs.add(row["ref"])
        for t, total in tx.items():
            p.expect(total == 0, "%s: booking does not add up to zero" % t)
        want = {i: [x["amount_cents"]] for i, x in pay.items()}
        for r in refunds:                          # some providers debit at the request, some at the end
            want[r["id"]] = {"succeeded": [-r["amount_cents"]], "pending": [0, -r["amount_cents"]], "requires_action": [0, -r["amount_cents"]],
                             "failed": [0], "canceled": [0]}.get(r["status"])
        for d in disputes:
            n, fee = d["id"], d["fee_cents"]
            want[n] = [0] if d["status"] in INQUIRY else [-fee] if d["status"] == "won" else [-fee - held(d)] if d["status"] in OPEN_DISPUTE + ("lost",) else None
            if d["status"] in OPEN_DISPUTE and moved[n] == 0 and want[n] != [0]:
                unknown.append("%s: open dispute without a booking: withdrawal not arrived yet, or missed?" % n)
                want[n] = None
        for ref, sums in want.items():
            p.expect(sums is None or moved[ref] in sums, "%s: ledger moves %d at the provider, expected %s" % (ref, moved[ref], " or ".join(map(str, sums or []))))
        unknown += ["ledger: %s is not in the file" % x for x in sorted(map(str, refs - set(want) - {None}))]
    for path, text in texts(e):
        p.expect(not has_card(text), "%s: looks like a card number (value not shown)" % path)
    return p, unknown


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields, self.sources, self.inline = [], [], 0
        self.label, self.labels, self.unnamed = None, {}, []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("input", "select", "textarea") and a.get("type", "").lower() not in ("hidden", "radio", "checkbox", "button", "submit", "image"):
            name = next((a[k] for k in ("autocomplete", "name", "id", "placeholder", "aria-label") if CARD_NAME.search(a.get(k, ""))), None)
            self.fields += [name] if name else []
            if not name:
                self.unnamed.append((a.get("id"), self.label))
        if tag == "label":
            self.label = a.get("for") or object()  # without "for" the label belongs to the field inside it
        if (tag == "form" and a.get("action")) or (tag == "base" and a.get("href")):
            self.sources.append((tag, a.get("action") or a["href"]))
        if tag in ("script", "iframe"):
            if a.get("src"):
                self.sources.append((tag, a["src"]))
            elif tag == "script":
                self.inline += 1
        if tag == "link" and a.get("href") and re.search(r"stylesheet|preload", a.get("rel", ""), re.I):
            self.sources.append((tag, a["href"]))
        if tag in ("object", "embed") and (a.get("data") or a.get("src")):
            self.sources.append((tag, a.get("data") or a["src"]))

    def handle_data(self, data):
        if self.label:
            self.labels[self.label] = self.labels.get(self.label, "") + data

    def handle_endtag(self, tag):
        if tag == "label":
            self.label = None

    def card_fields(self):
        """Fields named like card data, or with a label that asks for it."""
        texts_ = [self.labels.get(i, "") + " " + self.labels.get(around, "") for i, around in self.unnamed]
        return self.fields + [t.strip() for t in texts_ if CARD_NAME.search(t)]


def check_page(html, provider, allowed=()):
    """Returns (Check, open points)."""
    if not html.strip():
        raise ValueError("empty page")
    q, p = Page(), Check()
    q.feed(html)
    ok = set(provider) | set(allowed)
    p.expect(not q.card_fields(), "own card field on the page: %s" % ", ".join(q.card_fields()))
    foreign = sorted({"%s %s" % (t, urlsplit(s).hostname) for t, s in q.sources if urlsplit(s).hostname and urlsplit(s).hostname not in ok})
    p.expect(not foreign, "not on the list of allowed hosts: %s" % ", ".join(foreign))
    seen = any(urlsplit(s).hostname in provider for t, s in q.sources if t != "base")
    return p, [] if seen or p.findings else ["nothing from %s in the saved page (redirect, or added later by a script)" % ", ".join(provider)]


def check_app(base):
    u = urlsplit(base)
    n, line = {"key": 0, "event": 0}, threading.local()

    def call(method, path, body=None, headers=None):
        if not hasattr(line, "c"):                 # one open connection per thread, otherwise the selftest uses up local ports
            line.c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        c = line.c
        c.request(method, path, json.dumps(body) if body is not None else None, dict({"Content-Type": "application/json"}, **(headers or {})))
        r = c.getresponse()
        status, raw, kind = r.status, r.read().decode(), r.getheader("Content-Type") or ""
        if status == 404:
            raise LookupError("route %s missing" % path)
        return status, raw if "html" in kind else json.loads(raw or "{}")

    def get(path):
        return call("GET", path)[1]

    def pay(customer, amount=1000):
        s, v = call("POST", "/checkout", {"customer": customer, "amount_cents": amount, "payment_token": "tok_demo"})
        if s != 201:
            raise LookupError("plain checkout fails with %s" % s)
        return v["id"]

    def refund(pid, amount, key=None, actor="admin:kim", **more):
        n["key"] += 1
        key = "test-%d" % n["key"] if key is None else key
        body = dict({"amount_cents": amount, "currency": currency, "reason": "requested by customer"}, **more)
        return call("POST", "/payments/%s/refunds" % pid, body, dict({"X-Actor": actor}, **({"Idempotency-Key": key} if key else {})))

    def event(type_, eid=None, **more):
        n["event"] += 1
        return call("POST", "/provider/events", dict({"id": eid or "evt_%d" % n["event"], "type": type_}, **more))[0]

    def dispute(did, pid, amount=1000, eid=None, status="needs_response"):
        return event("dispute.created", eid, dispute=did, payment=pid, amount_cents=amount, due_at=now + 10 * DAY, status=status)

    def withdrawn(did, amount=1000, eid=None):
        return event("dispute.funds_withdrawn", eid, dispute=did, amount_cents=amount, fee_cents=fee, booking="out_" + did)

    def reinstated(did, amount=1000):
        return event("dispute.funds_reinstated", dispute=did, amount_cents=amount, booking="back_" + did)

    def money(*refs):
        return sum(r["amount_cents"] for r in get("/export")["ledger"] if r["account"] == "provider_balance" and r["ref"] in refs)

    def notes(rid):
        return [x["total_cents"] for x in get("/export")["credit_notes"] if x.get("refund") == rid and not x.get("void")]

    def debt(rid):
        return -sum(r["amount_cents"] for r in get("/export")["ledger"] if r["account"] == "customer_payable" and r["ref"] == rid)

    def access(customer):
        return get("/access/" + customer)["access"]

    def alerted(kind, ref):
        return {"kind": kind, "ref": ref} in get("/alerts")

    p, conf, now = Check(), get("/config"), get("/export")["as_of"]
    fee, currency = conf["dispute_fee_cents"], conf["currency"]

    # partial and full refund, upper limit, pending and final
    a = pay("cust-a")
    before = get("/export")["ledger"]
    s, r1 = refund(a, 400)
    if s != 201:
        raise LookupError("plain refund fails with %s" % s)
    v = get("/payments/" + a)
    p.expect(r1["status"] == "pending" and v["refunded_cents"] == 0 and v["pending_refund_cents"] == 400,
        "refund counts as finished before the provider confirms it")
    p.expect(refund(a, 700)[0] == 409, "refunds together exceed the payment (pending ones are not counted)")
    event("refund.requires_action", refund=r1["id"])
    p.expect(get("/payments/" + a)["pending_refund_cents"] == 400 and refund(a, 700)[0] == 409, "refund that waits for the customer's bank details no longer counts")
    event("refund.succeeded", refund=r1["id"])
    p.expect(access("cust-a") == "full", "partial refund ends the access")
    first = notes(r1["id"])
    p.expect(first, "refund without a credit note for the invoice")
    p.expect(sum(first) <= 400, "credit note is higher than the refund")
    p.expect(not first or sum(first) >= 400, "credit note is lower than the refund")
    p.expect(any(x["refund"] == r1["id"] and x["actor"] == "admin:kim" and x["amount_cents"] == 400 and x["reason"] for x in get("/audit")),
             "no audit entry with person, amount and reason")
    p.expect(get("/export")["ledger"][:len(before)] == before, "refund changes old ledger rows instead of adding a counter booking")
    s, r2 = refund(a, 600)
    event("refund.succeeded", refund=r2.get("id", r1["id"]))
    p.expect(access("cust-a") == "none", "fully refunded, but access stays")

    a1, a2 = pay("cust-two"), pay("cust-two")
    event("refund.succeeded", refund=refund(a1, 1000)[1].get("id"))
    p.expect(access("cust-two") == "full" and get("/payments/" + a2)["state"] == "paid", "refund of one payment ends the access that another payment bought")

    # two requests at the same moment, repeats, bad input, roles
    b = pay("cust-b")
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda i: refund(b, 400, "race-%d" % i)[0], range(8)))
    clean = set(got) <= {201, 409}
    got += [refund(b, 400, "race-late-%d" % i)[0] for i in range(3)]
    p.expect(clean and got.count(201) == 2, "simultaneous refunds: %d of 8 accepted, %d refused with 409; exactly 2 fit" % (got.count(201),
        got.count(409)))
    c = pay("cust-c")
    with ThreadPoolExecutor(4) as pool:
        ids = {x[1].get("id") for x in pool.map(lambda _: refund(c, 300, "same-key"), range(4))}
    p.expect(len(ids - {None}) == 1, "same idempotency key pays more than once")
    p.expect(refund(c, 200, "same-key")[0] in (400, 409, 422), "same key with another amount is accepted silently")
    p.expect(refund(c, 10, "")[0] in (400, 422), "refund without an idempotency key is accepted")
    p.expect(all(refund(c, x)[0] in (400, 422) for x in (0, -5, 1.5, "7")) and refund(c, 1, currency="XXX")[0] in (400, 409, 422),
             "zero, negative, broken amount or foreign currency is accepted")
    p.expect(refund(c, 10, actor="viewer:lee")[0] in (401, 403), "a role without the right can refund")
    big = pay("cust-big", conf["support_limit_cents"] * 2)
    p.expect(refund(big, conf["support_limit_cents"] + 1, actor="support:sam")[0] == 403, "support can refund above its limit")

    # failed refunds
    d = pay("cust-d")
    rid = refund(d, 1000)[1]["id"]
    event("refund.failed", refund=rid, reason="lost_or_stolen_card")
    r = get("/refunds/" + rid)
    p.expect(r["status"] == "failed" and r["needs_action"] and alerted("refund_failed", rid) and get("/payments/" + d)["pending_refund_cents"] == 0,
             "failed refund goes unnoticed or still counts as on its way")
    p.expect(debt(rid) == 1000, "failed refund is not booked as a debt to the customer")
    p.expect(refund(d, 1000)[0] == 409, "amount of a failed refund can be refunded again while it is still owed, second credit note")
    event("refund.succeeded", refund=rid)
    p.expect(get("/refunds/" + rid)["status"] != "succeeded" or r["status"] == "succeeded", "late success message overwrites a failed refund")
    paid = [call("POST", "/refunds/%s/paid" % rid, {"reference": "bank transfer"})[0] for _ in range(2)]
    p.expect(paid[0] == 200 and debt(rid) == 0, "debt paid another way is refused or stays in the books")
    p.expect(paid[1] == 409, "debt from a failed refund can be paid twice")
    f = pay("cust-f")
    rid = refund(f, 1000)[1]["id"]
    event("refund.succeeded", refund=rid)
    KEEP = ("number", "invoice", "refund", "total_cents", "void")
    frozen = lambda: [{k: x.get(k) for k in KEEP} for x in get("/export")["credit_notes"] if x.get("refund") == rid]
    issued = frozen()
    event("refund.failed", refund=rid, reason="unknown")
    p.expect(get("/refunds/" + rid)["status"] == "failed" and money(rid) == 0, "refund that fails after success is not taken back in the books")
    p.expect(debt(rid) == 1000 and alerted("refund_failed", rid), "late failure without debt or alarm")
    p.expect(frozen() == issued, "issued credit note is changed or voided after a failed refund")
    w = pay("cust-w")
    rid = refund(w, 1000)[1]["id"]
    event("refund.requires_action", refund=rid)
    event("refund.canceled", refund=rid)
    r = get("/refunds/" + rid)
    p.expect(debt(rid) == 1000 and alerted("refund_failed", rid) and refund(w, 1000)[0] == 409, "canceled refund: no debt, no alarm, or refundable again")
    p.expect(r["status"] == "canceled" and r["needs_action"], "canceled refund goes unnoticed")

    # inquiries: no money, no block, not in the rate
    q, q2, counted = pay("cust-q"), pay("cust-q2"), get("/metrics")["disputes_opened"]
    dispute("iq_1", q, status="warning_needs_response")
    p.expect(money("iq_1") == 0, "inquiry is booked like a dispute, although no money moved")
    p.expect(get("/metrics")["disputes_opened"] == counted, "inquiry counts in the dispute rate")
    p.expect(refund(q, 1000)[0] == 201, "inquiry blocks the full refund that could settle it")
    dispute("iq_2", q2, status="warning_needs_response")
    call("POST", "/disputes/iq_2/evidence", {"text": "answer to the inquiry"})
    event("dispute.updated", dispute="iq_2", status="needs_response", due_at=now + 10 * DAY)
    p.expect(get("/disputes/iq_2")["status"] == "needs_response" and refund(q2, 100)[0] == 409, "inquiry that becomes a dispute stays an inquiry")
    p.expect(call("POST", "/disputes/iq_2/evidence", {"text": "answer to the dispute"})[0] == 200, "answer to the inquiry blocks the answer to the dispute")
    p.expect(get("/metrics")["disputes_opened"] == counted + 1, "escalated inquiry is missing in the dispute rate")

    # disputes: hold, fee, access, no second payout, deadline, evidence
    g, g2 = pay("cust-g"), pay("cust-g2")
    pend, back = refund(g, 100)[1]["id"], refund(g2, 400)[1]["id"]
    event("refund.succeeded", refund=back)
    dispute("dp_g", g)
    dispute("dp_g2", g2)
    p.expect(alerted("refund_and_dispute", g), "dispute on a payment with a pending refund raises no alarm")
    p.expect(alerted("refund_and_dispute", g2), "full dispute after a finished partial refund raises no alarm")
    event("refund.succeeded", refund=pend)
    h = pay("cust-h")
    s1, s2 = event("dispute.closed", "evt_early", dispute="dp_h", status="won"), dispute("dp_h", h, eid="evt_dispute_h")
    p.expect(money("dp_h") == 0, "money is booked when the case opens, not when the provider withdraws it")
    decision = get("/disputes/dp_h")["access_decision"]
    p.expect(decision, "no decision about access stored for the dispute")
    p.expect(refund(h, 100)[0] == 409, "refund on an open dispute, money can leave twice")
    withdrawn("dp_h")
    p.expect(money("dp_h") == -1000 - fee, "money and fee are not booked when the provider withdraws them")
    call("POST", "/test/set", {"now": now + 8 * DAY})
    p.expect(alerted("evidence_due", "dp_h"), "no alarm before the evidence deadline")
    p.expect(call("POST", "/disputes/dp_h/evidence", {"text": "order log, refund policy"})[0] == 200, "evidence before the deadline is refused")
    p.expect(call("POST", "/disputes/dp_h/evidence", {"text": "more"})[0] == 409, "evidence can be sent twice, the provider takes only the first")
    call("POST", "/test/set", {"now": now})
    z = pay("cust-z")
    event("dispute.created", dispute="dp_z", payment=z, amount_cents=1000, due_at=None, status="lost")
    p.expect(call("POST", "/disputes/dp_z/evidence", {"text": "too bad"})[0] == 409, "answer is accepted although the bank allows none")
    k = pay("cust-k")
    call("POST", "/test/set", {"now": now})
    for eid in ("evt_k", "evt_k", "evt_k2"):
        dispute("dp_k", k, eid=eid)
    for eid in ("evt_k3", "evt_k3"):
        withdrawn("dp_k", eid=eid)
    p.expect(money("dp_k") >= -1000 - fee, "repeated event is booked twice")
    before = money("dp_k")
    withdrawn("dp_k", eid="evt_k4")
    p.expect(money("dp_k") == before, "same withdrawal under a new event ID is booked again")
    call("POST", "/test/set", {"now": now + 11 * DAY})
    p.expect(call("POST", "/disputes/dp_k/evidence", {"text": "late"})[0] == 409, "evidence is accepted after the deadline")
    call("POST", "/test/set", {"now": now})
    counted = get("/metrics")["disputes_opened"]
    event("dispute.closed", "evt_early", dispute="dp_h", status="won")
    row = get("/disputes/dp_h")
    p.expect(s1 >= 400 and row["status"] == "won", "event that arrives before its dispute is lost")
    if row["status"] != "won":
        event("dispute.closed", dispute="dp_h", status="won")
    reinstated("dp_h")
    after = money("dp_h")
    event("dispute.funds_reinstated", dispute="dp_h", amount_cents=1000, booking="back_dp_h")
    p.expect(money("dp_h") == after, "same return under a new event ID is booked again")
    p.expect(money("dp_h") != -1000 - fee, "won dispute: money is not booked back")
    p.expect(money("dp_h") in (-1000 - fee, -fee, 0), "won dispute: wrong amount is booked back")
    p.expect(money("dp_h") != 0, "won dispute: fee is booked back, although the contract keeps it")
    event("dispute.closed", dispute="dp_k", status="lost")
    lost = refund(k, 100)[0]
    part = pay("cust-part")
    dispute("dp_part", part, 300)
    withdrawn("dp_part", 300)
    event("dispute.closed", dispute="dp_part", status="lost")
    p.expect(lost == 409 and refund(part, 800)[0] == 409 and refund(part, 700)[0] == 201, "money taken by a lost dispute does not count in the refund limit")
    event("dispute.closed", dispute="dp_k", status="won")
    p.expect(get("/disputes/dp_k")["status"] == "won", "lost dispute that is won later stays lost")

    # early fraud warnings and the rate
    m = pay("cust-m")
    disputes = len(get("/export")["disputes"])
    event("early_fraud_warning.created", warning="fw_1", payment=m)
    rate = get("/metrics")
    p.expect(alerted("early_fraud_warning", m) and rate["early_fraud_warnings"] == 1, "early fraud warning is ignored")
    p.expect(len(get("/export")["disputes"]) == disputes and get("/payments/" + m)["state"] != "disputed", "early fraud warning is treated as a dispute")
    p.expect(rate["disputes_opened"] > counted and rate["alarm"], "won disputes are missing in the dispute rate")

    # card data
    card = demo_card()
    s = call("POST", "/checkout", {"customer": "cust-x", "amount_cents": 500, "card_number": card, "cvc": "98765"})[0]
    p.expect(s in (400, 422) and card not in get("/test/dump")["text"] and "98765" not in get("/test/dump")["text"], "own server accepts and keeps card number and CVC")
    s = refund(m, 1, reason="please pay to " + card)[0]
    p.expect(s in (201, 400, 422) and card not in get("/test/dump")["text"], "card number in a free text field is stored")
    found = check_page(get("/checkout/page"), ["pay.provider.example"])[0].findings
    p.expect(not any("own card field" in x for x in found), "payment page has its own card field")
    p.expect(not any("allowed hosts" in x for x in found), "payment page loads a script or style from an unknown host")
    return p


# flaw in the fixture -> words that must appear in the finding
EXPECTED = {
    "no_cap": "exceed the payment (pending", "race": "simultaneous refunds", "parallel_error": "simultaneous refunds", "key_repeat": "pays more than once",
    "key_other_body": "another amount", "bad_amount": "zero, negative", "role": "without the right", "limit": "above its limit", "no_audit": "no audit entry",
    "pending_is_final": "before the provider confirms", "action_frees_amount": "bank details no longer counts", "failed_ignored": "failed refund goes unnoticed",
    "canceled_ignored": "canceled refund goes unnoticed", "failed_frees_amount": "refunded again while", "no_debt": "as a debt", "debt_paid_twice": "paid twice",
    "stale_success": "late success", "late_failure": "fails after success", "note_voided": "changed or voided", "ledger_edit": "changes old ledger rows",
    "no_credit_note": "without a credit note", "credit_note_too_high": "higher than the refund", "credit_note_too_low": "lower than the refund",
    "partial_ends_access": "partial refund ends", "full_keeps_access": "access stays", "refund_while_disputed": "open dispute, money",
    "chargeback_not_counted": "in the refund limit", "booked_on_created": "when the case opens", "hold_not_booked": "when the provider withdraws them",
    "won_not_returned": "not booked back", "won_wrong_amount": "wrong amount is booked back", "fee_returned": "fee is booked back",
    "event_twice": "booked twice", "dispute_twice": "new event ID", "early_event_lost": "before its dispute", "late_win_ignored": "stays lost",
    "inquiry_booked": "inquiry is booked", "inquiry_blocks_refund": "inquiry blocks", "inquiry_counted": "inquiry counts", "escalation_ignored": "stays an inquiry",
    "no_deadline_alarm": "evidence deadline", "evidence_twice": "sent twice", "late_evidence": "after the deadline",
    "access_undecided": "no decision about access", "no_double_alert": "pending refund raises no alarm", "no_refunded_alert": "partial refund raises no alarm",
    "warning_ignored": "warning is ignored", "warning_is_dispute": "treated as a dispute", "won_not_counted": "missing in the dispute rate",
    "card_stored": "accepts and keeps", "card_in_text": "free text", "own_card_field": "own card field", "foreign_script": "script or style from",
    "foreign_style": "script or style from", "second_answer_blocked": "blocks the answer to the dispute", "answer_without_deadline": "although the bank allows none",
    "debt_not_booked": "stays in the books", "debt_pay_refused": "stays in the books", "late_no_debt": "late failure without", "late_no_alarm": "late failure without",
    "canceled_frees_amount": "canceled refund: no debt", "return_twice": "same return under", "card_logged": "accepts and keeps", "reason_logged": "free text",
    "escalated_not_counted": "escalated inquiry is missing", "other_payment_ends_access": "that another payment bought"}


def sample():
    t = 1_800_000_000
    return {"as_of": t, "payments": [{"id": "p%d" % i, "amount_cents": 5000, "invoice": "INV-%d" % i} for i in (1, 2, 3)],
            "refunds": [dict(id="r1", payment="p1", amount_cents=2000, status="succeeded", key="k1", actor="support:a", reason="late", created_at=t - 9 * DAY,
                 needs_action=False),
                        dict(id="r2", payment="p1", amount_cents=3000, status="pending", key="k2", actor="support:a", reason="late", created_at=t - DAY,
                             needs_action=False)],
            "disputes": [dict(id="d1", payment="p2", amount_cents=5000, fee_cents=70, status="won", withdrawn_cents=5000, reinstated_cents=5000,
                 opened_at=t - 90 * DAY, closed_at=t - DAY, due_at=t - 80 * DAY, evidence_at=t - 85 * DAY, access_decision="limited"),
                         dict(id="d2", payment="p3", amount_cents=5000, fee_cents=70, status="needs_response", opened_at=t - DAY, closed_at=None,
                              due_at=t + DAY, evidence_at=None, access_decision="limited")],
            "credit_notes": [dict(number="C1", invoice="INV-1", refund="r1", total_cents=2000), dict(number="C2", invoice="INV-1", refund="r2", total_cents=3000)],
            "ledger": [dict(tx="%s-%d" % (ref, i), ref=ref, account=acc, amount_cents=c * sign)
                       for ref, amounts in (("p1", [5000]), ("p2", [5000]), ("p3", [5000]), ("r1", [-2000]), ("d1", [-5000, -70, 5000]), ("d2", [-5000, -70]))
                       for i, c in enumerate(amounts) for acc, sign in (("provider_balance", 1), ("other", -1))]}


AUDIT_FLAWS = [      # words in the finding, change that plants the flaw
    ("above the payment", lambda e: e["refunds"][1].update(amount_cents=3001)), ("stands on 2 refunds", lambda e: e["refunds"][1].update(key="k1")),
    ("no idempotency key", lambda e: e["refunds"][0].update(key=None)), ("who refunded", lambda e: e["refunds"][0].update(actor="")),
    ("whole positive", lambda e: e["refunds"][0].update(amount_cents=20.5)), ("still open", lambda e: e["refunds"][1].update(status="failed", needs_action=True)),
    ("still open", lambda e: e["refunds"][1].update(status="canceled", needs_action=True)),
    ("follow-up mark", lambda e: e["refunds"][1].update(status="failed", needs_action=None)),
    ("pending for more", lambda e: e["refunds"][1].update(created_at=1_700_000_000)),
    ("do not match", lambda e: e["credit_notes"].clear()), ("above the invoice", lambda e: e["credit_notes"][0].update(total_cents=5001)),
    ("do not match", lambda e: e["credit_notes"][0].update(total_cents=1)),
    ("number used twice", lambda e: e["credit_notes"][1].update(number="C1")), ("wrong invoice", lambda e: e["credit_notes"][0].update(invoice="INV-2")),
    ("voided", lambda e: e["credit_notes"][0].update(void=True)),
    ("are above the payment", lambda e: e["refunds"][1].update(status="requires_action", amount_cents=3001)),
    ("together take more", lambda e: e["refunds"][0].update(payment="p3")), ("sent too late", lambda e: e["disputes"][0].update(evidence_at=1_799_999_000)),
    ("d2: ledger moves", lambda e: e["disputes"][1].update(status="warning_needs_response")),
    ("was open", lambda e: e["refunds"][1].update(payment="p3", created_at=e["as_of"])), ("no deadline", lambda e: e["disputes"][1].update(due_at=None)),
    ("deadline passed", lambda e: e["disputes"][1].update(due_at=1_799_999_000)), ("no decision", lambda e: e["disputes"][1].update(access_decision=None)),
    ("d2: deadline passed", lambda e: e["disputes"][1].update(due_at=e["as_of"] - 60, evidence_at=e["as_of"] - 5 * DAY)),
    ("add up to zero", lambda e: e["ledger"][1].update(amount_cents=-4999)), ("d1: ledger moves", lambda e: e["disputes"][0].update(status="lost", reinstated_cents=0)),
    ("r1: ledger moves", lambda e: e["ledger"].__setitem__(slice(None), [x for x in e["ledger"] if x["ref"] != "r1"])),
    ("looks like a card number", lambda e: e["refunds"][0].update(reason="card " + demo_card())),
    ("looks like a card number", lambda e: e["refunds"][0].update(reason="nr" + demo_card("."))),
    ("looks like a card number", lambda e: e["refunds"][0].update(reason="x_" + demo_card("_")))]
AUDIT_UNCLEAR = [    # words in the open point, change that must not end as ok
    ("status suceeded", lambda e: e["refunds"][1].update(status="suceeded", amount_cents=9000)),
    ("status prevented", lambda e: e["disputes"][1].update(status="prevented")),
    ("payment p9", lambda e: e["disputes"][1].update(payment="p9")), ("payment p9", lambda e: e["refunds"][0].update(payment="p9")),
    ("refund r9", lambda e: e["credit_notes"][0].update(refund="r9")), ("corrects C9", lambda e: e["credit_notes"].append(dict(number="C3", invoice="INV-1",
         corrects="C9", total_cents=1))),
    ("ledger: x9", lambda e: e["ledger"].extend([dict(tx="y", ref="x9", account=a, amount_cents=c) for a, c in (("provider_balance", 5), ("other", -5))])),
    ("without a booking", lambda e: e["ledger"].__setitem__(slice(None), [x for x in e["ledger"] if x["ref"] != "d2"])),
    ("no ledger", lambda e: e.update(ledger=None))]
AUDIT_FINE = [       # must stay clean
    lambda e: (e["disputes"][1].update(status="lost", due_at=None, closed_at=e["as_of"])),
    lambda e: e["disputes"][1].update(due_at=0),
    lambda e: e["credit_notes"].append(dict(number="C3", invoice="INV-2", refund=None, total_cents=100)),
    lambda e: (e["payments"][1].update(invoice="INV-1"), e["credit_notes"].append(dict(number="C3", invoice="INV-1", refund="r3", total_cents=5000)),
               e["refunds"].append(dict(id="r3", payment="p2", amount_cents=5000, status="pending", key="k3", actor="support:a", reason="late",
                                        created_at=e["as_of"] - 60, needs_action=False))),
    lambda e: e["refunds"][1].update(status="failed", needs_action=False),
    lambda e: (e["refunds"][1].update(status="canceled", needs_action=False), e["credit_notes"].append(dict(number="C3", invoice="INV-1", corrects="C2",
         total_cents=3000))),
    lambda e: e["disputes"].append(dict(id="d3", payment="p1", amount_cents=5000, fee_cents=0, status="warning_needs_response",
         opened_at=e["as_of"] - 9 * DAY, closed_at=None, due_at=e["as_of"] + DAY, evidence_at=None, access_decision=None))]


def selftest():
    bad = []

    def run(mode):
        with Fixture("refunds_server.py", mode) as f:
            return mode, check_app("http://127.0.0.1:%d" % f.port)
    with ThreadPoolExecutor(8) as pool:
        results = dict(pool.map(run, ["bad", "good"] + list(EXPECTED)))
    results["bad"].report("bad (all flaws together)"), results["good"].report("good")
    for name, words in EXPECTED.items():
        if not any(words in f for f in results[name].findings):
            bad.append("app flaw %s not detected, findings: %s" % (name, results[name].findings))
    if results["good"].findings or not results["bad"].findings or len({r.count for r in results.values()}) != 1:
        bad.append("good is not clean, bad is clean, or the number of checks differs")
    clean, unknown = audit(sample())
    if clean.findings or unknown:
        bad.append("audit of the clean sample: %s %s" % (clean.findings, unknown))
    for words, plant in AUDIT_FLAWS:
        e = copy.deepcopy(sample())
        plant(e)
        if not any(words in f for f in audit(e)[0].findings):
            bad.append("audit flaw '%s' not detected" % words)
    for words, plant in AUDIT_UNCLEAR:
        e = copy.deepcopy(sample())
        plant(e)
        if not any(words in x for x in audit(e)[1]):
            bad.append("audit case '%s' not reported as unclear" % words)
    for i, plant in enumerate(AUDIT_FINE):
        e = copy.deepcopy(sample())
        plant(e)
        if audit(e)[0].findings or audit(e)[1]:
            bad.append("audit of fine case %d: %s %s" % (i, audit(e)[0].findings, audit(e)[1]))
    ours = '<script src="/app.js"></script>'
    pages = [("ok", '<iframe src="https://p.example/f"></iframe>' + ours),
        ("own card", '<input autocomplete="cc-number"><script src="https://p.example/v.js"></script>'),
             ("own card", '<input name="cardNumber">'), ("own card", '<input id="cvc">'), ("allowed hosts", '<script src="//x.example/a.js"></script>'),
                  ("open", ours),
             ("own card", '<input name="cardCvc">'), ("own card", '<input id="creditcard">'), ("own card", '<input autocomplete="cc-exp">'),
             ("allowed hosts", '<link rel="stylesheet" href="https://x.example/a.css">'), ("allowed hosts", '<object data="https://x.example/a"></object>'),
             ("own card", '<label for="x">Card number</label><input id="x">'), ("own card", '<label>CVC <input name="y"></label>'),
             ("allowed hosts", '<form action="https://x.example/pay"></form>'), ("allowed hosts", '<base href="https://x.example/">'),
             ("ok", '<input name="gift_card_code"><input name="postcard_number"><iframe src="https://p.example/f"></iframe>'),
             ("ok", '<input type="radio" id="creditcard"><iframe src="https://p.example/f"></iframe>')]
    for want, html in pages:
        c, unknown = check_page(html, ["p.example"])
        if want not in (" ".join(c.findings) or ("open" if unknown else "ok")):
            bad.append("page sample '%s' not judged correctly" % want)
    from_fixture = subprocess.run([sys.executable, os.path.join(HERE, "fixtures", "refunds_server.py"), "?"], capture_output=True, text=True).stderr
    if set(from_fixture.split(": ")[-1].split()) != set(EXPECTED):
        bad.append("the fixture has flaws without an expected finding")
    print("--- summary\nSingle app flaws: %d, audit flaws: %d, audit unclear: %d, audit fine: %d, page samples: %d"
          % (len(EXPECTED), len(AUDIT_FLAWS), len(AUDIT_UNCLEAR), len(AUDIT_FINE), len(pages)))
    for x in bad:
        print("  - " + x)
    print("SELFTEST: " + ("FAILED" if bad else "ok"))
    return 1 if bad else 0


def offline(path, judge):
    try:
        with open(path, encoding="utf-8") as f:
            p, unknown = judge(f.read())
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
        unclear("file not readable in the expected form: %s %s" % (type(e).__name__, e))
    if p.findings or not unknown:
        for x in unknown:
            print("  open: " + x)
        p.report()
        return 1 if p.findings else 0
    unclear("; ".join(unknown))


def main(args):
    if args == ["selftest"]:
        return selftest()
    if len(args) == 2 and args[0] == "audit":
        return offline(args[1], lambda text: audit(json.loads(text)))
    if len(args) >= 4 and args[0] == "page" and len(args) % 2 == 0 and set(args[2::2]) <= {"--provider", "--allow"} and "--provider" in args:
        hosts = {k: [v for o, v in zip(args[2::2], args[3::2]) if o == k] for k in ("--provider", "--allow")}
        return offline(args[1], lambda text: check_page(text, hosts["--provider"], hosts["--allow"]))
    if len(args) == 1 and args[0].startswith("http"):
        return against_server(lambda: check_app(local_only(args[0])))
    print(__doc__)
    unclear("no valid call")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
