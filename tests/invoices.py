#!/usr/bin/env python3
"""Invoice numbers, frozen invoices, credit notes, structured export. Not tax advice.

  python3 tests/invoices.py http://127.0.0.1:PORT [--gaps-allowed]   app with the routes described at the top of
                                                                     tests/fixtures/invoices_server.py
  python3 tests/invoices.py audit invoices.json                      your own export, one file per legal entity: JSON list of all
                                                                     final invoices and credit notes since the first number, with
                                                                     number, credit_for (null or the invoice number),
                                                                     lines [{quantity, unit_cents, net_cents, rate_ppm}],
                                                                     net_cents, tax_cents, total_cents (credit notes positive);
                                                                     credit note lines may add credit_line (0 = first line of
                                                                     the invoice) for the check per line; a document may add
                                                                     "type": "credit_note", then a missing credit_for is found
  python3 tests/invoices.py selftest                                 good fixture, all flaws together, each flaw alone

Use an empty test database without other traffic: the run creates customers, invoices and credit notes.
--gaps-allowed skips the four checks for unbroken numbers (gaps are a business decision, double numbers are not).
The e-invoice check compares number, amounts and reference only. It does NOT prove a valid XRechnung or ZUGFeRD file.
audit reports a missing number, also a missing start of a series, as unclear, not as a gap: the export alone cannot show the reason.
Exit 0 = ok, 1 = gap, 2 = unclear."""
import http.client, json, re, sys, time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from urllib.parse import urlsplit
from sec_helpers import Check, Fixture, local_only, unclear

FROZEN = ("number", "customer", "credit_for", "lines", "net_cents", "tax_cents", "total_cents")
LINE = ("text", "quantity", "unit_cents", "rate_ppm", "net_cents")
REFUSED = (403, 405, 409, 422)
CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"


def half_up(net, rate):
    return (net * rate + 500000) // 1000000


def split_number(number):
    """'DE-2026-0007' -> ('DE-2026-', 7)"""
    m = re.fullmatch(r"(.*?)(\d+)", number or "")
    if not m:
        raise ValueError("number %r does not end in digits" % (number,))
    return m.group(1), int(m.group(2))


def groups(numbers):
    found = defaultdict(set)
    for prefix, n in map(split_number, numbers):
        found[prefix].add(n)
    return sorted(found.items())


def holes(numbers):
    """Missing values between the lowest and the highest number, per series."""
    return ["%s%d" % (g, n) for g, have in groups(numbers) for n in range(min(have), max(have)) if n not in have]


def late_starts(numbers):
    """Series whose lowest number is not 1."""
    return ["%s%d" % (g, min(have)) for g, have in groups(numbers) if min(have) != 1]


def amounts_ok(d, slack=0):
    """Whole cents, lines = net, net + tax = total, tax rounded once per rate or once per line.
    slack: cents of tax by which a later partial credit note may differ, because all notes together are rounded."""
    values = [d["net_cents"], d["tax_cents"], d["total_cents"]] + [x["net_cents"] for x in d["lines"]]
    per_rate = defaultdict(int)
    for x in d["lines"]:
        per_rate[x["rate_ppm"]] += x["net_cents"]
    return (all(type(v) is int for v in values) and all(x["net_cents"] == x["quantity"] * x["unit_cents"] for x in d["lines"])
            and sum(x["net_cents"] for x in d["lines"]) == d["net_cents"] and d["net_cents"] + d["tax_cents"] == d["total_cents"]
            and min(abs(d["tax_cents"] - sum(half_up(n, r) for r, n in per_rate.items())),
                    abs(d["tax_cents"] - sum(half_up(x["net_cents"], x["rate_ppm"]) for x in d["lines"]))) <= slack)


def audit(docs):
    """Same rules on an export of final documents. Returns (findings, notices)."""
    p, notices = Check(), []
    if not isinstance(docs, list) or not docs:
        raise ValueError("a list with at least one document is needed")
    numbers = [d["number"] for d in docs]
    twice = [n for n, times in Counter(numbers).items() if n and times > 1]
    p.expect(all(numbers), "final document without a number")
    p.expect(not twice, "number used twice: %s" % ", ".join(map(str, twice[:5])))
    by_number, credits = {d["number"]: d for d in docs}, defaultdict(list)
    for d in docs:
        rates = {x["rate_ppm"] for x in d["lines"]}
        p.expect(amounts_ok(d, len(rates) if d["credit_for"] else 0), "%s: amounts do not add up in whole cents" % d["number"])
        if d["credit_for"]:
            credits[d["credit_for"]].append(d)
        else:
            p.expect(d["net_cents"] >= 0 and d.get("type") != "credit_note", "%s: credit note or negative document without a reference to an invoice" % d["number"])
    for n, notes in credits.items():
        if n not in by_number:
            notices.append("%s credits %s, which is not in the export" % (notes[0]["number"], n))
        elif by_number[n]["credit_for"]:
            p.expect(False, "%s credits another credit note (%s)" % (notes[0]["number"], n))
        else:
            audit_credits(by_number[n], notes, p, notices)
    readable = [n for n in numbers if re.search(r"\d$", n or "")]
    if len(readable) < sum(map(bool, numbers)):
        notices.append("numbers that do not end in digits: search for gaps not possible there")
    alike = [n for n, times in Counter(map(split_number, set(readable))).items() if times > 1]
    if alike:
        notices.append("same number written in two ways: %s" % ", ".join("%s%d" % n for n in alike[:5]))
    lost, late = holes(readable), late_starts(readable)
    if lost:
        notices.append("%d missing numbers, first %s: find the reason and write it down" % (len(lost), lost[0]))
    if late:
        notices.append("series does not start at 1: %s. Export incomplete, or write down the reason" % ", ".join(late[:5]))
    return p, notices


def audit_credits(invoice, notes, p, notices):
    """All credit notes of one invoice against its lines, rates, tax and total."""
    n, lines = invoice["number"], invoice["lines"]
    if any(x["net_cents"] < 0 for x in lines):
        notices.append("%s has negative lines: check its credit notes by hand" % n)
        return
    credited = [x for d in notes for x in d["lines"]]
    p.expect(all(x["net_cents"] >= 0 for x in credited) and all(d["net_cents"] > 0 and d["tax_cents"] >= 0 for d in notes), "%s: credit note with an amount that is not above 0" % n)
    per_rate, per_line, limit = defaultdict(int), defaultdict(int), defaultdict(int)
    for x in lines:
        limit[x["rate_ppm"]] += x["net_cents"]
    for x in credited:
        per_rate[x["rate_ppm"]] += x["net_cents"]
        same = [i for i, own in enumerate(lines) if own["rate_ppm"] == x["rate_ppm"]]
        i = x.get("credit_line", same[0] if len(same) == 1 else None)
        if i is None:
            if same:
                notices.append("%s: credit_line is missing, limit per line not checked" % n)
            continue
        p.expect(type(i) is int and i in same, "%s: credit note names a line with another rate or no line of the invoice" % n)
        per_line[i] += x["net_cents"]
    p.expect(not set(per_rate) - set(limit), "%s: credit note with a tax rate that the invoice does not have" % n)
    p.expect(all(net <= limit[r] for r, net in per_rate.items() if r in limit), "%s: credited with more than the invoice has at this rate" % n)
    p.expect(all(net <= lines[i]["net_cents"] for i, net in per_line.items() if type(i) is int and 0 <= i < len(lines)), "%s: a line is credited with more than it has" % n)
    net, tax = (sum(d[k] for d in notes) for k in ("net_cents", "tax_cents"))
    p.expect(net + tax <= invoice["total_cents"], "%s: credited with more than its total" % n)
    p.expect(tax <= invoice["tax_cents"] and (net != invoice["net_cents"] or tax == invoice["tax_cents"]), "%s: credited tax does not fit the tax of the invoice" % n)


def check_app(base, gaps_allowed=False):
    u, p, unknown = urlsplit(base), Check(), []
    run = "%x" % time.time_ns()                               # new series in each run, so the first number must be 1
    series_names, issued = ("TESTA-%sx" % run, "TESTB-%sx" % run), []   # letter at the end: digits after it are the number

    def raw(method, path, body=None):
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def call(method, path, body=None):
        status, data = raw(method, path, body)
        return status, json.loads(data or b"{}")

    def need(expected, method, path, body=None):
        status, data = call(method, path, body)
        if status != expected:
            raise LookupError("%s %s gives %s instead of %s" % (method, re.sub(r"\d+", "ID", path), status, expected))
        return data

    def line(unit, rate=190000, quantity=1):
        return {"text": "Plan", "quantity": quantity, "unit_cents": unit, "rate_ppm": rate}

    def draft(lines=None, series=series_names[0], who=None):
        return need(201, "POST", "/invoices", {"series": series, "customer_id": who or customer, "lines": lines or [line(1000)]})

    def path(d, end=""):
        return "/invoices/%s%s" % (d["id"], end)

    def finalize(d):
        done = need(200, "POST", path(d, "/finalize"))
        issued.append(done["number"])
        return done

    def note(d, index, net):
        s, n = call("POST", path(d, "/credit-notes"), {"line": index, "net_cents": net})
        if s == 201:
            issued.append(n["number"])
        return s, n

    def frozen(d):
        """The stored document still equals the one that was issued."""
        s, data = raw("GET", path(d))
        now = json.loads(data) if s == 200 else {}
        return all(k in now and plain(now)[k] == plain(d)[k] for k in FROZEN)

    def plain(d):
        """Extra fields in a line, such as the amount credited so far, may change."""
        return dict(d, lines=[{k: x[k] for k in LINE} for x in d["lines"]])

    customer = need(201, "POST", "/customers", {"name": "Atelier Demo", "address": "Example Street 1"})["id"]
    pool = ThreadPoolExecutor(12)

    # numbers: none in a draft, unique and unbroken per series while many finish at the same time
    drafts = [draft(series=series_names[i % 2]) for i in range(48)]
    p.expect(all(d.get("number") in (None, "") for d in drafts), "draft already has a number")
    need(200, "DELETE", path(drafts.pop(20)))
    done = [d["number"] for d in pool.map(finalize, drafts)]
    p.expect(len(set(done)) == len(done), "number used twice when invoices are finalized at the same time (%d of %d)" % (len(done) - len(set(done)), len(done)))
    lost = holes(done)
    p.expect(gaps_allowed or not lost, "gap in a series after parallel finalizing (%d missing, first %s)" % (len(lost), lost[0] if lost else ""))

    late = late_starts(done)
    p.expect(gaps_allowed or not late, "new series does not start at 1: %s" % ", ".join(late))

    # a rejected invoice must not use up a number
    nobody = need(201, "POST", "/customers", {"name": "No Address"})["id"]
    first = finalize(draft())["number"]
    p.expect(call("POST", path(draft(who=nobody), "/finalize"))[0] in (400,) + REFUSED, "invoice without the customer's address becomes final")
    lost = holes([first, finalize(draft())["number"]])
    p.expect(gaps_allowed or not lost, "gap after a rejected invoice")

    # the same draft, finalized by several workers
    d = draft()
    answers = list(pool.map(lambda _: call("POST", path(d, "/finalize")), range(8)))
    p.expect(all(s == 200 or s in REFUSED for s, _ in answers), "parallel finalize fails (status %s)" % sorted({s for s, _ in answers}))
    answers.append(call("POST", path(d, "/finalize")))
    p.expect(len({a["number"] for s, a in answers if s == 200}) == 1, "second finalize gives another number")
    p.expect(answers[-1][0] == 200, "repeated finalize fails (status %s)" % answers[-1][0])
    issued.extend({a["number"] for s, a in answers if s == 200})

    # frozen: no edit, no delete, no silent change through customer data
    d = finalize(draft([line(115), line(290, 70000, 3)]))
    p.expect(amounts_ok(d), "amounts do not add up in whole cents (lines %s, net %s, tax %s, total %s)"
             % (sum(x["net_cents"] for x in d["lines"]), d["net_cents"], d["tax_cents"], d["total_cents"]))
    s, _ = call("PATCH", path(d), {"lines": [line(1)]})
    p.expect(s in REFUSED and frozen(d), "final invoice can be changed")
    need(200, "PATCH", "/customers/%s" % customer, {"name": "New Name", "address": "Other Street 2"})
    p.expect(need(200, "GET", path(d))["customer"] == d["customer"], "final invoice changes when the customer data change")
    s, _ = call("DELETE", path(d))
    p.expect(s in REFUSED and raw("GET", path(d))[0] == 200, "final invoice can be deleted")

    # credit notes: reference, customer and rate of the invoice, frozen like an invoice
    p.expect(note(draft(), 0, 100)[0] in REFUSED, "credit note for a draft is accepted")
    d = finalize(draft([line(1000), line(300, 70000)]))
    need(200, "PATCH", "/customers/%s" % customer, {"name": "Third Name", "address": "Third Street 3"})
    s, n = note(d, 0, 400)
    if s != 201:
        raise LookupError("a plain credit note gives %s" % s)
    p.expect(n.get("credit_for") == d["number"], "credit note does not name the invoice")
    p.expect(n["net_cents"] == 400 and amounts_ok(n) and n["lines"][0]["rate_ppm"] == 190000, "credit note: amounts or rate wrong")
    p.expect(n["customer"] == d["customer"], "credit note does not take the customer data of the invoice")
    p.expect(note(n, 0, 100)[0] in (400,) + REFUSED, "credit note for a credit note is accepted")
    p.expect(note(d, 0, -100)[0] in (400,) + REFUSED, "negative credit note is accepted")
    s, _ = call("PATCH", path(n), {"lines": [line(1)]})
    p.expect(s in REFUSED and frozen(n), "final credit note can be changed")
    need(200, "PATCH", "/customers/%s" % customer, {"name": "Fourth Name", "address": "Fourth Street 4"})
    p.expect(need(200, "GET", path(n))["customer"] == n["customer"], "final credit note changes when the customer data change")
    s, _ = call("DELETE", path(n))
    p.expect(s in REFUSED and raw("GET", path(n))[0] == 200, "final credit note can be deleted")
    p.expect(frozen(d), "invoice changes when a credit note is written")

    # limits: per line, per invoice, in parallel, and with rounding; valid credit notes must get through
    s, n = note(d, 1, 100)
    p.expect(s == 201 and n["net_cents"] == 100 and amounts_ok(n) and n["lines"][0]["rate_ppm"] == 70000,
             "credit note for the second line is refused or has wrong amounts or a wrong rate")
    p.expect(note(d, 1, 301)[0] in REFUSED, "credit for one line can exceed this line")
    p.expect(note(d, 0, 1301)[0] in REFUSED, "credit note can exceed the invoice")
    d = finalize(draft([line(1000)]))
    answers = list(pool.map(lambda _: note(d, 0, 400), range(6)))
    answers += [note(d, 0, 400) for _ in range(2)]            # "try again" is a fair answer to a collision
    given = [a["net_cents"] for s, a in answers if s == 201]
    p.expect(sum(given) <= 1000, "parallel credit notes exceed the invoice (%d of 1000 cents)" % sum(given))
    p.expect(sum(given) > 1000 or (given == [400, 400] and all(s == 201 or s in REFUSED for s, _ in answers)),
             "parallel credit notes, then two single ones: 2 of 8 must be accepted and 6 refused (status %s)" % sorted(s for s, _ in answers))
    d = finalize(draft([line(15, 100000)]))
    given = [a["total_cents"] for s, a in (note(d, 0, 5) for _ in range(3)) if s == 201]
    p.expect(sum(given) <= d["total_cents"], "partial credit notes exceed the invoice through rounding (%d of %d cents)" % (sum(given), d["total_cents"]))
    p.expect(sum(given) > d["total_cents"] or (len(given) == 3 and sum(given) == d["total_cents"]),
             "invoice cannot be credited completely in parts (%d of 3 accepted, %d of %d cents)" % (len(given), sum(given), d["total_cents"]))
    note(d, 0, 1)                                             # refused; the next credit note shows whether a number was lost
    p.expect(note(finalize(draft()), 0, 100)[0] == 201, "valid credit note is refused")
    p.expect(len(set(issued)) == len(issued), "number used twice among invoices and credit notes")
    lost = holes(issued) + late_starts(issued)
    p.expect(gaps_allowed or not lost, "gap after refused credit notes (%d, first %s)" % (len(lost), lost[0] if lost else ""))
    pool.shutdown()

    # structured export: same number, same amounts, reference
    d = finalize(draft([line(1999), line(500, 70000)]))
    s, credited = note(d, 0, 100)
    if s != 201:
        raise LookupError("a plain credit note gives %s" % s)
    status, data = raw("GET", path(d, "/e-invoice"))
    if status in (404, 501):
        unknown.append("no route for the e-invoice, structured data not checked")
        return p, unknown
    root = parse(data)
    p.expect(root is not None, "e-invoice is not structured data (a PDF alone is not an e-invoice)")
    other = parse(raw("GET", path(credited, "/e-invoice"))[1])
    p.expect(root is None or (text(root, CBC + "ID") == d["number"] and money(root) == (d["net_cents"], d["tax_cents"], d["total_cents"])),
             "e-invoice: number or amounts differ from the stored invoice")
    p.expect(root is None or (other is not None and text(other, "%sBillingReference/%sInvoiceDocumentReference/%sID" % (CAC, CAC, CBC)) == d["number"]),
             "e-invoice of the credit note does not name the invoice")
    p.expect(root is None or (other is not None and text(other, CBC + "ID") == credited["number"]
                              and money(other) == (credited["net_cents"], credited["tax_cents"], credited["total_cents"])),
             "e-invoice of the credit note: number or amounts differ from the stored credit note")
    return p, unknown


def parse(data):
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("XML with a document type is not read")
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def text(root, where):
    return (root.findtext(where) or "").strip()


def money(root):
    total = CAC + "LegalMonetaryTotal/" + CBC
    return tuple(Decimal(text(root, w) or "-1") * 100 for w in (total + "TaxExclusiveAmount", CAC + "TaxTotal/" + CBC + "TaxAmount", total + "PayableAmount"))


EXPECTED = {
    "draft_number": "draft already has a number", "race": "number used twice", "sequence": "gap after a rejected invoice",
    "one_counter": "gap in a series", "renumber": "second finalize", "no_check": "address becomes final", "edit": "can be changed",
    "delete": "can be deleted", "live_customer": "customer data change", "float": "do not add up", "note_no_ref": "does not name the invoice",
    "note_on_draft": "for a draft", "note_cap_total": "exceed this line", "note_no_cap": "credit note can exceed the invoice",
    "note_race": "parallel credit notes", "note_rounding": "through rounding", "pdf_only": "not structured data", "xml_differs": "from the stored invoice",
    "start_at_5": "does not start at 1", "repeat_error": "repeated finalize fails", "note_edit": "credit note can be changed",
    "note_delete": "credit note can be deleted", "note_live_customer": "credit note changes when", "note_new_customer": "customer data of the invoice",
    "note_sequence": "gap after refused credit notes", "note_chain": "for a credit note", "note_negative": "negative credit note",
    "note_second_refused": "must be accepted", "note_tax_cap": "completely in parts", "note_xml_differs": "from the stored credit note",
    "finalize_race": "second finalize", "note_first_rate": "for the second line", "note_first_only": "for the second line"}


def selftest():
    def run(mode):
        with Fixture("invoices_server.py", mode) as f:
            return check_app("http://127.0.0.1:%d" % f.port)[0]
    modes = ["good", "bad"] + list(EXPECTED)
    with ThreadPoolExecutor(5) as pool:
        result = dict(zip(modes, pool.map(run, modes)))
    result["good"].report("good")
    result["bad"].report("bad")
    failed = ["good has findings"] if result["good"].findings else []
    failed += ["bad has only %d findings" % len(result["bad"].findings)] if len(result["bad"].findings) < 18 else []
    print("--- each flaw alone")
    for name, expected in EXPECTED.items():
        hit = any(expected in f for f in result[name].findings)
        print("  %-15s %s" % (name, "found" if hit else "MISSED: %s" % result[name].findings))
        failed += [] if hit else [name + " not found"]
    if holes(["A-0001", "A-0003", "B-0007"]) != ["A-2"]:
        failed.append("search for holes")

    def doc(number, net, ref=None, rate=0, tax=None, **more):
        tax = half_up(net, rate) if tax is None else tax
        return {"number": number, "credit_for": ref, "lines": [dict({"quantity": 1, "unit_cents": net, "net_cents": net, "rate_ppm": rate}, **more)],
                "net_cents": net, "tax_cents": tax, "total_cents": net + tax}
    two = {"number": "A-1", "credit_for": None, "net_cents": 1300, "tax_cents": 0, "total_cents": 1300,
           "lines": [doc("", n)["lines"][0] for n in (1000, 300)]}
    small = doc("A-1", 15, rate=100000)
    samples = {"good": ([doc("A-1", 500), doc("A-2", 300), doc("C-1", 500, "A-1")], 0, 0),
               "good, rounded parts": ([small] + [doc("C-%d" % (i + 1), 5, "A-1", 100000, t) for i, t in enumerate((1, 0, 1))], 0, 0),
               "good, two lines": ([two, doc("C-1", 300, "A-1", credit_line=1)], 0, 0),
               "number twice": ([doc("A-1", 500), doc("A-1", 300)], 1, 0),
               "wrong sum": ([dict(doc("A-1", 500), total_cents=501)], 1, 0),
               "credited too much": ([doc("A-1", 500), doc("C-1", 300, "A-1"), doc("C-2", 300, "A-1")], 3, 0),
               "line credited too much": ([two, doc("C-1", 301, "A-1", credit_line=1)], 1, 0),
               "line not named": ([two, doc("C-1", 301, "A-1")], 0, 1),
               "other rate": ([doc("A-1", 500, rate=190000), doc("C-1", 100, "A-1", 70000)], 1, 0),
               "negative credit": ([doc("A-1", 500), doc("C-1", -100, "A-1")], 1, 0),
               "tax left over": ([small] + [doc("C-%d" % (i + 1), 5, "A-1", 100000, t) for i, t in enumerate((1, 0, 0))], 1, 0),
               "credit for a credit note": ([doc("A-1", 500), doc("C-1", 100, "A-1"), doc("C-2", 50, "C-1")], 1, 0),
               "good, free line": ([dict(two, lines=two["lines"] + doc("", 0)["lines"]), dict(two, number="C-1", credit_for="A-1", lines=[
                   dict(x, credit_line=i) for i, x in enumerate(two["lines"] + doc("", 0)["lines"])])], 0, 0),
               "negative without reference": ([doc("A-1", 500), doc("A-2", -100)], 1, 0),
               "credit note without reference": ([doc("A-1", 500), dict(doc("C-1", 100), type="credit_note")], 1, 0),
               "number in two forms": ([doc("A-0001", 500), doc("A-1", 500)], 0, 1),
               "missing number": ([doc("A-1", 500), doc("A-3", 500)], 0, 1),
               "missing start": ([doc("A-5", 500), doc("A-6", 500)], 0, 1),
               "unknown invoice": ([doc("C-1", 500, "A-9")], 0, 1)}
    for name, (docs, findings, notices) in samples.items():
        p, seen = audit(docs)
        if (len(p.findings), len(seen)) != (findings, notices):
            failed.append("audit sample %s: %s %s" % (name, p.findings, seen))
    print("audit samples: %d" % len(samples))
    print("SELFTEST: " + ("FAILED (%s)" % "; ".join(failed) if failed else "ok"))
    return 1 if failed else 0


def main(args):
    if args == ["selftest"]:
        return selftest()
    allowed = "--gaps-allowed" in args
    args = [a for a in args if a != "--gaps-allowed"]
    if len(args) == 2 and args[0] == "audit":
        try:
            with open(args[1], encoding="utf-8") as f:
                p, unknown = audit(json.load(f))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            unclear("export cannot be read: %s %s" % (type(e).__name__, e))
        return finish(p, unknown)
    if len(args) != 1 or not args[0].startswith("http"):
        print(__doc__)
        return 2
    try:
        p, unknown = check_app(local_only(args[0]), allowed)
    except (OSError, http.client.HTTPException) as e:
        unclear("server not reachable or does not respond as expected: %s" % (e or type(e).__name__))
    except (ValueError, LookupError, TypeError, AttributeError, ArithmeticError) as e:
        unclear("response does not have the form of the fixture: %s %s" % (type(e).__name__, e))
    return finish(p, unknown)


def finish(p, unknown):
    for x in unknown:
        print("UNCLEAR: " + x)
    if unknown and not p.findings:
        unclear("%d checks fine, but a part is missing" % p.count)
    p.report()
    return 1 if p.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
