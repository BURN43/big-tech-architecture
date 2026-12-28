#!/usr/bin/env python3
"""Example billing back end for tests/payments-refunds.py: refunds, disputes, no card data. Only 127.0.0.1, no provider.

  python3 tests/fixtures/refunds_server.py good|bad|FLAW PORT      (port 0 = free port; FLAW = one name from FLAWS)

CONTRACT (JSON, amounts in whole cents, times in seconds). Your app or a small adapter needs these routes:
  GET  /config                    {dispute_fee_cents, support_limit_cents, currency}
  POST /checkout                  {customer, amount_cents, payment_token} -> 201 payment; card fields -> 400 or 422
  GET  /checkout/page             HTML of the payment page; card fields only inside the provider's iframe
  GET  /payments/ID               {id, customer, amount_cents, refunded_cents, pending_refund_cents, owed_cents, state, invoice}
                                  pending = still on its way, owed = failed or canceled and not paid another way yet
  POST /payments/ID/refunds       {amount_cents, currency, reason}, headers Idempotency-Key and X-Actor: ROLE:NAME
                                  -> 201 refund (repeat of the same key: same refund); 400/422 bad input or no key;
                                  403 role or limit; 409 too much, disputed, or key used with another body
  GET  /refunds/ID                {id, payment, amount_cents, status: pending|requires_action|succeeded|failed|canceled, needs_action}
  POST /refunds/ID/paid           {reference} -> 200 once: a failed refund was paid another way, for example by bank transfer; else 409
  POST /provider/events           {id, type, ...} -> 200 processed, 409 object not known yet (send again later)
         refund.succeeded | refund.requires_action | refund.failed | refund.canceled {refund, reason}
         dispute.created {dispute, payment, amount_cents, due_at, status: needs_response|warning_needs_response}
         dispute.updated {dispute, status} | dispute.closed {dispute, status: won|lost|warning_closed}
         dispute.funds_withdrawn {dispute, amount_cents, fee_cents, booking} | dispute.funds_reinstated {dispute, amount_cents, booking}
         early_fraud_warning.created {warning, payment}
                                  booking = the provider's ID of the money movement. warning_* = inquiry, not a dispute
  GET  /disputes/ID               {id, payment, amount_cents, withdrawn_cents, reinstated_cents, fee_cents, status, due_at, evidence_at, access_decision}
  POST /disputes/ID/evidence      {text} -> 200 once and before due_at, else 409; once more after an inquiry became a dispute.
                                  due_at null or 0 = the bank allows no answer -> 409
  GET  /access/CUSTOMER           {access: full|limited|none}; the best one of all payments of this customer
  GET  /alerts                    [{kind, ref}], kinds: refund_failed, refund_and_dispute, evidence_due, early_fraud_warning
  GET  /metrics                   {payments, disputes_opened, early_fraud_warnings, dispute_activity_ppm, alarm}
  GET  /export                    {as_of, payments, refunds, disputes, credit_notes, ledger}, see payments-refunds.py
                                  ledger accounts used by the test: provider_balance, customer_payable (debt to the customer)
  GET  /audit                     [{actor, action, payment, refund, amount_cents, reason}]
  POST /test/set {now}            moves the clock (test only)
  GET  /test/dump                 {text}: everything stored plus the log (test only)
Real events need a signature check first; that is the job of payment-webhook-forgery and is left out here.
The fee, the limit and the alarm value are invented. A real app keeps this in a database: LOCK stands for a row lock."""
import contextlib, json, os, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FLAWS = """no_cap race parallel_error key_repeat key_other_body bad_amount role limit no_audit pending_is_final action_frees_amount
failed_ignored canceled_ignored failed_frees_amount no_debt debt_paid_twice stale_success late_failure note_voided ledger_edit no_credit_note
credit_note_too_high credit_note_too_low partial_ends_access full_keeps_access refund_while_disputed chargeback_not_counted
booked_on_created hold_not_booked won_not_returned won_wrong_amount fee_returned event_twice dispute_twice early_event_lost late_win_ignored
inquiry_booked inquiry_blocks_refund inquiry_counted escalation_ignored no_deadline_alarm evidence_twice late_evidence access_undecided
no_double_alert no_refunded_alert warning_ignored warning_is_dispute won_not_counted card_stored card_in_text own_card_field foreign_script
foreign_style second_answer_blocked answer_without_deadline debt_not_booked debt_pay_refused late_no_debt late_no_alarm canceled_frees_amount
return_twice card_logged reason_logged escalated_not_counted other_payment_ends_access""".split()
MODE = sys.argv[1]
if MODE not in ["good", "bad"] + FLAWS:
    sys.exit("mode must be good, bad or one of: " + " ".join(FLAWS))
FEE, SUPPORT_LIMIT, ALARM_PPM = 1500, 20000, 5000
LOCK = threading.RLock()
CLOCK = {"now": 1_800_000_000}
PAY, REF, DIS, NOTES, LEDGER, AUDIT, ALERTS, WARN, KEYS, SEEN, LOG = {}, {}, {}, [], [], [], [], {}, {}, set(), []
INFLIGHT, OPEN_REFUND, DEBT = [], ("pending", "requires_action"), ("failed", "canceled")
ACCESS = {}
CARD_FIELD = re.compile(r"^(card_?(number|no)|pan|cvc2?|cvv2?|security_?code)$", re.I)


def flaw(name):
    return MODE in ("bad", name)


def has_card(text):
    """13 to 19 digits that start like a payment card and have a valid check digit (Luhn); blank, dash, dot, underscore allowed."""
    for m in re.findall(r"(?<!\d)(?:[3-6]|2[ ._-]?[2-7])(?:[ ._-]?\d){11,18}(?!\d)", text):
        d = [int(c) for c in re.sub(r"\D", "", m)][::-1]
        if 13 <= len(d) <= 19 and sum(d[0::2] + [sum(divmod(2 * x, 10)) for x in d[1::2]]) % 10 == 0:
            return True
    return False


def book(ref, *lines):
    """Appends one transaction. Rows are never changed; the lines add up to zero."""
    tx = "tx%d" % (len(LEDGER) + 1)
    LEDGER.extend({"tx": tx, "ref": ref, "account": a, "amount_cents": c} for a, c in lines)


def alert(kind, ref):
    if {"kind": kind, "ref": ref} not in ALERTS:
        ALERTS.append({"kind": kind, "ref": ref})


def refunds_of(p, *status):
    return sum(r["amount_cents"] for r in REF.values() if r["payment"] == p["id"] and r["status"] in status)


def inquiry(d):
    return d["status"].startswith("warning")


def is_open(d):
    return d["status"] in ("needs_response", "under_review")


def view(p):
    paid = sum(r["amount_cents"] for r in REF.values() if r["payment"] == p["id"] and r["status"] in DEBT and not r["needs_action"])
    done, open_ = refunds_of(p, "succeeded") + paid, refunds_of(p, *(OPEN_REFUND[:1] if flaw("action_frees_amount") else OPEN_REFUND))
    owed = sum(r["amount_cents"] for r in REF.values() if r["payment"] == p["id"] and r["status"] in DEBT and r["needs_action"])
    state = "refunded" if done >= p["amount_cents"] else "partially_refunded" if done else "paid"
    states = [d["status"] for d in DIS.values() if d["payment"] == p["id"] and not inquiry(d)]
    if any(is_open(d) for d in DIS.values() if d["payment"] == p["id"]):
        state = "disputed"
    elif "lost" in states:
        state = "dispute_lost"
    return dict(p, refunded_cents=done, pending_refund_cents=open_, owed_cents=owed, state=state)


def left(p):
    """What may still be refunded: minus paid back, on its way, owed after a failure, and taken by disputes."""
    v = view(p)
    owed = 0 if flaw("failed_frees_amount") else v["owed_cents"]
    if flaw("canceled_frees_amount"):
        owed -= refunds_of(p, "canceled")
    taken = 0 if flaw("chargeback_not_counted") else sum(d["withdrawn_cents"] - d["reinstated_cents"] for d in DIS.values() if d["payment"] == p["id"])
    return p["amount_cents"] - v["refunded_cents"] - v["pending_refund_cents"] - owed - taken


def set_access(p):
    v = view(p)
    if v["state"] == "refunded" and not flaw("full_keeps_access"):
        a = "none"
    elif v["state"] == "partially_refunded" and flaw("partial_ends_access"):
        a = "none"
    else:
        a = {"disputed": "limited", "dispute_lost": "none"}.get(v["state"], "full")
    p["access"] = a                                       # each payment buys its own access
    rank = ("none", "limited", "full")
    ACCESS[p["customer"]] = a if flaw("other_payment_ends_access") else max((x["access"] for x in PAY.values() if x["customer"] == p["customer"]), key=rank.index)
    return a


def refund(pid, b, key, actor):
    p = PAY.get(pid)
    if not p:
        return 404, {}
    role, _, name = actor.partition(":")
    if not key:
        return 400, {"error": "Idempotency-Key missing"}
    a, reason = b.get("amount_cents"), str(b.get("reason") or "").strip()
    if not flaw("bad_amount") and (type(a) is not int or a <= 0 or b.get("currency") != "EUR" or not reason):
        return 422, {"error": "whole positive amount, currency of the payment and a reason are needed"}
    if role not in ("support", "admin") and not flaw("role"):
        return 403, {"error": "role may not refund"}
    if role == "support" and a > SUPPORT_LIMIT and not flaw("limit"):
        return 403, {"error": "above the limit of support"}
    if has_card(reason) and flaw("reason_logged"):
        LOG.append("refused " + reason)
    if has_card(reason) and not flaw("card_in_text"):
        return 422, {"error": "text looks like a card number"}
    body = json.dumps([pid, a, b.get("currency"), reason])
    if flaw("parallel_error"):
        INFLIGHT.append(key)
        time.sleep(0.05)
        crowded = len(INFLIGHT) > 1
        time.sleep(0.05)
        INFLIGHT.remove(key)
        if crowded:
            return 500, {"error": "deadlock"}
    with contextlib.nullcontext() if flaw("race") else LOCK:      # check and reservation must be one step
        if key in KEYS and not flaw("key_repeat"):
            old_body, rid = KEYS[key]
            if old_body != body and not flaw("key_other_body"):
                return 409, {"error": "key already used for another request"}
            return 201, REF[rid]
        blocked = [d for d in DIS.values() if d["payment"] == pid and (is_open(d) or (inquiry(d) and flaw("inquiry_blocks_refund")))]
        if blocked and not flaw("refund_while_disputed"):
            return 409, {"error": "payment is disputed, answer the dispute instead"}
        room = left(p)
        if flaw("race"):
            time.sleep(0.15)
        if a > room and not flaw("no_cap"):
            return 409, {"error": "only %d left" % room}
        with LOCK:
            rid = "re_%d" % (len(REF) + 1)
            REF[rid] = {"id": rid, "payment": pid, "amount_cents": a, "status": "pending", "needs_action": False, "key": key,
                        "actor": actor, "reason": reason, "created_at": CLOCK["now"]}
            KEYS[key] = (body, rid)
            if not flaw("ledger_edit"):
                book(rid, ("refunds", a), ("refunds_in_transit", -a))
            if not flaw("no_credit_note"):                # the decision reduces the invoice, the payout follows
                NOTES.append({"number": "CN-%d" % (len(NOTES) + 1), "invoice": p["invoice"], "refund": rid, "void": False,
                              "total_cents": p["amount_cents"] if flaw("credit_note_too_high") else 1 if flaw("credit_note_too_low") else a})
            if not flaw("no_audit"):
                AUDIT.append({"actor": actor, "action": "refund.create", "payment": pid, "refund": rid, "amount_cents": a, "reason": reason})
            if flaw("pending_is_final"):
                settle(REF[rid])
            return 201, REF[rid]


def settle(r):
    p, a = PAY[r["payment"]], r["amount_cents"]
    r["status"] = "succeeded"
    if flaw("ledger_edit"):                               # changes the old sale instead of booking against it
        for row in LEDGER:
            if row["ref"] == p["id"]:
                row["amount_cents"] -= a if row["amount_cents"] > 0 else -a
    else:
        book(r["id"], ("refunds_in_transit", a), ("provider_balance", -a))
    set_access(p)


def undo(r, status, reason):
    """The provider could not pay. The credit note stays, so the amount becomes a debt to the customer."""
    p, a = PAY[r["payment"]], r["amount_cents"]
    back = "provider_balance" if r["status"] == "succeeded" else "refunds_in_transit"
    r.update(status=status, needs_action=True, failure=reason)
    late = back == "provider_balance"
    book(r["id"], (back, a), ("refunds" if flaw("no_debt") or (late and flaw("late_no_debt")) else "customer_payable", -a))
    if flaw("note_voided"):
        for n in NOTES:
            n["void"] = n["void"] or n["refund"] == r["id"]
    if not (late and flaw("late_no_alarm")):
        alert("refund_failed", r["id"])


def paid_another_way(r):
    if r["status"] not in DEBT or not r["needs_action"] and not flaw("debt_paid_twice"):
        return 409, {"error": "nothing is owed for this refund"}
    if flaw("debt_pay_refused"):
        return 409, {"error": "refused"}
    r["needs_action"] = False
    if not flaw("debt_not_booked"):
        book(r["id"], ("customer_payable", r["amount_cents"]), ("bank", -r["amount_cents"]))
    set_access(PAY[r["payment"]])
    return 200, r


def balance_dispute(d):
    """Books only the difference between what should stand in the books and what does, so the order of events does not matter."""
    held = d["withdrawn_cents"] - d["reinstated_cents"]
    want = {"provider_balance": -held - d["fee_cents"], "dispute_fees": d["fee_cents"],
            "dispute_losses": held if d["status"] == "lost" else 0, "disputes_open": 0 if d["status"] == "lost" else held}
    now = {a: sum(x["amount_cents"] for x in LEDGER if x["ref"] == d["id"] and x["account"] == a) for a in want}
    lines = [(a, want[a] - now[a]) for a in want if want[a] != now[a]]
    if lines:
        book(d["id"], *lines)


def dispute_event(t, e, d):
    p = PAY[d["payment"]]
    if t == "dispute.funds_withdrawn":
        if not flaw("hold_not_booked") and (e["booking"] not in d["bookings"] or flaw("dispute_twice")) and not flaw("booked_on_created"):
            d["withdrawn_cents"] += e["amount_cents"]
            d["fee_cents"] += e["fee_cents"]
    elif t == "dispute.funds_reinstated":
        if not flaw("won_not_returned") and (e["booking"] not in d["bookings"] or flaw("return_twice")):
            d["reinstated_cents"] += 1 if flaw("won_wrong_amount") else e["amount_cents"]
            if flaw("fee_returned"):
                d["fee_cents"] = 0
    elif d["status"] != "won" and not (flaw("escalation_ignored") and inquiry(d)) and not (d["status"] == "lost" and flaw("late_win_ignored")):
        if inquiry(d) and not e["status"].startswith("warning"):
            if not flaw("second_answer_blocked"):
                d["evidence_at"] = None                   # the dispute needs its own answer
            d["was_inquiry"] = True
            d["opened_at"] = CLOCK["now"]                 # the real dispute begins here
        d["status"] = e["status"]
        if t == "dispute.closed":
            d["closed_at"] = CLOCK["now"]
        elif e.get("due_at"):
            d["due_at"] = e["due_at"]
    if "booking" in e:
        d["bookings"].append(e["booking"])
    balance_dispute(d)
    acc = set_access(p)
    if not flaw("access_undecided") and not inquiry(d):
        d["access_decision"] = {"access": acc, "rule": "dispute " + d["status"], "at": CLOCK["now"]}
    if not inquiry(d) and d["status"] != "won":
        done, open_ = view(p)["refunded_cents"], refunds_of(p, *OPEN_REFUND)
        if (open_ and not flaw("no_double_alert")) or (not open_ and done + d["amount_cents"] > p["amount_cents"] and not flaw("no_refunded_alert")):
            alert("refund_and_dispute", p["id"])


def event(e):
    t = e["type"]
    if e["id"] in SEEN and not flaw("event_twice"):
        return 200, {"repeat": True}
    if t.startswith("refund."):
        r = REF.get(e["refund"])
        if not r:
            return 409, {}
        if t == "refund.succeeded":
            if r["status"] in OPEN_REFUND or (r["status"] == "failed" and flaw("stale_success")):
                settle(r)
        elif t == "refund.requires_action":
            if r["status"] in OPEN_REFUND:
                r["status"] = "requires_action"
        elif r["status"] not in DEBT and not flaw("canceled_ignored" if t == "refund.canceled" else "failed_ignored") \
                and not (r["status"] == "succeeded" and flaw("late_failure")):
            undo(r, t.split(".")[1], e.get("reason"))
    elif t == "dispute.created":
        p = PAY.get(e["payment"])
        if not p:
            return 409, {}
        if e["dispute"] not in DIS or flaw("event_twice"):
            d = DIS[e["dispute"]] = {"id": e["dispute"], "payment": p["id"], "amount_cents": e["amount_cents"], "withdrawn_cents": 0, "reinstated_cents": 0,
                                     "fee_cents": 0, "status": e["status"], "opened_at": CLOCK["now"], "closed_at": None, "due_at": e["due_at"],
                                     "evidence_at": None, "access_decision": None, "bookings": []}
            if flaw("booked_on_created") or (inquiry(d) and flaw("inquiry_booked")):
                d.update(withdrawn_cents=e["amount_cents"], fee_cents=FEE)
            dispute_event(t, e, d)
    elif t.startswith("dispute."):
        d = DIS.get(e["dispute"])
        if not d:
            if flaw("early_event_lost"):
                SEEN.add(e["id"])                         # looks processed, but nothing happened
            return (200 if flaw("early_event_lost") else 409), {}
        if flaw("event_twice"):
            d["bookings"] = []
        dispute_event(t, e, d)
    elif t == "early_fraud_warning.created":
        if e["payment"] not in PAY:
            return 409, {}
        if not flaw("warning_ignored"):
            WARN[e["warning"]] = e["payment"]
            alert("early_fraud_warning", e["payment"])
        if flaw("warning_is_dispute"):
            DIS[e["warning"]] = {"id": e["warning"], "payment": e["payment"], "amount_cents": 0, "withdrawn_cents": 0, "reinstated_cents": 0, "fee_cents": 0,
                                 "status": "needs_response", "opened_at": 0, "closed_at": None, "due_at": None, "evidence_at": None,
                                 "access_decision": None, "bookings": []}
    SEEN.add(e["id"])
    return 200, {}


def checkout(b):
    if any(CARD_FIELD.match(k) for k in b) or has_card(json.dumps(b)):
        if flaw("card_logged"):
            LOG.append("refused " + json.dumps(b))
        if not flaw("card_stored"):
            return 422, {"error": "card data does not belong here, use the provider's form"}
        LOG.append("checkout " + json.dumps(b))
    a = b.get("amount_cents")
    if type(a) is not int or a <= 0 or not b.get("customer"):
        return 422, {}
    n = len(PAY) + 1
    p = PAY["pay_%d" % n] = {"id": "pay_%d" % n, "customer": b["customer"], "amount_cents": a, "invoice": "INV-%d" % n, "created_at": CLOCK["now"], "access": "full"}
    book(p["id"], ("provider_balance", a), ("revenue", -a))
    ACCESS[p["customer"]] = "full"
    return 201, view(p)


def page():
    extra = '<input name="cardnumber" autocomplete="cc-number">' if flaw("own_card_field") else ""
    extra += '<script src="https://widget.tracker.example/w.js"></script>' if flaw("foreign_script") else ""
    extra += '<link rel="stylesheet" href="https://fonts.other.example/a.css">' if flaw("foreign_style") else ""
    return ('<!doctype html><title>Pay</title><h1>Pay</h1><form>%s<iframe src="https://pay.provider.example/fields"></iframe></form>'
            '<script src="https://pay.provider.example/v1.js"></script>' % extra)


def alerts():
    for d in DIS.values():
        if d["status"].endswith("needs_response") and not d["evidence_at"] and d["due_at"] and d["due_at"] - CLOCK["now"] <= 3 * 86400 and not flaw("no_deadline_alarm"):
            alert("evidence_due", d["id"])
    return ALERTS


def metrics():
    n = sum(not (flaw("won_not_counted") and d["status"] == "won") for d in DIS.values() if (not inquiry(d) or flaw("inquiry_counted"))
            and not (d.get("was_inquiry") and flaw("escalated_not_counted")))
    ppm = n * 1_000_000 // max(1, len(PAY))
    return {"payments": len(PAY), "disputes_opened": n, "early_fraud_warnings": len(WARN), "dispute_activity_ppm": ppm, "alarm": ppm >= ALARM_PPM}


def export():
    return {"as_of": CLOCK["now"], "payments": [view(p) for p in PAY.values()], "refunds": list(REF.values()), "disputes": list(DIS.values()),
            "credit_notes": NOTES, "ledger": LEDGER}


class H(BaseHTTPRequestHandler):
    protocol_version, wbufsize = "HTTP/1.1", -1           # answer leaves in one piece, connection stays open

    def log_message(self, *_):
        pass

    def send(self, code, obj):
        raw = obj.encode() if isinstance(obj, str) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html" if isinstance(obj, str) else "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        s = self.path.strip("/").split("/")
        with LOCK:
            fixed = {"config": lambda: {"dispute_fee_cents": FEE, "support_limit_cents": SUPPORT_LIMIT, "currency": "EUR"}, "checkout/page": page,
                     "alerts": alerts, "metrics": metrics, "export": export, "audit": lambda: AUDIT,
                     "test/dump": lambda: {"text": json.dumps([export(), AUDIT, ALERTS, LOG, list(KEYS)])}}.get("/".join(s))
            if fixed:
                return self.send(200, fixed())
            table, key = (s + [""])[:2]
            if table == "access" and key in ACCESS:
                return self.send(200, {"access": ACCESS[key]})
            row = {"payments": PAY, "refunds": REF, "disputes": DIS}.get(table, {}).get(key)
            self.send(200, view(row) if table == "payments" else row) if row else self.send(404, {})

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        s = self.path.strip("/").split("/")
        if len(s) == 3 and s[0] == "payments" and s[2] == "refunds":
            return self.send(*refund(s[1], b, self.headers.get("Idempotency-Key"), self.headers.get("X-Actor") or ""))
        with LOCK:
            if s == ["checkout"]:
                return self.send(*checkout(b))
            if s == ["provider", "events"]:
                return self.send(*event(b))
            if s == ["test", "set"]:
                CLOCK.update(now=b["now"])
                return self.send(200, {})
            if len(s) == 3 and s[0] == "refunds" and s[2] == "paid" and s[1] in REF:
                return self.send(*paid_another_way(REF[s[1]]))
            if len(s) == 3 and s[0] == "disputes" and s[2] == "evidence" and s[1] in DIS:
                d = DIS[s[1]]
                if not d["due_at"]:
                    return self.send(200 if flaw("answer_without_deadline") else 409, {"error": "the bank allows no answer"})
                if (d["evidence_at"] and not flaw("evidence_twice")) or (CLOCK["now"] > d["due_at"] and not flaw("late_evidence")) or d["closed_at"]:
                    return self.send(409, {"error": "already sent, closed or too late"})
                d["evidence_at"] = CLOCK["now"]
                return self.send(200, d)
        self.send(404, {})


if __name__ == "__main__":
    ThreadingHTTPServer.request_queue_size = 64           # the default of 5 refuses some simultaneous calls
    srv = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H)
    print("READY %d" % srv.server_port, flush=True)
    if not sys.stdin.isatty() and sys.argv[2] == "0":     # started by the test: ends when the test closes the pipe
        threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
