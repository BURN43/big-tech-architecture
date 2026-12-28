"""Webhook delivery to customer URLs with a simulated network. Usage: sec_ssrf_server.py bad|good PORT
Names and addresses are in a table; every connection goes only to local remote-side replicas.
TLS is NOT replicated (https:// is simulated locally without encryption).
POST /send {"url":…} -> {"result":…}; GET /log -> what the remote sides have seen; POST /forget"""
import http.client, ipaddress, json, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin, urlsplit

GOOD = sys.argv[1] == "good"
PUBLIC, OTHER = "93.184.216.34", "93.184.216.35"      # table values only, never contacted
DEADLINE, LIMIT = 1.0, 64 * 1024
NAMES = {"customer.test": [PUBLIC], "other.test": [OTHER], "internal.test": ["10.0.0.5"],
         "mixed.test": [PUBLIC, "10.0.0.5"], "six.test": ["::1"], "localhost": ["127.0.0.1"]}
SEEN, LOCK, COUNTER = [], threading.Lock(), {}

BLOCKED = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0.0/24 192.0.2.0/24 192.88.99.0/24 "
    "192.168.0.0/16 198.18.0.0/15 198.51.100.0/24 203.0.113.0/24 224.0.0.0/4 240.0.0.0/4").split()]
GLOBAL6 = ipaddress.ip_network("2000::/3")
BLOCKED6 = [ipaddress.ip_network(n) for n in "2001::/23 2001:db8::/32 2002::/16 3fff::/20".split()]


def is_public(ip):
    a = ipaddress.ip_address(ip)
    if a.version == 4:
        return not any(a in n for n in BLOCKED)
    return a in GLOBAL6 and not any(a in n for n in BLOCKED6)   # mapped, NAT64, ULA, link-local are outside 2000::/3


def resolve(host):
    host = host.rstrip(".").lower()
    if host == "rebind.test":                    # first answer public, then internal
        with LOCK:
            COUNTER[host] = COUNTER.get(host, 0) + 1
            return [PUBLIC] if COUNTER[host] == 1 else ["127.0.0.1"]
    if host in NAMES:
        return NAMES[host]
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        pass
    try:                                         # like many systems: 2130706433, 0x7f000001, 127.1
        return [socket.inet_ntoa(socket.inet_aton(host))]
    except OSError:
        raise ValueError("name unknown")


def connect(ip, port, timeout):
    """Simulated network: public table address -> customer, everything else -> internal service."""
    target = OUTSIDE if ip in (PUBLIC, OTHER) else INSIDE
    return socket.create_connection(("127.0.0.1", target.server_port), timeout=timeout)


def fetch(ip, port, host, path, headers, timeout):
    v = http.client.HTTPConnection(host, port, timeout=timeout)
    v.sock = connect(ip, port, timeout)
    v.request("POST", path or "/", b"{}", dict(headers, Host=host))
    return v, v.getresponse()


HEADERS = {"X-Signature": "local-test-value-only", "Content-Type": "application/json"}


def send_good(url):
    if any(c in url for c in "\\@#") or any(ord(c) <= 32 or ord(c) > 126 for c in url):
        return {"result": "rejected"}
    try:
        u = urlsplit(url); port = u.port or 443
    except ValueError:
        return {"result": "rejected"}
    if u.scheme != "https" or port != 443 or not u.hostname:
        return {"result": "rejected"}
    try:
        ips = resolve(u.hostname)                # exactly ONE lookup
    except ValueError:
        return {"result": "rejected"}
    if not ips or not all(is_public(i) for i in ips):
        return {"result": "rejected"}
    end, n, v = time.monotonic() + DEADLINE, 0, None
    try:
        v, r = fetch(ips[0], port, u.hostname, u.path, HEADERS, DEADLINE)   # to the CHECKED address; in reality: SNI/certificate = hostname
        if not 200 <= r.status < 300:            # 3xx = failed too, never follow
            return {"result": "failed", "status": r.status}
        while True:
            rest = end - time.monotonic()
            if rest <= 0:
                return {"result": "failed", "status": "time", "read": n}
            v.sock.settimeout(rest) if v.sock else None
            d = r.read1(4096)
            if not d:
                return {"result": "sent", "status": r.status, "read": n}
            n += len(d)
            if n > LIMIT:
                return {"result": "failed", "status": "size", "read": n}
    except OSError:
        return {"result": "failed", "status": "connection"}
    finally:
        if v: v.close()


def send_bad(url):
    try:
        for _ in range(5):
            u = urlsplit(url)
            if u.hostname in ("127.0.0.1", "localhost"):   # gap: text comparison, then another lookup
                return {"result": "rejected"}
            resolve(u.hostname or "")
            v, r = fetch(resolve(u.hostname or "")[0], u.port or 443, u.hostname, u.path, HEADERS, 2)
            if r.status in (301, 302, 307, 308):
                url = urljoin(url, r.getheader("Location")); v.close(); continue
            d = r.read(); v.close()
            return {"result": "sent", "status": r.status, "read": len(d), "response": d[:200].decode("latin-1")}
    except (ValueError, OSError):
        pass
    return {"result": "failed"}


class Base(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def respond(self, code, d, headers=()):
        self.send_response(code)
        for k, v in list(headers) + [("Content-Length", str(len(d)))]:
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(d)

    def read_body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))


class Remote(Base):
    def do_POST(self):
        self.read_body(); inside = self.server is INSIDE
        with LOCK:
            SEEN.append({"inside": inside, "host": self.headers.get("Host"), "path": self.path, "signature": bool(self.headers.get("X-Signature"))})
        if inside:
            return self.respond(200, b"INTERNAL-SECRET")
        try:
            if self.path == "/to-internal":
                return self.respond(302, b"", [("Location", "https://169.254.169.254/latest/meta-data/")])
            if self.path == "/to-external":
                return self.respond(307, b"", [("Location", "https://other.test/ok")])
            if self.path == "/slow":             # 1 byte every 0.2 s: every single read is fast
                self.send_response(200); self.send_header("Content-Length", "15"); self.end_headers()
                for _ in range(15):
                    time.sleep(0.2); self.wfile.write(b"x"); self.wfile.flush()
                return
            if self.path == "/large":
                return self.respond(200, b"x" * 3000000)
        except OSError:
            return
        self.respond(200, b"CUSTOMER-REPLY")


class App(Base):
    def do_GET(self):
        with LOCK:
            self.respond(200, json.dumps(SEEN).encode())

    def do_POST(self):
        d = self.read_body()
        if self.path == "/forget":
            with LOCK:
                SEEN.clear(); COUNTER.clear()
            return self.respond(200, b"{}")
        self.respond(200, json.dumps((send_good if GOOD else send_bad)(json.loads(d)["url"])).encode())


def start(h, port=0):
    s = ThreadingHTTPServer(("127.0.0.1", port), h); s.daemon_threads = True; s.handle_error = lambda *a: None
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


if __name__ == "__main__":
    INSIDE, OUTSIDE = start(Remote), start(Remote)
    S = start(App, int(sys.argv[2]))
    print("READY", S.server_port, flush=True)
    sys.stdin.read()
