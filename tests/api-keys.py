#!/usr/bin/env python3
"""API keys for customers of a SaaS: creation, storage, rights, rotation, revocation, limits, leaks, people who leave.

  python3 tests/api-keys.py audit keys.json [--unused-days 90] [--checksum none]
        YOUR key table, exported to the form below, plus throwaway keys from YOUR generator. No network, prints no key.
  python3 tests/api-keys.py http://127.0.0.1:PORT [--max-revoke-seconds 2] [--checksum none]
        app with the routes of the contract at the top of fixtures/apikeys_server.py
  python3 tests/api-keys.py selftest

keys.json (times are epoch seconds or null, unknown fields are ignored):
{"now": 1800000000, "active_users": ["u1"], "active_tenants": ["t1"],
 "keys": [{"id": "k1", "tenant": "t1", "owner": "user", "created_by": "u1", "scopes": ["invoices:read"], "stored": "<column that holds the hash>",
           "created_at": 1, "last_used_at": null, "expires_at": null, "revoked_at": null, "replaced_at": null}],
 "sample_keys": ["at least 20 fresh keys of ONE type, created for this check and revoked afterwards"]}
owner: user or service. replaced_at: time of rotation, null if never rotated. --unused-days: own default, adapt it.
--checksum none: your keys carry no CRC32 in the form of the fixture (6 base62 characters at the end).
The randomness check is an upper limit: it finds short keys and counters, not a weak generator behind a hash.
Exit 0 = ok, 1 = gap, 2 = unclear."""
import concurrent.futures, hashlib, hmac, http.client, json, math, os, re, string, sys, time, zlib
from urllib.parse import urlsplit
from sec_helpers import Check, Fixture, local_only, unclear

B62, MIN_BITS = string.digits + string.ascii_letters, 112          # below 112 bits NIST SP 800-63B-4 asks for a password hash (look-up secrets)
HASH_FORM = re.compile(r"[0-9a-f]{64}|[0-9a-f]{128}|[A-Za-z0-9+/_-]{43}=?|\$(2[aby]|argon2|scrypt|pbkdf2)[^ ]+|(hmac-)?sha(256|512)[:$].+", re.I)
FLAWS_BAD_AUDIT = ["owner is gone", "tenant is gone", "no scopes", "wildcard", "not stored as a hash", "unused", "without an end", "longer than 7 days",
                   "same stored value", "random part", "duplicate sample", "no common prefix", "checksum"]


def checksum_ok(key):
    n, tail = zlib.crc32(key[:-6].encode()), ""
    for _ in range(6):
        n, r = divmod(n, 62); tail = B62[r] + tail
    return key[-6:] == tail


def prefix(keys):
    p = os.path.commonprefix(keys)
    return p[:max(p.rfind(c) for c in "_-.") + 1]                  # only up to the last separator


def random_bits(keys, crc):
    """Upper limit: positions that differ between the samples, times the bits of their alphabet."""
    n = min(map(len, keys)) - (6 if crc else 0)
    columns = [{k[i] for k in keys} for i in range(len(prefix(keys)), n)]
    columns = [c for c in columns if len(c) > 1]; chars = set().union(*columns)
    size = 10 if chars <= set(string.digits) else 16 if chars <= set(string.hexdigits) else 32 if len({c.lower() for c in chars}) == len(chars) and len(chars) <= 32 else 64 if chars - set(B62) else 62
    return len(columns) * math.log2(size)


def check_format(p, keys, crc, tag=lambda t: ""):
    p.expect(len(set(keys)) == len(keys), tag("short-key") + "duplicate sample keys")
    p.expect(random_bits(keys, crc) >= MIN_BITS, tag("weak") + "random part has at most %d bits, wanted %d" % (random_bits(keys, crc), MIN_BITS))
    p.expect(len(prefix(keys)) >= 3, tag("no-prefix") + "no common prefix that a secret scanner could recognise")
    if crc:
        p.expect(all(checksum_ok(k) for k in keys), tag("no-checksum") + "checksum at the end is missing or wrong")


def audit(d, unused_days=90, crc=True):
    """Returns (Check, open points). Reads the export only."""
    p, unknown, now, seen = Check(), [], d["now"], {}
    if not d["keys"]:
        raise ValueError("no keys in the export")
    for k in d["keys"]:
        i, stored = k["id"], k.get("stored")
        if not stored: unknown.append("%s: column with the stored value is missing" % i)
        else:
            p.expect(HASH_FORM.fullmatch(stored), "%s: not stored as a hash" % i)
            p.expect(stored not in seen, "%s: same stored value as %s" % (i, seen.get(stored))); seen[stored] = i
        if k["revoked_at"] or (k["expires_at"] and k["expires_at"] <= now): continue
        p.expect(k["tenant"] in d["active_tenants"], "%s: active, but its tenant is gone" % i)
        if k["owner"] == "user": p.expect(k["created_by"] in d["active_users"], "%s: personal key active, but its owner is gone" % i)
        elif k["created_by"] not in d["active_users"]: unknown.append("%s: service key, its creator left and may know it: rotated since?" % i)
        p.expect(bool(k["scopes"]), "%s: no scopes, does your code read that as 'everything'?" % i)
        p.expect(not any("*" in s or s.lower() in ("all", "admin", "full") for s in k["scopes"] or []), "%s: wildcard scope" % i)
        p.expect((k["last_used_at"] or k["created_at"]) >= now - unused_days * 86400, "%s: unused for more than %d days" % (i, unused_days))
        if k["replaced_at"]:
            p.expect(k["expires_at"], "%s: replaced, but still valid without an end" % i)
            p.expect(not k["expires_at"] or k["expires_at"] - k["replaced_at"] <= 7 * 86400, "%s: overlap after rotation longer than 7 days" % i)
    sample = d.get("sample_keys") or []
    if len(sample) < 20: unknown.append("fewer than 20 sample keys: format and randomness not checked")
    else: check_format(p, sample, crc)
    return p, unknown


class Open(Check):
    """Check that also remembers what the app does not offer: that makes 'unclear', never 'ok'."""
    def __init__(self): super().__init__(); self.open = []


def check_app(url, max_revoke=2.0, crc=True):
    p = Open(); u = urlsplit(url)
    line = http.client.HTTPConnection(u.hostname, u.port, timeout=8)      # one reused connection: a new one per call would use up the local ports

    def call(method, path, data=None, session=None, key=None, raw=None, **headers):
        h = {n.replace("_", "-"): w for n, w in headers.items()}
        if session: h["X-Session"] = session
        if key: h["Authorization"] = "Bearer " + key
        body = raw if raw is not None else None if data is None else json.dumps(data)
        reused = line.sock is not None
        try:
            line.request(method, path, body, h); r = line.getresponse()
        except ConnectionError:
            line.close()
            if not reused: raise
            line.request(method, path, body, h); r = line.getresponse()   # the server had closed the idle connection
        t = r.read()
        try: d = json.loads(t) if t else {}
        except ValueError: d = {}
        return r.status, d if isinstance(d, dict) else {}, r.headers

    def need(ok, text):                          # basics: without them no statement is possible
        if not ok: raise ValueError(text)
    def user(tenant, role):
        st, d, _ = call("POST", "/test/user", {"tenant": tenant, "role": role}); need(st == 201, "/test/user returns %s" % st); return d
    def ask(session, scopes=("invoices:read",), mode="live", owner="user", **more):
        return call("POST", "/keys", {"name": "test key", "scopes": list(scopes), "mode": mode, "owner": owner, **more}, session)
    def make(session, *a, **k):
        st, d, _ = ask(session, *a, **k); need(st == 201 and d.get("key") and d.get("id"), "creating a key returns %s instead of 201" % st)
        return d["id"], d["key"]
    read = lambda key, **h: call("GET", "/v1/invoices", None, None, key, **h)
    write = lambda key, name="x": call("POST", "/v1/invoices", {"name": name}, None, key)[0]
    items = lambda key, **h: read(key, **h)[1].get("items") or []
    works = lambda key: read(key)[0] == 200
    def soon(test):                              # wait until a change arrives everywhere, at most max_revoke
        end = time.time() + max_revoke
        while True:
            if test(): return True
            if time.time() > end: return False
            time.sleep(0.05)
    dead = lambda key: soon(lambda: read(key)[0] == 401)
    def rotate(session, i, overlap=60, key=None):
        st, d, _ = call("POST", "/keys/%s/rotate" % i, {"overlap_seconds": overlap}, session, key)
        return (d.get("id"), d["key"]) if st == 201 and d.get("key") else None
    listed = lambda s, i: next((k for k in call("GET", "/keys", None, s)[1].get("keys", []) if k.get("id") == i), {})

    st, a, _ = call("POST", "/test/tenant", {}); need(st == 201, "/test/tenant returns %s" % st)
    b = call("POST", "/test/tenant", {})[1]; A, B = a["session"], b["session"]
    both = ("invoices:read", "invoices:write")
    i_a, k_a = make(A, both); i_b, k_b = make(B, both)
    need(write(k_a, "of-a") == 201 and write(k_b, "of-b") == 201 and "of-a" in items(k_a) and "of-b" in items(k_b), "a fresh key cannot write and read")

    # start the clocks early, look at them at the end
    t0 = time.time(); i_e, k_e = make(A, expires_in=2.5); need(works(k_e), "key with an expiry does not work before it")
    i_o, k_o = make(A); need(works(k_o), "key before rotation does not work")
    new = rotate(A, i_o, 2.5); need(new, "rotation does not return 201 with a key")
    k_n, t1 = new[1], time.time()
    need(works(k_n) and k_n != k_o, "new key after rotation does not work")
    if t1 - t0 < 1.5: p.expect(works(k_o), "[rotate-no-overlap] old key is dead right after rotation although an overlap was asked for")
    else: p.open.append("server too slow to look at the overlap")
    p.expect(write(k_n) == 403, "[rotate-widens] key after rotation has more rights than the old one")

    # format and storage
    sample = [make(A)[1] for _ in range(20)]; tests = [make(A, mode="test")[1] for _ in range(2)]
    if len(set(sample)) == len(sample): check_format(p, sample, crc, lambda t: "[%s] " % t)
    else: p.expect(False, "[weak] same key issued twice")
    p.expect(prefix(sample) != prefix(tests), "[no-prefix] live and test keys look the same")
    secret = k_a[len(prefix(sample)):] or k_a
    def exposed(d):                              # 12 characters in a row are far more than a list needs to tell keys apart
        t = json.dumps(d); return any(secret[n:n + 12] in t for n in range(max(1, len(secret) - 11)))
    st, d, _ = call("GET", "/test/storage")
    if st == 200: p.expect(not exposed(d), "[plaintext-storage] stored data contains the key itself")
    else: p.open.append("/test/storage missing: look into the key table yourself")
    views = [call("GET", "/keys", None, A)[1], call("GET", "/keys/" + i_a, None, A)[1]]
    p.expect(secret not in json.dumps(views), "[shown-again] list or detail view returns the whole key")
    p.expect(secret in json.dumps(views) or not exposed(views), "[shown-in-part] list or detail view returns a large part of the key")
    p.expect(all(call("GET", "/v1/invoices", None, None, k)[0] == 401 for k in (None, "kbfix_live_wrong", k_a[:-1])), "[wrong-key-200] missing or wrong key is not answered with 401")
    p.expect(call("GET", "/v1/invoices?api_key=" + k_a)[0] != 200, "[key-in-url] key accepted in the address, where it lands in logs")

    # who may create, and how much
    T = a["tenant"]; mem, vie, edi = user(T, "member"), user(T, "viewer"), user(T, "editor"); M = mem["session"]
    p.expect(ask(vie["session"])[0] in (401, 403), "[viewer-creates] role without the right creates a key")
    i_m, k_m = make(M); need(works(k_m), "key of a member does not work")
    def can_write(st, d): return st == 201 and bool(d.get("key")) and write(d["key"]) == 201
    def promised(i): return "invoices:write" in (listed(A, i).get("scopes") or [])      # stored too wide = dangerous after the next promotion
    st, d, _ = ask(M, both)
    p.expect(st != 201 or not (can_write(st, d) or promised(d.get("id"))), "[escalation-create] member creates a key that may do more than the member")
    call("PATCH", "/keys/" + i_m, {"scopes": list(both)}, M)
    p.expect(not promised(i_m), "[escalation-update] member widens an own key beyond the own rights")
    i_s, k_s = make(A, both, owner="service")
    p.expect(not rotate(M, i_s), "[escalation-rotate] member rotates a stronger key and receives the new one")
    p.expect(not rotate(A, i_m), "[rotate-others-key] owner rotates the personal key of someone else and receives it")
    none = ([], ["invoices"], ["unknown:scope"]); i_p, _ = make(A)
    p.expect(not any(ask(A, s)[0] == 201 for s in none), "[empty-scopes] key without a valid scope can be created")
    p.expect(not any(call("PATCH", "/keys/" + i_p, {"scopes": s}, A)[0] < 400 for s in none) and listed(A, i_p).get("scopes") == ["invoices:read"],
             "[empty-scopes-update] a change to no scope or an unknown one is accepted")
    p.expect(call("POST", "/keys", {"name": "x", "scopes": ["invoices:read"], "mode": "live", "owner": "user"}, None, k_a)[0] != 201, "[key-mints-key] a key creates further keys")

    i_c, k_c = make(A, both); changed = call("PATCH", "/keys/" + i_c, {"scopes": ["invoices:read"]}, None, k_c)[0]
    p.expect(changed >= 400 and not rotate(None, i_c, key=k_c), "[key-changes-keys] a key changes or rotates itself")

    # rights at use
    i_r, k_r = make(A)
    p.expect(write(k_r) == 403, "[scopes-ignored] read-only key can write")
    p.expect("of-b" not in items(k_a, X_Tenant=b["tenant"], X_Tenant_Id=b["tenant"]) + (call("GET", "/v1/invoices?tenant=" + b["tenant"], None, None, k_a)[1].get("items") or []),
             "[tenant-from-request] key of A reads data of B by naming B in the request")
    seen = call("GET", "/keys/" + i_a, None, B)[0]; got = rotate(B, i_a); call("DELETE", "/keys/" + i_r, None, B)
    p.expect(seen == 404 and not got and works(k_r), "[foreign-manage] tenant B reads, rotates or revokes a key of A")
    p.expect(call("PATCH", "/keys/" + i_p, {"scopes": list(both)}, B)[0] == 404 and not promised(i_p), "[foreign-update] tenant B changes a key of A")
    p.expect(not listed(B, i_a) and listed(B, i_b), "[foreign-list] tenant B sees keys of A in the list, or not its own")
    p.expect("of-a" not in items(tests[0]), "[test-reads-live] test key reads live data")
    i_f, far = make(A, allowed_ips=["192.0.2.0/24"]); _, near = make(A, allowed_ips=["127.0.0.0/8", "::1/128"]); need(works(near), "key with an allowed address does not work")
    p.expect(not works(far), "[ip-ignored] key works from an address outside its list")
    p.expect(works(far) or read(far, X_Forwarded_For="192.0.2.7")[0] != 200, "[ip-from-header] address list can be bypassed with X-Forwarded-For")

    # what a rotation must keep, and how long the old key may live
    new = rotate(A, i_f); need(new, "key with an address list cannot be rotated")
    p.expect(works(far) or read(new[1])[0] == 403, "[rotate-drops-ip] rotation loses the address list")
    i_t, _ = make(A, expires_in=3600); end = listed(A, i_t).get("expires_at"); new = rotate(A, i_t); need(end and new, "key with an end date shows none or cannot be rotated")
    p.expect((listed(A, new[0]).get("expires_at") or math.inf) <= end + 1, "[rotate-drops-expiry] rotation loses or extends the end date")
    i_w, _ = make(A)
    p.expect(not rotate(A, i_w, 8 * 86400) or (listed(A, i_w).get("expires_at") or math.inf) <= time.time() + 7 * 86400 + 60, "[rotate-long-overlap] old key may live on for more than 7 days after rotation")

    # last use and rate limit
    L = call("POST", "/test/tenant", {})[1]["session"]              # own tenant, so other calls do not count
    i_l, k_l = make(L, rate_per_minute=5); before = listed(L, i_l); codes = [read(k_l) for _ in range(7)]; used = listed(L, i_l).get("last_used_at")
    p.expect(before.get("last_used_at") is None and isinstance(used, (int, float)) and abs(time.time() - used) < 120, "[no-last-used] list does not show when the key was last used")
    p.expect(codes[0][0] == 200 and codes[-1][0] == 429 and codes[-1][2].get("Retry-After"), "[no-rate-limit] 7 calls with a limit of 5 without 429 and Retry-After")
    p.expect(read(make(L, rate_per_minute=5)[1])[0] == 200, "[rate-shared] one busy key blocks another key of the same tenant")

    # leak report
    def report(key, sign):
        raw = json.dumps([{"token": key, "type": "fixture_key", "url": "", "source": "content"}]).encode()
        return call("POST", "/secret-scanning/alerts", raw=raw, X_Test_Signature=hmac.new(b"local-test-only", raw, hashlib.sha256).hexdigest() if sign else "00")[0]
    _, k_x = make(A); works(k_x); st = report(k_x, False)
    if st == 404: p.open.append("/secret-scanning/alerts missing: how do you revoke a reported key?")
    else:
        p.expect(st in (400, 401, 403) and works(k_x), "[leak-unsigned] leak report without a valid signature is accepted")
        _, k_y = make(A); works(k_y); report(k_y, True)
        p.expect(dead(k_y), "[leak-ignored] reported key still works")

    # people and tenants
    i_d, k_d = make(edi["session"], both); need(write(k_d) == 201, "key of an editor cannot write")
    call("PATCH", "/users/" + edi["id"], {"role": "member"}, A)
    p.expect(soon(lambda: write(k_d) == 403), "[demotion-ignored] key keeps rights that its owner has lost")
    exo = user(T, "owner"); i_q, _ = make(exo["session"], both, owner="service"); call("PATCH", "/users/" + exo["id"], {"role": "member"}, A)
    new = rotate(edi["session"], i_d)
    p.expect(soon(lambda: not rotate(exo["session"], i_q)) and not (new and promised(new[0])), "[rotate-after-demotion] person rotates a key that the lost role allowed, and receives the new one")
    works(k_m); call("DELETE", "/users/" + mem["id"], None, A)
    p.expect(dead(k_m), "[user-leaves] personal key works after its owner was removed")
    boss = user(T, "owner"); i_v, k_v = make(boss["session"], owner="service"); works(k_v); call("DELETE", "/users/" + boss["id"], None, A)
    p.expect(works(k_v) and listed(A, i_v).get("needs_rotation") is True, "[service-unflagged] service key of a person who left stops, or is not marked for rotation")

    # revocation, audit
    works(k_s); call("DELETE", "/keys/" + i_s, None, A)
    p.expect(dead(k_s), "[revoke-cached] revoked key still works after %.1f s" % max_revoke)
    new = rotate(A, i_s)
    p.expect(not (new and works(new[1])), "[rotate-revives] rotating a revoked key returns a working one")
    st, d, _ = call("GET", "/audit", None, A); log = d.get("entries", [])
    p.expect(all(any(e.get("action") == w and e.get("key_id") == i and e.get("actor") for e in log) for w, i in (("key.created", i_a), ("key.rotated", i_o), ("key.revoked", i_s))),
             "[no-audit] creation, rotation or revocation is not in the audit log")
    p.expect(not exposed(d), "[audit-leaks-key] audit log contains the key or a large part of it")

    # clocks
    time.sleep(max(0, t0 + 2.7 - time.time(), t1 + 2.7 - time.time()))
    p.expect(read(k_e)[0] == 401, "[expiry-ignored] key works after its expiry")
    p.expect(read(k_o)[0] == 401 and works(k_n), "[rotate-never-ends] old key works after the overlap, or the new one does not")
    works(k_b); call("DELETE", "/tenant", None, B)
    p.expect(dead(k_b), "[tenant-deleted] key works after its tenant was deleted")
    return p


def audit_selftest():
    import secrets
    def key(n=30):
        head = "kbfix_live_" + "".join(secrets.choice(B62) for _ in range(n)); c, t = zlib.crc32(head.encode()), ""
        for _ in range(6): c, r = divmod(c, 62); t = B62[r] + t
        return head + t
    now, day = 1800000000, 86400
    row = lambda i, **k: {"id": i, "tenant": "t1", "owner": "user", "created_by": "u1", "scopes": ["invoices:read"], "stored": hashlib.sha256(i.encode()).hexdigest(),
                          "created_at": now - 5 * day, "last_used_at": now - day, "expires_at": None, "revoked_at": None, "replaced_at": None, **k}
    base = {"now": now, "active_users": ["u1"], "active_tenants": ["t1"]}
    good = {**base, "keys": [row("k1"), row("k2", created_by="u9", revoked_at=now - 1), row("k3", replaced_at=now - day, expires_at=now + day)], "sample_keys": [key() for _ in range(20)]}
    bad = {**base, "keys": [row("k1", created_by="u9"), row("k2", tenant="t9"), row("k3", scopes=[]), row("k4", scopes=["*"]), row("k5", stored="kbfix_live_plain"), row("k6", stored="kbfix_live_plain"),
                            row("k7", created_at=now - 200 * day, last_used_at=None), row("k8", replaced_at=now - day), row("k9", replaced_at=now - day, expires_at=now + 30 * day)],
           "sample_keys": ["%06d" % (n // 2) for n in range(20)]}
    (g, gu), (b, _) = audit(good), audit(bad)
    unsure = audit({**good, "keys": [row("k1", owner="service", created_by="u9", stored=None)], "sample_keys": []})
    missing = [t for t in FLAWS_BAD_AUDIT if not any(t in f for f in b.findings)]
    ok = not g.findings and not gu and not missing and not unsure[0].findings and len(unsure[1]) == 3
    print("audit: good %d, bad %d of %d findings, unclear case %d open points%s" % (len(g.findings), len(FLAWS_BAD_AUDIT) - len(missing), len(FLAWS_BAD_AUDIT), len(unsure[1]), "" if ok else " FAILED " + str(missing + g.findings + gu)))
    return ok


def selftest():
    """good must be clean, every single flaw must be found on its own under its own name, bad must show many at once."""
    start = time.time(); source = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "apikeys_server.py"), encoding="utf-8").read()
    flaws = re.search(r'FLAWS = """(.*?)"""', source, re.S).group(1).split()
    def run(mode):
        with Fixture("apikeys_server.py", mode) as f: return check_app("http://127.0.0.1:%d" % f.port, 0.5)
    with concurrent.futures.ThreadPoolExecutor(20) as pool:
        jobs = {m: pool.submit(run, m) for m in ["good", "bad"] + flaws}
    done = {m: j.result() for m, j in jobs.items()}; ok = audit_selftest()
    for m in ("good", "bad"): print("%s: %d checks, %d findings" % (m, done[m].count, len(done[m].findings)))
    tags = lambda m: {re.match(r"\[(.*?)\]", f).group(1) for f in done[m].findings}
    name = lambda m: {"short-key": "weak", "counter-key": "weak"}.get(m, m)
    knock_on = ("scopes-ignored", "expiry-ignored", "wrong-key-200")     # these necessarily break other checks too
    wrong = {m: sorted(tags(m)) for m in flaws if name(m) not in tags(m) or (len(tags(m)) > 1 and m not in knock_on)}
    print("single flaws: %d of %d found under their own name, %d of them with knock-on findings" % (len(flaws) - len(wrong), len(flaws), len(knock_on)))
    for m, t in wrong.items(): print("  - %s gives %s" % (m, t or "nothing"))
    if done["good"].findings or done["good"].open: print("  - good: ", done["good"].findings, done["good"].open)
    ok = ok and not wrong and not done["good"].findings and not done["good"].open and len(done["bad"].findings) > 25
    print("time: %.1f s\nSELFTEST: %s" % (time.time() - start, "ok" if ok else "FAILED"))
    return 0 if ok else 1


def main(args):
    def option(name, default):
        if name not in args: return default
        i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
    try:
        crc = option("--checksum", "crc32") != "none"; days = int(option("--unused-days", 90)); wait = float(option("--max-revoke-seconds", 2))
    except (IndexError, ValueError):
        args = []
    if args == ["selftest"]: return selftest()
    if len(args) == 2 and args[0] == "audit":
        try:
            with open(args[1], encoding="utf-8") as f: p, unknown = audit(json.load(f), days, crc)
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
            unclear("file missing or not in the described form: %s %s" % (type(e).__name__, e))
    elif len(args) == 1 and args[0].startswith("http"):
        base = local_only(args[0])
        try:
            p = check_app(base, wait, crc); unknown = p.open
        except (OSError, http.client.HTTPException) as e:
            unclear("server not reachable or does not respond as expected: %s" % (e or type(e).__name__))
        except (ValueError, LookupError, TypeError, AttributeError) as e:
            unclear("app does not follow the contract: %s %s" % (type(e).__name__, e))
    else:
        print(__doc__); return 2
    for x in unknown: print("UNCLEAR: " + x)
    if unknown and not p.findings:
        print("Checks: %d, findings: 0" % p.count); unclear("%d open point(s)" % len(unknown))
    p.report(); return 1 if p.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
