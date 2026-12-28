#!/bin/bash
# Price/quantity test. Only local/your own test servers. Usage: price-tampering.sh <cart-url>  (POST JSON)
# Environment variables: FIELDS='"productId":"p1",' = additional required fields, TOKEN=... = login, PRICE=... = believable wrong price.
# Expected: server ignores the client price, rejects qty<=0. Control check: 2xx with JSON, same request = same response (order of fields does not matter),
# quantity 2 = different total. Exit: 0 ok, 1 gap, 2 unclear.
# If the server only displays the forged field and the total next to it stays the same: unclear, find out by hand which one is billed.
# If it answers with 200 and an error text without a total, that counts as rejected. 200 without error text and without total: unclear.
# Limit: only knows the price fields price, unitPrice, unit_price, amount, total and the quantity field qty at the top level. No vouchers.
[ $# -ge 1 ] || { sed -n 2,8p "$0"; exit 2; }
exec python3 - "$1" <<'PY'
import json, os, re, sys, urllib.error, urllib.request
E = os.environ.get
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None
net = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
def finish(n, t): print("RESULT: " + t); sys.exit(n)
def unclear(t): finish(2, f"unclear ({t})")
def post(rest):
    """Status and response as JSON; if it is not JSON, the text."""
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + E("TOKEN")} if E("TOKEN") else {})}
    try:
        try: r = net.open(urllib.request.Request(sys.argv[1], ("{" + E("FIELDS", "") + rest + "}").encode(), headers, method="POST"), timeout=15)
        except urllib.error.HTTPError as e: r = e
        s, t = r.status if hasattr(r, "status") else r.code, r.read().decode(errors="replace")
    except (OSError, ValueError): return 0, ""
    try: return s, json.loads(t)
    except ValueError: return s, t
QTY = ("qty", "quantity", "count"); NAME = re.compile(r"total|sum|amount|price", re.I)
def without(x, w): return {k: without(v, w) for k, v in x.items() if k not in w} if isinstance(x, dict) else [without(v, w) for v in x] if isinstance(x, list) else x
def numbers(x, p=()):
    """All numbers in the response with their path, also as text such as "19.99"."""
    if isinstance(x, (dict, list)): return {q: z for k, v in (x.items() if isinstance(x, dict) else enumerate(x)) for q, z in numbers(v, p + (k,)).items()}
    if isinstance(x, bool): return {}
    if isinstance(x, (int, float)): return {p: float(x)}
    return {p: float(x)} if isinstance(x, str) and re.fullmatch(r"-?\d+(\.\d+)?", x) else {}
def is_error(x): return isinstance(x, dict) and (any(x.get(k) for k in ("error", "errors")) or x.get("success") is False or x.get("ok") is False)
short = lambda x: json.dumps(x, ensure_ascii=False)[:200]
b, b2, z = post('"qty":1'), post('"qty":1'), post('"qty":2')
for s, x in (b, b2, z): print("HTTP", s, short(x))
for s, x in (b, b2, z):
    if s // 100 != 2: unclear("normal request without 2xx: server down, or path, login or required fields wrong")
    if x == "": unclear("empty response, not comparable")
    if is_error(x): unclear("normal request returns an error text: set the required fields in FIELDS")
if b[1] != b2[1]: unclear("same request returns varying responses, compare the total by hand")
if b[1] == z[1]: unclear("quantity 1 and 2 return the same response, it probably contains no total")
n1, n2 = numbers(b[1]), numbers(z[1])
totals = [p for p in n1 if p in n2 and n1[p] != n2[p] and str(p[-1] if p else "").lower() not in QTY]
if not totals: unclear("no number in the response depends on the quantity, it probably contains no total")
total = max(totals, key=lambda p: (bool(NAME.search(str(p[-1] if p else ""))), n1[p])); w = n1[total]
print("Total recognised in field", ".".join(map(str, total)) + ":", w)
wrong = E("PRICE") or (str(int(w * .9)) if w >= 10 else str(round(w * .9, 2)))   # 1 may fail only because of a minimum value
gap, unk = False, ""
def has_total(x): return total in numbers(x)
for q in (-5, 0):
    s, x = post(f'"qty":{q}'); print(f"qty {q}: HTTP {s} {short(x)} (expected 4xx)")
    if s in (400, 409, 422): continue
    if s // 100 != 2: unk = f"quantity {q}: status {s} is not a clear rejection"
    elif x == b[1]: print("  Note: treated like quantity 1")
    elif is_error(x) and not has_total(x): print("  Note: rejected, but with status 200 instead of 4xx")
    elif is_error(x) or not has_total(x): unk = f"quantity {q}: status {s}, neither a clear rejection nor a total. Look at the response"
    elif q == 0: unk = "quantity 0 is accepted: does that mean remove, or order for free?"
    else: print("  GAP: negative quantity accepted"); gap = True
for f in ("price", "unitPrice", "unit_price", "amount", "total"):
    for p in ("1", wrong):
        s, x = post(f'"{f}":{p},"qty":1')
        if s in (400, 422) or s // 100 == 2 and is_error(x) and not has_total(x): print(f"{f}={p}: rejected ({s})")
        elif s // 100 != 2: unk = f"{f}={p}: status {s}"
        elif x == b[1]: pass
        elif not has_total(x): unk = f"{f}={p}: response without total, look at it"
        elif without(x, (f,)) == without(b[1], (f,)) and without(b[1], (f, *QTY)) != without(z[1], (f, *QTY)): unk = f"{f} appears forged in the response, the total next to it stays the same: display only, or is it used for billing?"
        else: print(f"  GAP: {f}={p} changes the response: {short(x)}"); gap = True
if gap: finish(1, "gap")
if unk: unclear(unk)
finish(0, "ok (as far as measured)")
PY
