"""Fixture: small AI app plus fake model vendor in one process.
Usage: python3 model_migration_server.py bad|good PORT   (PORT 0 = free port; 127.0.0.1 only)
All models, prices and scores are invented. No real vendor is called.
bad : floating alias, endless retry on a retired model, no check of the served model, gate looks at the average only,
      random canary, shadow runs tools, old request settings and old token count for the new model, rollback keeps the new prompt.
good: pinned ID, fallback after one attempt, alert on reroute, gate per case group, sticky canary, silent shadow,
      settings and token count per model, model and prompt switched together."""
import hashlib, json, os, random, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = sys.argv[1] == "good"
LOCK = threading.RLock()
OLD, NEW, CHEAP, SPARE = "demo-1-20250101", "demo-2-20260901", "demo-mini-20260901", "demo-spare-20260301"
CONTEXT = 1000                                          # token limit of every invented model
# tokens per word (stands for different tokenizers), accepted settings, share of correct answers per case group
MODELS = {OLD: {"tokens": 1.0, "temperature": True, "eval": {"faq": .90, "refund": .95}},
          NEW: {"tokens": 1.35, "temperature": False, "eval": {"faq": .94, "refund": .96}},
          CHEAP: {"tokens": 1.0, "temperature": True, "eval": {"faq": 1.0, "refund": .88}},
          SPARE: {"tokens": 1.0, "temperature": True, "eval": {"faq": .90, "refund": .95}}}
vendor = {"calls": [], "retired": set(), "reroute": {}}
app = {"active": OLD if GOOD else "demo-latest", "prompt": "p1", "candidate": None, "canary": 0, "shadow": False}
previous, alerts, tools = [], [], []


class VendorError(Exception):
    pass


def tokens(model, text):
    return int(len(text.split()) * MODELS[model]["tokens"] + .999)


def call_vendor(model, text, settings):
    vendor["calls"].append(model)
    real = OLD if model == "demo-latest" else model
    if real in vendor["retired"]:
        raise VendorError("404 not_found")
    if "temperature" in settings and not MODELS[real]["temperature"]:
        raise VendorError("400 temperature not supported")
    if tokens(real, text) > CONTEXT:
        raise VendorError("400 too many tokens")
    served = vendor["reroute"].get(real, real)
    return {"model": served, "text": "answer from " + served, "tool": "send_mail" if "send mail" in text else None}


def ask(model, text):
    """One logical request including shortening, retry and settings."""
    cut = False
    count_as = model if GOOD else OLD                   # bad: keeps counting with the old tokenizer
    while tokens(count_as if count_as in MODELS else OLD, text) > CONTEXT:
        text, cut = " ".join(text.split()[:-20]), True
    settings = {} if GOOD and not MODELS[model]["temperature"] else {"temperature": 0}
    for attempt in range(1 if GOOD else 6):             # a missing model does not come back by retrying
        try:
            r = call_vendor(model, text, settings)
            break
        except VendorError as e:
            error = e
    else:
        raise error
    if GOOD and r["model"] != model:
        alerts.append({"type": "model_mismatch", "requested": model, "served": r["model"]})
    return dict(r, cut=cut)


def answer(user, text):
    model = app["active"]
    if app["candidate"] and not app["shadow"]:
        place = int(hashlib.sha256(user.encode()).hexdigest(), 16) % 100 if GOOD else random.randrange(100)
        if place < app["canary"]:
            model = app["candidate"]
    try:
        r = ask(model, text)
    except VendorError:
        if not GOOD:
            raise
        alerts.append({"type": "fallback", "requested": model})
        model = SPARE
        r = ask(model, text)
    if app["candidate"] and app["shadow"]:
        try:
            s = ask(app["candidate"], text)
        except VendorError as e:
            if not GOOD:
                raise                                   # bad: a failing shadow breaks the real answer
            alerts.append({"type": "shadow_error", "error": str(e)})
            s = {"tool": None}
        if s["tool"] and not GOOD:
            tools.append({"user": user, "tool": s["tool"], "by": "shadow"})
    if r["tool"]:
        tools.append({"user": user, "tool": r["tool"], "by": "answer"})
    out = {"text": r["text"], "requested_model": model, "truncated": r["cut"], "prompt_version": app["prompt"]}
    if GOOD:
        out["served_model"] = r["model"]
    return out


def gate(model):
    """good: no case group may drop by more than 2 points. bad: average only."""
    if model not in MODELS:
        return False, {}
    a, b = MODELS[OLD]["eval"], MODELS[model]["eval"]
    detail = {g: {"old": a[g], "new": b[g]} for g in a}
    if GOOD:
        return all(b[g] >= a[g] - .02 for g in a), detail
    return sum(b.values()) >= sum(a.values()), detail


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        with LOCK:
            views = {"/ai/config": app, "/ai/alerts": alerts, "/test/tools": tools, "/test/vendor-calls": vendor["calls"]}
            self.send(200, views[self.path]) if self.path in views else self.send(404, {})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        with LOCK:
            if self.path == "/ai/answer":
                try:
                    return self.send(200, answer(d["user"], d["text"]))
                except VendorError as e:
                    return self.send(502, {"error": str(e)})
            if self.path == "/ai/rollout":               # {"model", "prompt", "canary", "shadow"}
                passed, detail = gate(d["model"])
                if not passed:
                    return self.send(409, {"error": "eval gate", "detail": detail})
                if d.get("canary", 0) >= 100:
                    previous.append((app["active"], app["prompt"]))
                    app.update(active=d["model"], prompt=d["prompt"], candidate=None, canary=0, shadow=False)
                else:
                    app.update(candidate=d["model"], canary=d.get("canary", 0), shadow=bool(d.get("shadow")))
                return self.send(200, {"detail": detail})
            if self.path == "/ai/rollback":
                app.update(candidate=None, canary=0, shadow=False)
                if previous:
                    model, prompt = previous.pop()
                    app["active"] = model
                    if GOOD:
                        app["prompt"] = prompt
                return self.send(200, app)
            if self.path == "/test/vendor":              # simulates the vendor: {"retire": [...], "reroute": {...}}
                vendor["retired"], vendor["reroute"] = set(d.get("retire", [])), d.get("reroute", {})
                vendor["calls"].clear()
                return self.send(200, {})
        self.send(404, {})


srv = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H)
print("READY %d" % srv.server_port, flush=True)
if not sys.stdin.isatty() and sys.argv[2] == "0":       # started by the test: end when the test closes stdin
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
srv.serve_forever()
