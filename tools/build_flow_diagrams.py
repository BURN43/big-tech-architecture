#!/usr/bin/env python3
"""Draws the overview, the small start setup and one picture per flow as HTML (and PNG with Chrome) into diagrams/.
Usage: python3 tools/build_flow_diagrams.py [name ...]   CHROME=PATH sets the browser.
Exit 1 = a line runs through a box, crosses another line, has no explanation or is not in the Mermaid source (unless marked free=1)."""
import html, itertools, os, subprocess, sys, textwrap
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_full_diagram import COLORS, ROOT, mermaid, path, segments

W, BW, BH, PX = 1480, 270, 96, 370                       # page width, box width and height, distance between columns
esc = html.escape


class Diagram:
    def __init__(self, name, title, lead, rows):
        self.name, self.title, self.lead, self.rows = name, title, lead, rows
        self.boxes, self.lines, self.frames, self.steps, self.table = {}, [], [], [], []

    def box(self, i, area, col, row, title, sub="", h=BH, items=(), n=None):
        self.boxes[i] = dict(area=area, x=50 + PX * (col - 1), y=self.rows[row], h=h, title=title, sub=sub, items=items, n=n)

    def line(self, a, b, n=None, via=None, da=0, db=0, dy=0, gap=0, pts=None, **k):
        """via None = straight, gap = along the space between two rows, h = sideways then up or down. da, db, dy move the ends."""
        A, B = self.boxes.get(a), self.boxes.get(b)
        if not pts:
            ax, bx, down = A["x"] + BW // 2 + da, B["x"] + BW // 2 + db, B["y"] > A["y"]
            ay, by = (A["y"] + A["h"], B["y"]) if down else (A["y"], B["y"] + B["h"])
            if via == "gap":
                mid = (ay + by) // 2 + gap
                pts = [(ax, ay), (ax, mid), (bx, mid), (bx, by)]
            elif via == "h":
                y = A["y"] + BH // 2 + dy
                pts = [(A["x"] + (BW if bx > ax else 0), y), (bx, y), (bx, by)]
            elif A["x"] == B["x"]:
                pts = [(ax, ay), (ax, by)]
            else:
                y, right = max(A["y"], B["y"]) + BH // 2 + dy, B["x"] > A["x"]
                pts = [(A["x"] + (BW if right else 0), y), (B["x"] + (0 if right else BW), y)]
        self.lines.append((a, b, n, pts, k))

    def check(self, pairs):
        bad, L = [], self.lines
        for a, b, n, p, k in L:
            if (a, b) not in pairs and not k.get("free"): bad.append("line %s to %s is not in the Mermaid source" % (a, b))
            for (x1, y1), (x2, y2) in segments(p):
                if x1 != x2 and y1 != y2: bad.append("slanted line %s to %s" % (a, b))
                for i, m in self.boxes.items():
                    if min(x1, x2) < m["x"] + BW and max(x1, x2) > m["x"] and min(y1, y2) < m["y"] + m["h"] and max(y1, y2) > m["y"]:
                        bad.append("line %s to %s runs through %s" % (a, b, i))
        for l, m in itertools.combinations(L, 2):
            for ((ax, ay), (bx, by)), ((cx, cy), (dx, dy)) in itertools.product(segments(l[3]), segments(m[3])):
                if l[0] != m[0] and max(min(ax, bx), min(cx, dx)) <= min(max(ax, bx), max(cx, dx)) and max(min(ay, by), min(cy, dy)) <= min(max(ay, by), max(cy, dy)):
                    bad.append("lines meet: %s to %s and %s to %s" % (l[0], l[1], m[0], m[1]))
        used = {l[2] for l in L if l[2]} | {m["n"] for m in self.boxes.values() if m["n"]}
        if used != set(range(1, len(used) + 1)) or (used and len(self.steps) != len(used)): bad.append("numbers and explanations differ: %s, %d texts" % (sorted(used), len(self.steps)))
        return ["%s: %s" % (self.name, b) for b in bad]

    def svg(self):
        o = []
        for x1, y1, x2, y2, label, lx in self.frames:
            w = 30 + sum(14.5 if ch.isupper() else 10.6 for ch in label)
            o.append('<rect x="%d" y="%d" width="%d" height="%d" rx="14" fill="#f1f5f9" stroke="#0b1220" stroke-width="4" stroke-dasharray="16 9"/><rect x="%d" y="%d" width="%d" height="38" rx="8" fill="#0b1220"/><text x="%d" y="%d" fill="#fff" font-size="21" font-weight="700">%s</text>' % (x1, y1, x2 - x1, y2 - y1, lx, y1 - 19, w, lx + 14, y1 + 7, esc(label)))
        for a, b, n, p, k in sorted(self.lines, key=lambda l: bool(l[4].get("main"))):
            c = "m" if k.get("main") else "s" if k.get("late") else "n"
            o.append('<path class="%sl" d="%s" marker-end="url(#%s)"%s/>' % (c, path(p), c, ' marker-start="url(#n)"' if k.get("both") else ""))
        for i, m in self.boxes.items():
            c, x, y, h = COLORS[m["area"]][0], m["x"], m["y"], m["h"]
            mid = y + (BH if m["items"] else h) // 2
            o.append('<rect x="%d" y="%d" width="%d" height="%d" rx="10" fill="#fff" stroke="%s" stroke-width="3"/><path d="M%d %dh-4a9 9 0 0 0 -9 9v%da9 9 0 0 0 9 9h4z" fill="%s"/>' % (x, y, BW, h, c, x + 13, y, h - 18, c))
            o.append('<text x="%d" y="%d" font-size="26" font-weight="700">%s</text><text x="%d" y="%d" font-size="20" fill="#334155">%s</text>' % (x + 26, mid - 4, esc(m["title"]), x + 26, mid + 25, esc(m["sub"])))
            for r, t in enumerate(m["items"]):
                o.append('<text x="%d" y="%d" font-size="21">%s</text>' % (x + 26, y + 118 + 33 * r, esc(t)))
            if m["n"]: o.append('<circle cx="%d" cy="%d" r="18" fill="#0b1220" stroke="#fff" stroke-width="3"/><text x="%d" y="%d" text-anchor="middle" font-size="19" font-weight="700" fill="#fff">%d</text>' % (x + BW - 10, y + 2, x + BW - 10, y + 9, m["n"]))
        for a, b, n, p, k in self.lines:
            s = max(segments(p), key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1])) if "seg" not in k else segments(p)[k["seg"]]
            x, y = (s[0][0] + s[1][0]) // 2, (s[0][1] + s[1][1]) // 2
            if n: o.append('<circle cx="%d" cy="%d" r="17" fill="#0b1220" stroke="#fff" stroke-width="3"/><text x="%d" y="%d" text-anchor="middle" font-size="19" font-weight="700" fill="#fff">%d</text>' % (x, y, x, y + 7, n))
            if k.get("t"): o.append('<text x="%d" y="%d" font-size="20" font-weight="600" fill="#1e293b">%s</text>' % (x + 24, y + 7, esc(k["t"])))
        y = max([m["y"] + m["h"] for m in self.boxes.values()] + [f[3] for f in self.frames]) + 56
        x = 50
        kinds = {"m" if l[4].get("main") else "s" if l[4].get("late") else "n" for l in self.lines}
        for c, t in (("m", "main path"), ("n", "caller waits"), ("s", "runs later")):
            if c in kinds:
                o.append('<path class="%sl" d="M%d %dh64" marker-end="url(#%s)"/><text x="%d" y="%d" font-size="21">%s</text>' % (c, x, y, c, x + 78, y + 7, t)); x += 270
        y += 50
        if self.steps:                                    # explanations in two columns
            cells = [textwrap.wrap(t, 58) for t in self.steps]
            half, end = (len(cells) + 1) // 2, y
            for col, part in enumerate((cells[:half], cells[half:])):
                yy = y
                for j, rows in enumerate(part):
                    cx = 50 + 710 * col
                    if any(l[2] for l in self.lines) or any(m["n"] for m in self.boxes.values()):
                        o.append('<text x="%d" y="%d" font-size="21" font-weight="700">%d</text>' % (cx, yy, col * half + j + 1))
                    else:
                        o.append('<circle cx="%d" cy="%d" r="5"/>' % (cx + 6, yy - 7))
                    for r in rows:
                        o.append('<text x="%d" y="%d" font-size="21" fill="#1e293b">%s</text>' % (cx + 36, yy, esc(r))); yy += 28
                    yy += 12
                end = max(end, yy)
            y = end
        for r, (a, b) in enumerate(self.table):           # first row = heading
            o.append('<rect x="50" y="%d" width="1380" height="44" fill="%s"/><text x="66" y="%d" font-size="21" font-weight="700" fill="%s">%s</text><text x="410" y="%d" font-size="21" font-weight="%d" fill="%s">%s</text>' % (
                y, "#0b1220" if r == 0 else "#f1f5f9" if r % 2 else "#fff", y + 29, "#fff" if r == 0 else "#0b1220", esc(a), y + 29, 700 if r == 0 else 400, "#fff" if r == 0 else "#0b1220", esc(b))); y += 44
        return "".join(o), y + 20


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>%s</title>
<!-- Generated by tools/build_flow_diagrams.py. Do not edit by hand. -->
<style>body{margin:0;background:#fff;font-family:"Helvetica Neue",Helvetica,Arial,sans-serif}svg{display:block;width:100%%;max-width:%dpx;height:auto;margin:0 auto;fill:#0b1220}
.ml,.nl,.sl{fill:none}.ml{stroke:#0b1220;stroke-width:6}.nl{stroke:#475569;stroke-width:3}.sl{stroke:#475569;stroke-width:3;stroke-dasharray:9 7}</style></head><body>
<svg viewBox="0 0 %d %d" role="img" aria-labelledby="t d"><title id="t">%s</title><desc id="d">%s</desc>
<defs><marker id="m" markerWidth="4.2" markerHeight="4.2" refX="3.4" refY="2.1" orient="auto"><path d="M0 0L4.2 2.1L0 4.2z" fill="#0b1220"/></marker>
<marker id="n" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto-start-reverse"><path d="M0 0L6 3L0 6z" fill="#475569"/></marker>
<marker id="s" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6z" fill="#475569"/></marker></defs>
<rect width="100%%" height="100%%" fill="#fff"/><text x="50" y="72" font-size="44" font-weight="800">%s</text><text x="50" y="114" font-size="24" fill="#334155">%s</text>%s</svg></body></html>
"""


def overview():
    d = Diagram("overview", "Ultra-SaaS: overview", "Customers are spread over cells. If one cell fails, the others keep working.", [160, 356, 830])
    d.box("WEB", "cl", 1, 0, "Clients", "web, mobile, partners"); d.box("CDN", "ed", 2, 0, "Edge", "CDN, WAF, load balancer")
    d.box("GW", "gw", 3, 0, "API gateway", "token, limit, cell router"); d.box("AUTH", "id", 4, 0, "Identity", "login, MFA, SSO")
    parts = ("Core services", "Billing and payments", "Cache", "Database shards", "Outbox, event stream", "Queues", "Separate worker pools", "Audit log")
    for i, (t, s) in enumerate((("Cell 1", "many customers"), ("Cell 2", "same setup"), ("Cell N", "same setup"), ("Dedicated cell", "one large customer"))):
        d.box("C%d" % i, "sv", i + 1, 1, t, s, 372, parts)
    d.box("LED", "mo", 1, 2, "Ledger", "and reconciliation"); d.box("DWH", "db", 2, 2, "Data warehouse", "analytics"); d.box("PRIV", "sv", 3, 2, "Privacy service", "delete, export, retention"); d.box("REG2", "db", 4, 2, "Second region", "and separate backup")
    d.frames.append((26, 326, 1454, 752, "CELLS: each has its own copy of everything inside", 50))
    d.line("WEB", "CDN", main=1, free=1); d.line("CDN", "GW", main=1, free=1); d.line("GW", "AUTH")
    d.line("GW", "CELLS", pts=[(925, 256), (925, 326)], main=1, free=1, t="to the customer's cell")
    for c in (1, 2, 3, 4):
        x = 185 + PX * (c - 1); d.line("CELLS", "S%d" % c, pts=[(x, 752), (x, 830)], late=1, free=1, t=("events", "events", "delete requests", "copy")[c - 1])
    d.steps = ["Shared by all cells: edge, gateway, identity, ledger, data warehouse, privacy service and operations. An outage there can reach everyone, so they need extra care.",
               "Security and operations apply to every layer: secrets, encryption, supply chain checks, logs, alerts, releases cell by cell.",
               "This is a map for learning, not a building plan. Most teams should begin with the small start setup.",
               "Details: one picture each for request, payment, login, outage, async and database scaling."]
    return d


def start_small():
    d = Diagram("start-small", "Start small: what a new SaaS needs", "One app and managed services. Add more only when a real limit forces you to.", [160, 340, 520, 700])
    d.box("U", "cl", 1, 0, "Browser", "and mobile app"); d.box("E", "ed", 2, 0, "CDN and WAF", "managed service"); d.box("APP", "sv", 3, 0, "Your app", "two instances", 456)
    d.box("L", "id", 2, 1, "Login service", "managed, with MFA"); d.box("P", "ex", 2, 2, "Payment provider", "with billing"); d.box("O", "db", 4, 0, "Object storage", "files")
    d.box("BK", "db", 4, 1, "Backup", "restore is tested"); d.box("DB", "db", 4, 2, "Postgres", "tenant_id, outbox table"); d.box("Q", "as", 4, 3, "Queue", "fed from the outbox")
    d.box("W", "as", 3, 3, "Worker", "payments go first"); d.box("M", "ex", 2, 3, "Email", "external"); d.box("LOG", "op", 1, 3, "Logs and alerts", "with request ID")
    f = dict(free=1)
    d.line("U", "E", main=1, **f); d.line("E", "APP", main=1, **f); d.line("APP", "DB", main=1, **f); d.line("DB", "BK", late=1, **f); d.line("DB", "Q", late=1, **f)
    d.line("APP", "L", **f); d.line("APP", "P", both=1, **f); d.line("APP", "O", **f); d.line("Q", "W", late=1, **f); d.line("W", "M", **f)
    d.line("APP", "LOG", via="gap", da=-90, late=1, **f)
    d.steps = ["Every query filters by tenant. Permissions are checked in the app on every request.",
               "Payment webhooks also come in through the WAF. Check the signature, store the event, then answer 2xx. Compare with the provider every day.",
               "Secrets stay outside the code. The build checks packages and secrets.",
               "Write down on day one how you delete a customer's data, how long you keep it and where it is stored.",
               "Backups: decide how much data you may lose (RPO) and how long a restore may take (RTO). Then practise it.",
               "Not needed yet: cells, shards, event stream, own ledger, service mesh, active second region."]
    return d


def request():
    d = Diagram("flow-request", "Flow: one request", "A user saves something. Follow the numbers.", [160, 330, 550, 730, 910])
    d.box("WEB", "cl", 1, 0, "Browser", "or mobile app"); d.box("CDN", "ed", 2, 0, "CDN", "static files, cache"); d.box("WAF", "ed", 3, 0, "WAF", "blocks attacks"); d.box("LB", "ed", 4, 0, "Load balancer", "only the edge gets in")
    d.box("CELL", "gw", 1, 1, "Cell router", "picks the cell"); d.box("RL", "gw", 2, 1, "Rate limit", "per tenant, API key"); d.box("TOK", "gw", 3, 1, "Token check", "signature, session"); d.box("GW", "gw", 4, 1, "Gateway", "sets the request ID")
    d.box("BFF", "gw", 1, 2, "BFF", "answer for this app"); d.box("CORE", "sv", 2, 2, "Product core", "business logic"); d.box("PERM", "sv", 3, 2, "Permissions", "may the user do this?"); d.box("AUD", "sv", 4, 2, "Audit log", "who did what")
    d.box("RC", "db", 1, 3, "Cache", "Redis"); d.box("SHR", "db", 2, 3, "Shard router", "by tenant_id"); d.box("POOL", "db", 3, 3, "Connection pool", "per shard"); d.box("P1", "db", 4, 3, "Database shard", "data, audit, outbox")
    d.box("Q", "as", 2, 4, "Queues, workers", "separate pools"); d.box("EVS", "as", 3, 4, "Event stream", "many readers"); d.box("OUT", "as", 4, 4, "Outbox relay", "no event gets lost")
    d.frames.append((26, 496, 1454, 1032, "ONE CELL", 1240))
    m = dict(main=1)
    d.line("WEB", "CDN", 1, **m); d.line("CDN", "WAF", 2, **m); d.line("WAF", "LB", 3, free=1, **m); d.line("LB", "GW", 4, **m); d.line("GW", "TOK", 5, **m); d.line("TOK", "RL", 6, **m); d.line("RL", "CELL", 7, **m); d.line("CELL", "BFF", 8, **m)
    d.line("BFF", "CORE", 9, **m); d.line("CORE", "PERM", 10); d.line("CORE", "RC", 11, via="gap", da=-80); d.line("CORE", "SHR", 13, **m); d.line("SHR", "POOL", 14, **m); d.line("POOL", "P1", 15, **m)
    d.line("CORE", "AUD", 12, pts=[(635, 646), (635, 688), (1295, 688), (1295, 646)]); d.line("P1", "OUT", 16, late=1); d.line("OUT", "EVS", 17, late=1); d.line("EVS", "Q", 18, late=1, free=1)
    d.steps = ["The browser sends the request over HTTPS.", "The CDN answers static files itself and passes on the rest.", "The WAF blocks attacks. The servers accept traffic only from the edge.", "The load balancer picks a healthy gateway instance.",
               "The token is checked: signature, expiry, session.", "The limit counts per tenant and API key, so one customer cannot slow down all others.", "The router looks up which cell the customer belongs to.", "Web and mobile go to the BFF, the public API goes directly to the product core.",
               "The BFF asks the product core and builds the answer.", "The product core checks the permission again, for this user and this tenant.", "Reads try the cache first. The key contains the tenant.", "The audit entry says who, what and when. It is saved together with the data in step 15.", "Writes go to the shard of the tenant.",
               "The pool keeps the number of database connections small.", "One transaction saves the data, the audit entry and the event for the outbox. No audit entry, no change.", "After the commit, the relay reads the outbox.",
               "It publishes the event. It can arrive twice, so readers remember the event ID.", "Emails, webhooks and scans run later, each in its own pool."]
    return d


def payment():
    d = Diagram("flow-payment", "Flow: payment", "From the invoice to the posting in the ledger, including the provider's webhook and what happens on errors.", [160, 340, 520, 700, 880])
    d.box("INV", "mo", 1, 0, "Invoices", "and dunning"); d.box("PAY", "mo", 2, 0, "Payment service", "idempotency key"); d.box("PSP", "ex", 3, 0, "Payment provider", "external"); d.box("WAF", "ed", 4, 0, "Edge, gateway", "same way as all traffic")
    d.box("P1", "db", 1, 1, "Database shard", "payment, outbox"); d.box("SUB", "mo", 3, 1, "Subscriptions", "active, past due"); d.box("HOOK", "gw", 4, 1, "Webhook receiver", "checks signature")
    d.box("OUT", "as", 1, 2, "Outbox relay", "no event gets lost"); d.box("WP", "as", 2, 2, "Payment workers", "own pool"); d.box("QP", "as", 3, 2, "Queue: payments", "goes first"); d.box("INB", "gw", 4, 2, "Webhook inbox", "stored, with event ID")
    d.box("EVS", "as", 1, 3, "Event stream", "many readers"); d.box("LED", "mo", 2, 3, "Ledger", "debits = credits"); d.box("HOLD", "mo", 3, 3, "Held postings", "nothing gets lost"); d.box("ALR", "op", 4, 3, "Alert", "a person looks at it")
    d.box("REP", "ex", 1, 4, "Payout report", "from the provider"); d.box("REC", "mo", 2, 4, "Reconciliation", "every day")
    l = dict(late=1)
    d.line("INV", "PAY", 1); d.line("PAY", "PSP", 2); d.line("PSP", "WAF", 3, **l); d.line("WAF", "HOOK", 4, free=1); d.line("HOOK", "INB", 5); d.line("INB", "QP", 6, **l); d.line("QP", "WP", 7, **l); d.line("WP", "PAY", 8)
    d.line("PAY", "P1", 9, via="gap", da=-80, free=1); d.line("PAY", "SUB", 10, via="gap", da=80); d.line("P1", "OUT", 11, **l); d.line("OUT", "EVS", 12, **l); d.line("EVS", "LED", 13, **l); d.line("LED", "HOLD", 14, both=1, **l); d.line("HOLD", "ALR", 15, **l)
    d.line("REP", "REC", 16, free=1, **l); d.line("REC", "LED", 17); d.line("REC", "HOLD", 18, via="h", seg=1); d.line("REC", "ALR", 19, via="h", seg=1, **l)
    d.steps = ["The invoice is due and starts a payment.", "The payment is first saved as open, then charged with an idempotency key. A second try does not charge twice.", "The provider reports the result later with a signed webhook.", "The webhook passes the edge like all other traffic.",
               "Check the signature, store the event, only then answer 2xx.", "The stored event becomes a job. If the queue is down, the event is still in the inbox.", "Payment workers do nothing else. Virus scans or customer webhooks cannot block them.", "The worker re-reads the status from the provider. The order of webhooks does not matter.",
               "One transaction saves the payment, the audit entry and the event in the outbox.", "In the same transaction, the subscription becomes active or past due.", "The relay reads the outbox after the commit.", "The event goes to all readers. It can arrive twice.",
               "The ledger posts once per event ID. Debits always equal credits.", "If a posting fails, it is held and tried again after the fix. Other accounts go on.", "Every held posting raises an alert.", "The provider's report is compared with our own data.",
               "Payments without a posting are found here.", "The month is closed only when no posting is held.", "Any difference raises an alert. Nobody changes a posting: a correction is a new posting."]
    d.table = [("Where it runs", "Parts of this picture"), ("In the customer's cell", "Invoices, payment service, subscriptions, shard, inbox, queue, workers, outbox relay, event stream"),
               ("Shared by all cells", "Edge, gateway, webhook receiver, ledger, held postings, reconciliation, alerts"), ("Outside", "Payment provider and its payout report")]
    return d


def login():
    d = Diagram("flow-login", "Flow: login and password reset", "Password, second factor, company login, and the reset email that does not get lost.", [160, 340, 520, 700, 880])
    d.box("WEB", "cl", 1, 0, "Browser", "or mobile app"); d.box("GW", "gw", 2, 0, "Edge, gateway", "WAF, limit"); d.box("AUTH", "id", 3, 0, "Auth service", "login, reset, sessions", 276); d.box("BOT", "sx", 4, 0, "Bot check", "checked on the server")
    d.box("IDP", "ex", 1, 1, "Company login", "of the customer"); d.box("SSO", "id", 2, 1, "SSO", "SAML, OIDC, SCIM"); d.box("RR", "db", 4, 1, "Limit counters", "login attempts")
    d.box("TEN", "sv", 1, 2, "Tenants, users", "created and locked"); d.box("RS", "db", 2, 2, "Sessions", "Redis, with expiry"); d.box("MFA", "id", 3, 2, "MFA, passkeys", "second factor"); d.box("AUD", "sv", 4, 2, "Audit log", "every login")
    d.box("QM", "as", 1, 3, "Queue: messages", "own queue"); d.box("OUT", "as", 2, 3, "Outbox relay", "no event gets lost"); d.box("UDB", "id", 3, 3, "Identity DB", "hashes, own outbox")
    d.box("NOT", "as", 1, 4, "Notifications", "own pool"); d.box("MAIL", "ex", 2, 4, "Email", "external")
    d.line("WEB", "GW", 1, main=1, free=1); d.line("GW", "AUTH", 2, main=1); d.boxes["AUTH"]["y"] = 160
    d.line("AUTH", "BOT", 3); d.line("AUTH", "RR", 4); d.line("AUTH", "SSO", 5); d.line("SSO", "IDP", 6, both=1); d.line("SSO", "TEN", 7, via="gap", da=-80); d.line("SSO", "RS", 8, da=-20)
    d.line("AUTH", "MFA", 9, main=1); d.line("MFA", "UDB", 10, main=1); d.line("AUTH", "RS", 11, via="gap", da=-80, db=80); d.line("AUTH", "AUD", 12, via="gap", da=80)
    d.line("UDB", "OUT", 13, late=1); d.line("OUT", "QM", 14, late=1, free=1); d.line("QM", "NOT", 15, late=1); d.line("NOT", "MAIL", 16)
    d.steps = ["The user sends email and password.", "The gateway passes the login to the auth service.", "Human or bot? The answer is verified on the server.", "Attempts are counted per account and per address.",
               "Business customers log in through SSO.", "Their own company login checks the person.", "The customer's directory creates and locks users (SCIM).", "A locked user loses all sessions at once.",
               "After the password is correct, the second factor follows: a passkey or a code.", "The factors are read here. The auth service already checked the password hash here, before step 9.", "A session is created. After a password reset, all old sessions are deleted.", "Every login and every failed attempt is logged.",
               "Password reset: the request is saved together with an outbox entry.", "The relay sends it through the event stream to the message queue in the user's cell.", "If the email provider is down, the job waits and is tried again.", "The reset link is created only when sending. It is never stored in the event."]
    return d


def outage():
    d = Diagram("flow-outage", "Flow: a region fails", "The second region is a warm standby. The switch is a decision, not automatic, and it can cost the last writes.", [160, 330, 500])
    n = [("Alert", "region does not answer"), ("A person decides", "wait or switch?"), ("Lock the old side", "no more writes there"), ("Compare the lag", "per database, with RPO"),
         ("Promote copies", "all databases"), ("Rebuild queues", "replay the outbox"), ("Re-read payments", "from the provider"), ("Test", "login, read, write, pay"),
         ("Switch DNS", "last step of the switch"), ("Watch", "errors, load, cache"), ("Find lost writes", "list, repair, inform"), ("Way back", "planned, same order")]
    area = ("op", "op", "db", "db", "db", "as", "mo", "op", "ed", "op", "db", "op")
    for i, (t, s) in enumerate(n):
        r = i // 4; d.box("N%d" % i, area[i], (4 - i % 4) if r == 1 else i % 4 + 1, r, t, s, n=i + 1)
    for i in range(11): d.line("N%d" % i, "N%d" % (i + 1), main=1, free=1)
    d.steps = ["Several signals must agree. One failed check is not a lost region.", "On call decides with the runbook open: how much data would be lost, how long will the outage last?", "Without this lock, two regions accept writes and the data splits. If the old region does not answer, cut it off from outside.", "Every database can be at a different point. Is one further behind than the RPO allows? Then stop and get approval.",
               "Shards, identity DB, ledger, cell table and webhook inbox. Before this step they are read only.", "Events of the last hours are sent again from the outbox and the webhook inbox. Receivers drop duplicates by event ID.", "Webhooks that were lost do not come back by themselves.", "Only when the tests pass may customers come in.",
               "Now traffic moves. Old DNS answers can stay cached for some time.", "The cache is empty at first, so the databases get more load.", "The old region shows what was not copied. Repair it, compare the ledger, tell affected customers.", "Going back is a planned move at a quiet time, with the same steps."]
    d.table = [("In the second region", "State after the switch"), ("Databases", "Copied asynchronously: the last writes can be missing, each database at its own point"), ("Files", "Copied asynchronously: a database row can point to a file that is not there yet"),
               ("Sessions", "Not copied: users log in again"), ("Event stream and queues", "Not copied: rebuilt from the outbox and the webhook inbox"), ("Cache", "Empty: fills again, limit the load at first"), ("Keys and secrets", "Must exist there before the outage"),
               ("RPO and RTO", "RPO = data you may lose. RTO = time until it works again. Set both yourself and test them at fixed dates")]
    return d


def asynchronous():
    d = Diagram("async", "Async: one pool per kind of work", "A flood of scans or a slow customer server must not delay payments.", [160, 350, 530, 710])
    d.box("P1", "db", 1, 0, "Database shard", "data and outbox"); d.box("OUT", "as", 2, 0, "Outbox relay", "reads after the commit"); d.box("EVS", "as", 3, 0, "Event stream", "many readers"); d.box("R", "mo", 4, 0, "Other readers", "ledger, usage, analytics")
    for i, (q, t, s, w, wt, ws, e, et, es, ea) in enumerate((("QP", "Queue: payments", "goes first", "WP", "Payment workers", "reserved capacity", "PAY", "Payment service", "re-reads the status", "mo"),
            ("QM", "Queue: messages", "reset before invoice", "NOT", "Notifications", "own pool", "MAIL", "Email and SMS", "external", "ex"),
            ("QW", "Queue: webhooks", "to customers", "WHO", "Webhook delivery", "limit per customer", "EGR", "Egress proxy", "blocks internal", "sx"),
            ("QL", "Queue: jobs", "can wait", "WRK", "Job workers", "sandbox, fair share", "OBJ", "Object storage", "files to scan", "db"))):
        d.box(q, "as", i + 1, 1, t, s); d.box(w, "as", i + 1, 2, wt, ws); d.box(e, ea, i + 1, 3, et, es)
        d.line("EVS", q, late=1, **({} if q == "QW" else dict(via="gap"))); d.line(q, w, late=1); d.line(w, e)
    d.line("P1", "OUT", late=1); d.line("OUT", "EVS", late=1); d.line("EVS", "R", late=1, free=1)
    d.steps = ["Every change leaves the database through the outbox, also reset emails and invoices. Nothing is sent directly.", "Each queue has its own workers, its own limits, its own alert on waiting time and its own dead letters.", "Limits per tenant: a customer with a million jobs gets a fair share, not all workers.",
               "Events and jobs can arrive twice. Every receiver remembers the event ID.", "Files are scanned in a sandbox without access to other systems.", "Dead letters go back to their queue only after the cause is fixed."]
    return d


def database():
    d = Diagram("database-scaling", "Database scaling", "Each step only when the one before is no longer enough.", [160, 340, 520])
    d.box("RC", "db", 1, 0, "Cache", "Redis, may evict"); d.box("BAK", "db", 3, 0, "Backup", "separate account"); d.box("REG2", "db", 4, 0, "Second region", "warm standby")
    d.box("CORE", "sv", 1, 1, "Product core", "business logic"); d.box("SHR", "db", 2, 1, "Shard router", "by tenant_id"); d.box("POOL", "db", 3, 1, "Connection pool", "per shard"); d.box("P1", "db", 4, 1, "Shard 1", "primary")
    d.box("BIG", "db", 1, 2, "Dedicated shard", "large customer"); d.box("P2", "db", 2, 2, "Shards 2 to N", "same setup"); d.box("RP1", "db", 3, 2, "Read replicas", "slightly behind"); d.box("SB1", "db", 4, 2, "Standby", "different zone")
    m = dict(main=1)
    d.line("CORE", "RC", t="cache first"); d.line("CORE", "SHR", **m); d.line("SHR", "POOL", **m); d.line("POOL", "P1", **m); d.line("P1", "SB1", t="copy, waits"); d.line("P1", "REG2", t="copy", late=1); d.line("P1", "BAK", via="gap", da=-80, late=1)
    d.line("POOL", "RP1", t="read"); d.line("SHR", "P2", t="others"); d.line("SHR", "BIG", via="gap", da=-80)
    d.steps = ["Order, cheapest first: index and query, connection pool, cache, read replicas, partitions, shards.", "Every shard has its own pool, standby, replicas and backup. Only shard 1 is drawn in full.", "Read your own writes from the primary. Replicas can be behind.",
               "The standby protects against a failed zone, not against a wrong DELETE.", "The backup protects against a wrong DELETE. Only a tested restore counts.", "The copy in the second region runs behind. The last writes can be missing there."]
    return d


ALL = [overview, start_small, request, payment, login, outage, asynchronous, database]


def main(names):
    pairs, bad = {(a, b) for a, b, *_ in mermaid()}, []
    chrome = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    for make in ALL:
        d = make()
        if names and d.name not in names: continue
        bad += d.check(pairs)
        body, h = d.svg()
        out = os.path.join(ROOT, "diagrams", d.name)
        desc = d.lead + " Boxes: " + ", ".join(b["title"] for b in d.boxes.values()) + ". " + " ".join(d.steps)
        with open(out + ".html", "w", encoding="utf-8") as f:
            f.write(PAGE % (esc(d.title), W, W, h, esc(d.title), esc(desc), esc(d.title), esc(d.lead), body))
        if os.path.exists(chrome):
            subprocess.run([chrome, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=2", "--window-size=%d,%d" % (W, h), "--screenshot=" + out + ".png", "file://" + out + ".html"], check=True, stderr=subprocess.DEVNULL)
        else:
            print("PNG not updated: Chrome not found, set CHROME=PATH")
        print("%s: %d boxes, %d lines, %d px high" % (d.name, len(d.boxes), len(d.lines), h))
    print("\n".join(bad))
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
