#!/usr/bin/env python3
"""Tests tools/install-skill.sh in a temporary HOME, including update and uninstall. Usage: python3 tools/test_install.py"""
import os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "install-skill.sh")

def run(home, *args):
    env = dict(os.environ, HOME=home)
    return subprocess.run(["sh", SCRIPT, *args], capture_output=True, text=True, env=env)

def ok(cond, msg, p=None):
    if not cond:
        detail = ""
        if p is not None:
            detail = "\nstdout: %s\nstderr: %s" % (p.stdout.strip(), p.stderr.strip())
        raise AssertionError(msg + detail)

def main():
    tmp = tempfile.mkdtemp(prefix="big-tech-install-")
    try:
        home = os.path.join(tmp, "home")
        os.makedirs(home)
        p = run(home, "--list")
        ok(p.returncode == 0 and "claude" in p.stdout and "windsurf" in p.stdout, "--list misses targets", p)

        names = ["claude", "codex", "cursor", "opencode", "gemini", "copilot", "amp", "cline", "windsurf", "hermes", "xcode"]
        for name in names:
            p = run(home, name)
            ok(p.returncode == 0, "copy install failed for " + name, p)
            ok("Installed (copy)" in p.stdout, "no copy install message for " + name, p)
        expected = {
            "claude": ".claude/skills",
            "codex": ".codex/skills",
            "cursor": ".cursor/skills",
            "opencode": ".config/opencode/skills",
            "gemini": ".gemini/skills",
            "copilot": ".copilot/skills",
            "amp": ".amp/skills",
            "cline": ".cline/skills",
            "windsurf": ".codeium/windsurf/skills",
            "hermes": ".hermes/skills",
            "xcode": "Library/Developer/Xcode/CodingAssistant/codex/skills",
        }
        for name in names:
            d = os.path.join(home, expected[name], "big-tech-architecture-check")
            ok(os.path.isfile(os.path.join(d, "SKILL.md")), "missing SKILL.md for " + name)
            ok(os.path.isfile(os.path.join(d, "INDEX.md")), "missing INDEX.md for " + name)
            ok(os.path.isfile(os.path.join(d, "entries", "rate-limiting.md")), "missing entries for " + name)
            ok(os.path.isfile(os.path.join(d, "docs", "REPORT-TEMPLATE.md")), "missing report template for " + name)
            ok(not os.path.exists(os.path.join(d, ".git")), "copied .git for " + name)
            ok(open(os.path.join(d, "SKILL.md")).read().startswith("---\nname: big-tech-architecture-check\n"), "wrong SKILL.md for " + name)
        ok(os.path.isfile(os.path.join(home, ".agents", "skills", "big-tech-architecture-check", "INDEX.md")), "codex did not install universal copy")

        p = run(home, "--check", "claude", "opencode", "windsurf")
        ok(p.returncode == 0 and p.stdout.count("ok (copy):") == 3, "--check failed on copies", p)

        # A second install must not overwrite unless --force is given.
        skill = os.path.join(home, ".claude", "skills", "big-tech-architecture-check", "SKILL.md")
        marker = "\n<!-- local marker -->\n"
        with open(skill, "a") as f: f.write(marker)
        p = run(home, "claude")
        ok(p.returncode == 0 and "Already installed" in p.stdout and marker in open(skill).read(), "second install overwrote without --force", p)
        p = run(home, "--force", "claude")
        ok(p.returncode == 0 and marker not in open(skill).read(), "--force did not refresh the copy", p)

        # Foreign folders must never be overwritten, with or without --force.
        foreign = os.path.join(home, ".cursor", "skills", "big-tech-architecture-check")
        shutil.rmtree(foreign)
        os.makedirs(foreign)
        with open(os.path.join(foreign, "SKILL.md"), "w") as f: f.write("---\nname: other-skill\ndescription: x\n---\n")
        p = run(home, "--force", "cursor")
        ok(p.returncode != 0 and "belongs to something else" in p.stderr, "foreign skill was overwritten", p)
        ok("other-skill" in open(os.path.join(foreign, "SKILL.md")).read(), "foreign skill changed", p)

        # Link mode in a fresh HOME; the symlink must resolve the KB in the repo parent.
        home2 = os.path.join(tmp, "home2")
        os.makedirs(home2)
        p = run(home2, "--link", "claude")
        ok(p.returncode == 0 and "Installed (link)" in p.stdout, "link install failed", p)
        link = os.path.join(home2, ".claude", "skills", "big-tech-architecture-check")
        ok(os.path.islink(link) and os.path.realpath(link) == os.path.join(ROOT, "skills", "big-tech-architecture-check"), "wrong symlink target", p)
        p = run(home2, "--check", "claude")
        ok(p.returncode == 0 and "ok (link):" in p.stdout, "--check failed on link", p)

        # Missing install reports failure.
        p = run(home2, "--check", "cursor")
        ok(p.returncode != 0 and "MISSING:" in p.stdout, "--check accepted a missing install", p)

        # Update refreshes a copy and removes local markers.
        with open(skill, "a") as f: f.write(marker)
        p = run(home, "--update", "claude")
        ok(p.returncode == 0 and "Updated (copy)" in p.stdout, "--update failed for a copy", p)
        ok(marker not in open(skill).read(), "--update kept a local marker", p)

        # Update preserves link mode and keeps the symlink.
        p = run(home2, "--update", "claude")
        ok(p.returncode == 0 and "Updated (link)" in p.stdout and os.path.islink(link), "--update did not preserve link mode", p)
        ok(os.path.realpath(link) == os.path.join(ROOT, "skills", "big-tech-architecture-check"), "--update changed the link target", p)

        # Update refuses foreign folders and does not install missing named targets.
        foreign_before = open(os.path.join(home, ".cursor", "skills", "big-tech-architecture-check", "SKILL.md")).read()
        p = run(home, "--update", "cursor")
        ok(p.returncode != 0 and "belongs to something else" in p.stderr, "--update touched a foreign skill", p)
        ok(open(os.path.join(home, ".cursor", "skills", "big-tech-architecture-check", "SKILL.md")).read() == foreign_before, "foreign skill changed during update", p)
        home4 = os.path.join(tmp, "home4")
        os.makedirs(home4)
        p = run(home4, "--update", "claude")
        ok(p.returncode != 0 and "Not installed:" in p.stderr, "--update accepted a missing install", p)

        # Update --all refreshes installed targets only, without creating new ones.
        p = run(home4, "claude")
        ok(p.returncode == 0, "install before update --all failed", p)
        p = run(home4, "--link", "cursor")
        ok(p.returncode == 0, "link install before update --all failed", p)
        p = run(home4, "--update", "all")
        ok(p.returncode == 0 and "Updated (copy)" in p.stdout and "Updated (link)" in p.stdout, "update --all failed", p)
        ok(not os.path.exists(os.path.join(home4, ".codex")), "update --all created a missing target", p)

        # Uninstall removes copies and links only, leaves foreign folders alone and reports missing named targets.
        p = run(home4, "--uninstall", "claude")
        ok(p.returncode == 0 and not os.path.exists(os.path.join(home4, ".claude", "skills", "big-tech-architecture-check")), "uninstall did not remove a copy", p)
        p = run(home4, "--uninstall", "cursor")
        ok(p.returncode == 0 and not os.path.lexists(os.path.join(home4, ".cursor", "skills", "big-tech-architecture-check")), "uninstall did not remove a link", p)
        ok(os.path.isfile(os.path.join(ROOT, "skills", "big-tech-architecture-check", "SKILL.md")), "uninstall removed the source skill")
        p = run(home4, "--uninstall", "claude")
        ok(p.returncode != 0 and "Not installed:" in p.stderr, "uninstall accepted a missing install", p)
        p = run(home, "--uninstall", "cursor")
        ok(p.returncode != 0 and "belongs to something else" in p.stderr, "uninstall touched a foreign skill", p)
        ok("other-skill" in open(os.path.join(home, ".cursor", "skills", "big-tech-architecture-check", "SKILL.md")).read(), "foreign skill changed during uninstall", p)
        # Custom folder target and "all".
        custom = os.path.join(tmp, "my skills")
        p = run(home2, custom)
        ok(p.returncode == 0 and os.path.isfile(os.path.join(custom, "big-tech-architecture-check", "SKILL.md")), "custom folder install failed", p)
        home3 = os.path.join(tmp, "home3")
        os.makedirs(home3)
        p = run(home3, "all")
        ok(p.returncode == 0 and open(os.path.join(home3, ".claude", "skills", "big-tech-architecture-check", "INDEX.md")).read(), "all install failed", p)
        p = run(home3, "--check", "all")
        ok(p.returncode == 0, "--check all failed", p)
        p = run(home3, "--update", "all")
        ok(p.returncode == 0 and "Updated" in p.stdout, "update all failed", p)
        p = run(home3, "--uninstall", "all")
        ok(p.returncode == 0 and not os.path.exists(os.path.join(home3, ".claude", "skills", "big-tech-architecture-check")), "uninstall all failed", p)
        ok(not os.path.exists(os.path.join(home3, ".codex", "skills", "big-tech-architecture-check")), "uninstall all left a target behind", p)
        ok(not os.path.exists(os.path.join(home3, ".agents", "skills", "big-tech-architecture-check")), "uninstall all left universal copy behind", p)
        print("Installer tests: ok")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as e:
        print("Installer tests: FAILED: %s" % e)
        sys.exit(1)
