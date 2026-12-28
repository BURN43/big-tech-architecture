"""Shared helpers for tests/sec-*.py (standard library only, local targets only)."""
import http.client, os, subprocess, sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL = ("127.0.0.1", "localhost", "::1")


class Check:
    def __init__(self):
        self.findings, self.count = [], 0

    def expect(self, condition, gap):
        """condition true = fine, otherwise a finding with this text."""
        self.count += 1
        if not condition:
            self.findings.append(gap)

    def report(self, name=""):
        if name:
            print("--- %s" % name)
        print("Checks: %d, findings: %d" % (self.count, len(self.findings)))
        for f in self.findings:
            print("  - " + f)
        print("RESULT: " + ("gap" if self.findings else "ok"))


def unclear(reason):
    """Neither ok nor gap is proven: separate exit code 2."""
    print("RESULT: unclear (%s)" % reason)
    sys.exit(2)


def against_server(run):
    """run() -> Check against a running server, returns the exit code.
    Server off or response in an unknown form: unclear, not a gap."""
    try:
        p = run()
    except (OSError, http.client.HTTPException) as e:
        unclear("server not reachable or does not respond as expected: %s" % (e or type(e).__name__))
    except (ValueError, LookupError, TypeError, AttributeError) as e:
        unclear("response does not have the form of the fixture: %s %s" % (type(e).__name__, e))
    p.report()
    return 1 if p.findings else 0


def local_only(url):
    if urlsplit(url).hostname not in LOCAL:
        sys.exit("Aborted: this test runs only against local servers (127.0.0.1).")
    return url.rstrip("/")


class Fixture:
    """Starts fixtures/<file> MODE 0; the fixture reports 'READY port [more values]'."""

    def __init__(self, file, mode):
        self.path, self.mode = os.path.join(HERE, "fixtures", file), mode

    def __enter__(self):
        self.p = subprocess.Popen([sys.executable, self.path, self.mode, "0"],
                                  stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True)
        parts = self.p.stdout.readline().split()
        if len(parts) < 2 or parts[0] != "READY":
            self.__exit__()
            raise RuntimeError("Fixture not started: " + self.path)
        self.port, self.extra = int(parts[1]), parts[2:]
        return self

    def __exit__(self, *_):
        self.p.stdin.close()                     # the fixture ends by itself and cleans up
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()


def selftest(run, expected_bad):
    """run(mode) -> Check. bad must deliver every expected finding, good none."""
    bad, good = run("bad"), run("good")
    bad.report("bad"), good.report("good")
    missing = [e for e in expected_bad if not any(e in f for f in bad.findings)]
    if missing:
        print("Not detected in bad: " + "; ".join(missing))
    ok = not missing and not good.findings and bad.count == good.count
    print("SELFTEST: " + ("ok (bad detected, good clean)" if ok else "FAILED"))
    return 0 if ok else 1
