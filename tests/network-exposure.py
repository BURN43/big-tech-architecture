#!/usr/bin/env python3
"""Network exposure: open ports, listening addresses, sshd_config, cloud security groups.
  network-exposure.py selftest
  network-exposure.py ports [HOST] [--allow=80,443] [--ports=22,5432] [--own-system] [--strict]
       connects to a short list of sensitive ports of ONE host, default 127.0.0.1. Run it from OUTSIDE your server to see
       what the internet sees. Public addresses only with --own-system: use it only for a system that belongs to you.
       --strict: also count open ports on 127.0.0.1 as a gap (otherwise unclear: only the listening address decides)
  network-exposure.py listeners FILE|-     output of  ss -tln  |  netstat -an  |  lsof -nP -iTCP -sTCP:LISTEN
                                           |  docker ps --format '{{.Names}} {{.Ports}}'     [--allow=80,443]
  network-exposure.py sshd FILE            sshd_config, or better the output of  sudo sshd -T   ('-' = standard input)
  network-exposure.py aws-sg FILE|-        output of  aws ec2 describe-security-groups      [--allow=80,443]
Exit 0 = ok, 1 = gap, 2 = unclear. Nothing is changed; the port check sends at most one harmless request per open port."""
import glob, ipaddress, json, os, re, shlex, socket, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from sec_helpers import Check, Fixture, against_server, selftest, unclear

SENSITIVE = {21: "FTP", 22: "SSH", 23: "Telnet", 111: "rpcbind", 445: "SMB", 1433: "SQL Server", 1521: "Oracle", 2049: "NFS",
             2375: "Docker API", 2376: "Docker API", 2379: "etcd", 3306: "MySQL", 3389: "Remote Desktop", 5432: "PostgreSQL",
             5601: "Kibana", 5672: "RabbitMQ", 5900: "VNC", 5984: "CouchDB", 6379: "Redis", 6432: "PgBouncer", 6443: "Kubernetes API",
             8086: "InfluxDB", 9000: "admin tool", 9042: "Cassandra", 9090: "Prometheus", 9092: "Kafka", 9200: "Elasticsearch",
             10250: "kubelet", 11211: "Memcached", 15672: "RabbitMQ admin", 27017: "MongoDB"}
OWN_NETS = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")]


class Unclear(Exception):
    pass


def own_net(ip):
    return any(ip.version == n.version and ip in n for n in OWN_NETS)


def port_list(text):
    try:
        ports = {int(x) for x in text.split(",") if x}
    except ValueError:
        raise Unclear("not a port list: " + text)
    if not ports <= set(range(1, 65536)) or len(ports) > 100:
        raise Unclear("ports must be 1 to 65535, at most 100 of them")
    return ports


# ---------------------------------------------------------------- ports
def target(host, own_system):
    """-> one checked address. Nothing is sent before this decision."""
    if not re.fullmatch(r"[A-Za-z0-9.:_-]+", host):
        raise Unclear("one host name or address only, no range, no URL")
    try:
        found = sorted({a[4][0].split("%")[0] for a in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}, key=lambda a: ":" in a)
    except (OSError, UnicodeError):
        raise Unclear("host name cannot be resolved: " + host)
    ips = [ipaddress.ip_address(a) for a in found]
    foreign = [str(i) for i in ips if not own_net(i)]
    if foreign and not own_system:
        raise Unclear("refused, no connection was made: %s is not a local or private address. Add --own-system only if this system "
                      "belongs to you or you have written permission" % foreign[0])
    if len(ips) > 1:
        print("Note: the name has %d addresses, only %s is checked. Repeat with the others: %s" % (len(ips), ips[0], ", ".join(map(str, ips[1:]))))
    return ips[0]


def is_open(ip, port):
    try:
        with socket.create_connection((str(ip), port), 2):
            return True
    except (ConnectionRefusedError, socket.timeout):
        return False
    except OSError:
        return None                                   # no route, no permission: neither open nor closed


def no_password(ip, port):
    """One harmless request: does the service answer a stranger?"""
    ask = {"redis": b"PING\r\n", "http": b"GET /version HTTP/1.0\r\n\r\n"}
    for kind, data in ask.items():
        try:
            with socket.create_connection((str(ip), port), 2) as s:
                s.settimeout(1); s.sendall(data)
                a = s.recv(400)
        except OSError:
            continue
        if kind == "redis" and a.startswith(b"+PONG"):
            return "Redis answers without a password"
        if kind == "http" and re.match(rb"HTTP/1\.\d 200", a):
            return "HTTP API answers without a login"
    return None


def check_ports(p, ip, ports, allow, sensitive=SENSITIVE, strict=False):
    with ThreadPoolExecutor(20) as pool:
        state = dict(zip(sorted(ports), pool.map(lambda x: is_open(ip, x), sorted(ports))))
    if not any(state.values()):
        raise Unclear("no port of the list is open: a filter, a wrong host or a server that is off look the same. "
                      "Add a port with --allow= that must be open, for example 443")
    unknown = [str(x) for x, z in state.items() if z is None]
    if unknown:
        raise Unclear("no statement about port " + ", ".join(unknown))
    bad = [x for x, z in state.items() if z and x not in allow]
    if ip.is_loopback and not strict and bad:
        raise Unclear("open on loopback: %s. That is normal for local services. Check the listening address with 'listeners' "
                      "or run this from another machine" % ", ".join("%d %s" % (x, sensitive.get(x, "")) for x in bad))
    for x, z in state.items():
        if x in allow:
            continue
        p.expect(not z, "port %d (%s) is reachable" % (x, sensitive.get(x, "not in --allow")))
        open_door = no_password(ip, x) if z and x != 22 else None
        p.expect(not open_door, "port %d: %s" % (x, open_door))


# ---------------------------------------------------------------- listeners
ADDR = r"(\*|\[?[0-9a-fA-F:.]*\]?(?:%\w+)?)"
DOCKER = re.compile(r"(?:^|[\s,])" + ADDR + r":(\d+)(?:-(\d+))?->(\d+)(?:-\d+)?/tcp")


def listening(text):
    """-> list of (address, public port, service port, docker name or '')"""
    out = []
    for line in text.splitlines():
        docker = DOCKER.findall(line)
        if docker:
            for addr, a, b, inner in docker:
                for i in range(min(int(b or a) - int(a), 200) + 1):
                    out.append((addr, int(a) + i, int(inner) + i, line.split()[0]))
            continue
        if not re.search(r"\bLISTEN\b", line) or re.match(r"\s*udp", line):
            continue
        for word in line.split():                     # the first address:port is the local side
            m = re.fullmatch(ADDR + r"[:.](\d+)", word)
            if m:
                out.append((m.group(1), int(m.group(2)), int(m.group(2)), ""))
                break
    return out


def reachable(addr):
    a = addr.strip("[]").split("%")[0]
    if a in ("", "*", "::", "0.0.0.0"):
        return "all addresses"
    try:
        ip = ipaddress.ip_address(a)
    except ValueError:
        raise Unclear("unknown address in the list: " + addr)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_unspecified:
        return "all addresses"
    return "" if own_net(ip) or ip.is_link_local else "public address"


def check_listeners(p, text, allow):
    rows = listening(text)
    if not rows:
        raise Unclear("no listening TCP port found in this text")
    for addr, port, service, docker in sorted(set(rows)):
        where = reachable(addr)
        name = SENSITIVE.get(service) or SENSITIVE.get(port)
        if not name and not docker:
            continue                                  # unknown program: not judged, see the note in main
        ok = not where or port in allow or (docker and not name)
        p.expect(ok, "%s port %d listens on %s%s" % (name or "service", port, where,
                 " through Docker container '%s': host firewall rules such as ufw do not filter it" % docker if docker else ""))
    return [r for r in rows if reachable(r[0]) and r[1] not in allow and not (SENSITIVE.get(r[2]) or SENSITIVE.get(r[1]))]


# ---------------------------------------------------------------- sshd
ALIAS = {"challengeresponseauthentication": "kbdinteractiveauthentication", "skeyauthentication": "kbdinteractiveauthentication",
         "pubkeyacceptedkeytypes": "pubkeyacceptedalgorithms"}
DEFAULT = {"passwordauthentication": "yes", "kbdinteractiveauthentication": "yes", "permitrootlogin": "prohibit-password",
           "permitemptypasswords": "no", "gatewayports": "no", "maxauthtries": "6", "logingracetime": "120",
           "pubkeyauthentication": "yes", "authenticationmethods": "any", "x11forwarding": "no"}
MULTI = {"allowusers", "allowgroups", "denyusers", "denygroups", "port", "listenaddress", "hostkey", "acceptenv", "subsystem", "setenv"}


def sshd_lines(path, text=None, depth=0):
    """Lines with Include resolved, as sshd does: relative to /etc/ssh, in lexical order. An own copy: next to the file."""
    if depth > 16:
        raise Unclear("Include nested too deeply")
    if text is None:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError as e:
            raise Unclear("cannot read %s (%s): use the output of 'sudo sshd -T'" % (path, e.strerror))
    for raw in text.splitlines():
        m = re.match(r"\s*([A-Za-z0-9]+)(?:\s*=\s*|\s+)(.*)$", raw)
        if raw.strip().startswith("#") or not m:
            continue
        key, rest = m.group(1).lower(), m.group(2)
        try:
            words = shlex.split(rest, comments=True)
        except ValueError:
            raise Unclear("unreadable line: " + raw.strip()[:60])
        if key != "include":
            yield ALIAS.get(key, key), words
            continue
        for pattern in words:
            base = os.path.dirname(os.path.abspath(path))
            full = pattern if os.path.isabs(pattern) else os.path.join("/etc/ssh", pattern)
            if not base.startswith("/etc/ssh"):       # a copy of the server's files: never mix in the files of this machine
                full = os.path.join(base, os.path.relpath(full, "/etc/ssh")) if full.startswith("/etc/ssh/") else full
                if not glob.glob(full):
                    raise Unclear("Include %s is missing next to this copy: use the output of 'sudo sshd -T'" % pattern)
            for f in sorted(glob.glob(full)):
                yield "startinclude", []
                yield from sshd_lines(f, None, depth + 1)
                yield "endinclude", []


def seconds(v):
    parts = re.findall(r"(\d+)([smhdw]?)", v.lower())
    return sum(int(n) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[u] for n, u in parts)


def sshd_settings(path, text=None):
    """-> (global settings, [(match condition, settings)]). For each keyword the first value counts."""
    top, blocks = {}, []
    current, before = top, []
    for key, words in sshd_lines(path, text):
        if key == "startinclude":
            before.append(current); continue
        if key == "endinclude":                       # a Match inside an included file ends with that file
            current = before.pop(); continue
        if key == "match":
            cond = " ".join(words)
            current = top if cond.lower() == "all" else {}
            if current is not top:
                blocks.append((cond, current))
            continue
        if not words:
            continue
        if key in MULTI:
            current.setdefault(key, []).extend(words)
        else:
            current.setdefault(key, " ".join(words).lower())
    if not top:
        raise Unclear("no sshd setting found: wrong or empty file")
    return top, blocks


def check_sshd(p, path, text=None):
    top, blocks = sshd_settings(path, text)
    for name, own in [("", {})] + [(" (Match %s)" % c, b) for c, b in blocks]:
        s = dict(DEFAULT); s.update(top); s.update(own)

        def expect(key, fine, gap, *also):            # in a Match block only what this block itself sets
            touched = not name or any(k in own for k in (key,) + also)
            p.expect(fine or not touched, gap + ("" if key in top or key in own else " by default") + name)

        ways = s["authenticationmethods"].split()
        key_always = bool(ways) and all("publickey" in [x.split(":")[0] for x in w.split(",")] for w in ways)
        for k, what in (("passwordauthentication", "password login is on"),
                        ("kbdinteractiveauthentication", "keyboard-interactive login (can ask for a password through PAM) is on")):
            expect(k, s[k] == "no" or key_always, what, "authenticationmethods")
        expect("permitrootlogin", s["permitrootlogin"] != "yes", "root may log in with every method")
        expect("permitemptypasswords", s["permitemptypasswords"] != "yes", "empty passwords are allowed")
        expect("gatewayports", s["gatewayports"] == "no", "GatewayPorts: remote forwards can listen on public addresses")
        expect("pubkeyauthentication", s["pubkeyauthentication"] != "no", "key login is off")
        try:
            tries = int(s["maxauthtries"])
        except ValueError:
            raise Unclear("MaxAuthTries is not a number")
        expect("maxauthtries", tries <= 6, "MaxAuthTries %d is above the default of 6" % tries)
    p.expect(seconds(top.get("logingracetime", "120")) > 0, "LoginGraceTime 0: unfinished logins never end")
    notes = []
    if top.get("permitrootlogin", "prohibit-password") != "no":
        notes.append("root login is not fully off (PermitRootLogin no gives every admin an own trace)")
    if not {"allowusers", "allowgroups"} & set(top):
        notes.append("no AllowUsers or AllowGroups: every system account with a key may log in")
    return notes


# ---------------------------------------------------------------- aws
def world(cidr):
    try:
        n = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        raise Unclear("unknown range " + str(cidr))
    return not n.is_private and n.prefixlen <= 8 or n.prefixlen == 0


def check_aws(p, text, allow):
    try:
        groups = json.loads(text)["SecurityGroups"]
        rules = [(g["GroupId"], r) for g in groups for r in g["IpPermissions"]]
    except (ValueError, KeyError, TypeError):
        raise Unclear("not the JSON of 'aws ec2 describe-security-groups'")
    if not rules:
        raise Unclear("no inbound rule in this output")
    for gid, r in rules:
        ranges = [x.get("CidrIp") for x in r.get("IpRanges", [])] + [x.get("CidrIpv6") for x in r.get("Ipv6Ranges", [])]
        openly = [x for x in ranges if world(x)]
        kind, a, b = r.get("IpProtocol"), r.get("FromPort"), r.get("ToPort")
        if kind in ("icmp", "icmpv6", "1", "58"):
            continue
        every = kind == "-1" or a is None or a == -1 or (a == 0 and b == 65535)
        ok = not openly or (not every and b - a < 100 and set(range(a, b + 1)) <= allow)
        what = "all ports" if every else "port %d%s" % (a, "" if a == b else "-%d" % b)
        p.expect(ok, "%s: %s%s open to %s" % (gid, what, "" if every else " (%s)" % SENSITIVE.get(a, "not in --allow"), ", ".join(openly)))


# ---------------------------------------------------------------- selftest data (invented; 203.0.113.0/24 is a documentation range)
SS_BAD = """State  Recv-Q Send-Q Local Address:Port Peer Address:Port
LISTEN 0 128 0.0.0.0:22 0.0.0.0:*
LISTEN 0 511 *:443 *:*
LISTEN 0 244 0.0.0.0:5432 0.0.0.0:*
LISTEN 0 511 [::]:6379 [::]:*
LISTEN 0 100 203.0.113.7:27017 0.0.0.0:*
db 0.0.0.0:15432->5432/tcp, [::]:15432->5432/tcp
"""
SS_GOOD = """State  Recv-Q Send-Q Local Address:Port Peer Address:Port
LISTEN 0 128 10.0.0.5:22 0.0.0.0:*
LISTEN 0 511 *:443 *:*
LISTEN 0 244 127.0.0.1:5432 0.0.0.0:*
LISTEN 0 511 [::1]:6379 [::]:*
LISTEN 0 100 127.0.0.1%lo:27017 0.0.0.0:*
db 127.0.0.1:15432->5432/tcp, [::1]:15432->5432/tcp
"""
SSHD_BAD = """# the second line has no effect: the first value counts
Include sshd_config.d/*.conf
PasswordAuthentication no
PermitRootLogin yes
PermitEmptyPasswords yes
GatewayPorts yes
MaxAuthTries 20
LoginGraceTime 0
Match User backup
    KbdInteractiveAuthentication yes
"""
SSHD_GOOD = """Include sshd_config.d/*.conf
PasswordAuthentication no
ChallengeResponseAuthentication no
PermitRootLogin no
PermitEmptyPasswords no
GatewayPorts no
MaxAuthTries 3
LoginGraceTime 30
AllowUsers deploy
Match User backup
    ForceCommand internal-sftp
"""


def sg(cidr, all_ports):
    r = [{"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "IpRanges": [{"CidrIp": "0.0.0.0/0"}], "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
         {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": cidr}], "Ipv6Ranges": []},
         {"IpProtocol": "-1" if all_ports else "tcp", "IpRanges": [], "Ipv6Ranges": [{"CidrIpv6": "::/0" if all_ports else "fd00::/8"}],
          **({} if all_ports else {"FromPort": 5432, "ToPort": 5432})}]
    return json.dumps({"SecurityGroups": [{"GroupId": "sg-example", "IpPermissions": r}]})


def sample(mode):
    bad, p = mode == "bad", Check()
    with Fixture("network_exposure_server.py", mode) as f:           # real sockets on 127.0.0.1
        web, redis, api, db = f.port, *map(int, f.extra)
        check_ports(p, ipaddress.ip_address("127.0.0.1"), {web, redis, api, db}, {web},
                    {redis: "Redis", api: "Docker API", db: "PostgreSQL"}, strict=True)
    check_listeners(p, SS_BAD if bad else SS_GOOD, {443})
    with tempfile.TemporaryDirectory() as d:
        os.mkdir(d + "/sshd_config.d")
        with open(d + "/sshd_config.d/50-cloud.conf", "w") as f:
            f.write("PasswordAuthentication %s\n" % ("yes" if bad else "no"))
        with open(d + "/sshd_config", "w") as f:
            f.write(SSHD_BAD if bad else SSHD_GOOD)
        check_sshd(p, d + "/sshd_config")
    check_aws(p, sg("0.0.0.0/0" if bad else "10.0.0.0/8", bad), {80, 443})
    return p


EXPECTED = ["(Redis) is reachable", "(Docker API) is reachable", "(PostgreSQL) is reachable", "Redis answers without", "HTTP API answers without",
            "SSH port 22 listens on all", "PostgreSQL port 5432 listens on all", "Redis port 6379 listens on all", "MongoDB port 27017 listens on public",
            "Docker container 'db'", "password login is on", "keyboard-interactive login (can ask for a password through PAM) is on by default",
            "is on (Match User backup)", "root may log in", "empty passwords", "GatewayPorts", "MaxAuthTries 20",
            "LoginGraceTime 0", "port 22 (SSH) open to 0.0.0.0/0", "all ports open to ::/0"]


def refusals():
    """Must end with exit 2, and quickly: foreign hosts, ranges, a server that is off, empty input."""
    me, ok = [sys.executable, os.path.abspath(__file__)], True
    s = socket.socket(); s.bind(("127.0.0.1", 0)); free = s.getsockname()[1]; s.close()
    # --allow replaces the default 80 and 443: a web server on this computer must not decide the result
    for name, args in [("server off", ["ports", "--ports=%d" % free, "--allow=%d" % free]), ("foreign host", ["ports", "203.0.113.7"]),
                       ("range", ["ports", "10.0.0.0/24"]), ("empty input", ["listeners", "-"])]:
        r = subprocess.run(me + args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=30)
        print("%s: exit %d (expected 2)" % (name.capitalize(), r.returncode))
        ok = ok and r.returncode == 2
    return ok


def main(a):
    if a == ["selftest"]:
        code = selftest(sample, EXPECTED)
        return code if refusals() else 1
    if not a or a[0] not in ("ports", "listeners", "sshd", "aws-sg"):
        print(__doc__); return 2
    flags = dict((x.partition("=")[0], x.partition("=")[2]) for x in a[1:] if x.startswith("--"))
    rest = [x for x in a[1:] if not x.startswith("--")]
    known = {"ports": {"--allow", "--ports", "--own-system", "--strict"}, "listeners": {"--allow"}, "aws-sg": {"--allow"}, "sshd": set()}[a[0]]
    if set(flags) - known or len(rest) > 1 or (a[0] != "ports" and not rest):
        print(__doc__); return 2
    try:
        allow = port_list(flags.get("--allow", "80,443"))
        p = Check()
        if a[0] == "ports":
            ip = target(rest[0] if rest else "127.0.0.1", "--own-system" in flags)
            ports = port_list(flags["--ports"]) if "--ports" in flags else set(SENSITIVE)
            print("Host %s, %d ports" % (ip, len(ports | allow)))
            def run():
                check_ports(p, ip, ports | allow, allow, strict="--strict" in flags)
                return p
            return against_server(run)
        path = rest[0]
        if a[0] == "sshd":
            notes = check_sshd(p, path, sys.stdin.read() if path == "-" else None)
        else:
            text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8", errors="replace").read()
            if a[0] == "listeners":
                other = check_listeners(p, text, allow)
                notes = ["not judged, open on a reachable address: port " + ", ".join(str(x) for x in sorted({r[1] for r in other}))] if other else []
                if not p.count and other:
                    raise Unclear(notes[0])
            else:
                notes = []; check_aws(p, text, allow)
    except Unclear as e:
        unclear(str(e))
    except OSError as e:
        unclear("cannot read the input: %s" % e.strerror)
    p.report()
    for n in notes:
        print("Note: " + n)
    return 1 if p.findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
