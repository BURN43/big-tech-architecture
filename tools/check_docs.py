#!/usr/bin/env python3
"""Checks links, anchors, entry lists and test names in the docs. Usage: python3 tools/check_docs.py   Exit 0 = ok, 1 = problems."""
import glob, json, os, re, sys
from urllib.parse import unquote
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
read = lambda p: open(p, encoding="utf-8").read()
no_code = lambda s: re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", s, flags=re.S))

def anchors(path):
    found = {}
    for title in re.findall(r"^#{1,6} +(.+?) *$", re.sub(r"```.*?```", "", read(path), flags=re.S), re.M):
        title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title)
        slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        n = found.get(slug, -1) + 1; found[slug] = n
        if n: found["%s-%d" % (slug, n)] = 0
    return found

bad = []
docs = sorted(p for p in glob.glob("**/*.md", recursive=True) if not p.startswith("test-results/"))
for doc in docs:
    for link in re.findall(r"\]\(<?([^)>\s]+)>?\)", no_code(read(doc))):
        if re.match(r"[a-z]+:", link): continue
        path, _, anchor = unquote(link).partition("#")
        target = os.path.normpath(os.path.join(os.path.dirname(doc), path)) if path else doc
        if not os.path.exists(target): bad.append("%s: dead link %s" % (doc, link))
        elif anchor and target.endswith(".md") and anchor not in anchors(target): bad.append("%s: dead anchor %s" % (doc, link))
    for test in re.findall(r"\btests/[\w./-]+\.(?:sh|py|js|sql|txt)\b", read(doc)):
        if (doc.startswith("entries/") or doc in ("INDEX.md", "README.md")) and not os.path.exists(test): bad.append("%s: missing test %s" % (doc, test))
for p in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", ".codex-plugin/plugin.json",
          ".agents/plugins/marketplace.json", ".cursor-plugin/plugin.json", ".antigravity-plugin/plugin.json",
          ".devin-plugin/plugin.json", ".kimi-plugin/plugin.json", ".muse-plugin/plugin.json",
          ".muse-plugin/marketplace.json", "gemini-extension.json", "package.json"):
    try:
        json.loads(read(p))
    except (OSError, ValueError) as e:
        bad.append("%s: invalid JSON (%s)" % (p, e))
if read("SKILL.md") != read("skills/big-tech-architecture-check/SKILL.md"):
    bad.append("SKILL.md and skills/big-tech-architecture-check/SKILL.md differ")
for p in ("SKILL.md", "skills/big-tech-architecture-check/SKILL.md", "skill-router/SKILL.md"):
    m = re.match(r"^---\n(.*?)\n---\n", read(p), re.S)
    if not m:
        bad.append("%s: missing frontmatter" % p); continue
    fm = m.group(1)
    name = re.search(r"^name:[ \t]*(.+)$", fm, re.M)
    desc = re.search(r"^description:[ \t]*(.+)$", fm, re.M)
    if not name or len(name.group(1).strip()) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name.group(1).strip()):
        bad.append("%s: invalid skill name" % p)
    if not desc or not (0 < len(desc.group(1).strip()) <= 1024):
        bad.append("%s: invalid skill description" % p)
entries = [os.path.basename(p) for p in glob.glob("entries/*.md") if not p.endswith("_TEMPLATE.md")]
for lst in ("INDEX.md", "TOPICS.md"):
    text = read(lst)
    bad += ["%s: entry not listed %s" % (lst, e) for e in entries if "entries/" + e not in text]
print("\n".join(bad))
print("Files: %d, entries: %d, problems: %d" % (len(docs), len(entries), len(bad)))
sys.exit(1 if bad else 0)
