"""Four sockets on 127.0.0.1 like a small server. Usage: network_exposure_server.py bad|good PORT
Prints READY web redis docker-api database. bad: all four are open, Redis and the API answer without a login.
good: only web is open, the other three ports are closed."""
import socketserver, sys, threading


def answer(text):
    class H(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            try:
                got = self.request.recv(400)
                if got and text:
                    self.request.sendall(text(got))
            except OSError:
                pass
    return H


HTTP = b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n{\"Version\": \"0.0-example\"}"
KINDS = [answer(lambda g: HTTP),
         answer(lambda g: b"+PONG\r\n" if g.startswith(b"PING") else b"-ERR unknown command\r\n"),
         answer(lambda g: HTTP if g.startswith(b"GET ") else b"HTTP/1.0 400 Bad Request\r\n\r\n"),
         answer(None)]                                       # a database: open, but silent for a stranger


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True


servers = [Server(("127.0.0.1", int(sys.argv[2]) if i == 0 else 0), k) for i, k in enumerate(KINDS)]
ports = [s.server_address[1] for s in servers]
for i, s in enumerate(servers):
    if i and sys.argv[1] == "good":
        s.server_close()
    else:
        threading.Thread(target=s.serve_forever, daemon=True).start()
print("READY", *ports, flush=True)
sys.stdin.read()
