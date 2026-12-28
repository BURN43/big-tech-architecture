#!/usr/bin/env python3
"""Edge protection: origin bypass, forged visitor IP, bot token check, orphaned DNS records.
  sec-edge.py selftest
  sec-edge.py https://127.0.0.1:PORT CERT_FOLDER    (folder: own, foreign, neighbor, each .pem/.key; neighbor = another person, same CA; paths like the fixture)
  sec-edge.py dns RECORDS.json INVENTORY.txt        (offline: list with name,type,content,proxied; targets that still exist)
"""
import http.client, ipaddress, json, os, re, shutil, socket, ssl, subprocess, sys, tempfile
from urllib.parse import urlsplit, urlencode
from sec_helpers import Check, Fixture, against_server, local_only, selftest, unclear

ADMIN_IP = "203.0.113.10"


def call(url, folder, cert, method="GET", path="/", headers=None, data=None):
    """Status, or 0 if the connection was refused."""
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE   # local test only: it checks the origin, not the server name
    if cert:
        c.load_cert_chain("%s/%s.pem" % (folder, cert), "%s/%s.key" % (folder, cert))
    u = urlsplit(url)
    v = http.client.HTTPSConnection(u.hostname, u.port, timeout=8, context=c)
    k = dict(headers or {})
    if data is not None:
        data = urlencode(data)
        k["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        v.request(method, path, data, k)
        r = v.getresponse(); r.read()
        return r.status
    except (ssl.SSLError, ConnectionError, http.client.HTTPException):
        return 0
    finally:
        v.close()


def check(url, o):
    p = Check()
    first = call(url, o, "own")
    if not first:
        raise OSError("no connection with your own certificate")
    p.expect(first == 200, "control check: access through your own edge does not work")
    p.expect(call(url, o, None) in (0, 400, 403), "origin directly reachable (without client certificate)")
    p.expect(call(url, o, "foreign") in (0, 400, 403), "origin accepts a foreign client certificate")
    p.expect(call(url, o, "neighbor") in (0, 400, 403), "origin accepts another certificate from the same issuer")
    p.expect(call(url, o, None, path="/admin", headers={"CF-Connecting-IP": ADMIN_IP}) != 200,
             "forged CF-Connecting-IP opens /admin")
    p.expect(call(url, o, "own", path="/admin", headers={"CF-Connecting-IP": ADMIN_IP}) == 200,
             "control check: admin IP does not get in through the edge")
    p.expect(call(url, o, "own", path="/admin", headers={"CF-Connecting-IP": "198.51.100.7", "X-Forwarded-For": ADMIN_IP + ", 198.51.100.7"}) == 403,
             "forged X-Forwarded-For opens /admin")
    def login(t):
        return call(url, o, "own", "POST", "/login", data={} if t is None else {"cf-turnstile-response": t})
    p.expect(login("ok-1") == 200, "control check: valid bot token is rejected")
    p.expect(login("ok-1") == 403, "bot token can be used twice")
    for t, name in ((None, "missing bot token"), ("invented", "invented bot token"), ("old-1", "expired bot token"),
                    ("ok-otherhost", "bot token issued for another hostname"),
                    ("ok-otheraction", "bot token issued for another action"), ("outage", "bot token not verified because the verification service is down")):
        p.expect(login(t) == 403, name + ": accepted")
    return p


def dns(records, inventory):
    """Shows CNAME/MX/NS pointing to targets that are no longer known, and records that reveal an IP also used as proxied."""
    n = lambda s: s.rstrip(".").lower()
    known = {n(z) for z in inventory if z.strip() and not z.startswith("#")}
    behind = {e["content"] for e in records if e["type"] in ("A", "AAAA") and e.get("proxied")}
    b = []
    for e in records:
        if e["type"] in ("CNAME", "MX", "NS") and n(e["content"]) not in known:
            b.append("%s %s points to %s: not in the inventory (orphaned?)" % (e["type"], e["name"], e["content"]))
        if e["type"] in ("A", "AAAA") and not e.get("proxied") and e["content"] in behind:
            b.append("%s %s (DNS-only) reveals the origin IP" % (e["type"], e["name"]))
        if e["type"] in ("TXT", "SPF"):
            for net in re.findall(r"\bip[46]:([0-9a-fA-F:./]+)", e["content"]):
                try:
                    n4 = ipaddress.ip_network(net, strict=False)
                except ValueError:
                    continue
                if any(ipaddress.ip_address(i) in n4 for i in behind):
                    b.append("SPF at %s reveals the origin IP" % e["name"])
    return b


def dns_selftest():
    good = [{"name": "app.example.test", "type": "A", "content": "192.0.2.5", "proxied": True},
            {"name": "docs.example.test", "type": "CNAME", "content": "docs.host.example.", "proxied": False}]
    bad = good + [{"name": "mail.example.test", "type": "A", "content": "192.0.2.5", "proxied": False},
                  {"name": "old.example.test", "type": "CNAME", "content": "gone.host.example", "proxied": False},
                  {"name": "example.test", "type": "TXT", "content": "v=spf1 ip4:192.0.2.0/28 -all"}]
    good.append({"name": "news.example.test", "type": "TXT", "content": "v=spf1 ip4:198.51.100.7 -all"})
    inv = ["# Inventory", "docs.host.example"]
    ok = len(dns(bad, inv)) == 3 and dns(good, inv) == []
    print("DNS part: " + ("ok" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["selftest"]:
        if not shutil.which("openssl"):
            unclear("openssl is missing, test skipped")
        def run(m):
            with Fixture("sec_edge_server.py", m) as f:
                return check("https://127.0.0.1:%d" % f.port, f.extra[0])
        e = selftest(run, ["directly reachable", "foreign client", "same issuer", "CF-Connecting-IP opens", "X-Forwarded-For opens", "twice",
                           "invented", "expired", "another hostname", "another action", "service is down"])
        with tempfile.TemporaryDirectory() as d:     # nothing is listening: must be unclear, not a gap
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0)); free = s.getsockname()[1]
            for n in ("own", "foreign", "neighbor"):
                subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=" + n, "-keyout", "%s/%s.key" % (d, n),
                                "-out", "%s/%s.pem" % (d, n)], check=True, capture_output=True)
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "https://127.0.0.1:%d" % free, d], capture_output=True, text=True)
        off = r.returncode == 2 and "unclear" in r.stdout
        print("Server off: " + ("unclear, correct" if off else "FAILED"))
        sys.exit(e or dns_selftest() or (0 if off else 1))
    if len(a) == 3 and a[0] == "dns":
        with open(a[1]) as f, open(a[2]) as g:
            records, inv = json.load(f), g.read().splitlines()
        if not records:
            unclear("0 records")
        b = dns(records, inv)
        print("Records: %d, findings: %d" % (len(records), len(b)))
        print("\n".join("  - " + x for x in b))
        print("RESULT: " + ("gap" if b else "ok"))
        sys.exit(1 if b else 0)
    if len(a) == 2:
        missing = [n for n in ("own", "foreign", "neighbor") if not os.path.exists("%s/%s.pem" % (a[1], n))]
        if missing:
            unclear("certificate missing: " + ", ".join(missing))
        target = local_only(a[0]); sys.exit(against_server(lambda: check(target, a[1])))
    sys.exit(__doc__)
