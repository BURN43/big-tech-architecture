#!/usr/bin/env python3
"""Data warehouse from an event stream: duplicates, order, tenant separation, deletion, replay.
  warehouse-stream.py selftest
  warehouse-stream.py reconcile SOURCE.csv WAREHOUSE.csv [DELETED.csv]
     offline; columns: tenant,customer,seq (DELETED: tenant,customer). Export identifiers only, no content."""
import csv, os, subprocess, sys, tempfile
from collections import Counter
from sec_helpers import HERE, Check, selftest, unclear

sys.path.insert(0, os.path.join(HERE, "fixtures"))


def ev(i, m, k, seq, email=None, amount=0, kind="upsert", **more):
    return dict(id=i, tenant=m, customer=k, seq=seq, kind=kind, email=email, amount=amount, **more)


def check(mode):
    import warehouse_model as M
    p, w = Check(), M.Warehouse(mode)
    A, B = {"tenant": "a"}, {"tenant": "b"}
    total = lambda s: sum(z[3] for z in w.report(s))

    def denied(f):
        try:
            f()
        except M.NoTenant:
            return True
        return False
    start = [ev("e1", "a", "k1", 1, "anna@test.invalid", 10), ev("e2", "a", "k2", 1, "bert@test.invalid", 5),
             ev("e3", "b", "k9", 1, "cora@test.invalid", 7)]
    w.load(start)
    p.expect(total(A) == 15 and total(B) == 7, "control check: normal loading is not correct")
    w.load(start[:1])
    p.expect(total(A) == 15, "duplicate counted twice")
    w.load([ev("e5", "a", "k1", 3, "anna.new@test.invalid", 30), ev("e4", "a", "k1", 2, "anna.old@test.invalid", 20)])
    p.expect([z[2] for z in w.customers(A) if z[1] == "k1"] == ["anna.new@test.invalid"], "late arrival overwrites newer state")
    w.load([ev("e6", "b", "k2", 1, "dora@test.invalid", 1)])
    p.expect(any(z[1] == "k2" for z in w.customers(A)) and any(z[1] == "k2" for z in w.customers(B)),
             "same customer number for two tenants overwrites itself")
    w.load([{"id": "e7", "customer": "k3", "seq": 1, "kind": "upsert"}])
    p.expect(w.rejected() == 1, "event without a tenant disappears without a message")
    w.load([ev("e8", "a", "k4", 1, "emil@test.invalid", 2, password_hash="SECRET-TEST-VALUE")])
    p.expect(not w.locations("SECRET-TEST-VALUE"), "field that is not approved in the warehouse")

    p.expect(denied(lambda: w.customers({})), "query without a tenant returns data")
    p.expect(all(z[0] == "a" for z in w.customers(A, wanted="b")), "tenant from the parameter instead of the session")
    w.rebuild()
    p.expect(w.report(A) and all(z[0] == "a" for z in w.report(A)), "row filter missing after the table rebuild")

    w.days(1)
    w.load([ev("e9", "a", "k1", 4, kind="delete")])
    p.expect(not any(z[1] == "k1" for z in w.customers(A)), "control check: deletion has no effect in the main table")
    places = w.locations("anna")
    p.expect("raw" not in places, "deleted person still in the raw layer")
    p.expect("report" not in places, "deleted person still in the derived table")
    w.days(8)
    p.expect("history" not in w.locations("anna"), "deleted person still in the history after the retention period")
    w.load([start[0], ev("e5b", "a", "k1", 3, "anna.new@test.invalid", 30)])
    p.expect(not any(o in w.locations("anna") for o in ("raw", "customers", "report")), "replay brings back a deleted person")
    w.load([ev("e10", "a", "k1", 5, "anna.back@test.invalid", 1)])
    p.expect(any(z[1] == "k1" for z in w.customers(A)), "control check: new sign-up after the deletion is discarded")

    w.delete("b", "*", 10)
    w.days(8)
    p.expect(not w.locations("cora") and not w.locations("dora"), "cancelled tenant leaves data behind")
    w.load([start[2]])
    p.expect(not w.customers(B), "replay brings back a cancelled tenant")
    p.expect(any(z[1] == "k2" for z in w.customers(A)), "control check: deleting tenant B affects tenant A")

    q = [("a", "1", 2), ("a", "2", 1), ("b", "1", 1)]
    p.expect(not reconcile(q, q, [("a", "9")]), "control check: reconciliation reports errors for identical state")
    actual = [("a", "1", 1), ("a", "1", 1), ("c", "1", 1), ("a", "9", 1)]
    kinds = " ".join(reconcile(q, actual, [("a", "9")]))
    p.expect(all(x in kinds for x in ("missing", "duplicate", "outdated", "surplus", "deleted, but")), "reconciliation misses an error")
    return p


def highest(rows):
    """If a customer appears several times in the source, the newest state counts."""
    q = {}
    for m, k, s in rows:
        q[m, k] = max(int(s), q.get((m, k), int(s)))
    return q


def reconcile(source, target, deleted=()):
    q, z = highest(source), {}
    for m, k, s in target:
        z[m, k] = max(int(s), z.get((m, k), int(s)))
    gone = set(deleted)
    number = Counter((m, k) for m, k, _ in target)
    kinds = {"missing in the warehouse": [x for x in q if x not in z],
             "duplicate": [x for x, n in number.items() if n > 1],
             "outdated": [x for x in q if x in z and z[x] < q[x]],
             "deleted, but still there": [x for x in z if x in gone and x not in q],
             "surplus (not in the source)": [x for x in z if x not in q and x not in gone]}
    return ["%s: %d, per tenant %s" % (a, len(l), dict(Counter(m for m, _ in l))) for a, l in kinds.items() if l]


def ahead(source, target):
    """The warehouse knows a newer state than the source: no proof of ok, usually the source export is older."""
    q = highest(source)
    return sum(1 for m, k, s in target if (m, k) in q and int(s) > q[m, k])


def read(path, fields):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            r = csv.DictReader(f)
            if not set(fields) <= set(r.fieldnames or ()):
                unclear("%s needs the columns %s" % (path, ",".join(fields)))
            rows = []
            for z in r:
                if None in z or None in z.values() or not all(z[x].strip() for x in fields):
                    unclear("%s, line %d: columns are missing, empty or too many" % (path, r.line_num))
                rows.append(tuple(z[x] for x in fields))
            return rows
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        unclear("%s not readable: %s" % (path, e))


def reconcile_selftest():
    k, g = "tenant,customer,seq\n", "tenant,customer\n"
    q = k + "a,1,2\nb,1,1\n"
    cases = [("same", q, q, 0), ("missing", q, k + "a,1,2\n", 1), ("outdated", q, k + "a,1,1\nb,1,1\n", 1), ("newer than source", q, k + "a,1,3\nb,1,1\n", 2),
             ("newer and missing", q, k + "a,1,3\n", 1), ("source duplicate, warehouse old", k + "a,1,2\na,1,1\nb,1,1\n", k + "a,1,1\nb,1,1\n", 1),
             ("source duplicate, warehouse new", k + "a,1,2\na,1,1\nb,1,1\n", q, 0), ("short line", q, k + "a,1\nb,1,1\n", 2), ("long line", q, k + "a,1,2,9\nb,1,1\n", 2),
             ("empty field", q, k + ",1,2\nb,1,1\n", 2), ("seq not a number", q, k + "a,1,x\nb,1,1\n", 2), ("column missing", q, g + "a,1\n", 2),
             ("source empty", k, k, 2), ("warehouse empty", q, k, 1), ("file missing", q, None, 2)]
    wrong = []
    with tempfile.TemporaryDirectory() as o:
        for i, (name, a, b, expected) in enumerate(cases):
            pf = [os.path.join(o, "%d%s.csv" % (i, x)) for x in "qw"]
            for p, t in zip(pf, (a, b)):
                if t is not None:
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(t)
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "reconcile"] + pf, capture_output=True, text=True)
            word = {0: "RESULT: ok", 1: "RESULT: gap", 2: "RESULT: unclear"}[expected]
            if r.returncode != expected or word not in r.stdout:
                wrong.append((name, expected, r.returncode))
    print("Reconcile cases: %d, wrongly evaluated: %s" % (len(cases), wrong or 0))
    return 1 if wrong else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["selftest"]:
        sys.exit(reconcile_selftest() or selftest(check, ["duplicate", "late arrival", "two tenants", "without a message", "not approved", "without a tenant returns",
                                     "from the parameter", "rebuild", "raw layer", "derived", "history", "replay brings back a deleted",
                                     "leaves data behind"]))
    if len(a) in (3, 4) and a[0] == "reconcile":
        q, z = (read(x, ("tenant", "customer", "seq")) for x in a[1:3])
        if not q:
            unclear("source is empty")
        try:
            b = reconcile(q, z, read(a[3], ("tenant", "customer")) if len(a) == 4 else ())
        except ValueError:
            unclear("seq must be an integer")
        print("\n".join(b))
        if not b and ahead(q, z):
            unclear("warehouse is newer than the source for %d entries, repeat the source export" % ahead(q, z))
        print("RESULT: " + ("gap" if b else "ok")); sys.exit(1 if b else 0)
    sys.exit(__doc__)
