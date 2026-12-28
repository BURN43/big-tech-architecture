"""SIMULATION of database operations over a fleet: SQLite files as shards, a folder as file store, made-up data.
It shows the control flow (order, stop, resume, compare). It is not PostgreSQL and proves nothing about locks, WAL or pg_upgrade there.
Every class takes a set of flaws. An empty set follows the rules of the entry, each flaw breaks exactly one rule."""
import json, os, shutil, sqlite3, time


def connect(path, wait=0.1):
    db = sqlite3.connect(path, timeout=wait, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=OFF")       # throwaway data, faster
    except sqlite3.OperationalError:
        pass                                       # somebody holds the lock, the real statement decides
    return db


# ------------------------------------------------------------------ 1 schema migration over many shards
class Fleet:
    """Version 1: name. Version 2 (expand): + display_name (still empty), unique email, amounts in cents.
    Backfill: fills display_name in small batches. Version 3 (contract): name removed."""
    CANARY, WAVES = "s0", (("s0",), ("s1", "s2"), ("s3", "s4", "s5"))

    def __init__(self, folder, flaws=()):
        self.dir, self.flaws, self.status, self.central = folder, set(flaws), {}, 1
        self.old_apps_running, self.shards = True, [s for w in self.WAVES for s in w]
        for s in self.shards:
            self._create(s, 1)
            db = connect(self.path(s))
            db.executemany("INSERT INTO users(name, email, amount) VALUES(?,?,?)", [("Ann", "a@x.test", 5), ("Bob", "b@x.test", 7)])
            db.close()

    def path(self, shard):
        return os.path.join(self.dir, shard + ".db")

    def _create(self, shard, version):
        db = connect(self.path(shard))
        extra = ", display_name TEXT" if version == 2 else ""
        db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT, email TEXT, amount INT%s)" % extra)
        if version == 2:
            db.execute("CREATE UNIQUE INDEX users_email ON users(email)")
        db.execute("CREATE TABLE schema_state(version INT)")
        db.execute("INSERT INTO schema_state VALUES(?)", (version,))
        db.close()

    def query(self, shard, sql, args=()):
        db = connect(self.path(shard))
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()

    def real_version(self, shard):
        """Looks at the tables, not at any status."""
        columns = [r[1] for r in self.query(shard, "PRAGMA table_info(users)")]
        index = self.query(shard, "SELECT 1 FROM sqlite_master WHERE name='users_email'")
        return 3 if "name" not in columns else 2 if "display_name" in columns and index else 1 if "display_name" not in columns else "half"

    def reported(self, shard):
        if "central version" in self.flaws:
            return self.central
        return self.query(shard, "SELECT version FROM schema_state")[0][0]

    def _expand(self, shard):
        wait = 5 if "no lock timeout" in self.flaws else 0.1
        db, atomic = connect(self.path(shard), wait), "not atomic" not in self.flaws
        try:
            db.execute("BEGIN IMMEDIATE")          # waits for the lock, at most the timeout
            if not atomic:
                db.execute("COMMIT")
            done = db.execute("SELECT version FROM schema_state").fetchone()[0] >= 2
            if not done:
                db.execute("ALTER TABLE users ADD COLUMN display_name TEXT")
            if not done or "blind repeat" in self.flaws:
                db.execute("UPDATE users SET amount = amount * 100")
            if not done:
                db.execute("CREATE UNIQUE INDEX users_email ON users(email)")
                db.execute("UPDATE schema_state SET version = 2")
            if atomic:
                db.execute("COMMIT")
        except sqlite3.Error as e:
            if db.in_transaction:
                db.execute("ROLLBACK")
            return "failed: %s" % e
        finally:
            db.close()
        return "ok"

    def rollout(self):
        """Safe to call again: shards that are done do nothing."""
        waves = (self.shards,) if "no canary" in self.flaws else self.WAVES
        for wave in waves:
            for s in wave:
                self.status[s] = self._expand(s)
            if any(self.status[s] != "ok" for s in wave) and "no stop" not in self.flaws:
                break
        self.central = 2
        return dict(self.status)

    def unfilled(self, shard):
        return self.query(shard, "SELECT count(*) FROM users WHERE display_name IS NULL")[0][0]

    def backfill(self):
        """Fills old rows, one per batch here. Each batch commits on its own; a second call goes on where the first one stopped."""
        for s in self.shards:
            if "backfill overwrites" in self.flaws and self.real_version(s) == 2:
                self.query(s, "UPDATE users SET display_name = name")
            while self.real_version(s) == 2 and self.unfilled(s):
                self.query(s, "UPDATE users SET display_name = name WHERE id = (SELECT min(id) FROM users WHERE display_name IS NULL)")
                if "backfill stops early" in self.flaws:
                    break

    def contract(self):
        """Removes the old column. Allowed only when every shard is expanded, no old code runs and no row is left to fill."""
        ready = not self.old_apps_running and all(self.real_version(s) in (2, 3) for s in self.shards)
        if ready and "backfill not checked" not in self.flaws:
            ready = not any(self.unfilled(s) for s in (self.shards[:1] if "first shard counted only" in self.flaws else self.shards))
        if not ready and "early contract" not in self.flaws:
            return "refused"
        for s in self.shards:
            if self.real_version(s) == 2:
                db = connect(self.path(s))
                db.executescript("""BEGIN; CREATE TABLE u(id INTEGER PRIMARY KEY, email TEXT, amount INT, display_name TEXT);
                    INSERT INTO u SELECT id, email, amount, display_name FROM users; DROP TABLE users; ALTER TABLE u RENAME TO users;
                    UPDATE schema_state SET version = 3; COMMIT;""")
                db.close()
        return "done"

    def app_read(self, shard):
        """New code. It must cope with version 1 and 2 as long as the shards differ."""
        if "new code only" in self.flaws or self.real_version(shard) == 3:
            return self.query(shard, "SELECT display_name FROM users ORDER BY id")[0][0]
        if self.real_version(shard) == 1:
            return self.query(shard, "SELECT name FROM users ORDER BY id")[0][0]
        return self.query(shard, "SELECT coalesce(display_name, name) FROM users ORDER BY id")[0][0]

    def old_app_write(self, shard, email):
        self.query(shard, "INSERT INTO users(name, email, amount) VALUES('Old', ?, 1)", (email,))

    def place_tenant(self):
        """Returns the shard for a new tenant."""
        if "tenant on old schema" in self.flaws:
            return self.shards[-1]
        return next((s for s in self.shards if self.real_version(s) == 2), None)

    def add_shard(self, name):
        self._create(name, 1 if "old template" in self.flaws else 2)
        self.shards.append(name)


# ------------------------------------------------------------------ 2 major version: blue/green and file modes
class BlueGreen:
    """Old and new database with a change log per direction, like logical replication: rows are copied, nothing else."""

    def __init__(self, folder, flaws=()):
        self.flaws, self.active, self.stopped = set(flaws), "old", False
        self.log, self.back_log, self.steps = [], [], []
        self.forward, self.reverse, self.old_login, self.loop = True, False, True, False
        self.new_login = True
        self.db = {k: connect(os.path.join(folder, k + ".db")) for k in ("old", "new")}
        self.extensions = {"old": {"ext_a", "ext_b"}, "new": {"ext_a"}}
        self.large = {"old": {1: b"scan"}, "new": {}}
        for d in self.db.values():
            d.execute("CREATE TABLE orders(id INT PRIMARY KEY, text TEXT)")
            d.execute("CREATE TABLE seq(last INT)")
            d.execute("INSERT INTO seq VALUES(0)")
        for i in range(3):
            self.write("before %d" % i)

    def _insert(self, which, text):
        d = self.db[which]
        d.execute("UPDATE seq SET last = last + 1")
        row = (d.execute("SELECT last FROM seq").fetchone()[0], text)
        d.execute("INSERT INTO orders(id, text) VALUES(?,?)", row)
        return row

    def write(self, text):
        """The application writes where the route points: number from the sequence, then the row. Returns the row."""
        if self.stopped:
            raise RuntimeError("writes stopped")
        row = self._insert(self.active, text)
        if self.active == "old" and self.forward:
            self.log.append(row)
        if self.active == "new" and self.reverse:
            self.back_log.append(row)
        return row

    def forgotten_client(self, which, text):
        """A job that still knows the address of the side that is no longer in use."""
        if not (self.old_login if which == "old" else self.new_login):
            raise RuntimeError("login blocked")
        return self._insert(which, text)

    def add_column_on_old(self):
        self.db["old"].execute("ALTER TABLE orders ADD COLUMN note TEXT")

    def columns(self, which):
        return [r[1] for r in self.db[which].execute("PRAGMA table_info(orders)")]

    def rows(self, which):
        return dict(self.db[which].execute("SELECT id, text FROM orders"))

    def _apply_forward(self):
        while self.log:
            no, text = self.log.pop(0)
            text = text.upper() if "content differs" in self.flaws else text
            self.db["new"].execute("INSERT INTO orders(id, text) VALUES(?,?)", (no, text))

    def _apply_back(self):
        while self.back_log:
            row = self.back_log.pop(0)
            self.db["old"].execute("INSERT INTO orders(id, text) VALUES(?,?)", row)
            if self.forward:                       # the old direction still listens and sends the row back
                try:
                    self.db["new"].execute("INSERT INTO orders(id, text) VALUES(?,?)", row)
                except sqlite3.IntegrityError:
                    self.loop = True

    def _sequence(self, source, target):
        last = self.db[source].execute("SELECT last FROM seq").fetchone()[0]
        self.db[target].execute("UPDATE seq SET last = ?", (last + 1000,))   # reserve, gaps are harmless

    def _analyze(self):
        self.db["new"].execute("ANALYZE")
        self.steps.append("analyze while writes are stopped" if self.stopped else "analyze")

    def prepare(self):
        """Everything slow happens while the application still writes to the old side."""
        if "ddl drift" not in self.flaws:
            for c in set(self.columns("old")) - set(self.columns("new")):
                self.db["new"].execute("ALTER TABLE orders ADD COLUMN %s TEXT" % c)
        if "extension missing" not in self.flaws:
            self.extensions["new"] |= self.extensions["old"]
        self._apply_forward()
        if not {"no statistics", "analyze too late"} & self.flaws:
            self._analyze()

    def switch(self, during=lambda: None):
        """during() is traffic that arrives in the middle of the switch."""
        if "writes go on" not in self.flaws:
            self.stopped = True
        if "old login open" not in self.flaws:
            self.old_login = False
        if "lag ignored" in self.flaws:
            self.log.clear()                       # the subscription is dropped with changes still under way
        self._apply_forward()
        during()
        if "analyze too late" in self.flaws:
            self._analyze()
        if "sequence forgotten" not in self.flaws:
            self._sequence("old", "new")
        if "large objects forgotten" not in self.flaws:
            self.large["new"].update(self.large["old"])
        if "old direction kept" not in self.flaws:
            self.forward = False                   # first drop the old subscription ...
        if "no way back" not in self.flaws:
            self.reverse = True                    # ... then start the reverse one, both before the first new write
        self.active, self.stopped = "new", False

    def has_statistics(self):
        return bool(self.db["new"].execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_stat1'").fetchone())

    def go_back(self):
        self.stopped = True
        if "new login open" not in self.flaws:
            self.new_login = False
        self._apply_back()
        if "way back without sequences" not in self.flaws:
            self._sequence("new", "old")
        self.active, self.stopped, self.old_login = "old", False, True

    def close(self):
        for d in self.db.values():
            d.close()


def upgrade_files(folder, flaws=()):
    """Real hard links: with link mode the new cluster writes into the files of the old one. Returns True if the old file is untouched."""
    old, new = os.path.join(folder, "old_data"), os.path.join(folder, "new_data")
    with open(old, "wb") as f:
        f.write(b"page 1")
    os.link(old, new) if "link mode as way back" in flaws else shutil.copyfile(old, new)
    with open(new, "r+b") as f:                    # the new cluster has been started and writes
        f.write(b"PAGE 2")
    with open(old, "rb") as f:
        return f.read() == b"page 1"


# ------------------------------------------------------------------ 3 coordinated restore of several stores
class Stores:
    """Time runs in seconds. Every primary store keeps a history (t, action), so it can be restored to a moment.
    Target 60, failure 100. Outside systems (payment provider, sent mails, deletion register) are never set back."""
    TARGET, FAILURE = 60, 100

    def __init__(self, folder, flaws=()):
        self.dir, self.flaws = folder, set(flaws)
        self.history = {
            "accounts": [(10, "acme"), (20, "beta"), (30, "gone")],
            "documents": [(12, ("acme", "a.txt")), (22, ("beta", "b.txt")), (32, ("gone", "g.txt")), (55, ("acme", "lost.txt")), (70, ("late", "l.txt"))],
            "invoices": [(15, (1, "acme", 100)), (25, (2, "beta", 200)), (65, (3, "acme", 300))]}
        self.history["accounts"].append((68, "late"))
        self.files_backup = ["a.txt", "b.txt", "g.txt", "orphan.txt"]                       # lost.txt never arrived, orphan.txt has no row
        self.stream = [(16, "e1", "acme", 5), (26, "e2", "beta", 7), (66, "e3", "acme", 9)]  # id, tenant, usage
        self.projection_backup = {"acme": 14, "beta": 7}                                     # taken after e3
        self.search_backup = ["a.txt", "b.txt", "g.txt", "old-title.txt"]
        self.outbox = [(57, "mail-6"), (58, "mail-7"), (59, "mail-8")]                       # open at 60; mail-7 left at 62
        # outside
        self.provider = {1: 100, 2: 200, 3: 300}
        self.sent, self.unknown = ["mail-7"], {"mail-6"}                                     # mail-6: the mail provider gives no answer
        self.deleted = {"gone": 80}
        self.held, self.person, self.report = [], [], {}

    def restore(self):
        clock, moment = time.monotonic(), dict.fromkeys(self.history, self.TARGET)
        if "own time per store" in self.flaws:
            moment["documents"] = 75
        db = connect(os.path.join(self.dir, "restored.db"))
        self.db = db
        db.executescript("CREATE TABLE accounts(id TEXT PRIMARY KEY); CREATE TABLE documents(tenant TEXT, file TEXT, state TEXT);"
                         "CREATE TABLE invoices(no INTEGER PRIMARY KEY, tenant TEXT, cents INT, source TEXT); CREATE TABLE counter(last INT);")
        until = lambda store: [x for t, x in sorted(self.history[store]) if t <= moment[store]]
        db.executemany("INSERT INTO accounts VALUES(?)", [(a,) for a in until("accounts")])
        db.executemany("INSERT INTO documents VALUES(?,?,'ok')", until("documents"))
        db.executemany("INSERT INTO invoices VALUES(?,?,?,'backup')", until("invoices"))
        db.execute("INSERT INTO counter SELECT max(no) FROM invoices")
        self.files, self.quarantine = os.path.join(self.dir, "files"), os.path.join(self.dir, "quarantine")
        for d in (self.files, self.quarantine):
            os.makedirs(d)
        for f in self.files_backup:
            with open(os.path.join(self.files, f), "w") as h:
                h.write(f)
        if "deletion forgotten" not in self.flaws:
            for tenant in self.deleted:
                for (f,) in db.execute("SELECT file FROM documents WHERE tenant=?", (tenant,)).fetchall():
                    os.remove(os.path.join(self.files, f))
                db.execute("DELETE FROM documents WHERE tenant=?", (tenant,))
                db.execute("DELETE FROM accounts WHERE id=?", (tenant,))
        if "references not compared" not in self.flaws:
            rows, there = {r[0] for r in db.execute("SELECT file FROM documents")}, set(os.listdir(self.files))
            db.executemany("UPDATE documents SET state='file missing' WHERE file=?", [(f,) for f in rows - there])
            for f in there - rows:                 # keep, do not delete: the row may be the missing part
                if "orphan deleted" in self.flaws:
                    os.remove(os.path.join(self.files, f))
                else:
                    os.rename(os.path.join(self.files, f), os.path.join(self.quarantine, f))
        if "provider not compared" not in self.flaws:
            known = {r[0] for r in db.execute("SELECT no FROM invoices")}
            db.executemany("INSERT INTO invoices VALUES(?,NULL,?,?)",
                           [(n, c, None if "origin not noted" in self.flaws else "provider") for n, c in self.provider.items() if n not in known])
        if "numbers reused" not in self.flaws:
            db.execute("UPDATE counter SET last = max(last, ?)", (max(self.provider),))
        # derived stores
        if "index from backup" in self.flaws:
            self.search = list(self.search_backup)
        else:
            self.search = sorted(r[0] for r in db.execute("SELECT file FROM documents WHERE state='ok'"))
        self.projection = dict(self.projection_backup) if "stream counted twice" in self.flaws else {}
        for _, _, tenant, n in self.stream:        # the stream still holds all events, read again from the start
            self.projection[tenant] = self.projection.get(tenant, 0) + n
        # effects to the outside come last
        for t, mail in self.outbox:
            if mail in self.sent and "mail sent again" not in self.flaws:
                self.held.append(mail)
            elif mail in self.unknown and "unknown mail sent" not in self.flaws:
                self.person.append(mail)           # a person decides
            else:
                self.sent.append(mail)
        self.report = {"moment": moment}
        if "time not measured" not in self.flaws:
            self.report.update(rpo=self.FAILURE - self.TARGET, rto=time.monotonic() - clock)

    def next_invoice(self):
        self.db.execute("UPDATE counter SET last = last + 1")
        return self.db.execute("SELECT last FROM counter").fetchone()[0]

    def column(self, sql):
        return [r[0] for r in self.db.execute(sql)]
