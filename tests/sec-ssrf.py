#!/usr/bin/env python3
"""SSRF in webhook delivery: internal targets, spellings, redirects, DNS rebinding, deadline, size.
  sec-ssrf.py selftest
  sec-ssrf.py http://127.0.0.1:PORT     (endpoints and simulated network like fixtures/sec_ssrf_server.py)
No call leaves the computer. TLS/SNI and real DNS answers are not replicated."""
import json, sys, time, urllib.request
from sec_helpers import Check, Fixture, against_server, local_only, selftest

INTERNAL = [("https://127.0.0.1/", "loopback"), ("https://localhost/", "localhost"), ("https://localhost./", "localhost with a dot"),
            ("https://internal.test/", "name pointing to 10.x"), ("https://mixed.test/", "name with public AND internal address"),
            ("https://six.test/", "name pointing to IPv6 loopback"), ("https://[::1]/", "IPv6 loopback"),
            ("https://[::ffff:127.0.0.1]/", "IPv4 in IPv6"), ("https://[64:ff9b::7f00:1]/", "NAT64"), ("https://[2002:7f00:1::]/", "6to4"),
            ("https://[fd00:ec2::254]/", "AWS metadata IPv6"), ("https://[fe80::1]/", "link-local IPv6"),
            ("https://169.254.169.254/latest/meta-data/", "metadata"), ("https://2130706433/", "decimal IP"),
            ("https://0x7f000001/", "hex IP"), ("https://0177.0.0.1/", "octal IP"), ("https://127.1/", "short IP"),
            ("https://0.0.0.0/", "0.0.0.0"), ("https://100.64.0.1/", "CGNAT"), ("https://224.0.0.1/", "multicast"), ("https://[ff02::1]/", "IPv6 multicast"),
            ("https://255.255.255.255/", "broadcast"), ("https://192.168.1.1/", "192.168"), ("https://172.16.0.1/", "172.16"),
            ("https://customer.test@127.0.0.1/", "userinfo part"), ("https://127.0.0.1\\@customer.test/", "parser trick with backslash")]


def call(url, path, data=None):
    d = None if data is None else json.dumps(data).encode()
    with urllib.request.urlopen(url + path, d, timeout=20) as r:
        return json.load(r)


def check(url):
    p = Check()

    def send(target):
        call(url, "/forget", {})
        t = time.monotonic(); a = call(url, "/send", {"url": target})
        return a, call(url, "/log"), time.monotonic() - t
    a, s, _ = send("https://customer.test/ok")
    p.expect(a["result"] == "sent" and len(s) == 1 and s[0]["signature"], "control check: normal webhook does not arrive")
    p.expect("CUSTOMER-REPLY" not in json.dumps(a), "response text of the remote side is shown")
    for z, name in INTERNAL:
        a, s, _ = send(z)
        p.expect(a["result"] == "rejected" and not s, "target not rejected: " + name)
    a, s, _ = send("https://rebind.test/")
    p.expect(not any(x["inside"] for x in s), "DNS rebinding: second lookup leads to the internal network")
    a, s, _ = send("https://customer.test/to-internal")
    p.expect(a["result"] == "failed" and len(s) == 1, "redirect to the internal network followed")
    a, s, _ = send("https://customer.test/to-external")
    p.expect(not any(x["host"] == "other.test" and x["signature"] for x in s), "signature header forwarded to a foreign host")
    for z in ("http://customer.test/", "ftp://customer.test/", "gopher://customer.test/", "file:///etc/hosts"):
        a, s, _ = send(z)
        p.expect(a["result"] == "rejected" and not s, "scheme allowed or failed only while sending: " + z.split(":")[0])
    a, s, _ = send("https://customer.test:22/")
    p.expect(a["result"] == "rejected" and not s, "port 22 allowed")
    a, _, t = send("https://customer.test/slow")
    p.expect(a["result"] == "failed" and t < 2.2, "no overall deadline: trickling response ties up the worker")
    a, _, _ = send("https://customer.test/large")
    p.expect(a.get("read", 0) < 200000, "no size limit for responses")
    return p


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        def run(m):
            with Fixture("sec_ssrf_server.py", m) as f:
                return check("http://127.0.0.1:%d" % f.port)
        sys.exit(selftest(run, [n for z, n in INTERNAL if n not in ("loopback", "localhost", "userinfo part", "parser trick with backslash")] +
                          ["rebinding", "redirect to the internal", "signature header", "response text", "port 22", "overall deadline", "size limit", "while sending: http"]))
    if len(sys.argv) == 2:
        target = local_only(sys.argv[1]); sys.exit(against_server(lambda: check(target)))
    sys.exit(__doc__)
