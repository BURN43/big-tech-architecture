#!/usr/bin/env python3
"""XSS output, CSP, CSRF and session cookie.
  sec-browser.py selftest
  sec-browser.py http://127.0.0.1:PORT      (endpoints like the fixture: /login /search?q= /csrf-token /email)
  sec-browser.py csp "HEADER VALUE"         (offline: evaluates a copied CSP)
Checks responses at HTTP level. The test does not check whether a browser really executes code."""
import http.client, json, re, sys
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urlsplit
from sec_helpers import Check, Fixture, against_server, local_only, selftest

APP = "https://app.example.test"
BROAD = ("*", "http:", "https:", "data:", "blob:", "wss:", "ws:", "https://*", "http://*", "https://*:*", "*:443", "*.com", "https://*.com", "*.com:443")     # examples for the selftest
ANY_SOURCE = re.compile(r"\*(:(\*|\d+))?|(https?|wss?):(//\*(:(\*|\d+))?/?)?|((https?|wss?)://)?\*\.[a-z]+(:(\*|\d+))?/?|data:|blob:|filesystem:")     # per CSP, wss: also matches https:


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(); self.tags = []; self.feed(text); self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def call(url, method, path, headers=None, data=None):
    u = urlsplit(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=8)
    try:
        c.request(method, path, data, headers or {})
        r = c.getresponse()
        return r.status, r, r.read().decode()
    finally:
        c.close()


def csp_findings(value):
    d = {}
    for part in (value or "").split(";"):
        w = part.split()
        if w:
            d.setdefault(w[0].lower(), [x if x.startswith("'nonce-") or x.startswith("'sha") else x.lower() for x in w[1:]])
    base = d.get("script-src", d.get("default-src"))
    if base is None:
        return ["CSP: no rule for scripts"]
    b = []
    strong = lambda q: any(re.match(r"'(nonce|sha256|sha384|sha512)-", x) for x in q)
    for name, s in (("script-src", base), ("script-src-elem", d.get("script-src-elem"))):
        if s is None or s == ["'none'"]:
            continue
        if not strong(s):
            b.append("CSP: %s has neither nonce nor hash (allowlist)" % name)
            if "'unsafe-inline'" in s:
                b.append("CSP: 'unsafe-inline' is effective in " + name)
        broad = [x for x in s if ANY_SOURCE.fullmatch(x)]
        if broad and not (strong(s) and "'strict-dynamic'" in s):   # a nonce does not help if every source is allowed next to it
            b.append("CSP: %s allows any source via %s" % (name, " ".join(broad)))
    if "'unsafe-inline'" in d.get("script-src-attr", []) and not strong(d["script-src-attr"]):
        b.append("CSP: 'unsafe-inline' is effective in script-src-attr")
    if "'unsafe-eval'" in base:
        b.append("CSP: 'unsafe-eval' allowed")
    if d.get("object-src", d.get("default-src")) != ["'none'"]:
        b.append("CSP: object-src is not 'none'")
    if d.get("base-uri") not in (["'none'"], ["'self'"]):
        b.append("CSP: base-uri missing or too broad")
    for name in ("frame-ancestors", "form-action"):               # neither falls back to default-src
        if name not in d:
            b.append("CSP: %s missing" % name)
        elif any(ANY_SOURCE.fullmatch(x) for x in d[name]):
            b.append("CSP: %s allows any source" % name)
    return b


def csp_selftest():
    rest = "; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    good = ["script-src 'nonce-x' 'strict-dynamic'" + rest, "script-src 'nonce-x' 'strict-dynamic' https: 'unsafe-inline'" + rest,
            "script-src 'nonce-x' 'self'" + rest, "script-src 'nonce-x' https://*.example.test https://cdn.example.test:443" + rest, "default-src 'none'; script-src 'sha256-x'" + rest]
    bad = ["script-src %s 'nonce-x'" % q + rest for q in BROAD] + [
        "script-src 'nonce-x'; script-src-elem 'unsafe-inline' *" + rest, "script-src 'nonce-x'; script-src-attr 'unsafe-inline'" + rest,
        "script-src 'strict-dynamic' https:" + rest, good[0].replace("form-action 'self'", ""), good[0].replace("form-action 'self'", "form-action *"),
        good[0].replace("frame-ancestors 'none'", "frame-ancestors *"), good[0].replace("frame-ancestors 'none'", "frame-ancestors https:"),
        good[0].replace("frame-ancestors 'none'", "frame-ancestors https://*"), good[0].replace("form-action 'self'", "form-action https://*"), ""]
    wrong = [x for x in good if csp_findings(x)] + [x for x in bad if not csp_findings(x)]
    print("CSP cases: %d, wrongly evaluated: %s" % (len(good + bad), wrong or 0))
    return 1 if wrong else 0


def check(url):
    p = Check()
    search = lambda w: call(url, "GET", "/search?q=" + quote(w, safe=""))
    st, r1, text = search("harmless")
    p.expect(st == 200 and "harmless" in text, "control check: search does not show the term")
    norm = [t for t, _ in Page(text).tags]
    for w, name in (("<img src=x onerror=alert(1)>", "HTML text"), ('"><svg onload=alert(1)>', "attribute"),
                    ("</script><script>alert(1)</script>", "script block")):
        p.expect([t for t, _ in Page(search(w)[2]).tags] == norm, "XSS: input in context %s becomes markup" % name)
    attr = lambda t: [a for _, a in Page(t).tags]
    p.expect(not any(k.startswith("on") for a in attr(search('" onfocus="alert(1)')[2]) for k in a),
             "XSS: input creates an event attribute")
    p.expect(not any((a.get("href") or "").strip().lower().startswith("javascript:") for a in attr(search("javascript:alert(1)")[2])),
             "XSS: javascript: link accepted")
    csp1, csp2 = r1.getheader("Content-Security-Policy"), search("harmless")[1].getheader("Content-Security-Policy")
    b = csp_findings(csp1)
    p.expect(not b, "; ".join(b))
    n1, n2 = (re.findall(r"'nonce-([^']+)'", c or "") for c in (csp1, csp2))
    p.expect(n1 and n2 and n1 != n2 and len(n1[0]) >= 22, "CSP: nonce missing, too short or not changed per response")

    def login():
        k = call(url, "GET", "/login")[1].getheader("Set-Cookie") or ""
        return k, {"Cookie": k.split(";")[0]}
    raw, a = login(); _, other = login()
    flags = [f.strip().lower() for f in raw.split(";")[1:]]
    p.expect(raw.startswith("__Host-") and "secure" in flags and "path=/" in flags and not any(f.startswith("domain") for f in flags),
             "Cookie: not bound to exactly this host (__Host-, Secure, Path=/, no Domain)")
    p.expect("httponly" in flags, "Cookie: HttpOnly missing")
    p.expect("samesite=lax" in flags or "samesite=strict" in flags, "Cookie: SameSite not set explicitly")
    tok = call(url, "GET", "/csrf-token", a)[2]; tok_other = call(url, "GET", "/csrf-token", other)[2]
    number = [0]

    def changes(headers, token, as_json=False):
        """True if the email really changed (state, not just status)."""
        number[0] += 1; new = "n%d@example.test" % number[0]
        f = {"new": new}
        if token: f["csrf"] = token
        k = dict(a); k.update(headers); k["Content-Type"] = "text/plain" if as_json else "application/x-www-form-urlencoded"
        call(url, "POST", "/email", k, json.dumps(f) if as_json else urlencode(f))
        return call(url, "GET", "/email", a)[2] == new
    good = {"Origin": APP, "Sec-Fetch-Site": "same-origin"}
    p.expect(changes(good, tok), "control check: genuine change does not work")
    p.expect(changes({"Origin": APP}, tok), "control check: older browser without Sec-Fetch-Site locked out")
    for headers, t, j, name in ((good, None, False, "without token"), (good, tok_other, False, "with token of another session"),
                                ({"Origin": "https://evil.example"}, tok, False, "from foreign origin"),
                                ({"Origin": "null"}, tok, False, "with origin null"),
                                ({"Origin": APP + ".evil.example"}, tok, False, "from origin with the same prefix"),
                                ({"Sec-Fetch-Site": "cross-site"}, tok, False, "with Sec-Fetch-Site cross-site"),
                                ({"Sec-Fetch-Site": "same-site", "Origin": "https://blog.example.test"}, tok, False, "from sibling subdomain"),
                                ({}, tok, False, "without any proof of origin"),
                                ({"Origin": "https://evil.example"}, None, True, "as JSON in text/plain without a token"),
                                ({"Host": "evil.example", "Origin": APP, "Sec-Fetch-Site": "same-origin"}, tok, False, "with a foreign Host header")):
        p.expect(not changes(headers, t, j), "CSRF: change " + name + " accepted")
    call(url, "GET", "/email?new=get@example.test", a)
    p.expect(call(url, "GET", "/email", a)[2] != "get@example.test", "CSRF: GET changes state")
    return p


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["selftest"]:
        def run(m):
            with Fixture("sec_browser_server.py", m) as f:
                return check("http://127.0.0.1:%d" % f.port)
        sys.exit(csp_selftest() or selftest(run, ["HTML text", "attribute becomes", "script block", "event attribute", "javascript:", "unsafe-inline", "nonce missing",
                                   "__Host-", "HttpOnly", "SameSite", "without token", "another session", "foreign origin", "origin null", "same prefix",
                                   "cross-site", "sibling", "proof of origin", "text/plain", "foreign Host", "GET changes"]))
    if len(a) == 2 and a[0] == "csp":
        b = csp_findings(a[1]); print("\n".join("  - " + x for x in b))
        print("RESULT: " + ("gap" if b else "ok")); sys.exit(1 if b else 0)
    if len(a) == 1:
        target = local_only(a[0]); sys.exit(against_server(lambda: check(target)))
    sys.exit(__doc__)
