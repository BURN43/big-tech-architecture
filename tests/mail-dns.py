#!/usr/bin/env python3
# Checks SPF, DKIM, DMARC from a saved records file OR via dig for ONE DOMAIN OF YOUR OWN.
# Usage: python3 mail-dns.py file RECORDS.txt DOMAIN SELECTOR   |   python3 mail-dns.py live DOMAIN SELECTOR   |   python3 mail-dns.py selftest
# (live only queries public DNS records of the given domain, sends no emails.)
import sys, os, re, base64, subprocess
def load_file(path):
    recs = {}
    for l in open(path):
        if l.startswith("#") or not l.strip(): continue
        t, n, v = l.rstrip("\n").split(" ", 2); recs.setdefault(n.lower(), []).append(v)
    return recs
def load_live(domain, sel):
    recs = {}
    for n in (domain, f"{sel}._domainkey.{domain}", f"_dmarc.{domain}"):
        out = subprocess.run(["dig", "+short", "TXT", n], capture_output=True, text=True).stdout
        recs[n.lower()] = [re.sub(r'"\s*"', "", x).strip('"') for x in out.splitlines() if x.strip()]
    return recs
def check(recs, domain, sel):
    gaps = []; domain = domain.lower()
    spf = [v for v in recs.get(domain, []) if v.lower().startswith("v=spf1")]
    if len(spf) == 0: gaps.append("SPF missing")
    elif len(spf) > 1: gaps.append("more than one SPF record (SPF is then invalid, RFC 7208)")
    for s in spf:
        if re.search(r"\+all|\s\?all|\sall\b(?!\s)", s) and not re.search(r"[-~]all", s): gaps.append("SPF does not end with -all or ~all: " + s)
        if "+all" in s: gaps.append("SPF allows every sender with +all")
        if len(re.findall(r"\b(include:|a\b|mx\b|ptr\b|exists:|redirect=)", s)) > 10: gaps.append("SPF over 10 DNS lookups (RFC 7208, not in the sources read)")
    dk = [v for v in recs.get(f"{sel}._domainkey.{domain}", []) if "v=dkim1" in v.lower() or "p=" in v.lower()]
    if not dk: gaps.append("DKIM record for selector missing")
    else:
        m = re.search(r"p=([A-Za-z0-9+/=]*)", dk[0]); p = m.group(1) if m else ""
        if not p: gaps.append("DKIM key empty (revoked)")
        else:
            nbytes = len(base64.b64decode(p + "=" * (-len(p) % 4)))
            if nbytes < 160: gaps.append(f"DKIM key apparently below 1024 bits (Google requires at least 1024, recommends 2048); DER length {nbytes} bytes")
    dm = [v for v in recs.get(f"_dmarc.{domain}", []) if v.upper().startswith("V=DMARC1")]
    if not dm: gaps.append("DMARC missing")
    else:
        pol = re.search(r"\bp=(\w+)", dm[0], re.I)
        if not pol: gaps.append("DMARC without p=")
        elif pol.group(1).lower() == "none": gaps.append("DMARC p=none: monitoring only, no protection against forgery (ok as a starting phase)")
        if "rua=" not in dm[0]: gaps.append("DMARC without rua= (no reports)")
    print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); return not gaps
if __name__ == "__main__":
    a = sys.argv[1:]; here = os.path.dirname(os.path.abspath(__file__))
    if a[0] == "selftest":
        g = check(load_file(here + "/fixtures/mail_dns_good.txt"), "example.test", "sel1"); b = check(load_file(here + "/fixtures/mail_dns_bad.txt"), "example.test", "sel1")
        ok = g and not b; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 2)
    recs = load_file(a[1]) if a[0] == "file" else load_live(a[1], a[2])
    sys.exit(0 if check(recs, a[2] if a[0] == "file" else a[1], a[3] if a[0] == "file" else a[2]) else 1)
