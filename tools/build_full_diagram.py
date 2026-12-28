#!/usr/bin/env python3
"""Draws diagrams/ultra-saas-full.html (and .png with Chrome) from top to bottom. All connections come from diagrams/ultra-saas.mmd.
Usage: python3 tools/build_full_diagram.py   CHROME=PATH sets the browser. Exit 1 = a box or line does not match the Mermaid source."""
import html, itertools, json, os, re, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "diagrams", "ultra-saas-full")
X0, W, BW, BH = -40, 1800, 250, 96                       # left edge and width of the page, width and height of a box
X = {1: 64, 2: 414, 3: 730, 4: 1046, 5: 1362}          # left edge of the five columns
CX = {k: v + BW // 2 for k, v in X.items()}
G12, G23, G34 = 364, 697, 1013                          # middle of the gaps between the columns
COLORS = {  # area: (line, light background)
    "cl": ("#1d4ed8", "#e3edff"), "ed": ("#0e7490", "#d9f3f8"), "gw": ("#4338ca", "#e6e6ff"), "sv": ("#15803d", "#ddf5e3"),
    "db": ("#7e22ce", "#f1e4ff"), "as": ("#c2410c", "#ffe8d6"), "mo": ("#92620a", "#fdf0c4"), "id": ("#be185d", "#fde2ef"),
    "op": ("#334155", "#e5eaf1"), "sx": ("#b91c1c", "#ffe1e1"), "ex": ("#57534e", "#ebe8e4")}
NAMES = {"cl": "Clients", "ed": "Edge", "gw": "API gateway", "sv": "Core services", "db": "Data and Redis", "as": "Async", "mo": "Money",
         "id": "Identity", "op": "Operations", "sx": "Security", "ex": "Third party"}
R = dict(cl=260, ed=476, gw1=692, gw2=852, sv0=1160, sv1=1320, sv2=1480, db1=1716, db2=1876, as1=2112, as2=2272, as3=2432, as4=2592,
         mo=2828, sh=3110, id1=3346, id2=3506, op1=3742, op2=3902)       # top edge of each row
B = {}
OUTSIDE = {"BAK", "REG2", "LLM", "MAIL", "KSRV"}               # drawn in the cell frame, but not part of the cell: dashed outline


def box(i, area, col, row, title, sub="", step=None, h=BH):
    B[i] = dict(area=area, x=X[col], y=R[row], h=h, title=title, sub=sub, step=step)


for a in [
    ("WEB", "cl", 1, "cl", "Web app", "browser"), ("MOB", "cl", 2, "cl", "Mobile app", "iOS, Android"),
    ("ADM", "cl", 3, "cl", "Admin UI", "for customer admins"), ("PAPI", "cl", 4, "cl", "Partner servers", "public API"),
    ("DNS", "ed", 1, "ed", "DNS", "switch by hand"), ("CDN", "ed", 2, "ed", "CDN", "static files, cache", 1),
    ("WAF", "ed", 3, "ed", "WAF", "DDoS, bot protection", 2), ("ORI", "sx", 4, "ed", "Origin protection", "only the edge gets in", 3),
    ("LB", "ed", 5, "ed", "Load balancer", "TLS, health checks", 4),
    ("CMAP", "gw", 1, "gw1", "Cell table", "tenant, cell, region"), ("CELL", "gw", 2, "gw1", "Cell router", "picks the cell", 8),
    ("RL", "gw", 3, "gw1", "Rate limit", "per tenant, API key", 7), ("TOK", "gw", 4, "gw1", "Token check", "signature, session", 6),
    ("GW", "gw", 5, "gw1", "Gateway", "routing, request ID", 5),
    ("RR", "db", 3, "gw2", "Limit counters", "Redis, own instance"), ("RS", "db", 4, "gw2", "Sessions", "Redis, with expiry"),
    ("HOOK", "gw", 5, "gw2", "Webhook receiver", "signature, duplicates"),
    ("TEN", "sv", 1, "sv0", "Tenants", "and users"), ("BFF", "gw", 2, "sv0", "BFF", "web and mobile", 9),
    ("AUD", "sv", 1, "sv1", "Audit log", "append-only table"), ("CORE", "sv", 2, "sv1", "Product core", "business logic", 10, 256),
    ("AIS", "sv", 3, "sv1", "AI service", "budget, timeout"), ("FIL", "sv", 4, "sv1", "File service", "signed URLs"),
    ("SEA", "sv", 5, "sv1", "Search service", "tenant filter"),
    ("PERM", "sv", 1, "sv2", "Permissions", "roles, policies"), ("LLM", "ex", 3, "sv2", "AI provider", "external"),
    ("OBJ", "db", 4, "sv2", "Object storage", "files"), ("IDX", "db", 5, "sv2", "Search index", "per tenant"),
    ("RC", "db", 1, "db1", "Cache", "Redis, may evict"), ("SHR", "db", 2, "db1", "Shard router", "by tenant_id", 11),
    ("POOL", "db", 3, "db1", "Connection pool", "per shard", 12), ("P1", "db", 4, "db1", "Shard 1", "primary, outbox", 13),
    ("SB1", "db", 5, "db1", "Standby", "different zone"),
    ("BIG", "db", 1, "db2", "Dedicated shard", "large customer"), ("P2", "db", 2, "db2", "Shards 2 to N", "same setup"),
    ("RP1", "db", 3, "db2", "Read replicas", "read only"), ("BAK", "db", 4, "db2", "Backup", "separate account"),
    ("REG2", "db", 5, "db2", "Second region", "warm standby"),
    ("CRON", "as", 1, "as1", "Scheduler", "scheduled jobs"), ("EVS", "as", 3, "as1", "Event stream", "many readers"),
    ("OUT", "as", 4, "as1", "Outbox relay", "no event gets lost"),
    ("QL", "as", 1, "as2", "Queue: jobs", "can wait"), ("QM", "as", 2, "as2", "Queue: messages", "reset, invoice"),
    ("QW", "as", 3, "as2", "Queue: webhooks", "to customers"), ("QP", "as", 4, "as2", "Queue: payments", "goes first"),
    ("INB", "gw", 5, "as2", "Webhook inbox", "stored, with event ID"),
    ("WRK", "as", 1, "as3", "Job workers", "own pool, limits"), ("NOT", "as", 2, "as3", "Notifications", "own pool, limits"),
    ("WHO", "as", 3, "as3", "Webhook delivery", "own pool, limits"), ("WP", "as", 4, "as3", "Payment workers", "own pool, limits"),
    ("DLQ", "as", 5, "as3", "Dead letters", "one per queue"),
    ("MAIL", "ex", 2, "as4", "Email and SMS", "external"), ("EGR", "sx", 3, "as4", "Egress proxy", "blocks internal"),
    ("KSRV", "ex", 4, "as4", "Customer server", "external"),
    ("MET", "mo", 2, "mo", "Metering", "counts usage"), ("INV", "mo", 3, "mo", "Invoices", "and dunning"),
    ("SUB", "mo", 4, "mo", "Subscriptions", "plans, state machine"), ("PAY", "mo", 5, "mo", "Payment service", "idempotency key"),
    ("DWH", "db", 1, "sh", "Data warehouse", "analytics"), ("HOLD", "mo", 2, "sh", "Held postings", "stored, alert, retry"),
    ("LED", "mo", 3, "sh", "Ledger", "debits = credits"), ("REC", "mo", 4, "sh", "Reconciliation", "with the provider"),
    ("PSP", "ex", 5, "sh", "Payment provider", "external"),
    ("RET", "sv", 1, "id1", "Retention rules", "limit per data type"), ("PRIV", "sv", 1, "id2", "Privacy service", "delete and export"),
    ("IDP", "ex", 2, "id1", "Company login", "of the customer"), ("SSO", "id", 3, "id1", "SSO", "SAML, OIDC, SCIM"),
    ("AUTH", "id", 4, "id1", "Auth service", "login, reset"), ("BOT", "sx", 5, "id1", "Bot check", "human or bot?"),
    ("SUPP", "sx", 2, "id2", "Support access", "time-limited, logged"), ("UDB", "id", 3, "id2", "Identity DB", "own outbox, standby"),
    ("MFA", "id", 4, "id2", "MFA, passkeys", "second factor"), ("JWKS", "id", 5, "id2", "Public keys", "JWKS"),
    ("CICD", "op", 1, "op1", "CI/CD", "canary, cell by cell"), ("FLAG", "op", 2, "op1", "Feature flags", "on or off"),
    ("OTEL", "op", 3, "op1", "Telemetry", "collects signals"), ("SIEM", "sx", 4, "op1", "Attack detection", "rules on logs"),
    ("SEC", "op", 5, "op1", "Secret manager", "rotation"),
    ("SCAN", "sx", 1, "op2", "Supply chain", "packages, secrets"), ("OBS", "op", 3, "op2", "Logs, metrics", "and traces"),
    ("ALR", "op", 4, "op2", "SLO alerts", "on call"), ("DRP", "op", 2, "op2", "Failover runbook", "RPO, RTO, order"),
    ("KMS", "sx", 5, "op2", "Key service", "KMS, encryption"),
]:
    box(*a)


def T(i): return B[i]["y"]
def M(i): return B[i]["y"] + BH // 2
def E(i): return B[i]["y"] + B[i]["h"]
def L(i): return B[i]["x"]
def RT(i): return B[i]["x"] + BW


def side(a, b, **k):
    """Straight horizontal line between neighbours."""
    y = M(b) if a == "CORE" else M(a)
    return (a, b, [(RT(a), y), (L(b), y)] if L(a) < L(b) else [(L(a), y), (RT(b), y)], k)


def down(a, b, **k):
    x = L(a) + BW // 2
    return (a, b, [(x, E(a)), (x, T(b))], k)


C = lambda i, d=0: L(i) + BW // 2 + d
main, late = dict(main=1), dict(late=1)
LANE1, LANE2, LEFT = 1684, 1714, -6                      # right margin: webhooks, login; left margin: provider webhook
BUS = 2240                                               # the event stream feeds all queues, usage, ledger and warehouse from here


def branch(b, d=0):
    return ("EVS", b, [(C("EVS"), BUS), (C(b, d), BUS), (C(b, d), T(b))], dict(late=1))


LINES = [
    ("CL", "DNS", [(CX[1], 372), (CX[1], T("DNS"))], dict(t="look up", at=(CX[1] + 12, 406))), ("CL", "CDN", [(CX[2], 372), (CX[2], T("CDN"))], dict(t="HTTPS", main=1, at=(CX[2] + 12, 406))),
    side("CDN", "WAF", **main), side("WAF", "ORI", **main), side("ORI", "LB", **main), down("LB", "GW", **main),
    side("GW", "TOK", **main), side("TOK", "RL", **main), side("RL", "CELL", **main), down("CELL", "BFF", t="web, mobile", main=1),
    down("BFF", "CORE", main=1), down("CORE", "SHR", t="read, write", main=1), side("SHR", "POOL", **main), side("POOL", "P1", **main),
    side("CELL", "CMAP"), down("RL", "RR", t="count"), down("TOK", "RS", t="valid?"), down("GW", "HOOK", t="webhooks"), side("BFF", "TEN"),
    ("CELL", "CORE", [(C("CELL", -90), E("CELL")), (C("CELL", -90), 820), (G12 + 12, 820), (G12 + 12, 1290), (C("CORE", -90), 1290), (C("CORE", -90), T("CORE"))],
     dict(main=1, t="public API", at=(G12, 950), anchor="end")),
    ("BFF", "FIL", [(RT("BFF"), M("BFF")), (C("FIL"), M("BFF")), (C("FIL"), T("FIL"))], dict(t="files", at=(C("FIL") + 12, 1290), anchor="start")),
    ("BFF", "SEA", [(RT("BFF"), M("BFF")), (C("SEA"), M("BFF")), (C("SEA"), T("SEA"))], dict(t="search", at=(C("SEA") + 12, 1290), anchor="start")),
    ("PERM", "AUD", [(C("PERM"), T("PERM")), (C("PERM"), E("AUD"))], dict(t="role changes", at=(C("PERM") + 12, 1453))), down("TEN", "AUD", t="user changes"),
    side("CORE", "AUD"), side("CORE", "PERM"), side("CORE", "AIS"), down("AIS", "LLM", t="ask"), down("FIL", "OBJ", t="store"), down("SEA", "IDX", t="find"),
    ("CORE", "RC", [(C("CORE", -80), E("CORE")), (C("CORE", -80), 1644), (G12, 1644), (G12, M("RC")), (RT("RC"), M("RC"))], dict(t="cache first", at=(G12 - 12, 1638), anchor="end")),
    side("P1", "SB1"), down("SHR", "P2", t="others"), down("POOL", "RP1", t="read"), down("P1", "BAK", t="back up", late=1),
    ("SHR", "BIG", [(C("SHR", -80), E("SHR")), (C("SHR", -80), 1844), (C("BIG"), 1844), (C("BIG"), T("BIG"))], dict(t="large customer", at=(C("BIG") + 12, 1837), anchor="start")),
    ("P1", "REG2", [(C("P1", 90), E("P1")), (C("P1", 90), 1844), (C("REG2"), 1844), (C("REG2"), T("REG2"))], dict(late=1, t="copy", at=(C("REG2") - 12, 1837), anchor="end")),
    ("P1", "OUT", [(C("P1", -90), E("P1")), (C("P1", -90), 1844), (G34, 1844), (G34, 2024), (C("OUT"), 2024), (C("OUT"), T("OUT"))], dict(late=1, t="changes", at=(C("OUT") + 12, 2086), anchor="start")),
    side("OUT", "EVS", **late), ("EVS", "QW", [(C("EVS"), E("EVS")), (C("EVS"), T("QW"))], dict(late=1)), branch("QL", 60), branch("QM"), branch("QP"),
    down("CRON", "QL", **late),
    ("EVS", "MET", [(C("EVS"), BUS), (G12, BUS), (G12, M("MET")), (L("MET"), M("MET"))], dict(late=1, t="usage", at=(G12 - 12, M("MET") + 6), anchor="end")),
    ("EVS", "LED", [(G12, M("MET")), (G12, 3030), (C("LED"), 3030), (C("LED"), T("LED"))], dict(late=1, t="postings", at=(C("LED") + 12, 3094), anchor="start")),
    ("EVS", "DWH", [(G12, 3030), (G12, M("DWH")), (RT("DWH"), M("DWH"))], dict(late=1)),
    ("HOOK", "INB", [(RT("HOOK"), M("HOOK")), (LANE1, M("HOOK")), (LANE1, M("INB")), (RT("INB"), M("INB"))], {}),
    side("INB", "QP", **late), down("QL", "WRK", **late), down("QM", "NOT", **late), down("QW", "WHO", **late), down("QP", "WP", **late), side("WP", "DLQ", late=1, t="same for all four queues", at=(CX[5], 2414), anchor="middle"),
    down("NOT", "MAIL"), down("WHO", "EGR"), side("EGR", "KSRV"),
    ("WP", "PAY", [(C("WP", 90), E("WP")), (C("WP", 90), 2560), (C("PAY"), 2560), (C("PAY"), T("PAY"))], dict(t="payment", at=(C("PAY") + 12, 2650), anchor="start")),
    side("MET", "INV"), side("SUB", "INV"), side("PAY", "SUB"), down("PAY", "PSP", t="charge", at=(C("PAY") + 12, 3094)), side("REC", "PSP"), side("REC", "LED"), side("LED", "HOLD", both=1, late=1),
    ("INV", "PAY", [(C("INV", 60), E("INV")), (C("INV", 60), 2954), (C("PAY", -80), 2954), (C("PAY", -80), E("PAY"))], dict(t="collect", at=(C("SUB"), 2947), anchor="middle")),
    ("PSP", "WAF", [(C("PSP"), E("PSP")), (C("PSP"), 3242), (LEFT, 3242), (LEFT, 615), (C("WAF"), 615), (C("WAF"), E("WAF"))], dict(late=1, t="payment webhook", at=(LEFT + 60, 608), anchor="start")),
    down("RET", "PRIV", t="expired"),
    ("GW", "AUTH", [(RT("GW"), M("GW")), (LANE2, M("GW")), (LANE2, 3270), (C("AUTH"), 3270), (C("AUTH"), T("AUTH"))], dict(t="login", at=(C("AUTH") + 12, 3330), anchor="start")),
    side("AUTH", "BOT"), side("AUTH", "SSO"), side("SSO", "IDP", both=1), down("AUTH", "MFA", t="code"), side("MFA", "UDB"),
    ("AUTH", "UDB", [(C("AUTH", -90), E("AUTH")), (C("AUTH", -90), 3474), (C("UDB"), 3474), (C("UDB"), T("UDB"))], dict(t="password hash", at=(C("UDB") - 12, 3482), anchor="end")),
    ("AUTH", "JWKS", [(C("AUTH", 90), E("AUTH")), (C("AUTH", 90), 3474), (C("JWKS"), 3474), (C("JWKS"), T("JWKS"))], dict(late=1, t="publishes", at=(C("JWKS") + 12, 3482), anchor="start")),
    down("CICD", "SCAN", t="before release"), down("OTEL", "OBS", t="save", late=1), side("OBS", "ALR"), down("SIEM", "ALR", late=1), down("SEC", "KMS", t="key"),
    ("ALR", "DRP", [(C("ALR"), E("ALR")), (C("ALR"), 4022), (C("DRP"), 4022), (C("DRP"), E("DRP"))], dict(t="region down: a person decides", at=(C("OBS"), 4016), anchor="middle")),
]
FRAME = (18, 1040, 1658, 2992)                           # one cell
def rect(y1, y2, x1=40, x2=1636): return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


BANDS = [  # area, title, outline
    ("cl", "CLIENTS", rect(210, 372)), ("ed", "EDGE", rect(426, 588)), ("gw", "API GATEWAY, MULTIPLE ZONES", rect(642, 964)),
    ("sv", "CORE SERVICES", rect(1110, 1592)), ("db", "DATABASE, CACHE", rect(1666, 1988)), ("as", "ASYNC", rect(2062, 2704)), ("mo", "BILLING", rect(2778, 2968)),
    ("mo", "SHARED BY ALL CELLS", rect(3060, 3222)), ("sv", "PRIVACY", rect(3296, 3618, 40, 338)), ("id", "IDENTITY", rect(3296, 3618, 390)), ("op", "OPERATIONS", rect(3692, 4040)),
]


def mermaid():
    """All connections of the Mermaid source as (from, to, text, runs later)."""
    out = []
    for line in open(os.path.join(ROOT, "diagrams", "ultra-saas.mmd"), encoding="utf-8"):
        m = re.match(r"\s*([\w &]+?)\s*(<-->|-\.->|==>|-->)\|([^|]*)\|\s*([\w &]+?)\s*$", line)
        if m:
            for a, b in itertools.product(m[1].split(" & "), m[4].split(" & ")):
                out.append((a, b, m[3], int(m[2] == "-.->")))
    return out


def segments(p):
    return list(zip(p, p[1:]))


def check(edges):
    """Finds wrong lines. The one allowed crossing: BFF to tenants and the path of the public API."""
    bad, pairs = [], {(a, b) for a, b, *_ in edges}
    for a, b, p, k in LINES:
        if a != "CL" and (a, b) not in pairs: bad.append("line %s to %s is not in the Mermaid source" % (a, b))
        for (x1, y1), (x2, y2) in segments(p):
            if x1 != x2 and y1 != y2: bad.append("slanted line %s to %s" % (a, b))
            for i, n in B.items():
                if min(x1, x2) < n["x"] + BW and max(x1, x2) > n["x"] and min(y1, y2) < n["y"] + n["h"] and max(y1, y2) > n["y"]:
                    bad.append("line %s to %s runs through %s" % (a, b, i))
    for l, m in itertools.combinations(LINES, 2):
        for ((ax, ay), (bx, by)), ((cx, cy), (dx, dy)) in itertools.product(segments(l[2]), segments(m[2])):
            hit = max(min(ax, bx), min(cx, dx)) <= min(max(ax, bx), max(cx, dx)) and max(min(ay, by), min(cy, dy)) <= min(max(ay, by), max(cy, dy))
            if hit and {l[1], m[1]} != {"TEN", "CORE"} and l[0] != m[0]: bad.append("lines cross: %s to %s and %s to %s" % (l[0], l[1], m[0], m[1]))
            elif hit and l[0] not in ("BFF", "EVS") and {l[1], m[1]} != {"TEN", "CORE"}: bad.append("lines touch: %s to %s and %s" % (l[0], l[1], m[1]))
    ids = {i for a, b, *_ in edges for i in (a, b)}
    if ids ^ set(B): bad.append("boxes differ from the Mermaid source: %s" % sorted(ids ^ set(B)))
    return bad


def path(p, r=12):
    d = "M%d %d" % p[0]
    for (x0, y0), (x1, y1), (x2, y2) in zip(p, p[1:], p[2:]):
        s = lambda a, b: (b > a) - (b < a)
        q = min(r, (abs(x1 - x0) + abs(y1 - y0)) / 2, (abs(x2 - x1) + abs(y2 - y1)) / 2)
        d += "L%g %gQ%d %d %g %g" % (x1 - q * s(x0, x1), y1 - q * s(y0, y1), x1, y1, x1 + q * s(x1, x2), y1 + q * s(y1, y2))
    return d + "L%d %d" % p[-1]


def svg():
    o, esc = [], html.escape
    x1, y1, x2, y2 = FRAME
    o.append('<rect x="%d" y="%d" width="%d" height="%d" rx="14" fill="#f8fafc" stroke="#0b1220" stroke-width="5" stroke-dasharray="18 10"/>' % (x1, y1, x2 - x1, y2 - y1))
    o.append('<rect x="%d" y="%d" width="306" height="44" rx="8" fill="#0b1220"/><text x="%d" y="%d" fill="#fff" font-size="24" font-weight="800">ONE CELL, 1 OF N</text>' % (x1, y1, x1 + 20, y1 + 31))
    for n, t in enumerate(("Every cell has its own copy of the boxes in this frame.", "Boxes with a dashed outline are outside the cell.")):
        o.append('<text x="760" y="%d" font-size="22" font-weight="600" fill="#0b1220">%s</text>' % (y1 + 30 + 28 * n, t))
    for area, title, pts in BANDS:
        c, light = COLORS[area]
        o.append('<path d="%sZ" fill="%s" stroke="%s" stroke-width="2" stroke-linejoin="round"/>' % (path(pts, 0).replace("Q", "L"), light, c))
        x, y = pts[0]
        o.append('<rect x="%d" y="%d" width="%d" height="34" fill="%s"/><text x="%d" y="%d" fill="#fff" font-size="19" font-weight="700" letter-spacing=".6">%s</text>' % (x, y, 32 + 12.6 * len(title), c, x + 16, y + 24, title))
    for a, b, p, k in sorted(LINES, key=lambda l: bool(l[3].get("main"))):
        cls = "m" if k.get("main") else "s" if k.get("late") else "n"
        o.append('<path class="e %s" data-from="%s" data-to="%s" d="%s" marker-end="url(#%s)"%s/>' % (cls + "l", a, b, path(p), cls, ' marker-start="url(#n)"' if k.get("both") else ""))
        if k.get("t"):
            (x, y), anchor = k.get("at", (p[0][0] + 12, (p[0][1] + p[-1][1]) // 2 + 4)), k.get("anchor", "start")
            o.append('<text class="t" x="%d" y="%d" text-anchor="%s">%s</text>' % (x, y, anchor, esc(k["t"])))
    for i, n in B.items():
        c, light = COLORS[n["area"]]; x, y, h = n["x"], n["y"], n["h"]; hero = i == "CORE"; mid = y + h // 2
        o.append('<g class="b" data-id="%s" tabindex="0" role="button" aria-label="%s"><rect x="%d" y="%d" width="%d" height="%d" rx="10" fill="%s" stroke="%s" stroke-width="3"%s/>' % (i, esc(n["title"]), x, y, BW, h, c if hero else "#fff", c, ' stroke-dasharray="10 7"' if i in OUTSIDE else ""))
        if not hero: o.append('<path d="M%d %dh-4a9 9 0 0 0 -9 9v%da9 9 0 0 0 9 9h4z" fill="%s"/>' % (x + 13, y, h - 18, c))
        o.append('<text x="%d" y="%d" font-size="25" font-weight="700" fill="%s">%s</text><text x="%d" y="%d" font-size="19" fill="%s">%s</text>' % (x + 25, mid - 4, "#fff" if hero else "#0b1220", esc(n["title"]), x + 25, mid + 25, "#fff" if hero else "#334155", esc(n["sub"])))
        if n["step"]:
            o.append('<circle cx="%d" cy="%d" r="19" fill="#0b1220" stroke="#fff" stroke-width="3"/><text x="%d" y="%d" text-anchor="middle" font-size="20" font-weight="700" fill="#fff">%d</text>' % (x + BW - 12, y + 4, x + BW - 12, y + 11, n["step"]))
        o.append("</g>")
    y = 4100
    for x, cls, text in ((40, "m", "main path, numbers 1 to 13"), (480, "n", "caller waits"), (770, "s", "runs later")):
        o.append('<path class="%sl" d="M%d %dh70" marker-end="url(#%s)"/><text x="%d" y="%d" font-size="22" fill="#0b1220">%s</text>' % (cls, x, y, cls, x + 86, y + 7, text))
    x, y = 40, 4146
    for k, name in NAMES.items():
        if x > 1500: x, y = 40, y + 42
        o.append('<rect x="%d" y="%d" width="28" height="28" rx="6" fill="%s"/><text x="%d" y="%d" font-size="22" fill="#0b1220">%s</text>' % (x, y - 21, COLORS[k][0], x + 40, y, name))
        x += 270
    o.append('<text x="40" y="4240" font-size="21" fill="#334155">A box has the color of its own area, even inside another area. Red boxes are protection. Dashed outline = outside the cell.</text>')
    return "".join(o)


NOTE = [
    "Not drawn, to keep it readable (click a box in the HTML file):",
    "CI/CD rolls out cell by cell, shared services zone by zone. All services send telemetry. Support access works through the BFF and the permissions.",
    "Changes to subscriptions, refunds and releases also go to the audit log. Every queue has its own dead letters. Failed jobs go back to their queue after the fix.",
    "The privacy service deletes in databases, files, search, cache, warehouse and at providers, and again after a restore.",
    "Backup and second region are outside the cell and also cover ledger, identity DB and files. The identity DB has its own outbox.",
    "Second region: sessions, stream and queues are not copied. Users log in again, events are replayed from the outbox, payments are re-read from the provider.",
]
PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Ultra-SaaS: full architecture</title>
<!-- Generated by tools/build_full_diagram.py. Do not edit by hand. -->
<style>
body{margin:0;background:#fff;color:#0b1220;font-family:"Helvetica Neue",Helvetica,Arial,sans-serif}svg{display:block;width:100%%;max-width:%dpx;height:auto;margin:0 auto}
.ml,.nl,.sl{fill:none}.ml{stroke:#0b1220;stroke-width:7}.nl{stroke:#475569;stroke-width:2.6}.sl{stroke:#475569;stroke-width:2.6;stroke-dasharray:9 7}
.t{font-size:19px;font-weight:600;fill:#1e293b}
.b{cursor:pointer;outline:none}.b:focus-visible rect{stroke-width:6}
.pick .b{opacity:.2}.pick .b.on,.pick .b.nb{opacity:1}.pick .b.on rect{stroke-width:7}.pick .e,.pick .t{opacity:.1}.pick .e.on{opacity:1}
aside{position:fixed;right:16px;top:16px;width:320px;max-width:calc(100vw - 32px);box-sizing:border-box;max-height:calc(100vh - 32px);overflow:auto;background:#fff;border:2px solid #0b1220;border-radius:12px;padding:16px;font-size:16px;line-height:1.4}
aside h2{margin:0 0 8px;font-size:22px}aside h3{margin:14px 0 4px;font-size:16px}aside ul{margin:0;padding-left:18px}aside button{float:right;font:inherit;padding:6px 12px;cursor:pointer}
</style></head><body>
<svg viewBox="%d 0 %d %d" role="group" aria-label="Full architecture, 83 boxes from the clients at the top to operations at the bottom">
<defs><marker id="m" markerWidth="4.2" markerHeight="4.2" refX="3.4" refY="2.1" orient="auto"><path d="M0 0L4.2 2.1L0 4.2z" fill="#0b1220"/></marker>
<marker id="n" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto-start-reverse"><path d="M0 0L7 3.5L0 7z" fill="#475569"/></marker>
<marker id="s" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0L7 3.5L0 7z" fill="#475569"/></marker></defs>
<rect x="-40" width="100%%" height="100%%" fill="#fff"/>
<text x="40" y="88" font-size="56" font-weight="800" fill="#0b1220">Ultra-SaaS: full architecture</text>
<text x="40" y="136" font-size="27" fill="#334155">Read from top to bottom. Follow the numbers 1 to 13: one request from the CDN to the database.</text>
<text x="40" y="174" font-size="22" fill="#334155">A map for learning, not a building plan for a small SaaS. In the HTML file: click a box to see all its connections.</text>
%s</svg><aside hidden aria-live="polite"></aside>
<script>const A=%s,N=%s,S=document.querySelector('svg'),I=document.querySelector('aside');
function clr(){S.classList.remove('pick');S.querySelectorAll('.on,.nb').forEach(e=>e.classList.remove('on','nb'));I.hidden=true}
function add(tag,text,to){const e=document.createElement(tag);e.textContent=text;to.append(e);return e}
function pick(id){clr();S.classList.add('pick');const o=A.filter(e=>e[0]===id),i=A.filter(e=>e[1]===id),nb=new Set([...o.map(e=>e[1]),...i.map(e=>e[0])]);
S.querySelectorAll('.b').forEach(n=>{if(n.dataset.id===id)n.classList.add('on');else if(nb.has(n.dataset.id))n.classList.add('nb')});
S.querySelectorAll('.e').forEach(e=>{const f=e.dataset.from,t=e.dataset.to;if(f===id||t===id||(f==='CL'&&A.some(a=>a[0]===id&&a[1]===t&&['WEB','MOB','ADM','PAPI'].includes(id))))e.classList.add('on')});
I.textContent='';add('button','Close',I).onclick=clr;add('h2',N[id],I);
for(const[t,l,k]of[['Goes to',o,1],['Comes from',i,0]]){if(!l.length)continue;add('h3',t+' ('+l.length+')',I);const u=add('ul','',I);for(const e of l)add('li',N[e[k]]+': '+e[2]+(e[3]?' (runs later)':''),u)}I.hidden=false}
S.onclick=e=>{const n=e.target.closest('.b');n?pick(n.dataset.id):clr()};S.onkeydown=e=>{const n=e.target.closest('.b');if(n&&(e.key==='Enter'||e.key===' ')){e.preventDefault();pick(n.dataset.id)}};
addEventListener('keydown',e=>{if(e.key==='Escape')clr()});</script></body></html>
"""


def main_():
    edges, H = mermaid(), 4460
    bad = check(edges)
    print("%d boxes, %d lines, %d connections in the Mermaid source" % (len(B), len(LINES), len(edges)))
    notes = "".join('<text x="40" y="%d" font-size="21" font-weight="%d" fill="#334155">%s</text>' % (4284 + 30 * n, 700 if n == 0 else 400, t) for n, t in enumerate(NOTE))
    with open(OUT + ".html", "w", encoding="utf-8") as f:
        f.write(PAGE % (W, X0, W, H, svg() + notes, json.dumps(edges, ensure_ascii=False, separators=(",", ":")), json.dumps({i: n["title"] for i, n in B.items()}, separators=(",", ":"))))
    chrome = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if os.path.exists(chrome):
        subprocess.run([chrome, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=2", "--window-size=%d,%d" % (W, H), "--screenshot=" + OUT + ".png", "file://" + OUT + ".html"], check=True, stderr=subprocess.DEVNULL)
    else:
        print("PNG not updated: Chrome not found, set CHROME=PATH")
    print("\n".join(bad))
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main_())
