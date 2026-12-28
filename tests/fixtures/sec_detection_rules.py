"""Alert rules over audit, login and WAF events (one JSON object per line).
Fields: t (seconds), event, optional account, ip, tenant, who, count, planned, source, sensitive.
The thresholds are starting values (own choice, not taken from a source): tune them to your own normal level."""
import json
from collections import defaultdict, deque

IMMEDIATE = {  # a single event is enough: (severity, action)
    "honeytoken_used": ("critical", "Lock the place where the token was found, determine the scope"),
    "emergency_access": ("high", "Confirm the reason with a second person"),
    "audit_disabled": ("critical", "Turn the log back on, document the gap"),
    "admin_role_granted": ("high", "Compare the grant with the ticket, otherwise revoke it"),
    "mfa_disabled": ("high", "Ask the account owner through a second channel"),
    "token_reused": ("high", "Revoke the token family"),
    "disabled_account_used": ("critical", "Lock the account, rotate all credentials"),
}


class Good:
    WINDOW = 600

    def __init__(self, start=0, sources=("audit", "login", "waf")):
        self.account, self.ip, self.export, self.waf = (defaultdict(deque) for _ in range(4))
        self.all, self.last, self.reported, self.alerts = deque(), {q: start for q in sources}, {}, []

    def alert(self, t, rule, key, severity, action):
        k = (rule, key)
        if t - self.reported.get(k, -10 ** 9) >= 3600:         # same cause at most once per hour
            self.reported[k] = t
            self.alerts.append({"t": t, "rule": rule, "key": key, "severity": severity, "to": "on-call", "action": action})

    def fresh(self, d, t, length=None):
        while d and d[0][0] <= t - (length or self.WINDOW): d.popleft()
        return d

    def event(self, e):
        t, kind, account, ip = e["t"], e["event"], e.get("account", ""), e.get("ip", "")
        self.last[e.get("source", "audit")] = t
        if kind in IMMEDIATE and not (kind == "admin_role_granted" and e.get("planned")):
            self.alert(t, kind, account or e.get("who", ""), *IMMEDIATE[kind])
        if kind == "login_failed":
            for d in (self.account[account], self.ip[ip], self.all): d.append((t, account, ip))
            if len(self.fresh(self.account[account], t)) >= 10:
                self.alert(t, "guessing_one_account", account, "medium", "Throttle the account, inform its owner")
            if len({x[1] for x in self.fresh(self.ip[ip], t)}) >= 10:
                self.alert(t, "many_accounts_one_ip", ip, "high", "Throttle the IP, check the hits")
            if len({x[1] for x in self.fresh(self.all, t)}) >= 50:
                self.alert(t, "distributed_login_wave", "total", "high", "Tighten the bot check, review successful logins")
        if kind == "login_ok" and len(self.fresh(self.account[account], t)) >= 5:
            self.alert(t, "success_after_failures", account, "high", "Revoke sessions, ask the account owner")
        if kind == "export" and not e.get("planned"):   # planned exports do not count toward the sum
            d = self.export[(e.get("tenant"), e.get("who"))]; d.append((t, e.get("count", 1)))
            if sum(z for _, z in self.fresh(d, t, 3600)) > 10000:
                self.alert(t, "mass_export", "%s/%s" % (e.get("tenant"), e.get("who")), "critical", "End the session, measure the outflow")
        if kind == "waf_block": self.waf[ip].append((t,))
        if kind == "request_ok" and e.get("sensitive") and len(self.fresh(self.waf[ip], t)) >= 20:
            self.alert(t, "hit_after_waf_blocks", ip, "high", "Read the request in the app log, look for the gap in the code")

    def clock(self, t):                          # runs independently of events
        for q, l in self.last.items():
            if t - l >= 900: self.alert(t, "source_silent", q, "high", "Check the log path, document the gap")

    def show(self, a):                           # neutralize line breaks from untrusted values
        return " ".join("%s=%s" % (k, json.dumps(v, ensure_ascii=False)) for k, v in a.items())


class Bad(Good):
    """Only one rule: 3 failures per account. No grouping, no silence detection, raw text."""
    def event(self, e):
        if e["event"] == "login_failed":
            self.account[e["account"]].append((e["t"],))
            if len(self.account[e["account"]]) >= 3:
                self.alerts.append({"t": e["t"], "rule": "login_failed", "key": e["account"]})

    def clock(self, t): pass

    def show(self, a):
        return " ".join("%s=%s" % x for x in a.items())
