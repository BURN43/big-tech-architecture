"""Model of a data warehouse that is loaded from an event stream (sqlite in memory, made-up data).
Mode bad = typical mistakes, good = rules from the entry. Not a substitute for a real warehouse.
Event: {id, tenant, customer, seq, kind: upsert|delete, email, amount, ...}; seq increases per customer in the source."""
import json, sqlite3

ALLOWED = ("email", "amount")                     # only these fields may go from the stream into the warehouse
HISTORY_DAYS = 7


class NoTenant(Exception):
    pass


class Warehouse:
    def __init__(self, mode):
        self.good, self.day, self.filter_active = mode == "good", 0, True
        self.db = sqlite3.connect(":memory:")
        key = "tenant, customer" if self.good else "customer"
        self.db.executescript("""
          CREATE TABLE raw(event_id TEXT %s, tenant TEXT, customer TEXT, seq INT, data TEXT);
          CREATE TABLE customers(tenant TEXT, customer TEXT, seq INT, email TEXT, amount INT, PRIMARY KEY(%s));
          CREATE TABLE report(tenant TEXT, customer TEXT, email TEXT, total INT);
          CREATE TABLE history(day INT, tenant TEXT, customer TEXT, email TEXT);
          CREATE TABLE deletion_list(tenant TEXT, customer TEXT, until_seq INT, PRIMARY KEY(tenant, customer));
          CREATE TABLE quarantine(event_id TEXT, reason TEXT);""" % ("PRIMARY KEY" if self.good else "", key))

    # --- Loading ---------------------------------------------------------------------------------------
    def load(self, events):
        for e in events:
            missing = [k for k in ("id", "tenant", "customer", "seq", "kind") if e.get(k) in (None, "")]
            if missing:
                if self.good:                     # store visibly, without the payload content
                    self.db.execute("INSERT INTO quarantine VALUES(?,?)", (str(e.get("id")), "missing: " + ",".join(missing)))
                continue
            self._good(e) if self.good else self._bad(e)
        self._report()

    def _good(self, e):
        m, k, seq = e["tenant"], e["customer"], e["seq"]
        limit = self.db.execute("SELECT max(until_seq) FROM deletion_list WHERE tenant=? AND customer IN (?, '*')", (m, k)).fetchone()[0]
        if limit is not None and seq <= limit:
            return                                # deleted stays deleted, even with replay or late arrivals
        if e["kind"] == "delete":
            return self.delete(m, k, seq)
        data = {f: e.get(f) for f in ALLOWED}
        new = self.db.execute("INSERT OR IGNORE INTO raw VALUES(?,?,?,?,?)", (e["id"], m, k, seq, json.dumps(data))).rowcount
        if new:
            self.db.execute("""INSERT INTO customers VALUES(?,?,?,?,?) ON CONFLICT(tenant, customer) DO UPDATE
              SET seq=excluded.seq, email=excluded.email, amount=excluded.amount WHERE excluded.seq > customers.seq""",
                            (m, k, seq, data["email"], data["amount"]))

    def _bad(self, e):
        self.db.execute("INSERT INTO raw VALUES(?,?,?,?,?)", (e["id"], e["tenant"], e["customer"], e["seq"], json.dumps(e)))
        if e["kind"] == "delete":
            self.db.execute("DELETE FROM customers WHERE customer=?", (e["customer"],))
        else:                                     # last arrival wins, key without tenant
            self.db.execute("INSERT OR REPLACE INTO customers VALUES(?,?,?,?,?)",
                            (e["tenant"], e["customer"], e["seq"], e.get("email"), e.get("amount")))

    def _report(self):
        if self.good:                             # derived table always from the current state
            self.db.execute("DELETE FROM report")
            self.db.execute("INSERT INTO report SELECT tenant, customer, email, amount FROM customers")
        else:                                     # counts raw rows, including duplicates; deleted data remains
            self.db.execute("DELETE FROM report")
            for m, k, d in self.db.execute("SELECT tenant, customer, data FROM raw").fetchall():
                d = json.loads(d)
                if d.get("amount"):
                    self.db.execute("INSERT INTO report VALUES(?,?,?,?)", (m, k, d.get("email"), d["amount"]))

    # --- Reading: the tenant comes from the session, never from the parameter ----------------------------
    def _tenant(self, session, wanted):
        if self.good:
            if not session.get("tenant"):
                raise NoTenant()
            return session["tenant"]
        return wanted or session.get("tenant")

    def _read(self, sql, session, wanted):
        m = self._tenant(session, wanted)
        if m is None or not self.filter_active:   # good never gets here
            return self.db.execute(sql).fetchall()
        return self.db.execute(sql + " WHERE tenant=?", (m,)).fetchall()

    def customers(self, session, wanted=None):
        return self._read("SELECT tenant, customer, email, amount FROM customers", session, wanted)

    def report(self, session, wanted=None):
        return self._read("SELECT tenant, customer, email, total FROM report", session, wanted)

    def rebuild(self):
        """Replace the table, as a transformation run does."""
        self._report()
        self.filter_active = self.good            # bad: the row filter was lost during the replacement

    # --- Deleting --------------------------------------------------------------------------------------
    def delete(self, tenant, customer, until_seq):
        """customer='*' = the whole tenant."""
        if not self.good:
            self.db.execute("DELETE FROM customers WHERE tenant=? AND (customer=? OR ?='*')", (tenant, customer, customer))
            return
        self.db.execute("""INSERT INTO deletion_list VALUES(?,?,?) ON CONFLICT(tenant, customer) DO UPDATE
          SET until_seq=max(until_seq, excluded.until_seq)""", (tenant, customer, until_seq))
        for t in ("raw", "customers"):
            self.db.execute("DELETE FROM %s WHERE tenant=? AND (customer=? OR ?='*') AND seq<=?" % t, (tenant, customer, customer, until_seq))
        self._report()

    def days(self, n):
        for _ in range(n):
            self.db.execute("INSERT INTO history SELECT ?, tenant, customer, email FROM customers", (self.day,))
            self.day += 1
            if self.good:
                self.db.execute("DELETE FROM history WHERE day < ?", (self.day - HISTORY_DAYS,))

    # --- Control ---------------------------------------------------------------------------------------
    def locations(self, marker):
        """Which tables still contain the test value?"""
        return [t for t in ("raw", "customers", "report", "history", "deletion_list", "quarantine")
                if any(marker in str(z) for z in self.db.execute("SELECT * FROM " + t))]

    def rejected(self):
        return self.db.execute("SELECT count(*) FROM quarantine").fetchone()[0]
