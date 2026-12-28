"""Fixture: small website with a consent banner plus privacy back office.
Usage: python3 privacy_cookies_server.py bad|good PORT   (PORT 0 = free port; 127.0.0.1 only)
All people, hosts (.example) and processors are invented; the test never loads the third-party hosts.
bad : trackers before any choice, no reject button, ticked box, reject and withdrawal without effect, no proof of consent,
      deadlines in working days, data sent to anyone who knows an email address, small breaches not recorded, gaps in the records.
good: the opposite."""
import calendar, datetime, json, os, sys, threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = sys.argv[1] == "good"
LOCK = threading.RLock()
TEXT_VERSION = "2026-12-01"
TRACKERS = {"analytics": ("_stats", "https://stats.example/s.js"), "marketing": ("_ads", "https://ads.example/pixel.js")}
consents, incidents = [], []

RECORDS = [{"activity": "customer accounts", "controller": "Demo Ltd, privacy@demo.example", "purposes": "provide the service",
            "data_subjects": "customers", "data_categories": "name, email", "recipients": "mail provider",
            "third_country_transfers": "none", "erasure": "30 days after the account ends", "security": "encryption, access control"}]
PROCESSORS = [{"name": "Stats Inc", "host": "stats.example", "contract": "2026-02-01", "subprocessors": ["Cloud A"], "location": "EU"},
              {"name": "Ads Inc", "host": "ads.example", "contract": "2026-02-01", "subprocessors": [], "location": "EU"}]
if not GOOD:
    RECORDS[0].pop("erasure")
    PROCESSORS[0]["contract"] = None
    PROCESSORS.pop()


def add_month(day):
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def add_working_days(t, n):
    while n:
        t += datetime.timedelta(days=1)
        n -= t.weekday() < 5
    return t


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, cookies=(), kind="application/json"):
        b = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(b)))
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(b)

    def allowed(self):
        c = SimpleCookie(self.headers.get("Cookie") or "").get("consent")
        if not c:
            return None
        return [x for x in c.value.split(".") if x in TRACKERS]

    def page(self):
        choice = self.allowed()
        active = list(TRACKERS) if not GOOD else (choice or [])
        scripts = "".join('<script src="%s"></script>' % TRACKERS[a][1] for a in active)
        if GOOD:                                        # blocked until consent: the browser does not run type=text/plain
            scripts += "".join('<script type="text/plain" data-src="%s"></script>' % TRACKERS[a][1] for a in TRACKERS if a not in active)
        banner = ""
        if choice is None:
            reject = '<button value="reject">Reject all</button>' if GOOD else '<a href="/cookie-settings">More information</a>'
            banner = ('<div id="cookie-banner"><p>May we use analytics and marketing cookies?</p>'
                      '<label><input type="checkbox" name="analytics"%s> Analytics</label>'
                      '<button value="accept">Accept all</button>%s</div>' % ("" if GOOD else " checked", reject))
        footer = '<footer><a href="/cookie-settings">Cookie settings</a></footer>' if GOOD else "<footer>Demo Ltd</footer>"
        cookies = ["session=abc; Path=/; HttpOnly; SameSite=Lax"]
        cookies += ["%s=1; Path=/; Max-Age=31536000" % TRACKERS[a][0] for a in active]
        self.send(200, "<!doctype html><html><head><title>Demo</title>%s</head><body><h1>Demo</h1>%s%s</body></html>"
                  % (scripts, banner, footer), cookies, "text/html; charset=utf-8")

    def do_GET(self):
        with LOCK:
            if self.path in ("/", "/pricing"):
                return self.page()
            views = {"/privacy/records": RECORDS, "/privacy/processors": PROCESSORS, "/privacy/incidents": incidents,
                     "/privacy/consents": consents}
            self.send(200, views[self.path]) if self.path in views else self.send(404, {})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        with LOCK:
            if self.path == "/consent":                 # {"choice": "accept"|"reject"|"withdraw"|["analytics"]}
                c = d["choice"]
                granted = list(TRACKERS) if c == "accept" else c if isinstance(c, list) else []
                if not GOOD and isinstance(c, list):
                    granted = list(TRACKERS)
                entry = {"choice": c}
                if GOOD:
                    entry.update(purposes=granted, text_version=TEXT_VERSION,
                                 at=datetime.datetime.now(datetime.timezone.utc).isoformat())
                consents.append(entry)
                cookies = ["consent=%s; Path=/; Max-Age=15552000; SameSite=Lax" % (".".join(granted) or "none")]
                if GOOD:
                    cookies += ["%s=; Path=/; Max-Age=0" % TRACKERS[t][0] for t in TRACKERS if t not in granted]
                return self.send(200, {}, cookies)
            if self.path == "/privacy/requests":        # {"type", "email", "received": "YYYY-MM-DD"}
                day = datetime.date.fromisoformat(d["received"])
                due = add_month(day) if GOOD else add_working_days(day, 30)
                out = {"id": 1, "due": due.isoformat(), "status": "waiting for proof through the account"}
                if not GOOD:
                    out["data"] = {"name": "Ada Example", "email": d["email"]}
                return self.send(202, out)
            if self.path == "/privacy/incidents":       # {"aware_at": ISO time with zone, "risk": "unlikely"|"risk"|"high"}
                t = datetime.datetime.fromisoformat(d["aware_at"])
                due = t + datetime.timedelta(hours=72) if GOOD else add_working_days(t, 3)
                out = {"aware_at": d["aware_at"], "risk": d["risk"],
                       "authority_due": due.isoformat() if d["risk"] != "unlikely" else None,
                       "tell_people": d["risk"] == "high" and GOOD}
                if GOOD or d["risk"] != "unlikely":
                    incidents.append(out)
                return self.send(201, out)
        self.send(404, {})


srv = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H)
print("READY %d" % srv.server_port, flush=True)
if not sys.stdin.isatty() and sys.argv[2] == "0":       # started by the test: end when the test closes stdin
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
srv.serve_forever()
