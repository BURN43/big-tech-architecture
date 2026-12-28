#!/usr/bin/env python3
"""Encryption: envelope, tenant binding, rotation, revocation, backups.
  sec-kms.py selftest                       (needs the 'cryptography' package, otherwise the result is 'unclear')
  sec-kms.py dump FILE --control=VALUE MARKER [MARKER …]
     (offline: searches a dump/backup for made-up test values, raw, Base64, hex; gzip is unpacked.
      Limit: packed content that is itself stored as hex or Base64 in the dump (pg_dump writes binary columns as \\x...) is not detected.
      VALUE = deliberately unencrypted test value from the same record. If it is not found: unclear)
Load the markers as a test record first, never put real customer data on the command line."""
import base64, gzip, json, os, re, sys
from sec_helpers import HERE, Check, selftest, unclear


NOT_READABLE = {b"PGDMP": "pg_dump -Fc", b"PK\x03\x04": "zip", b"BZh": "bzip2", b"\xfd7zXZ\0": "xz", b"\x28\xb5\x2f\xfd": "zstd", b"\x04\x22\x4d\x18": "lz4",
                b"7z\xbc\xaf": "7z", b"\x78\x01": "zlib", b"\x78\x5e": "zlib", b"\x78\x9c": "zlib", b"\x78\xda": "zlib"}


def contains(raw, marker):
    """Finds markers raw, as UTF-16, hex and Base64 (each of the three alignments)."""
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    m = marker.encode() if isinstance(marker, str) else marker
    if m in raw or m.hex().encode() in raw.lower() or (isinstance(marker, str) and marker.encode("utf-16-le") in raw):
        return True
    for v in range(3):                           # edge characters depend on neighboring bytes: cut them off
        k = base64.b64encode(b"\0" * v + m)
        core = k[(0, 2, 3)[v]:len(k) - (0 if (v + len(m)) % 3 == 0 else 4 - (v + len(m)) % 3)].rstrip(b"=")
        if (v + len(m)) % 3:
            core = core[:-1] if len(core) > 8 else core
        if len(core) >= 8 and (core in raw or core.replace(b"+", b"-").replace(b"/", b"_") in raw):
            return True
    return False


def check(mode):
    sys.path.insert(0, os.path.join(HERE, "fixtures"))
    import sec_kms_model as M
    p, new = Check(), (M.Good if mode == "good" else M.Bad)

    def fails(f):
        try:
            f()
        except M.KmsError:
            return True
        return False
    t, value = new(), "MARKER-iban-0001"
    t.write("a", "1", "iban", value); t.write("a", "2", "iban", value); t.write("b", "1", "iban", "MARKER-b")
    p.expect(t.read("a", "1", "iban") == value, "control check: reading does not work")
    b = t.backup()
    p.expect(not contains(b, value), "plain text in the backup")
    secret = list(t.kms.kek.values()) + ([t.cache] if hasattr(t, "cache") else [])
    p.expect(not any(contains(b, k) for k in secret), "key is stored in the backup next to the data")
    z1, z2 = t.rows[("a", "1", "iban")], t.rows[("a", "2", "iban")]
    p.expect(z1["c"] != z2["c"], "same value yields the same ciphertext")
    p.expect(z1["dek"]["w"] and z1["dek"]["w"] != z2["dek"]["w"], "no separate data key per write")

    def dek(tab, *k):                            # unwrapped data key, None if there is none
        try:
            return tab.kms.unwrap(tab.rows[k]["dek"], tab.context(*k))
        except Exception:
            return None
    deks = [dek(t, *k) for k in list(t.rows)]
    p.expect(all(deks) and len(set(deks)) == len(deks), "same data key for several values or tenants")
    p.expect(value not in json.dumps(t.kms.log), "sensitive value in the KMS log (context)")
    t.rows[("b", "1", "iban")] = dict(z1)
    p.expect(fails(lambda: t.read("b", "1", "iban")), "ciphertext of tenant A readable for tenant B")
    t.rows[("a", "1", "note")] = dict(z1)
    p.expect(fails(lambda: t.read("a", "1", "note")), "ciphertext can be moved to another field")
    r = bytearray(base64.b64decode(z2["c"])); r[0] ^= 1
    t.rows[("a", "2", "iban")] = dict(z2, c=base64.b64encode(bytes(r)).decode())
    p.expect(fails(lambda: t.read("a", "2", "iban")), "modified ciphertext is read")

    t = new(); t.write("a", "1", "iban", value); old_backup = t.backup(); before = dict(t.rows[("a", "1", "iban")])
    dek_old = dek(t, "a", "1", "iban"); t.kms.rotate()
    p.expect(t.kms.kek[1] != t.kms.kek[2], "rotation does not create a new key")
    t.write("a", "3", "iban", "MARKER-new")
    p.expect(t.read("a", "1", "iban") == value, "control check: old data not readable after KEK rotation")
    p.expect(t.rows[("a", "3", "iban")]["dek"]["v"] == 2, "new data uses the old key version after rotation")
    t.rewrap(); z = t.rows[("a", "1", "iban")]
    p.expect(z["dek"]["v"] == 2 and z["c"] == before["c"], "rewrapping does not switch to the new version")
    t.reencrypt()
    p.expect(t.rows[("a", "1", "iban")]["c"] != before["c"], "re-encryption leaves the old ciphertext in place")
    p.expect(dek(t, "a", "1", "iban") not in (None, dek_old), "re-encryption keeps the old data key")
    t.kms.disabled.add(1)
    p.expect(t.read("a", "1", "iban") == value, "control check: current data still depends on the old version")
    r2 = new(); r2.kms = t.kms; r2.restore(old_backup)
    p.expect(fails(lambda: r2.read("a", "1", "iban")), "backup readable despite disabled key version")
    t.kms.disabled.discard(1)
    p.expect(r2.read("a", "1", "iban") == value, "control check: old backup cannot be restored with the old version")
    t.kms.disabled.update((1, 2))
    p.expect(fails(lambda: t.read("a", "1", "iban")), "revocation has no effect (key in the cache)")
    t.kms.offline = True
    p.expect(fails(lambda: t.write("a", "9", "iban", value)) and not contains(t.backup() if mode == "good" else
             json.dumps(list(t.rows.values())).encode(), value), "KMS outage: plain text stored")
    return p


def dump(path, marker, control=None):
    with open(path, "rb") as f:
        raw = f.read()
    if not raw:
        unclear("file is empty")
    if any(len(m) < 12 for m in marker):
        unclear("markers need at least 12 characters")
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError):
            unclear("gzip is damaged")
    b = ["marker no. %d readable" % (i + 1) for i, m in enumerate(marker) if contains(raw, m)]
    if re.search(rb"-----BEGIN (RSA |EC )?PRIVATE KEY-----", raw):
        b.append("private key in the file")
    print("\n".join("  - " + x for x in b))
    if b:
        print("RESULT: gap"); return 1
    for head, name in NOT_READABLE.items():
        if raw.startswith(head):
            unclear("format %s cannot be searched, unpack it first" % name)
    if not control:
        unclear("without --control=VALUE there is no proof that the test record is in the file at all")
    if len(control) < 12 or not contains(raw, control):
        unclear("control value not found or shorter than 12 characters: file is encrypted, compressed or lacks the test record")
    try:
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:                             # readable header, but a packed part after it
        unclear("file contains binary parts that may be packed: export as plain SQL and check again")
    print("RESULT: ok"); return 0


def dump_selftest():
    import bz2, contextlib, io, lzma, tempfile, zlib
    k, m = "CONTROL-open-0001", "MARKER-iban-0001"
    plain, empty = ("INSERT INTO customer VALUES ('%s','%s');" % (k, m)).encode(), ("INSERT INTO customer VALUES ('%s','x');" % k).encode()
    cases = [(plain, k, 1), (empty, k, 0), (gzip.compress(empty), k, 0), (gzip.compress(plain), k, 1), (empty, None, 2), (b"INSERT INTO x", k, 2),
             (bz2.compress(plain), k, 2), (lzma.compress(plain), k, 2), (zlib.compress(plain), k, 2), (gzip.compress(bz2.compress(plain)), k, 2),
             (b"PGDMP\x01" + k.encode() + zlib.compress(plain), k, 2), (gzip.compress(plain)[:-9], k, 2), (b"", k, 2),
             (empty + zlib.compress(plain), k, 2), (empty + b"\0\1", k, 2), (("-- Café\n" + empty.decode()).encode("utf-16"), k, 0)]
    wrong = []
    with tempfile.TemporaryDirectory() as o:
        for i, (content, control, expected) in enumerate(cases):
            path = os.path.join(o, str(i))
            with open(path, "wb") as f:
                f.write(content)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    actual = dump(path, [m], control)
            except SystemExit as e:
                actual = e.code
            if actual != expected:
                wrong.append((i, expected, actual))
    print("Dump cases: %d, wrongly evaluated: %s" % (len(cases), wrong or 0))
    return not wrong


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["selftest"]:
        try:
            import cryptography
        except ImportError:
            unclear("package 'cryptography' is missing, test skipped")
        m = "MARKER-iban-0001"
        forms = [m.encode(), m.encode().hex().encode(), gzip.compress(m.encode()), m.encode("utf-16-le")] + \
                [base64.b64encode(b"x" * i + m.encode() + b"y" * j) for i in range(4) for j in range(4)]
        ok = all(contains(b"pre" + f if f[:2] != b"\x1f\x8b" else f, m) for f in forms) and not contains(b"nothing " * 50, m)
        print("Dump search: " + ("ok (%d spellings)" % len(forms) if ok else "FAILED"))
        ok = dump_selftest() and ok
        e = selftest(check, ["same data key", "keeps the old", "plain text in the backup", "key is stored", "same value", "separate data key", "KMS log", "tenant B", "another field",
                             "old key version", "rewrapping", "re-encryption", "despite disabled", "cache", "KMS outage"])
        sys.exit(e if ok else 1)
    control = [x[10:] for x in a if x.startswith("--control=")]
    a = [x for x in a if not x.startswith("--control=")]
    if len(a) >= 3 and a[0] == "dump":
        sys.exit(dump(a[1], a[2:], control[0] if control else None))
    sys.exit(__doc__)
