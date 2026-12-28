# Network exposure: firewall, open ports, published containers and SSH

- Topic: network security / operations | Risk: high | Keywords: firewall, default deny, open port, public database, Docker publish, ufw, security group, bastion, zero trust, SSH hardening, sshd_config, PasswordAuthentication, 0.0.0.0/0
- Sources (all read 2026-12-28, own summary):
  1. NewsBlur, "Story of a Hacking" (2021-06-28): https://blog.newsblur.com/2021/06/28/story-of-a-hacking/
  2. Docker, packet filtering and firewalls: https://docs.docker.com/engine/network/packet-filtering-firewalls/, iptables: https://docs.docker.com/engine/network/firewall-iptables/ and publishing ports: https://docs.docker.com/engine/network/port-publishing/
  3. OpenBSD manual, sshd_config: https://man.openbsd.org/sshd_config
  4. Mozilla, OpenSSH guidelines: https://infosec.mozilla.org/guidelines/openssh
  5. AWS, security groups: https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html and Session Manager: https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager.html
  6. Google, BeyondCorp (abstract only): https://research.google/pubs/beyondcorp-a-new-approach-to-enterprise-security/
  7. OWASP, Network Segmentation: https://cheatsheetseries.owasp.org/cheatsheets/Network_Segmentation_Cheat_Sheet.html and Database Security: https://cheatsheetseries.owasp.org/cheatsheets/Database_Security_Cheat_Sheet.html
  8. PostgreSQL, connection settings: https://www.postgresql.org/docs/current/runtime-config-connection.html and Ubuntu, ufw manual: https://manpages.ubuntu.com/manpages/noble/man8/ufw.8.html

## Summary

- **What happened at NewsBlur:** A new MongoDB server went live at 6:10 pm. At 9:35 pm, about 3.5 hours later, an automated attack deleted the database and asked for ransom. The firewall `ufw` was active with a strict allowlist. Docker had opened port 27017 past it, and MongoDB had no user login. The old primary was still intact and saved the data.
- **Why Docker bypasses the host firewall:** Packets for a published port are redirected in the `nat` table, before they reach the chains `ufw` uses. In Docker's words: "effectively ignoring your firewall configuration". `-p 5432:5432` therefore means "open to everybody who can reach this machine", even if `ufw status` says the opposite.
- **Three doors, not one:** (1) the address the service listens on, (2) the rule on the host, (3) the rule in the provider's network (security group, cloud firewall). Only the third one lies in front of Docker by itself; on the host you would have to put your rules into Docker's own chain `DOCKER-USER`. A service is safe if the first is right, and stays safe after one mistake if the third is right too (own conclusion).
- **Default deny:** Everything inbound is closed, single ports are opened with a reason. With ufw: `ufw default deny incoming`. AWS security groups are stateful: answers to allowed requests pass without an extra rule.
- **A database never needs a public address:** OWASP puts it into its own back-end zone that only the application servers reach. This also applies to Redis, Elasticsearch, the Docker API and admin pages.
- **SSH defaults are weaker than many think:** `PasswordAuthentication` and `KbdInteractiveAuthentication` are both `yes` by default. Mozilla warns that `PasswordAuthentication no` alone is not enough, because keyboard-interactive can ask for the same password through PAM.
- **First value wins:** `sshd` takes the first value of a keyword. An `Include sshd_config.d/*.conf` at the top therefore beats your later line `PasswordAuthentication no`. Only `sudo sshd -T` shows what is active.
- **No SSH port at all:** AWS Session Manager works "without the need to open inbound ports, maintain bastion hosts, or manage SSH keys". Google's BeyondCorp goes further and gives the internal network no special trust: who breaks through the perimeter would otherwise reach everything easily.

## Decision / rationale

| Situation | Way in for administrators |
|---|---|
| Platform without servers (Vercel, Railway, managed database) | none: do not run SSH, use the provider's console with a second factor; restrict the database to private network or allowlist |
| 1 to 3 own servers, small team | VPN or the provider's tunnel service; otherwise SSH with keys only, reachable from fixed addresses only |
| Servers in AWS, Google Cloud or Azure | access through the provider's identity (for example Session Manager), no inbound port 22 |
| Many servers, no such service | one hardened bastion, jump with `ProxyJump`, no agent forwarding (Mozilla) |
| Several internal web tools | proxy with login and device check in front of each tool instead of "inside the VPN, therefore allowed" |

The table is an own assessment from the sources, not a quoted rule.

- **Which ports may be public?** 443, and 80 for the redirect. Every other public port needs a named owner and a reason. Behind a CDN or load balancer even 443 is only open to that service, see [load-balancing](load-balancing.md).
- **Container needs no `ports:`** if only other containers use it: services in the same Docker network reach each other without it. For your own access write `127.0.0.1:5432:5432`. Before Docker 28.0.0, neighbors in the same local network could still reach such ports: update.
- **SSH minimum:** `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PermitRootLogin no`, `AllowUsers` with names. Keep a second session open while changing it, and test a new login before you close the first (own rule).
- **Do not trust one layer:** The database needs its own login even inside the private network. NewsBlur relied on the firewall alone and added user logins, a private network and limited delete rights afterwards.
- **Another port than 22** only makes logs quieter. It is not protection and does not count as a check (own assessment).
- **When not to use:** No bastion for one server: it is a second machine to patch. No device-based zero-trust system for a team of a few people (own assessment). No host firewall as the only measure on a Docker host. Do not close SSH before the replacement was tested, including on the day the provider's console is down.
- **Unverified/gap:** The NewsBlur time between start and attack (about 3.5 hours) is one case, not an average. Security groups do not filter everything: AWS names the metadata service and its DNS among the exceptions, so outgoing calls need [security-ssrf-and-egress-control](security-ssrf-and-egress-control.md). Of BeyondCorp only the abstract was read.
- Related: [attack-surface-and-exposed-endpoints](attack-surface-and-exposed-endpoints.md) (what is reachable through HTTP), [security-support-access-and-break-glass](security-support-access-and-break-glass.md), [service-mesh-sidecar-mtls](service-mesh-sidecar-mtls.md), [security-sql-injection](security-sql-injection.md) (rights of the database user), [forgotten-legacy-systems-and-backups](forgotten-legacy-systems-and-backups.md)

## Verify

**(a) Static:** in the project or infrastructure folder.

```zsh
print -- '# 1 Published container ports without 127.0.0.1 (Compose and docker run; is it port 80 or 443?)'
rg -n -g '*compose*.y*ml' -g '*.sh' -g '*.md' -g 'Makefile' -g '*.service' -g '!node_modules' -e '^\s*-\s*["'\'']?(0\.0\.0\.0:|\[::\]:)?(\$\{[^}]+\}|\d{2,5})(-\d+)?:\d{2,5}(-\d+)?(/tcp)?["'\'']?\s*(#.*)?$|\bports: *\[ *["'\'']?(0\.0\.0\.0:)?(\$\{[^}]+\}|\d{2,5})(-\d+)?:\d|published:|network_mode: *["'\'']?host|(\s-p|--publish)[ =]?["'\'']?(0\.0\.0\.0:)?\d+:\d+|--net(work)?[ =]host' .
print -- '# 2 Cloud rules open to the whole internet (each match: is it port 80 or 443?)'
rg -n -i '0\.0\.0\.0/0|["'\'' ]::/0|publicly_?accessible["'\'']?\s*[=:]\s*["'\'']?true' -g '*.tf' -g '*.tfvars' -g '*.y*ml' -g '*.json' -g '*.ts' -g '!node_modules' .
print -- '# 3 Services that listen on every address or accept logins from everywhere'
rg -n --hidden -i 'listen_addresses *= *'\''?(\*|0\.0\.0\.0)|^\s*bind +(0\.0\.0\.0|\*)|bind_?ip(_all)?: *(0\.0\.0\.0|\*|true)|protected-mode +no|tcp://0\.0\.0\.0:237|^\s*host\w*\s.*(0\.0\.0\.0/0|::/0)|^\s*(host\w*|local)\s.*\btrust\s*$|ufw +disable|ufw +allow +(from +any +to +any +port +)?(22|3306|5432|6379|27017)\b|-P +INPUT +ACCEPT' -g '!node_modules' -g '!.git' .
print -- '# 4 SSH settings that open the door (no line with "no" also means: the default is yes)'
rg -n --hidden -i '^\s*(PasswordAuthentication|KbdInteractiveAuthentication|ChallengeResponseAuthentication|PermitEmptyPasswords|PermitRootLogin)[ =]+yes|ssh_pwauth: *(true|yes|1)' -g '!node_modules' -g '!.git' .
```

Tried on invented Compose, shell, Terraform, CloudFormation, `sshd_config`, PostgreSQL, Redis, MongoDB and Docker files: every planted flaw was found. Of 22 harmless lines only `443:443` and `80:8080` match in search 1, as intended. No match proves nothing: many firewalls are only clicked together in the console. Then enter `unclear` and use (b).

| Check | ok / gap / unclear | Evidence (file:line or command) | Smallest fix |
|---|---|---|---|
| From outside only 80 and 443 are reachable, on IPv4 **and** IPv6 | | | close it in the provider's firewall |
| Database, cache, search, queue have no public address | | | private network, `publicly_accessible = false` |
| Published container ports carry `127.0.0.1:` or are gone | | | delete `ports:` or add the address |
| Provider rule on default deny, no `0.0.0.0/0` except 80/443 | | | narrow the source range |
| SSH: passwords and keyboard-interactive off in `sshd -T` | | | file in `sshd_config.d` that sorts first |
| Root login off, users named | | | `PermitRootLogin no`, `AllowUsers` |
| Database asks for a login even in the private network | | | create users, no `trust` |
| Way in was tested without port 22, including an emergency way | | | rehearse once, write it down |

**(b) Dynamic on your own system:** [tests/network-exposure.py](../tests/network-exposure.py) reads the output of your servers and checks ports.

```zsh
# on the server: who listens where? (Docker separately, because ss does not show the way past ufw)
ss -tln | python3 tests/network-exposure.py listeners -
docker ps --format '{{.Names}} {{.Ports}}' | python3 tests/network-exposure.py listeners -
# active SSH settings. Match blocks are only visible in the file, so check both
sudo sshd -T | python3 tests/network-exposure.py sshd -
python3 tests/network-exposure.py sshd /etc/ssh/sshd_config
# AWS rules, read-only
aws ec2 describe-security-groups | python3 tests/network-exposure.py aws-sg -
# from OUTSIDE (another network, not the server): about 30 sensitive ports of one host that belongs to you
python3 tests/network-exposure.py ports app.example.com --own-system
```

Without `--own-system` the port check refuses every public address, and it never takes a range. Only run it against a host you own or have written permission for. It needs one port that must be open (80 or 443). Otherwise a wrong name would look like a perfect firewall, so the result is `unclear`.

**(c) Test of the test:** with this [fixture](../tests/fixtures/network_exposure_server.py) (four real sockets on 127.0.0.1) and invented server outputs.

```zsh
python3 tests/network-exposure.py selftest
```

Trial run 2026-12-28: bad 21 findings in 30 checks, good 0. Server off, foreign host, address range and empty input each end with exit 2 and without a connection to a foreign host. The SSH reading was compared with the real `sshd -T` of macOS on a file with Include, `=` spelling, an old alias and a Match block: same values.

**Not verified dynamically:** the Docker bypass itself (no Docker was running, it rests on sources 1 and 2), a real security group, Session Manager, a check from outside, UDP ports.

Score according to QUALITY.md from an independent review (2026-12-28): 9/10. Source 2, core idea 2, rule/when not to use 2, checks 1.5 (Docker bypass, real security group and view from outside untested; search 1 misses a bare container port), variety 1.5 (one incident report, the rest vendor documentation).
