import os
import re
from pathlib import Path


def _skills_dir():
    here = os.path.dirname(os.path.realpath(__file__))
    candidates = (
        os.path.realpath(os.path.join(here, "..", "skills")),
        os.path.realpath(os.path.join(here, "skills")),
    )
    for cand in candidates:
        if os.path.isfile(os.path.join(cand, "big-tech-architecture-check", "SKILL.md")):
            return cand
    raise RuntimeError(
        "big-tech-architecture plugin: cannot find skills/big-tech-architecture-check/SKILL.md. "
        "Reinstall with `hermes plugins install BURN43/big-tech-architecture --enable`."
    )


def _frontmatter_value(content, key):
    match = re.match(r"^---\n([\s\S]*?)\n---\n", content)
    if not match:
        return ""
    for line in match.group(1).splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip() == key:
            return value.strip().strip("\"'")
    return ""


def register(ctx):
    skill_md = Path(os.path.join(_skills_dir(), "big-tech-architecture-check", "SKILL.md"))
    description = _frontmatter_value(skill_md.read_text(encoding="utf-8"), "description")
    ctx.register_skill("big-tech-architecture-check", skill_md, description=description)
