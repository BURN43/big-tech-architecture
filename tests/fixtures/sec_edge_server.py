"""Origin behind an edge provider (replica). Usage: sec_edge_server.py bad|good PORT
good requires a client certificate from your OWN CA (like Authenticated Origin Pulls per zone)
and checks the bot token against the local Siteverify replica. No contact with real services.
Reports: READY port certificate_folder"""
import json, os, shutil, ssl, subprocess, sys, tempfile, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

MODE, PORT = sys.argv[1], int(sys.argv[2])
GOOD = MODE == "good"
ADMIN_IP = "203.0.113.10"
HOST, ACTION = "app.example.test", "login"


def ssl_folder(o):
    def r(*a):
        subprocess.run(["openssl"] + list(a), cwd=o, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(o + "/c.cnf", "w") as f:
        f.write("[req]\ndistinguished_name=d\n[d]\n[ca]\nbasicConstraints=critical,CA:TRUE\n"
                "keyUsage=critical,keyCertSign\nsubjectKeyIdentifier=hash\n[leaf]\nbasicConstraints=CA:FALSE\n"
                "subjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n")
    def leaf(ca, name, serial):
        r("req", "-newkey", "rsa:2048", "-nodes", "-keyout", name + ".key", "-out", name + ".csr",
          "-subj", "/CN=" + name + "-client", "-config", "c.cnf")
        r("x509", "-req", "-in", name + ".csr", "-CA", ca + "-ca.pem", "-CAkey", ca + "-ca.key", "-set_serial", serial,
          "-days", "1", "-out", name + ".pem", "-extfile", "c.cnf", "-extensions", "leaf")
    for ca in ("own", "foreign"):
        r("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", ca + "-ca.key", "-out", ca + "-ca.pem",
          "-days", "1", "-subj", "/CN=" + ca, "-config", "c.cnf", "-extensions", "ca")
        leaf(ca, ca, "7")
    leaf("own", "neighbor", "8")                 # another certificate from the SAME issuer


class Siteverify(BaseHTTPRequestHandler):
    used, lock = set(), threading.Lock()

    def log_message(self, *a): pass

    def do_POST(self):
        t = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).get("response", [""])[0]
        if t.startswith("outage"):
            self.send_response(500); self.end_headers(); return
        with self.lock:
            new = t not in self.used
            self.used.add(t)
        a = {"success": t.startswith("ok") and new, "hostname": HOST, "action": ACTION, "error-codes": []}
        if not a["success"]:
            a["error-codes"] = ["timeout-or-duplicate" if not new or t.startswith("old") else "invalid-input-response"]
        if "otherhost" in t: a["hostname"] = "evil.example.test"
        if "otheraction" in t: a["action"] = "newsletter"
        d = json.dumps(a).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)


def token_ok(token):
    if not GOOD:
        return bool(token)                       # gap: only presence is checked
    if not token or len(token) > 2048:
        return False
    try:
        data = ("secret=local-test-value-only&response=" + token).encode()
        with urllib.request.urlopen("http://127.0.0.1:%d/siteverify" % SV.server_port, data, timeout=3) as r:
            a = json.load(r)
    except (urllib.error.URLError, ValueError, OSError):
        return False                             # outage = reject
    return a.get("success") is True and a.get("hostname") == HOST and a.get("action") == ACTION


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def respond(self, code, text):
        d = text.encode()
        self.send_response(code); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)

    def ip(self):
        if not GOOD and self.headers.get("X-Forwarded-For"):   # gap: the left part comes from the client
            return self.headers["X-Forwarded-For"].split(",")[0].strip()
        return self.headers.get("CF-Connecting-IP", self.client_address[0])  # good: the connection is proven by mTLS

    def do_GET(self):
        if self.path == "/admin":
            return self.respond(200 if self.ip() == ADMIN_IP else 403, "admin")
        self.respond(200, "start")

    def do_POST(self):
        t = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
        self.respond(200 if token_ok(t.get("cf-turnstile-response", [""])[0]) else 403, "login")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a): pass

    def finish_request(self, req, address):      # TLS per connection in its own thread
        req.settimeout(5)
        with CTX.wrap_socket(req, server_side=True) as s:
            if GOOD and s.getpeercert(True) != ALLOWED:   # the CA check alone would let through every certificate from the same CA
                return
            super().finish_request(s, address)


FOLDER = tempfile.mkdtemp(prefix="sec-edge-")
try:
    ssl_folder(FOLDER)
    CTX = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    CTX.load_cert_chain(FOLDER + "/own.pem", FOLDER + "/own.key")
    with open(FOLDER + "/own.pem") as f:
        ALLOWED = ssl.PEM_cert_to_DER_cert(f.read())
    if GOOD:
        CTX.load_verify_locations(FOLDER + "/own-ca.pem")
        CTX.verify_mode = ssl.CERT_REQUIRED
    SV = ThreadingHTTPServer(("127.0.0.1", 0), Siteverify)
    threading.Thread(target=SV.serve_forever, daemon=True).start()
    S = Server(("127.0.0.1", PORT), Origin)
    threading.Thread(target=S.serve_forever, daemon=True).start()
    print("READY", S.server_port, FOLDER, flush=True)
    sys.stdin.read()                             # ends when the test closes the pipe
finally:
    shutil.rmtree(FOLDER, ignore_errors=True)
