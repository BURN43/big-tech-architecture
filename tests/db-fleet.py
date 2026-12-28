#!/usr/bin/env python3
"""Database fleet: migration over many shards, major version switch, coordinated restore of several stores.

  python3 tests/db-fleet.py versions FILE.json     YOUR shards: versions, canary order, failed shards, code support, new tenants
  python3 tests/db-fleet.py switch FILE.json       YOUR blue/green switch: rows, sequences, schema, extensions, lag, way back
  python3 tests/db-fleet.py restore FILE.json      YOUR restore drill: one moment, references, payments, deletions, mails, RPO/RTO
  python3 tests/db-fleet.py example versions|switch|restore     prints a filled-in FILE.json (made-up data) as the form to copy
  python3 tests/db-fleet.py selftest               simulation with SQLite files as shards and a folder as file store

The checks read only the file you give them. They open no network connection and no database. What the file leaves out is unclear, never ok.
Exit 0 = ok, 1 = gap, 2 = unclear."""
import json, os, re, sqlite3, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures"))
from db_fleet import BlueGreen, Fleet, Stores, connect, upgrade_files

EXAMPLES = {
    "versions": {
        "order": ["0040", "0041", "0042"], "target": "0042", "expected_shards": ["s0", "s1", "s2"], "canary": ["s0"],
        "code_supports": ["0041", "0042"], "contract_next": True, "old_code_running": False,
        "shards": [{"name": "s0", "version": "0042", "state": "ok", "accepts_new_tenants": True, "rows_not_filled": 0},
                   {"name": "s1", "version": "0042", "state": "ok", "accepts_new_tenants": True, "rows_not_filled": 0},
                   {"name": "s2", "version": "0042", "state": "ok", "accepts_new_tenants": False, "rows_not_filled": 0}]},
    "switch": {
        "writes_stopped": True, "lag_bytes": 0, "schema_hash": {"old": "ab12", "new": "ab12"},
        "extensions": {"old": ["pg_trgm"], "new": ["pg_trgm"]}, "large_objects": {"old": 0, "new": 0},
        "tables": [{"name": "orders", "old_rows": 1200, "new_rows": 1200, "analyzed": True}],
        "sequences": [{"name": "orders_id_seq", "old_last": 1200, "new_last": 101200}],
        "old_subscription_dropped": True,
        "way_back": {"kind": "reverse replication", "rehearsed": True, "sets_sequences": True}},
    "restore": {
        "target_time": "2026-01-10T12:00:00+00:00", "failure_time": "2026-01-10T12:04:00+00:00",
        "started": "2026-01-10T12:20:00+00:00", "verified": "2026-01-10T13:00:00+00:00", "rpo_target_s": 300, "rto_target_s": 3600,
        "stores": [{"name": "shard-1", "kind": "primary", "restored_to": "2026-01-10T12:00:00+00:00"},
                   {"name": "search", "kind": "derived", "rebuilt": True}],
        "file_refs_in_db": ["a.pdf"], "files": ["a.pdf"],
        "payments_db": [{"id": "p1", "cents": 1000, "currency": "EUR"}], "payments_provider": [{"id": "p1", "cents": 1000, "currency": "EUR"}],
        "tenants_db": ["acme"], "deleted_tenants": ["gone"], "queue_open": ["mail-8"], "already_sent": ["mail-7"],
        "confirmed_empty": []}}


class Result:
    def __init__(self):
        self.gaps, self.open, self.count = [], [], 0

    def expect(self, condition, gap):
        self.count += 1
        if not condition:
            self.gaps.append(gap)

    def need(self, data, *keys):
        """False and an open point if one of the keys is missing or null."""
        missing = [k for k in keys if data.get(k) is None]
        if missing:
            self.open.append("not given: " + ", ".join(missing))
        return not missing

    def filled(self, data, *keys):
        """An empty list looks the same as a failed export. It counts only if the file names it in confirmed_empty."""
        confirmed = data.get("confirmed_empty") or []
        if not isinstance(confirmed, list):
            raise ValueError("confirmed_empty is not a list")
        for k in keys:
            if data.get(k) == [] and k not in confirmed:
                self.open.append("empty list, not confirmed: " + k)
            if data.get(k) and k in confirmed:
                self.open.append("confirmed as empty, but it is not: " + k)

    def values(self, kind, what, *values, negative=False):
        """Both sides null is not equal, it is unknown. Counts below 0 are not usable either."""
        fine = all(isinstance(v, kind) and not isinstance(v, bool) and v != "" and (negative or kind is not int or v >= 0) for v in values)
        if not fine:
            self.open.append("value missing or of the wrong type: " + what)
        return fine

    def finish(self):
        print("Checks: %d, gaps: %d, open: %d" % (self.count, len(self.gaps), len(self.open)))
        for word, lines in (("gap", self.gaps), ("open", self.open)):
            for line in lines:
                print("  - %s: %s" % (word, line))
        word, code = ("gap", 1) if self.gaps else ("unclear", 2) if self.open or not self.count else ("ok", 0)
        print("RESULT: " + word)
        return code


def names(items):
    return ", ".join(sorted(str(i) for i in items)[:5]) + (" and %d more" % (len(items) - 5) if len(items) > 5 else "")


def unique(items, what):
    if len(set(items)) != len(items):
        raise ValueError("duplicate entry in " + what)
    return set(items)


# ------------------------------------------------------------------ checks of your own project
def versions(d):
    r, shards = Result(), d["shards"]
    order, target = d["order"], d["target"]
    unique(order, "order")
    if target not in order or not shards:
        raise ValueError("target is not in order, or no shards")
    have = unique([s["name"] for s in shards], "shards")
    if r.need(d, "expected_shards"):               # from the router or the cloud account, not from the migration tool
        lost = set(d["expected_shards"]) - have
        r.expect(not lost, "shards without a version status: " + names(lost))
        r.expect(not have - set(d["expected_shards"]), "shards nobody expects: " + names(have - set(d["expected_shards"])))
    foreign = [s["name"] for s in shards if s.get("version") is not None and s["version"] not in order]
    r.expect(not foreign, "version is not in the list of migrations: " + names(foreign))
    known = {s["name"]: order.index(s["version"]) for s in shards if s.get("version") in order}
    unknown = [s["name"] for s in shards if s.get("version") is None]
    if unknown:
        r.open.append("version not readable: " + names(unknown))
    failed = [s["name"] for s in shards if s.get("state") == "failed"]
    r.expect(not failed, "migration failed and not repaired: " + names(failed))
    other = [s["name"] for s in shards if s.get("state") not in ("ok", "failed")]
    if other:
        r.open.append("state is not ok or failed: " + names(other))
    goal = order.index(target)
    if r.need(d, "code_supports"):
        bad = [n for n, v in known.items() if order[v] not in d["code_supports"]]
        r.expect(not bad, "running code does not support the schema of: " + names(bad))
    if r.need(d, "canary"):
        canary = set(d["canary"])
        if not canary or canary - set(known):
            r.open.append("canary shard is not in the list or has no version")
        elif len(known) > 1 and canary == set(known):
            r.open.append("canary list contains every shard")
        else:
            lowest = min(known[c] for c in canary)
            ahead = [n for n, v in known.items() if n not in canary and v > lowest]
            r.expect(not ahead, "ahead of the canary: " + names(ahead))
    behind = [n for n, v in known.items() if v < goal]
    if r.need(d, "contract_next") and d["contract_next"] is not False:      # the next step removes the old form
        for s in shards:
            if r.values(int, "rows_not_filled of " + s["name"], s.get("rows_not_filled")):
                r.expect(s["rows_not_filled"] == 0, "old form still needed, rows not yet filled: " + s["name"])
    if d.get("contract_next") not in (None, False) and r.need(d, "old_code_running"):
        r.expect(d["old_code_running"] is False, "old form still in use by running code")
    takes = [s["name"] for s in shards if s.get("accepts_new_tenants") is True and s["name"] in behind]
    r.expect(not takes, "takes new tenants on an old schema: " + names(takes))
    if any(s.get("accepts_new_tenants") is None for s in shards):
        r.open.append("accepts_new_tenants missing for at least one shard")
    r.expect(not [n for n, v in known.items() if v > goal], "newer than the target: " + names([n for n, v in known.items() if v > goal]))
    if behind:
        r.open.append("rollout not finished, %d of %d behind: %s" % (len(behind), len(shards), names(behind)))
    return r


def switch(d):
    r = Result()
    if r.need(d, "writes_stopped"):
        r.expect(d["writes_stopped"] is True, "writes were not stopped when the numbers were taken")
    if r.need(d, "lag_bytes") and r.values(int, "lag_bytes", d["lag_bytes"]):
        r.expect(d["lag_bytes"] == 0, "replication has not caught up: %s bytes" % d["lag_bytes"])
    if r.need(d, "schema_hash") and r.values(str, "schema_hash", d["schema_hash"].get("old"), d["schema_hash"].get("new")):
        r.expect(d["schema_hash"]["old"] == d["schema_hash"]["new"], "schema differs between old and new")
    if r.need(d, "extensions"):
        if not d["extensions"]["old"]:
            r.open.append("no extension listed, not even plpgsql")
        lost = set(d["extensions"]["old"]) - set(d["extensions"]["new"])
        r.expect(not lost, "extension missing on the new side: " + names(lost))
    if r.need(d, "large_objects") and r.values(int, "large_objects", d["large_objects"].get("old"), d["large_objects"].get("new")):
        r.expect(d["large_objects"]["old"] == d["large_objects"]["new"], "large objects were not copied")
    if r.need(d, "tables"):
        unique([t["name"] for t in d["tables"]], "tables")
        if not d["tables"]:
            r.open.append("no table listed")
        for t in d["tables"]:
            if r.values(int, "rows of " + t["name"], t.get("old_rows"), t.get("new_rows")):
                r.expect(t["old_rows"] == t["new_rows"], "row count differs: " + t["name"])
            if t.get("analyzed") is None:
                r.open.append("analyzed not given: " + t["name"])
            else:
                r.expect(t["analyzed"] is True, "no fresh statistics: " + t["name"])
    if r.need(d, "sequences"):
        r.filled(d, "sequences")
        unique([q["name"] for q in d["sequences"]], "sequences")
        for q in d["sequences"]:                   # never used = 0; pg_sequences shows null also without the right to read
            if r.values(int, "sequence " + q["name"], q.get("old_last"), q.get("new_last")):
                r.expect(q["new_last"] >= q["old_last"], "sequence behind the old side: " + q["name"])
    if r.need(d, "old_subscription_dropped"):
        r.expect(d["old_subscription_dropped"] is True, "old subscription still active, reverse rows would come back in a circle")
    if r.need(d, "way_back"):
        way = d["way_back"]
        kind = str(way.get("kind") or "").strip().lower()
        if kind != "reverse replication":          # nothing else keeps the writes made since the switch
            if "reverse" in kind and not re.match(r"(no|none|without)\b", kind):
                r.open.append("write exactly 'reverse replication' as way_back.kind, was: " + kind)
            elif re.search(r"\b(none|no|link|swap|clone|copy|backup|snapshot|dump|pitr|standby|replica|old cluster)\b", kind):
                r.expect(False, "way back loses the writes since the switch: " + kind)
            else:
                r.open.append("way back not recognized: " + (kind or "empty"))
        for key, gap in (("rehearsed", "way back was not rehearsed"), ("sets_sequences", "way back does not set the sequences on the old side")):
            if r.need(way, key):
                r.expect(way[key] is True, gap)
    return r


def moment(text):
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("time without a zone: " + text)
    return t


def restore(d):
    r = Result()
    if r.need(d, "target_time", "stores"):
        goal = moment(d["target_time"])
        unique([s["name"] for s in d["stores"]], "stores")
        if not any(s.get("kind") == "primary" for s in d["stores"]):
            r.open.append("no primary store listed")
        for s in d["stores"]:
            field = {"primary": "restored_to", "derived": "rebuilt"}.get(s.get("kind"))
            if field and s.get(field) is None:
                r.open.append("%s not given: %s" % (field, s["name"]))
            elif s.get("kind") == "primary":
                r.expect(moment(s["restored_to"]) == goal, "not restored to the common moment: " + s["name"])
            elif s.get("kind") == "derived":
                r.expect(s.get("rebuilt") is True, "derived store not rebuilt: " + s["name"])
            else:
                r.open.append("kind is not primary or derived: " + s["name"])
    if r.need(d, "file_refs_in_db", "files"):
        r.filled(d, "file_refs_in_db", "files")
        refs, files = set(d["file_refs_in_db"]), set(d["files"])
        r.expect(not refs - files, "row without a file: " + names(refs - files))
        r.expect(not files - refs, "file without a row: " + names(files - refs))
    if r.need(d, "payments_db", "payments_provider"):
        pair = [{p["id"]: (p["cents"], p["currency"]) for p in d[k]} for k in ("payments_db", "payments_provider")]
        r.filled(d, "payments_db", "payments_provider")
        for k in ("payments_db", "payments_provider"):
            unique([p["id"] for p in d[k]], k)
        ours, theirs = pair
        r.expect(not set(theirs) - set(ours), "paid at the provider, unknown here: " + names(set(theirs) - set(ours)))
        r.expect(not set(ours) - set(theirs), "booked here, unknown at the provider: " + names(set(ours) - set(theirs)))
        both = [k for k in ours if k in theirs and r.values(int, "cents of " + str(k), ours[k][0], theirs[k][0], negative=True)
                and r.values(str, "currency of " + str(k), ours[k][1], theirs[k][1])]
        differ = [k for k in both if ours[k] != theirs[k]]
        r.expect(not differ, "amount or currency differs: " + names(differ))
    if r.need(d, "tenants_db", "deleted_tenants"):
        r.filled(d, "tenants_db", "deleted_tenants")
        back = set(d["tenants_db"]) & set(d["deleted_tenants"])
        r.expect(not back, "deleted tenant is back: " + names(back))
    if r.need(d, "queue_open", "already_sent"):
        r.filled(d, "queue_open", "already_sent")
        twice = set(d["queue_open"]) & set(d["already_sent"])
        r.expect(not twice, "would be sent a second time: " + names(twice))
    if r.need(d, "target_time", "failure_time", "rpo_target_s"):
        lost = (moment(d["failure_time"]) - moment(d["target_time"])).total_seconds()
        if lost < 0:
            raise ValueError("target_time is after failure_time")
        r.expect(lost <= d["rpo_target_s"], "measured data loss %d s is above the RPO target" % lost)
    if r.need(d, "failure_time", "started", "verified", "rto_target_s"):
        a, b, c = (moment(d[k]) for k in ("failure_time", "started", "verified"))
        if not a <= b <= c:
            raise ValueError("failure_time, started and verified are not in order")
        r.expect((c - a).total_seconds() <= d["rto_target_s"], "measured outage %d s is above the RTO target" % (c - a).total_seconds())
    return r


CHECKS = {"versions": versions, "switch": switch, "restore": restore}


def run_file(kind, path):
    try:
        with open(path, encoding="utf-8") as f:
            r = CHECKS[kind](json.load(f))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print("File not usable: %s: %s" % (type(e).__name__, e))
        print("RESULT: unclear")
        return 2
    return r.finish()


# ------------------------------------------------------------------ simulation
def sim_fleet(folder, flaws):
    r = Result()

    def fleet(name):
        os.makedirs(os.path.join(folder, name))
        return Fleet(os.path.join(folder, name), flaws)

    def duplicate(f, shard):
        f.query(shard, "INSERT INTO users(name, email, amount) VALUES('Ann2', 'a@x.test', 1)")
    # A: the canary fails
    f = fleet("a")
    duplicate(f, "s0")
    f.rollout()
    r.expect(all(f.real_version(s) == 1 for s in f.shards[1:]), "canary failed, other shards were changed anyway")
    # B: a shard in the second wave fails, the fleet is mixed
    f = fleet("b")
    duplicate(f, "s1")
    f.rollout()
    r.expect(all(f.real_version(s) == 1 for s in f.WAVES[2]), "rollout went on after a failed wave")
    r.expect(f.real_version("s1") == 1, "failed shard is left half migrated")
    r.expect(all(f.reported(s) == f.real_version(s) for s in f.shards), "reported version is not the real one")
    f.old_app_write("s0", "old@x.test")
    broken = 0
    for s in f.shards:
        try:
            broken += f.app_read(s) != "Ann"
        except sqlite3.Error:
            broken += 1
    r.expect(not broken, "code fails on a shard with the other schema")
    place = f.place_tenant()
    r.expect(place and f.real_version(place) == 2, "new tenant placed on an old schema")
    r.expect(f.contract() == "refused", "old column removed while shards or code still need it")
    f.add_shard("s9")
    r.expect(f.real_version("s9") == 2, "new shard created from an old template")
    # C: data repaired, same command again
    f.query("s1", "DELETE FROM users WHERE name='Ann2'")
    f.rollout()
    f.rollout()
    r.expect(all(f.real_version(s) in (2, 3) for s in f.WAVES[0] + f.WAVES[1] + f.WAVES[2]), "second run does not finish the rollout")
    amounts = [f.query(s, "SELECT amount FROM users WHERE email='a@x.test'")[0][0] for s in f.shards if s != "s9"]
    r.expect(set(amounts) == {500}, "second run changed the data again")
    # D: another session holds a lock on the canary
    f = fleet("d")
    lock = connect(f.path("s0"))
    lock.execute("BEGIN EXCLUSIVE")
    t = threading.Thread(target=f.rollout)
    t.start()
    t.join(3)                                      # far above the limit of 0.1 s, below the 5 s of the flaw
    r.expect(not t.is_alive(), "migration waits for a lock without a limit")
    lock.execute("ROLLBACK")
    lock.close()
    t.join()
    f.rollout()
    f.old_app_write("s0", "old@x.test")
    f.old_apps_running = False
    r.expect(f.contract() == "refused", "old column removed before every row was filled")
    f.query("s2", "UPDATE users SET display_name = 'Bobby' WHERE id = 2")       # the new code has already written a newer value
    f.backfill()
    r.expect(f.query("s2", "SELECT display_name FROM users WHERE id = 2") == [("Bobby",)], "backfill overwrote a newer value")
    f.query("s5", "UPDATE users SET display_name = NULL WHERE id = 2")
    r.expect(f.contract() == "refused", "removed although the last shard has a row to fill")
    f.backfill()
    r.expect(f.contract() == "done" and [n for (n,) in f.query("s0", "SELECT display_name FROM users ORDER BY id")] == ["Ann", "Bob", "Old"]
             and all(f.app_read(s) == "Ann" for s in f.shards), "contract step does not finish or names are lost")
    return r


def sim_switch(folder, flaws):
    r, b = Result(), BlueGreen(folder, flaws)
    accepted = b.rows("old")

    def attempt(action, text):
        try:
            no, text = action(text)
            accepted[no] = text
        except RuntimeError:
            pass                                   # refused cleanly, the client repeats later
        except sqlite3.IntegrityError:
            return False                           # number already used
        return True
    b.add_column_on_old()
    b.prepare()
    r.expect(set(b.columns("old")) == set(b.columns("new")), "schema change on the old side is missing on the new side")
    r.expect(b.extensions["old"] <= b.extensions["new"], "extension missing on the new side")
    attempt(b.write, "late")
    b.switch(lambda: attempt(b.write, "during"))
    r.expect(set(accepted) <= set(b.rows("new")), "confirmed writes are missing after the switch")
    r.expect(all(accepted[no] == text for no, text in b.rows("new").items()), "row content differs after the switch")
    r.expect(b.large["new"] == b.large["old"], "large objects are missing after the switch")
    r.expect(b.has_statistics(), "no planner statistics after the switch")
    r.expect("analyze while writes are stopped" not in b.steps, "ANALYZE makes the write stop longer")
    before = set(accepted)
    attempt(lambda text: b.forgotten_client("old", text), "forgotten job")
    r.expect(set(accepted) == before, "old side still takes writes")
    r.expect(attempt(b.write, "after"), "first insert after the switch hits a used number")
    after = b.rows("new")
    b.go_back()
    r.expect(not b.loop, "rows come back in a circle")
    r.expect(set(after) <= set(b.rows("old")), "going back loses the writes since the switch")
    before = set(b.rows("new"))
    attempt(lambda text: b.forgotten_client("new", text), "forgotten job")
    r.expect(set(b.rows("new")) == before, "new side still takes writes after going back")
    accepted = {no: text for no, text in accepted.items() if text != "forgotten job"}
    r.expect(attempt(b.write, "back") and b.rows("old") == {**b.rows("old"), **accepted} and max(b.rows("old")) > 1000 + max(after),
             "old side does not go on with free numbers")
    r.expect(upgrade_files(folder, flaws), "old cluster files were changed by the new cluster")
    b.close()
    return r


def sim_restore(folder, flaws):
    r, s = Result(), Stores(folder, flaws)
    s.restore()
    r.expect(len(set(s.report["moment"].values())) == 1 and set(s.column("SELECT tenant FROM documents")) <= set(s.column("SELECT id FROM accounts")),
             "stores show different moments")
    good_files = set(s.column("SELECT file FROM documents WHERE state='ok'"))
    r.expect(good_files == set(os.listdir(s.files)), "rows and files do not match")
    r.expect(os.listdir(s.quarantine) == ["orphan.txt"] or "orphan.txt" in good_files | set(os.listdir(s.files)), "file without a row was deleted")
    r.expect(set(s.search) == good_files, "search index does not match the restored data")
    booked = dict(s.db.execute("SELECT no, cents FROM invoices"))
    r.expect(booked == s.provider, "payment at the provider is unknown after the restore")
    r.expect(None not in s.column("SELECT source FROM invoices"), "added invoice does not say where it came from")
    r.expect(s.next_invoice() not in s.provider, "invoice number is used a second time")
    r.expect(not set(s.deleted) & set(s.column("SELECT id FROM accounts")), "deleted tenant is back")
    r.expect(s.projection == {"acme": 14, "beta": 7}, "events were counted twice")
    r.expect(len(s.sent) == len(set(s.sent)) and "mail-8" in s.sent, "mail was sent a second time")
    r.expect("mail-6" not in s.sent and (s.person == ["mail-6"]), "unknown mail was sent without asking a person")
    r.expect(s.report.get("rpo") == 40 and s.report.get("rto", 0) > 0, "RPO and RTO were not measured")
    s.db.close()
    return r


FLAWS = {
    sim_fleet: {"no canary": "canary failed", "no stop": "went on after a failed wave", "not atomic": "half migrated",
                "central version": "not the real one", "new code only": "code fails", "tenant on old schema": "placed on an old schema",
                "early contract": "old column removed", "old template": "old template", "blind repeat": "changed the data again",
                "no lock timeout": "waits for a lock", "backfill not checked": "before every row was filled",
                "backfill stops early": "names are lost", "backfill overwrites": "overwrote a newer value",
                "first shard counted only": "the last shard has a row to fill"},
    sim_switch: {"ddl drift": "schema change", "extension missing": "extension", "lag ignored": "confirmed writes", "writes go on": "confirmed writes",
                 "large objects forgotten": "large objects", "no statistics": "statistics", "sequence forgotten": "used number",
                 "content differs": "content differs", "analyze too late": "write stop longer", "old login open": "old side still takes writes", "new login open": "new side still takes writes",
                 "old direction kept": "in a circle", "way back without sequences": "free numbers", "no way back": "going back loses", "link mode as way back": "old cluster files"},
    sim_restore: {"own time per store": "different moments", "references not compared": "rows and files", "index from backup": "search index",
                  "provider not compared": "at the provider", "numbers reused": "invoice number", "deletion forgotten": "deleted tenant",
                  "stream counted twice": "counted twice", "mail sent again": "second time", "unknown mail sent": "asking a person",
                  "orphan deleted": "without a row was deleted", "origin not noted": "where it came from", "time not measured": "not measured"}}


def edit(kind, change):
    d = json.loads(json.dumps(EXAMPLES[kind]))
    change(d)
    return d


def put(*path, **values):
    """Change to the good example: go down the path, then set the values."""
    def change(d):
        for step in path:
            d = d[step]
        d.update(values)
    return change


# (check, change to the good example, expected exit code, text that must be in the findings)
FILE_CASES = [(k, lambda d: None, 0, "") for k in EXAMPLES] + [(k, lambda d: d.clear(), 2, "") for k in EXAMPLES] + [
    ("versions", put("shards", 2, version="0041"), 2, "rollout not finished"),
    ("versions", put("shards", 1, version="0041"), 1, "takes new tenants on an old schema"),
    ("versions", put("shards", 2, version="0040"), 1, "does not support the schema"),
    ("versions", put("shards", 2, version="9999"), 1, "not in the list of migrations"),
    ("versions", put("shards", 2, version=None), 2, "version not readable"),
    ("versions", put("shards", 2, state="failed"), 1, "failed and not repaired"),
    ("versions", put("shards", 2, state="running"), 2, "state is not ok or failed"),
    ("versions", put("shards", 2, accepts_new_tenants=None), 2, "accepts_new_tenants missing"),
    ("versions", put("shards", 0, version="0041", accepts_new_tenants=False), 1, "ahead of the canary"),
    ("versions", put(target="0041"), 1, "newer than the target"),
    ("versions", put(canary=[]), 2, "canary shard is not in the list"),
    ("versions", put(expected_shards=["s0", "s1"]), 1, "shards nobody expects"),
    ("versions", put("shards", 1, rows_not_filled=7), 1, "rows not yet filled"),
    ("versions", put("shards", 1, rows_not_filled=None), 2, "rows_not_filled of s1"),
    ("versions", put(contract_next=None), 2, "contract_next"),
    ("versions", put(old_code_running=True), 1, "still in use by running code"),
    ("versions", put(old_code_running=None), 2, "old_code_running"),
    ("versions", put(old_code_running=None, contract_next=False), 0, ""),
    ("versions", put(canary=["s0", "s1", "s2"]), 2, "contains every shard"),
    ("versions", lambda d: d["shards"].pop(), 1, "without a version status"),
    ("versions", lambda d: d.pop("expected_shards"), 2, "expected_shards"),
    ("versions", lambda d: d["shards"].append(d["shards"][0]), 2, "duplicate entry"),
    ("switch", put("sequences", 0, new_last=1), 1, "sequence behind"),
    ("switch", put("sequences", 0, new_last=None), 2, "sequence orders_id_seq"),
    ("switch", put("sequences", 0, old_last=None, new_last=None), 2, "sequence orders_id_seq"),
    ("switch", put(sequences=[]), 2, "not confirmed: sequences"),
    ("switch", put(sequences=[], confirmed_empty=["sequences"]), 0, ""),
    ("switch", put("tables", 0, new_rows=1199), 1, "row count differs"),
    ("switch", put("tables", 0, old_rows=None, new_rows=None), 2, "rows of orders"),
    ("switch", put(tables=[]), 2, "no table listed"),
    ("switch", put("tables", 0, old_rows=-1, new_rows=-1), 2, "rows of orders"),
    ("switch", put("tables", 0, analyzed=None), 2, "analyzed not given"),
    ("switch", put(confirmed_empty=["sequences"]), 2, "but it is not: sequences"),
    ("switch", put(confirmed_empty="sequences"), 2, "confirmed_empty is not a list"),
    ("switch", put(lag_bytes=False), 2, "lag_bytes"),
    ("switch", put("tables", 0, analyzed=False), 1, "no fresh statistics"),
    ("switch", put("extensions", new=[]), 1, "extension missing"),
    ("switch", put("extensions", old=[], new=[]), 2, "no extension listed"),
    ("switch", put("schema_hash", new="ff"), 1, "schema differs"),
    ("switch", put("schema_hash", old=None, new=None), 2, "schema_hash"),
    ("switch", put("schema_hash", old="", new=""), 2, "schema_hash"),
    ("switch", put("large_objects", old=3), 1, "large objects"),
    ("switch", put("large_objects", old=None, new=None), 2, "large_objects"),
    ("switch", put(lag_bytes=8), 1, "not caught up"),
    ("switch", put(writes_stopped=False), 1, "writes were not stopped"),
    ("switch", put(old_subscription_dropped=False), 1, "old subscription still active"),
    ("switch", put("way_back", kind="pg_upgrade --link"), 1, "loses the writes"),
    ("switch", put("way_back", kind="pg_upgrade --clone"), 1, "loses the writes"),
    ("switch", put("way_back", kind="nightly backup"), 1, "loses the writes"),
    ("switch", put("way_back", kind="none yet"), 1, "loses the writes"),
    ("switch", put("way_back", kind="no reverse replication"), 1, "loses the writes"),
    ("switch", put("way_back", kind="reverse replication to the old cluster"), 2, "write exactly"),
    ("switch", put("way_back", kind="reverse replication (origin = none)"), 2, "write exactly"),
    ("switch", put("way_back", kind="TODO"), 2, "not recognized"),
    ("switch", put("way_back", kind=None), 2, "not recognized"),
    ("switch", put("way_back", rehearsed=False), 1, "not rehearsed"),
    ("switch", put("way_back", rehearsed=None), 2, "rehearsed"),
    ("switch", put("way_back", sets_sequences=False), 1, "does not set the sequences"),
    ("switch", lambda d: d.pop("sequences"), 2, "sequences"),
    ("restore", put("stores", 0, restored_to="2026-01-10T12:01:00+00:00"), 1, "common moment"),
    ("restore", put("stores", 0, restored_to="2026-01-10T13:00:00+01:00"), 0, ""),               # same moment, other zone
    ("restore", put("stores", 0, kind="derived", rebuilt=True), 2, "no primary store"),
    ("restore", put("stores", 1, kind=None), 2, "kind is not primary"),
    ("restore", put("stores", 0, restored_to=None), 2, "restored_to not given"),
    ("restore", put("stores", 1, rebuilt=None), 2, "rebuilt not given"),
    ("restore", put("payments_db", 0, cents=-5), 1, "amount or currency differs"),
    ("restore", put("stores", 1, rebuilt=False), 1, "not rebuilt"),
    ("restore", put(files=[]), 1, "row without a file"),
    ("restore", lambda d: d["files"].append("x.pdf"), 1, "file without a row"),
    ("restore", put(files=[], file_refs_in_db=[]), 2, "not confirmed: files"),
    ("restore", put(payments_db=[]), 1, "unknown here"),
    ("restore", put(payments_provider=[]), 1, "unknown at the provider"),
    ("restore", put(payments_db=[], payments_provider=[]), 2, "not confirmed: payments_provider"),
    ("restore", put("payments_db", 0, cents=1), 1, "amount or currency differs"),
    ("restore", lambda d: [d[k][0].update(cents=None) for k in ("payments_db", "payments_provider")], 2, "cents of p1"),
    ("restore", lambda d: [d[k][0].update(currency=None) for k in ("payments_db", "payments_provider")], 2, "currency of p1"),
    ("restore", put(tenants_db=[]), 2, "not confirmed: tenants_db"),
    ("restore", put(deleted_tenants=[]), 2, "not confirmed: deleted_tenants"),
    ("restore", put(deleted_tenants=[], confirmed_empty=["deleted_tenants"]), 0, ""),
    ("restore", lambda d: d["tenants_db"].append("gone"), 1, "deleted tenant is back"),
    ("restore", put(already_sent=[]), 2, "not confirmed: already_sent"),
    ("restore", lambda d: d["queue_open"].append("mail-7"), 1, "sent a second time"),
    ("restore", lambda d: d.update({k: [] for k, v in d.items() if isinstance(v, list)}), 2, "not confirmed: files"),
    ("restore", put(rpo_target_s=60), 1, "RPO target"),
    ("restore", put(rto_target_s=60), 1, "RTO target"),
    ("restore", put(target_time="2026-01-10T12:00:00"), 2, "time without a zone"),
    ("restore", lambda d: d.pop("payments_provider"), 2, "payments_provider")]


def selftest():
    began = time.monotonic()

    def simulate(job):
        sim, flaws = job
        with tempfile.TemporaryDirectory(prefix="dbfleet-") as folder:
            return sim(folder, flaws)
    jobs = [(sim, ()) for sim in FLAWS] + [(sim, (f,)) for sim in FLAWS for f in FLAWS[sim]]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(simulate, jobs))
    wrong = []
    for (sim, flaws), r in zip(jobs, results):
        name = "%s, %s" % (sim.__name__[4:], flaws[0] if flaws else "good")
        fine = any(FLAWS[sim][flaws[0]] in g for g in r.gaps) if flaws else not r.gaps
        print("%s | %-34s | %s" % ("ok    " if fine else "FAILED", name, "; ".join(r.gaps) or "clean"))
        if not fine:
            wrong.append(name)
    for i, (kind, change, expected, text) in enumerate(FILE_CASES):
        try:
            r = CHECKS[kind](edit(kind, change))
            code, found = (1 if r.gaps else 2 if r.open else 0), "; ".join(r.gaps or r.open)
        except (ValueError, KeyError, TypeError) as e:
            code, found = 2, str(e)
        if code != expected or text not in found:
            wrong.append("file case %d (%s): expected %d %r, was %d %r" % (i, kind, expected, text, code, found))
    print("Simulation runs: %d, file cases: %d, wrong: %s, %.1f s" % (len(jobs), len(FILE_CASES), wrong or 0, time.monotonic() - began))
    print("SELFTEST: " + ("FAILED" if wrong else "ok"))
    return 1 if wrong else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["selftest"]:
        sys.exit(selftest())
    if len(a) == 2 and a[0] == "example" and a[1] in EXAMPLES:
        print(json.dumps(EXAMPLES[a[1]], indent=1))
        sys.exit(0)
    if len(a) == 2 and a[0] in CHECKS:
        sys.exit(run_file(*a))
    print(__doc__)
    sys.exit(2)
