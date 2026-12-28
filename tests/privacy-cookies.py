#!/usr/bin/env python3
"""Privacy: nothing non-essential before consent, reject as easy as accept, deadlines and records. Not legal advice.

  python3 tests/privacy-cookies.py pages http://127.0.0.1:3000 [--paths=/,/pricing] [--necessary=session,csrf]
        YOUR local site, no special routes needed: a first visit without any cookie
  python3 tests/privacy-cookies.py http://127.0.0.1:PORT       app with the routes of the fixture
  python3 tests/privacy-cookies.py selftest

Reads what the server sends (HTML and Set-Cookie). It does not run JavaScript: cookies, storage and requests that scripts
create later stay invisible. Exit 0 = ok, 1 = gap, 2 = unclear."""
import datetime, http.client, json, re, sys
from html.parser import HTMLParser
from http.cookies import SimpleCookie
from urllib.parse import urljoin, urlsplit
from sec_helpers import LOCAL, Check, Fixture, against_server, local_only, selftest, unclear

ACCEPT = re.compile(r"\b(accept|agree|allow|consent|got it|ok(ay)?)\b|akzeptier|zustimm|einverstanden|accepter", re.I)
REJECT = re.compile(r"\b(reject|decline|refuse|deny|disagree|do not (allow|accept)|don['\u2019]t (allow|accept)|without (accepting|consent)|"
                    r"(only|just|strictly) (necessary|essential|required)|(necessary|essential|required) (cookies )?only)\b|ablehnen|"
                    r"nur notwendige|refuser", re.I)
SETTINGS = re.compile(r"(cookie|consent|privacy).{0,12}(setting|preference|choice|option)|(manage|change|withdraw).{0,12}(cookie|consent)|"
                      r"cookie-?einstellung", re.I)
REGION = re.compile(r"cookie|consent|gdpr|cmp", re.I)
INLINE = re.compile(r"googletagmanager|google-analytics|gtag\(|fbq\(|connect\.facebook|hotjar|clarity\.ms|snap\.licdn|analytics\.tiktok|"
                    r"posthog\.init|mixpanel\.init|amplitude\.init", re.I)
LOADS = {"script": "src", "img": "src", "iframe": "src", "link": "href", "video": "src", "audio": "src", "source": "src", "embed": "src"}
LINK_RELS = {"stylesheet", "preload", "modulepreload", "prefetch", "preconnect", "dns-prefetch", "icon"}
VOID = {"input", "img", "link", "meta", "br", "hr", "source", "embed", "area", "base", "col", "track", "wbr"}


class Page(HTMLParser):
    def __init__(self, url, html):
        super().__init__(convert_charrefs=True)
        self.url, self.hosts, self.buttons, self.links, self.ticked, self.inline = url, set(), [], [], [], []
        self.stack, self.text, self.script = [], None, None
        self.feed(html)
        self.close()

    def load(self, address):
        parts = urlsplit(urljoin(self.url, address or ""))
        if parts.scheme in ("http", "https") and parts.hostname not in LOCAL:
            self.hosts.add(parts.hostname)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        runs = tag != "script" or a.get("type", "").lower() in ("", "module", "text/javascript", "application/javascript")
        if tag in LOADS and runs and (tag != "link" or LINK_RELS & set(a.get("rel", "").lower().split())):
            self.load(a.get(LOADS[tag]))
            for part in a.get("srcset", "").split(","):
                if part.strip():
                    self.load(part.split()[0])
        if tag == "script":
            self.script = "" if runs and not a.get("src") else None
        label = " ".join((a.get("id", ""), a.get("class", ""), a.get("name", "")))
        inside = any(s[1] for s in self.stack)
        if tag == "input":
            if a.get("type", "").lower() == "checkbox" and "checked" in a and "disabled" not in a and (inside or REGION.search(label)):
                self.ticked.append(a.get("name") or a.get("id") or "?")
            if a.get("type", "").lower() in ("submit", "button"):
                self.buttons.append(a.get("value", ""))
        if tag in ("button", "a"):
            self.text = [tag, a.get("aria-label", "") + " "]
        if tag not in VOID:
            self.stack.append((tag, bool(REGION.search(label)) and tag not in ("html", "body")))

    def handle_data(self, data):
        if self.text:
            self.text[1] += data
        if self.script is not None:
            self.script += data

    def handle_endtag(self, tag):
        if self.text and tag == self.text[0]:
            (self.buttons if tag == "button" else self.links).append(" ".join(self.text[1].split()))
            self.text = None
        if tag == "script":
            if self.script and INLINE.search(self.script):
                self.inline.append(INLINE.search(self.script).group(0))
            self.script = None
        if any(s[0] == tag for s in self.stack):
            while self.stack.pop()[0] != tag:
                pass


class Browser:
    """Keeps cookies like a browser, honours deletion through Max-Age=0 or an old date."""

    def __init__(self, base):
        self.base, self.jar = base, {}

    def call(self, method, path, body=None):
        u = urlsplit(self.base)
        c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=10)
        head = {"Content-Type": "application/json"} if body is not None else {"Accept": "text/html,application/json"}
        if self.jar:
            head["Cookie"] = "; ".join("%s=%s" % x for x in self.jar.items())
        c.request(method, path, json.dumps(body) if body is not None else None, head)
        r = c.getresponse()
        raw = r.read().decode("utf-8", "replace")
        for line in r.headers.get_all("Set-Cookie") or []:
            for name, m in SimpleCookie(line).items():
                if m["max-age"] in ("0", "-1") or "1970" in m["expires"]:
                    self.jar.pop(name, None)
                else:
                    self.jar[name] = m.value
        c.close()
        return r.status, raw, r.headers

    def page(self, path):
        for _ in range(5):
            status, raw, head = self.call("GET", path)
            if status not in (301, 302, 303, 307, 308):
                break
            target = urljoin(self.base + path, head.get("Location", ""))
            if urlsplit(target).hostname not in LOCAL:
                raise ValueError("redirect leaves the local machine")
            path = urlsplit(target)._replace(scheme="", netloc="").geturl() or "/"
        if status != 200 or "html" not in (head.get("Content-Type") or ""):
            raise ValueError("%s: status %s, no HTML page" % (path, status))
        return Page(self.base + path, raw)

    def data(self, method, path, body=None):
        status, raw, _ = self.call(method, path, body)
        if status >= 300:
            raise LookupError("route %s: status %s" % (path, status))
        return json.loads(raw)


def matches(texts, pattern):
    return [t for t in texts if pattern.search(t)]


def first_visit(p, base, paths, necessary):
    """First visit without a cookie. Returns whether a choice (accept button) was seen in the HTML."""
    seen = False
    for path in paths:
        b = Browser(base)                                # new visitor for every page
        page = b.page(path)
        extra = sorted(set(b.jar) - necessary)
        p.expect(not extra, "%s: cookie before any choice, not on the necessary list: %s" % (path, ", ".join(extra)))
        p.expect(not page.hosts, "%s: third party contacted before any choice: %s" % (path, ", ".join(sorted(page.hosts))))
        p.expect(not page.inline, "%s: tracker started inline before any choice: %s" % (path, ", ".join(page.inline)))
        p.expect(not page.ticked, "%s: box already ticked: %s" % (path, ", ".join(page.ticked)))
        accept = [t for t in matches(page.buttons, ACCEPT) if not REJECT.search(t)]
        p.expect(not accept or matches(page.buttons, REJECT), "%s: accept button without a reject button next to it" % path)
        seen = seen or bool(accept)
    return seen


def check_pages(base, paths, necessary):
    p = Check()
    seen = first_visit(p, base, paths, necessary)
    if not seen and not p.findings:
        raise ValueError("no accept button in the HTML; if a script draws the banner, check it in a browser")
    print("Note: only server HTML and Set-Cookie were read, no JavaScript was run.")
    return p


def check_app(base):
    p, necessary = Check(), {"session", "consent"}
    if not first_visit(p, base, ["/", "/pricing"], necessary):
        raise LookupError("no banner on the first visit")
    trackers = {"_stats", "_ads"}

    b = Browser(base)
    b.page("/")
    b.data("POST", "/consent", {"choice": "reject"})
    page = b.page("/")
    p.expect(not trackers & set(b.jar) and not page.hosts, "after reject: trackers still active")
    p.expect(not matches(page.buttons, ACCEPT), "after reject: banner asks again on the next page")

    b = Browser(base)
    b.data("POST", "/consent", {"choice": ["analytics"]})
    page = b.page("/")
    p.expect("_ads" not in b.jar and "ads.example" not in page.hosts, "consent for analytics also starts marketing")

    b = Browser(base)
    b.data("POST", "/consent", {"choice": "accept"})
    page = b.page("/")
    if not page.hosts or not trackers & set(b.jar):
        raise LookupError("control failed: no tracker even after accept, nothing was measured")
    hosts = page.hosts
    p.expect(matches(page.links + page.buttons, SETTINGS), "after accept: no visible way to withdraw on the page")
    b.data("POST", "/consent", {"choice": "withdraw"})
    page = b.page("/")
    p.expect(not trackers & set(b.jar) and not page.hosts, "after withdrawal: trackers still active")
    proof = b.data("GET", "/privacy/consents")
    p.expect(all(e.get("at") and e.get("text_version") and "purposes" in e for e in proof), "consent stored without time, text version or purposes")

    # records and processors
    need = {"controller", "purposes", "data_subjects", "data_categories", "recipients", "third_country_transfers", "erasure", "security"}
    for r in b.data("GET", "/privacy/records"):
        p.expect(all(r.get(f) for f in need), "record of processing incomplete: " + ", ".join(sorted(f for f in need if not r.get(f))))
    processors = b.data("GET", "/privacy/processors")
    p.expect(all(x.get("contract") and "subprocessors" in x for x in processors), "processor without contract or sub-processor list")
    missing = hosts - {x["host"] for x in processors}
    p.expect(not missing, "third party in use but not in the processor list: " + ", ".join(sorted(missing)))

    # request by a person: received on 31 March, last day 30 April (a Thursday)
    r = Browser(base).data("POST", "/privacy/requests", {"type": "access", "email": "ada@demo.example", "received": "2026-03-31"})
    p.expect("2026-03-31" < r["due"] <= "2026-04-30", "request deadline %s is later than one month" % r["due"])
    p.expect("data" not in r, "personal data goes to anyone who enters the email address")

    # breach: aware on Friday evening, 72 hours include the weekend
    aware = datetime.datetime(2026, 5, 1, 20, 0, tzinfo=datetime.timezone.utc)
    i = b.data("POST", "/privacy/incidents", {"aware_at": aware.isoformat(), "risk": "high"})
    due = datetime.datetime.fromisoformat(i["authority_due"])
    p.expect(aware < due <= aware + datetime.timedelta(hours=73), "breach deadline is %d hours after awareness" % ((due - aware).total_seconds() // 3600))
    p.expect(i["tell_people"] is True, "high risk: people concerned are not told")
    before = len(b.data("GET", "/privacy/incidents"))
    b.data("POST", "/privacy/incidents", {"aware_at": aware.isoformat(), "risk": "unlikely"})
    p.expect(len(b.data("GET", "/privacy/incidents")) == before + 1, "breach without notification duty is not documented")
    return p


EXPECTED = ["cookie before any choice", "third party contacted", "already ticked", "without a reject button", "after reject: trackers",
            "also starts marketing", "no visible way to withdraw", "after withdrawal", "without time, text version", "record of processing incomplete",
            "processor without contract", "not in the processor list", "later than one month", "anyone who enters", "hours after awareness",
            "are not told", "not documented"]


def parser_selftest():
    """Hit and non-hit samples for the HTML reader."""
    hit = Page("http://127.0.0.1/", '<link rel="preconnect" href="https://fonts.example"><img srcset="//cdn.example/a.png 2x"><script>gtag("js")</script>'
               '<form class="cookie-form"><p>x<input type=checkbox name=ads checked></form><button><span>Accept</span> all</button>')
    miss = Page("http://127.0.0.1/", '<link rel="canonical" href="https://demo.example/"><a href="https://other.example">Partner</a><script src="/app.js"></script>'
                '<script type="text/plain">gtag("js")</script><div id="consent"><input type=checkbox name=need checked disabled></div>'
                '<form><input type=checkbox name=remember checked></form><button>Only necessary</button>')
    ok = (hit.hosts == {"fonts.example", "cdn.example"} and hit.inline and hit.ticked == ["ads"] and matches(hit.buttons, ACCEPT)
          and not (miss.hosts or miss.inline or miss.ticked or matches(miss.buttons, ACCEPT)) and matches(miss.buttons, REJECT))
    print("HTML reader: " + ("hit and non-hit samples ok" if ok else "FAILED"))
    return 0 if ok else 1


def main(args):
    if args == ["selftest"]:
        def run(mode):
            with Fixture("privacy_cookies_server.py", mode) as f:
                return check_app("http://127.0.0.1:%d" % f.port)
        return parser_selftest() or selftest(run, EXPECTED)
    if len(args) >= 2 and args[0] == "pages":
        base = local_only(args[1])
        options = dict(a[2:].split("=", 1) for a in args[2:] if a.startswith("--") and "=" in a)
        paths = options.get("paths", "/").split(",")
        necessary = set(filter(None, options.get("necessary", "").split(",")))
        return against_server(lambda: check_pages(base, paths, necessary))
    if len(args) == 1 and args[0].startswith("http"):
        base = local_only(args[0])
        return against_server(lambda: check_app(base))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
