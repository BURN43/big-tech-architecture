#!/usr/bin/env python3
"""Limits, audit log, exposed files, health checks, provider outage and SSO: six shell tests against their example servers.
Usage: python3 tests/shell-selftest.py   Expects gap (exit 1) for bad, ok (exit 0) for good, unclear (exit 2) if the server is off."""
import concurrent.futures, os, socket, subprocess, sys, time
D = os.path.dirname(os.path.abspath(__file__))
CASES = {  # test: (fixture, arguments; {0} = port, {1} = next port)
    "api-limits.sh": ("api_limits_server.py", ["http://127.0.0.1:{0}"]),
    "audit-log.sh": ("sso_audit_server.py", ["http://127.0.0.1:{0}", "tok_user", "tok_admin"]),
    "exposure-headers.sh": ("server.py", ["http://127.0.0.1:{0}"]),
    "health-readiness.sh": ("ops_server.py", ["http://127.0.0.1:{0}"]),
    "integration-outage.sh": ("integration_server.py", ["http://127.0.0.1:{0}", "http://127.0.0.1:{1}"]),
    "sso-oauth.sh": ("sso_audit_server.py", ["http://127.0.0.1:{0}"]),
}


def ports():
    """A free port whose next port is free too."""
    while True:
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0)); p = a.getsockname()[1]
            try:
                b.bind(("127.0.0.1", p + 1)); return p
            except (OSError, OverflowError):
                continue


def run(test, args, p):
    r = subprocess.run(["bash", os.path.join(D, test)] + [a.format(p, p + 1) for a in args], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def case(job):
    test, mode, p = job
    fixture, args = CASES[test]
    if mode == "off":
        code, out = run(test, args, p)
        return test, mode, code, code == 2, out
    server = subprocess.Popen([sys.executable, os.path.join(D, "fixtures", fixture), mode, str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", p), 0.2).close(); break
            except OSError:
                time.sleep(0.05)
        else:
            return test, mode, -1, False, "example server does not start\n"
        if test == "health-readiness.sh": time.sleep(2.5)  # its server reports "warming up" for two seconds
        code, out = run(test, args, p)
        return test, mode, code, code == (1 if mode == "bad" else 0), out
    finally:
        server.terminate(); server.wait()


used, jobs = set(), []
for t in CASES:
    for m in ("bad", "good", "off"):
        p = ports()
        while {p, p + 1} & used: p = ports()
        used |= {p, p + 1}; jobs.append((t, m, p))
with concurrent.futures.ThreadPoolExecutor(6) as pool:
    results = list(pool.map(case, jobs))
for test, mode, code, right, out in results:
    print("--- %s, %s: exit %d, %s\n%s" % (test, {"off": "server off"}.get(mode, mode), code, "as expected" if right else "WRONG", out.rstrip()))
wrong = sum(1 for r in results if not r[3])
print("SELFTEST: %s (%d runs, %d wrong)" % ("failed" if wrong else "ok", len(results), wrong))
sys.exit(1 if wrong else 0)
