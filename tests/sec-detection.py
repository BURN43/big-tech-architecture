#!/usr/bin/env python3
"""Check alert rules: is the attack reported, and does normal operation stay silent?
  sec-detection.py selftest
  sec-detection.py file EVENTS.jsonl [END_SECONDS]   (apply the sample rules to your own, renamed fields)"""
import json, os, sys
from sec_helpers import HERE, Check, selftest, unclear

sys.path.insert(0, os.path.join(HERE, "fixtures"))
import sec_detection_rules as R

F = lambda t, account, ip="198.51.100.1": {"t": t, "event": "login_failed", "account": account, "ip": ip, "source": "login"}
ATTACKS = {
    "guessing_one_account": [F(i * 5, "u1", "198.51.100.%d" % i) for i in range(10)],
    "many_accounts_one_ip": [F(i * 5, "u%d" % i) for i in range(10)],
    "distributed_login_wave": [F(i * 5, "u%d" % i, "198.51.100.%d" % i) for i in range(50)],
    "success_after_failures": [F(i, "u1") for i in range(5)] + [{"t": 9, "event": "login_ok", "account": "u1", "source": "login"}],
    "mass_export": [{"t": i, "event": "export", "tenant": "a", "who": "u1", "count": 2001} for i in range(5)],
    "hit_after_waf_blocks": [{"t": i, "event": "waf_block", "ip": "198.51.100.9", "source": "waf"} for i in range(20)] +
                            [{"t": 30, "event": "request_ok", "ip": "198.51.100.9", "sensitive": True}],
}
ATTACKS.update({k: [{"t": 1, "event": k, "account": "u1"}] for k in R.IMMEDIATE})
NORMAL = {
    "three typos, then correct": [F(i * 9, "u1") for i in range(3)] + [{"t": 40, "event": "login_ok", "account": "u1"}],
    "typos spread over the day": [F(i * 700, "u1") for i in range(12)],
    "office with shared IP": [F(i * 200, "u%d" % (i % 9)) for i in range(20)],
    "planned export": [{"t": 1, "event": "export", "tenant": "a", "who": "job", "count": 50000, "planned": True}],
    "small export after a planned one": [{"t": 1, "event": "export", "tenant": "a", "who": "job", "count": 50000, "planned": True},
                                         {"t": 9, "event": "export", "tenant": "a", "who": "job", "count": 1}],
    "harmless request after WAF blocks": [{"t": i, "event": "waf_block", "ip": "198.51.100.9", "source": "waf"} for i in range(20)] +
                                         [{"t": 30, "event": "request_ok", "ip": "198.51.100.9", "sensitive": False}],
    "small exports": [{"t": i * 400, "event": "export", "tenant": "a", "who": "u1", "count": 1000} for i in range(20)],
    "planned role grant": [{"t": 1, "event": "admin_role_granted", "account": "u2", "planned": True}],
    "WAF only blocks": [{"t": i, "event": "waf_block", "ip": "198.51.100.9", "source": "waf"} for i in range(200)],
}


def replay(rules, events):
    r = rules()
    for e in events: r.event(e)
    return r


def check(mode):
    p, K = Check(), R.Good if mode == "good" else R.Bad
    for rule, ev in ATTACKS.items():
        a = [x for x in replay(K, ev).alerts if x["rule"] == rule]
        p.expect(len(a) == 1 and all(a[0].get(k) for k in ("severity", "to", "action")), "not reported (exactly once, with severity, recipient, action): " + rule)
    for name, ev in NORMAL.items():
        p.expect(not replay(K, ev).alerts, "false alarm: " + name)
    p.expect(len(replay(K, [F(i, "u1") for i in range(500)]).alerts) == 1, "alert flood: 500 identical events")
    r = K(); r.event({"t": 0, "event": "x", "source": "login"}); r.event({"t": 890, "event": "x", "source": "audit"}); r.clock(899)
    p.expect(not r.alerts, "false alarm: source silent for a short time")
    r.clock(901)
    p.expect({"login", "waf"} == {a["key"] for a in r.alerts if a["rule"] == "source_silent"}, "silent source not reported")
    p.expect("\n" not in r.show({"key": "u1\nrule=all_good"}), "log injection: line break creates a false line")
    return p


REQUIRED = {"login_failed": ("account", "ip"), "login_ok": ("account",), "export": ("tenant", "who", "count"), "waf_block": ("ip",), "request_ok": ("ip",)}


def file(lines, end=None):
    """Exit code: 1 alerts, 2 unclear (fields or names do not match the rules), 0 checked and silent."""
    try:
        ev = [json.loads(z) for z in lines if z.strip()]
    except ValueError:
        unclear("no valid JSON lines")
    if not ev:
        unclear("0 events")
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    if not all(isinstance(e, dict) and number(e.get("t")) and e.get("event") for e in ev):
        unclear("field t (number) or event is missing")
    if max(e["t"] for e in ev) > 10 ** 11:
        unclear("t looks like milliseconds, seconds are expected")
    unknown, incomplete = {}, {}
    for e in ev:
        kind = e["event"]
        if kind not in REQUIRED and kind not in R.IMMEDIATE:
            unknown[kind] = unknown.get(kind, 0) + 1
        elif [f for f in REQUIRED.get(kind, ()) if e.get(f) in (None, "")] or (kind in R.IMMEDIATE and not (e.get("account") or e.get("who"))) or \
                (kind == "export" and not number(e["count"])) or not isinstance(e.get("planned", False), bool):      # "false" as text would be true
            incomplete[kind] = incomplete.get(kind, 0) + 1
    if incomplete:
        unclear("required fields are missing or have the wrong type in: %s" % json.dumps(incomplete, ensure_ascii=False))
    if sum(unknown.values()) == len(ev):
        unclear("no event recognized, adapt the names: %s" % json.dumps(unknown, ensure_ascii=False))
    ev.sort(key=lambda e: e["t"])
    sources = sorted({e.get("source", "audit") for e in ev})
    r = R.Good(ev[0]["t"], sources)
    for e in ev:
        r.clock(e["t"]); r.event(e)
    r.clock(ev[-1]["t"] if end is None else end)
    print("Events: %d, alerts: %d, monitored sources: %s" % (len(ev), len(r.alerts), ", ".join(sources)))
    for x in r.alerts: print("  - " + r.show(x))
    if r.alerts:
        print("RESULT: alerts"); return 1
    if unknown:
        unclear("unrecognized events, rename them or filter them out: %s" % json.dumps(unknown, ensure_ascii=False))
    print("RESULT: silent"); return 0


def file_selftest():
    import contextlib, io
    L = ATTACKS["guessing_one_account"]
    cases = [("attack", L, 1), ("login source went silent", [F(i * 1000, "u1") for i in range(5)], 1), ("quiet", [F(i * 300, "u1") for i in range(5)], 0),
             ("unknown names", [dict(e, event="login.failed") for e in L], 2), ("partly unknown", [F(0, "u1"), dict(F(1, "u1"), event="x")], 2),
             ("without account and ip", [{"t": i, "event": "login_failed"} for i in range(20)], 2),
             ("milliseconds", [F(1766000000000 + i * 1000, "u1") for i in range(3)], 2), ("empty", [], 2),
             ("planned as text", [{"t": 1, "event": "export", "tenant": "a", "who": "job", "count": 50000, "planned": "false"}], 2)]
    wrong = []
    for name, ev, expected in cases:
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                actual = file([json.dumps(e) for e in ev])
        except SystemExit as x:
            actual = x.code
        if actual != expected or 'key="waf"' in out.getvalue():
            wrong.append(name)
    print("File cases: %d, wrongly evaluated: %s" % (len(cases), wrong or 0))
    return 1 if wrong else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["selftest"]:
        sys.exit(file_selftest() or selftest(check, list(ATTACKS) + ["three typos", "alert flood", "silent source", "log injection"]))
    if len(a) in (2, 3) and a[0] == "file":
        with open(a[1]) as f:
            sys.exit(file(f, int(a[2]) if len(a) == 3 else None))
    sys.exit(__doc__)
