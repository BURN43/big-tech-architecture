# Installing Big Tech Architecture Check for OpenCode

OpenCode loads skills from its global skills folder (`~/.config/opencode/skills/`). Install the self-contained skill there:

```sh
git clone https://github.com/BURN43/big-tech-architecture.git
cd big-tech-architecture
sh tools/install-skill.sh opencode
```

Restart OpenCode, then ask for the skill by name:

```text
Use big-tech-architecture-check to review this project.
```

Or use OpenCode's skill tool to list skills and load `big-tech-architecture-check`.

## Verify

```sh
sh tools/install-skill.sh --check opencode
```

The check must show `ok (copy)` and find `INDEX.md`.

## Update

```sh
git pull
sh tools/install-skill.sh --force opencode
```

## Remove

```sh
rm -rf ~/.config/opencode/skills/big-tech-architecture-check
```

The skill is read-only on the reviewed project unless you explicitly allow dynamic tests. It never needs live or third-party systems.
