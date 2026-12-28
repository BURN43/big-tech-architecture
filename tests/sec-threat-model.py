#!/usr/bin/env python3
"""Form check of a boundary table in the threat model.
  sec-threat-model.py selftest
  sec-threat-model.py MODEL.md
Expects a table whose header contains 'boundary', 'threat' and 'hold' (upper or lower case). Does not judge the content."""
import os, re, sys, tempfile
from sec_helpers import Check, unclear


def rows(text):
    header, out = None, []
    for z in text.splitlines():
        if not z.startswith("|"):
            if header: break
            continue
        cells = [c.strip() for c in z.strip().strip("|").split("|")]
        if header is None:
            if all(any(w in c.lower() for c in cells) for w in ("boundary", "threat", "hold")): header = cells
        elif not re.match(r"^[-: ]+$", cells[0]):
            out.append(cells)
    return header, out


def check(path):
    p = Check()
    with open(path, encoding="utf-8") as f:
        text = f.read()
    header, table = rows(text)
    if not table:
        return None
    column, found = [i for i, c in enumerate(header) if "threat" in c.lower()][0], set()
    for r in table:
        p.expect(len(r) == len(header) and all(c and c.lower() not in ("?", "todo", "tbd") for c in r), "cell empty or open in row " + r[0])
        m = re.search(r"\(([STRIDE](?:, ?[STRIDE])*)\)", r[column]) if len(r) > column else None
        p.expect(m, "no STRIDE letters in row " + r[0])
        found |= set(re.findall("[STRIDE]", m.group(1))) if m else set()
    p.expect(found == set("STRIDE"), "threat type covered nowhere: " + ", ".join(sorted(set("STRIDE") - found)))
    targets = [z for z in re.findall(r"\]\(([^)#\s]+)", text) if "://" not in z]
    dead = [z for z in targets if not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(path)), z))]
    p.expect(not dead, "dead link: " + ", ".join(dead))
    p.expect(len(text.splitlines()) <= 250, "longer than 250 lines")
    return p


GOOD = "| No. | Boundary | Threat | Must hold |\n|---|---|---|---|\n| 1 | a | x (S, T, R) | y |\n| 2 | b | x (I, D, E) | y |\n"
BAD = "| No. | Boundary | Threat | Must hold |\n|---|---|---|---|\n| 1 | a | x (S, T) | |\n| 2 | b | x | y |\n\n[gone](missing.md)\n" + "\n" * 250

if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        with tempfile.TemporaryDirectory() as o:
            e = []
            for t in (GOOD, BAD, "no model\n"):
                q = os.path.join(o, "m.md")
                with open(q, "w", encoding="utf-8") as f: f.write(t)
                e.append(check(q))
        e[1].report("bad"); e[0].report("good")
        ok = not e[0].findings and len(e[1].findings) == 5 and e[2] is None
        print("SELFTEST: " + ("ok (bad detected, good clean)" if ok else "FAILED")); sys.exit(0 if ok else 1)
    if len(sys.argv) != 2: sys.exit(__doc__)
    p = check(sys.argv[1])
    if p is None: unclear("no boundary table found")
    p.report(); sys.exit(1 if p.findings else 0)
