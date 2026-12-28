#!/usr/bin/env python3
"""Support and emergency access: reason, time limit, four eyes, scope, log, customer view, alert, HAR files.
  sec-support.py selftest
  sec-support.py http://127.0.0.1:PORT     (freshly started server with endpoints like the fixture)"""
import http.client, json, sys
from urllib.parse import urlsplit
from sec_helpers import Check, Fixture, against_server, local_only, selftest

REASON = "Invoice is displayed incorrectly"


def check(url):
    p = Check(); u = urlsplit(url)

    def call(who, method, path, data=None):
        v = http.client.HTTPConnection(u.hostname, u.port, timeout=8)
        try:
            v.request(method, path, None if data is None else json.dumps(data), {"X-Test-Person": who})
            r = v.getresponse(); t = r.read()
            return r.status, json.loads(t) if t else None
        finally:
            v.close()
    clock = lambda s: call("", "POST", "/test/clock", {"plus": s})
    read = lambda who, m: call(who, "GET", "/support/data?tenant=" + m)[0]

    def request(who="sup1", **k):
        d = {"tenant": "a", "reason": REASON, "ticket": "T-1", "minutes": 30, "scope": ["read"]}; d.update(k)
        s, a = call(who, "POST", "/support/request", d); return s, (a or {}).get("id")
    approve = lambda who, i: call(who, "POST", "/support/approval", {"id": i})[0]

    p.expect(read("sup1", "a") == 403, "access without a request")
    p.expect(request(who="accounting")[0] == 403, "request by a person without the support role")
    for k, name in (({"reason": "  "}, "without a reason"), ({"ticket": ""}, "without a ticket"), ({"minutes": 100000}, "with an excessive time limit"),
                    ({"minutes": None}, "without a time limit"), ({"scope": []}, "without a scope")):
        p.expect(request(**k)[0] == 400, "request " + name + " accepted")
    _, i = request()
    p.expect(read("sup1", "a") == 403, "access before approval")
    p.expect(approve("sup1", i) == 403, "requester approves their own request")
    p.expect(approve("sup2", i) == 403, "approval without the approver role")
    _, i = request()
    p.expect(approve("boss", i) == 200 and read("sup1", "a") == 200, "control check: approved access does not work")
    p.expect(read("sup1", "b") == 403, "approval also applies to another tenant")
    p.expect(read("sup2", "a") == 403, "approval also applies to another person")
    for path, name in (("data", "writing"), ("export", "mass export"), ("password", "password change")):
        p.expect(call("sup1", "POST", "/support/" + path, {"tenant": "a"})[0] == 403, name + " possible despite read-only approval")
    st, view = call("customer-a", "GET", "/customer/accesses")
    hits = [e for e in view if e["what"] == "read"]
    p.expect(st == 200 and hits and all(e["who"] == "sup1" and e["reason"] == REASON and e["access"] == i for e in hits),
             "customer does not see the access with the real person and reason")
    p.expect(all(e["tenant"] == "b" for e in call("customer-b", "GET", "/customer/accesses")[1]), "customer B sees entries of customer A")
    clock(30 * 60 - 1)
    p.expect(read("sup1", "a") == 200, "control check: access ends before the time limit")
    clock(1)
    p.expect(read("sup1", "a") == 403, "access does not expire")
    _, j = request(); approve("boss", j); call("customer-a", "POST", "/support/end", {"id": j})
    p.expect(read("sup1", "a") == 403, "customer cannot end a running access")
    _, j = request(); clock(5 * 86400)
    p.expect(approve("boss", j) == 403, "old request can still be approved after 5 days")

    _, j = request(scope=["read", "write"]); approve("boss", j)
    p.expect(call("sup1", "POST", "/support/data", {"tenant": "a"})[0] == 200, "control check: approved writing does not work")
    for path, name in (("export", "mass export"), ("password", "password change")):
        p.expect(call("sup1", "POST", "/support/" + path, {"tenant": "a"})[0] == 403, name + " possible with write approval")
    for who in ("sup2", "customer-b"):
        p.expect(call(who, "POST", "/support/end", {"id": j})[0] == 403 and read("sup1", "a") == 200, who + " ends someone else's access")
    clock(20 * 60)
    p.expect(approve("boss", j) == 403, "second approval accepted")
    clock(10 * 60)
    p.expect(read("sup1", "a") == 403, "second approval extends the access")
    _, j = request(); call("sup1", "POST", "/support/end", {"id": j})
    p.expect(approve("boss", j) == 403 and read("sup1", "a") == 403, "ended request can be approved")
    p.expect(any(e["what"] == "denied" and e["who"] == "sup2" for e in call("boss", "GET", "/log")[1]), "denied access is missing from the log")
    for who, path in (("customer-b", "/support/attachment"), ("accounting", "/support/attachment"), ("sup1", "/alerts"), ("customer-a", "/alerts"), ("sup1", "/log")):
        p.expect(call(who, "GET", path)[0] == 403, "%s sees %s" % (who, path))

    p.expect(call("sup1", "POST", "/emergency", {"tenant": "a", "reason": REASON})[0] == 403, "emergency access for the normal support role")
    p.expect(call("oncall1", "POST", "/emergency", {"tenant": "a", "reason": ""})[0] == 403, "emergency access without a reason")
    p.expect(call("oncall1", "POST", "/emergency", {"tenant": "a", "reason": "Database disrupted, customer is blocked"})[0] == 200, "control check: emergency access does not work")
    alerts = call("boss", "GET", "/alerts")[1]
    p.expect(len(alerts) == 1 and alerts[0]["who"] == "oncall1" and alerts[0]["review"] == "open", "emergency access without alert and review")
    p.expect(read("oncall1", "a") == 200, "control check: emergency access does not grant access")
    clock(31 * 60)
    p.expect(read("oncall1", "a") == 403, "emergency access stays open")
    call("sup1", "DELETE", "/log")
    p.expect(len(call("boss", "GET", "/log")[1]) > 5, "log can be deleted")
    har = {"log": {"entries": [{"request": {"method": "GET", "url": "https://app.example.test/x?token=SECRET1#SECRET2", "headers": [
        {"name": "Cookie", "value": "sid=SECRET3"}, {"name": "X-Custom-Auth", "value": "SECRET4"}, {"name": "Accept", "value": "text/html"}],
        "cookies": [{"name": "sid", "value": "SECRET5"}], "postData": {"text": "SECRET6"}},
        "response": {"status": 500, "content": {"text": "SECRET7"}, "headers": []}, "time": 12}]}}
    call("customer-a", "POST", "/support/attachment", har)
    stored = json.dumps(call("sup1", "GET", "/support/attachment")[1])
    p.expect("SECRET" not in stored, "HAR file with session token stored")
    p.expect("500" in stored and "/x" in stored, "control check: sanitized HAR file is unusable")
    return p


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        def run(m):
            with Fixture("sec_support_server.py", m) as f:
                return check("http://127.0.0.1:%d" % f.port)
        sys.exit(selftest(run, ["without a reason", "without a ticket", "excessive", "without a time limit", "without a scope", "own request", "without the approver role",
                                "another tenant", "writing", "mass export", "password", "customer does not see", "does not expire", "cannot end",
                                "5 days", "mass export possible with", "password change possible with", "sup2 ends", "customer-b ends", "second approval a", "second approval e", "ended request",
                                "denied access", "normal support role", "without alert", "stays open", "can be deleted", "HAR file with"]))
    if len(sys.argv) == 2:
        target = local_only(sys.argv[1]); sys.exit(against_server(lambda: check(target)))
    sys.exit(__doc__)
