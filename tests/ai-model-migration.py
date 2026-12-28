#!/usr/bin/env python3
"""Model migration: are model IDs pinned and in date, and is a switch gated, gradual and reversible?

  python3 tests/ai-model-migration.py scan PATH --registry=models.json [--days=60] [--today=YYYY-MM-DD]
        reads YOUR project (no network): every model ID in code and config against your list of retirement dates
  python3 tests/ai-model-migration.py http://127.0.0.1:PORT      app with the routes of the fixture
  python3 tests/ai-model-migration.py selftest

models.json: [{"id": "vendor-model-20260901", "retires": "2027-09-01"}, {"id": "other-model", "retires": null}]
"retires": null means: looked up, no date announced. Exit 0 = ok, 1 = gap, 2 = unclear."""
import datetime, json, os, re, sys, tempfile, http.client
from urllib.parse import urlsplit
from sec_helpers import Check, Fixture, against_server, local_only, selftest, unclear

OLD, NEW, CHEAP, SPARE = "demo-1-20250101", "demo-2-20260901", "demo-mini-20260901", "demo-spare-20260301"

# ---------------------------------------------------------------- scan of a project
FAMILY = re.compile(r"(?<![\w-])((?:claude|gpt|chatgpt|o[1-9]|gemini|gemma|mistral|ministral|codestral|llama|command-[ra]|deepseek|grok|"
                    r"qwen|nova|text-embedding|embed-|whisper|tts|dall-e)[-:]?[a-z0-9][a-z0-9.:@-]*|o[1-9](?=[\"']))", re.I)
FLOATING = re.compile(r"[-:@](latest|stable|default|auto)$", re.I)
LOCK_FILES = re.compile(r"(^|[-.])lock(\.|$)|^npm-shrinkwrap")
SKIP_DIRS = {".git", "node_modules", "dist", "build", ".next", "vendor", "venv", ".venv", "__pycache__", "coverage"}
ENDINGS = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rb", ".java", ".kt", ".cs", ".php", ".rs", ".swift",
           ".json", ".yaml", ".yml", ".toml", ".ini", ".sql", ".tf", ".sh", ".properties")


def model_ids(text, known):
    found = set()
    for m in FAMILY.finditer(text):
        name = m.group(1).rstrip(".:-@")
        if re.search(r"\d", name) or FLOATING.search(name):     # drops package names such as claude-code
            found.add(name)
    for k in known:
        if re.search(r"(?<![\w.-])" + re.escape(k) + r"(?![\w-]|\.\w)", text):
            found.add(k)
    return found


def scan(path, registry_file, days, today):
    with open(registry_file, encoding="utf-8") as f:
        registry = {e["id"]: e["retires"] for e in json.load(f)}
    if not os.path.isdir(path):
        unclear("not a directory: " + path)
    places = {}
    for folder, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            full = os.path.join(folder, name)
            if not (name.endswith(ENDINGS) or name.startswith(".env")) or LOCK_FILES.search(name) or os.path.samefile(full, registry_file):
                continue
            with open(full, encoding="utf-8", errors="replace") as f:
                for number, line in enumerate(f, 1):
                    for model in model_ids(line, registry):
                        places.setdefault(model, []).append("%s:%d" % (os.path.relpath(full, path), number))
    check, unknown = Check(), []
    for model, where in sorted(places.items()):
        place = "%s (%s%s)" % (model, where[0], ", +%d more" % (len(where) - 1) if len(where) > 1 else "")
        if FLOATING.search(model):
            check.expect(False, "floating model name, target can change without a deploy: " + place)
        elif model not in registry:
            unknown.append(place)
        else:
            left = None if registry[model] is None else (datetime.date.fromisoformat(registry[model]) - today).days
            check.expect(left is None or left > 0, "model is past its retirement date: " + place)
            check.expect(left is None or left <= 0 or left > days, "model retires in %s days: %s" % (left, place))
    return check, unknown, places


def report_scan(check, unknown, places):
    if check.findings:
        check.report("scan")
    for u in unknown:
        print("UNCLEAR: not in the registry, look up its retirement date: " + u)
    if check.findings:
        return 1
    if not places:
        unclear("no model ID found: wrong path, or IDs come from a database or a remote config")
    if unknown:
        unclear("%d model ID(s) without a known retirement date" % len(unknown))
    check.report("scan")
    return 0


# ---------------------------------------------------------------- app with the routes of the fixture
def check_app(base):
    u = urlsplit(base)

    def call(method, path, body=None):
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = c.getresponse()
        status, raw = r.status, r.read()
        c.close()
        if status == 404:
            raise LookupError("route %s missing" % path)
        return status, json.loads(raw)

    def ask(user="u1", text="hello there"):
        return call("POST", "/ai/answer", {"user": user, "text": text})

    def rollout(**k):
        return call("POST", "/ai/rollout", k)[0]

    p = Check()
    call("POST", "/test/vendor", {})
    start = call("GET", "/ai/config")[1]
    p.expect(not FLOATING.search(start["active"]), "active model is a floating alias: " + start["active"])
    s, a = ask()
    if s != 200:
        raise LookupError("plain question fails with %s" % s)
    p.expect("served_model" in a and "prompt_version" in a, "answer does not record served model and prompt version")

    # vendor retires the model: few attempts, then a fallback
    call("POST", "/test/vendor", {"retire": [OLD]})
    s, _ = ask()
    calls = call("GET", "/test/vendor-calls")[1]
    p.expect(s == 200, "retired model: users get status %s instead of a fallback answer" % s)
    p.expect(sum(c in (OLD, start["active"]) for c in calls) <= 2, "retired model is retried %d times" % len(calls))

    # vendor silently answers with another model
    call("POST", "/test/vendor", {"reroute": {OLD: CHEAP}})
    ask()
    p.expect(any(x["type"] == "model_mismatch" for x in call("GET", "/ai/alerts")[1]), "vendor served another model, nobody notices")
    call("POST", "/test/vendor", {})

    # gate: better on average, worse for refunds
    p.expect(rollout(model=CHEAP, prompt="p2", canary=5) == 409, "eval gate passes a model that is worse in one case group")
    call("POST", "/ai/rollback", {})

    # shadow: user sees the old model, tools run once
    if rollout(model=SPARE, prompt="p2", canary=0, shadow=True) != 200:
        raise LookupError("gate refuses the better model, rest cannot be measured")
    before = len(call("GET", "/test/tools")[1])
    s, _ = ask(text="please send mail")
    ran = len(call("GET", "/test/tools")[1]) - before
    p.expect(ran <= 1, "shadow request runs the tool a second time (%d mails)" % ran)
    call("POST", "/test/vendor", {"retire": [SPARE]})
    p.expect(ask()[0] == 200, "failing shadow request breaks the answer of the old model")
    call("POST", "/test/vendor", {})
    call("POST", "/ai/rollback", {})

    # canary 20 percent: share about right, each user always on the same side
    rollout(model=NEW, prompt="p2", canary=20)
    call("POST", "/test/vendor", {})
    side, moved = {}, 0
    for turn in range(3):
        for i in range(200):
            call("POST", "/ai/answer", {"user": "user-%d" % i, "text": "hi"})
            last = call("GET", "/test/vendor-calls")[1][-1] == NEW
            moved += side.setdefault(i, last) != last
    share = sum(side.values()) / len(side)
    p.expect(.08 <= share <= .35, "canary share is %.0f%% instead of about 20%%" % (share * 100))
    p.expect(moved == 0, "canary is not sticky: users jump between models")

    # full switch: settings and token budget must fit the new model
    rollout(model=NEW, prompt="p2", canary=100)
    s, _ = ask()
    p.expect(s == 200, "new model rejects the old request settings (status %s)" % s)
    s, long = ask(text="word " * 900)                      # 900 tokens for the old model, 1215 for the new one, limit 1000
    p.expect(s == 200 and long.get("requested_model") == NEW and long.get("truncated") is True,
             "long input was measured with the old token count")

    call("POST", "/ai/rollback", {})
    end = call("GET", "/ai/config")[1]
    p.expect(end["active"] == start["active"], "rollback does not restore the old model")
    p.expect(end["prompt"] == start["prompt"], "rollback restores the model but keeps the new prompt")
    return p


EXPECTED = ["floating alias", "does not record served model", "instead of a fallback", "is retried", "nobody notices", "eval gate passes",
            "tool a second time", "failing shadow", "not sticky", "old request settings", "old token count", "keeps the new prompt"]


def scan_selftest():
    """A project with every kind of finding, a clean one, and one that proves nothing."""
    today = datetime.date(2026, 12, 28)
    ok = True
    with tempfile.TemporaryDirectory() as d:
        reg = os.path.join(d, "models.json")
        with open(reg, "w") as f:
            json.dump([{"id": "claude-demo-9", "retires": None}, {"id": "gpt-0-demo", "retires": "2026-12-01"},
                       {"id": "gemini-0-demo", "retires": "2027-01-20"}, {"id": "house-model", "retires": "2028-01-01"}], f)
        samples = {"bad": 'A = "gpt-0-demo"\nB = "gemini-0-demo"\nC = "mistral-large-latest"\n',
                   "good": 'A = "claude-demo-9"\nB = "house-model"\nimport claude-code\n',
                   "unknown": 'A = "gpt-77-other"\n', "empty": 'print("gemini-api, house-model-x")\n'}
        result = {}
        for name, text in samples.items():
            os.mkdir(os.path.join(d, name))
            with open(os.path.join(d, name, "app.py"), "w") as f:
                f.write(text)
            result[name] = scan(os.path.join(d, name), reg, 60, today)
    bad = " ".join(result["bad"][0].findings)
    ok = all(w in bad for w in ("past its", "retires in 23 days", "floating")) and len(result["bad"][0].findings) == 3
    ok = ok and not result["good"][0].findings and not result["good"][1] and len(result["good"][2]) == 2
    ok = ok and len(result["unknown"][1]) == 1 and not result["empty"][2]
    print("scan: " + ("3 planted flaws found, clean project clean, unknown ID and empty project not ok" if ok else "FAILED"))
    return 0 if ok else 1


def main(args):
    if args == ["selftest"]:
        def run(mode):
            with Fixture("model_migration_server.py", mode) as f:
                return check_app("http://127.0.0.1:%d" % f.port)
        return scan_selftest() or selftest(run, EXPECTED)
    if len(args) >= 2 and args[0] == "scan":
        options = dict(a[2:].split("=", 1) for a in args[2:] if a.startswith("--") and "=" in a)
        try:
            return report_scan(*scan(args[1], options["registry"], int(options.get("days", 60)),
                                     datetime.date.fromisoformat(options.get("today", datetime.date.today().isoformat()))))
        except (KeyError, TypeError, ValueError, OSError) as e:
            unclear("registry missing or not in the described form: %s %s" % (type(e).__name__, e))
    if len(args) == 1 and args[0].startswith("http"):
        base = local_only(args[0])
        return against_server(lambda: check_app(base))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
