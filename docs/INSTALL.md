# Install and use the skill

The skill works with any coding agent that reads `SKILL.md` folders. Installation differs by agent; install it separately for each agent you use, or use the one-command installer for all supported skills folders. Native plugin commands fetch this repository from GitHub; the shell installer needs `git`, `sh` and `tar`.

To let a coding agent do the install, paste this into the agent:

```text
Fetch and follow the installation instructions from https://raw.githubusercontent.com/BURN43/big-tech-architecture/main/INSTALL.md
```

## Native install commands

These use the plugin and extension manifests included in this repository.

| Agent | Command |
|---|---|
| Claude Code | `/plugin marketplace add BURN43/big-tech-architecture` then `/plugin install big-tech-architecture-check@big-tech-architecture` |
| Codex CLI | `codex plugin marketplace add BURN43/big-tech-architecture` then `codex plugin add big-tech-architecture-check@big-tech-architecture` |
| Antigravity | `agy plugin install https://github.com/BURN43/big-tech-architecture` |
| Devin CLI | `devin plugins install BURN43/big-tech-architecture` |
| Factory Droid | `droid plugin marketplace add https://github.com/BURN43/big-tech-architecture` then `droid plugin install big-tech-architecture-check@big-tech-architecture` |
| Gemini CLI | `gemini extensions install https://github.com/BURN43/big-tech-architecture` |
| Kimi Code | `/plugins install https://github.com/BURN43/big-tech-architecture` |
| OpenCode | tell OpenCode: `Fetch and follow instructions from https://raw.githubusercontent.com/BURN43/big-tech-architecture/main/.opencode/INSTALL.md` |
| Pi | `pi install git:github.com/BURN43/big-tech-architecture` |
| Qwen Code | `qwen extensions install BURN43/big-tech-architecture` |
| Hermes Agent | `hermes plugins install BURN43/big-tech-architecture --enable` |
| Muse | `muse plugins install ./` then `muse plugins approve big-tech-architecture-check` in a local checkout |

Restart active agent sessions after installing a plugin or extension. For agents without a native plugin command here, use the shell installer below.

## Shell installer for all agents

Get the repository once:

```sh
git clone https://github.com/BURN43/big-tech-architecture.git
cd big-tech-architecture
```

Install for all supported skills folders:

```sh
sh tools/install-skill.sh all
sh tools/install-skill.sh --check all
```

This copies a self-contained skill (about 8 MB) into every folder below, so it also works when an agent ignores symlinks or cannot read outside its skills folder. Run it again on another machine or when you add an agent.

| Agent | Target name | Installed to |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/skills) | `claude` | `~/.claude/skills/` |
| [OpenAI Codex](https://learn.chatgpt.com/docs/build-skills) | `codex` | `~/.codex/skills/` and `~/.agents/skills/` |
| Universal `SKILL.md` agents | `universal` | `~/.agents/skills/` |
| Cursor | `cursor` | `~/.cursor/skills/` |
| OpenCode | `opencode` | `~/.config/opencode/skills/` |
| Gemini CLI / Gemini agents | `gemini` | `~/.gemini/skills/` |
| GitHub Copilot CLI | `copilot` | `~/.copilot/skills/` |
| Amp | `amp` | `~/.amp/skills/` |
| Cline | `cline` | `~/.cline/skills/` |
| Windsurf | `windsurf` | `~/.codeium/windsurf/skills/` |
| Hermes | `hermes` | `~/.hermes/skills/` |
| Xcode Codex assistant | `xcode` | `~/Library/Developer/Xcode/CodingAssistant/codex/skills/` |
| Any other folder | `/path/to/skills` | your folder, with `big-tech-architecture-check/` inside it |

Useful commands:

```sh
sh tools/install-skill.sh --list                 # show every target and folder
sh tools/install-skill.sh claude codex cursor   # only named agents
sh tools/install-skill.sh /path/to/skills       # custom skills folder
sh tools/install-skill.sh --check all           # verify SKILL.md and INDEX.md are readable
sh tools/install-skill.sh --update all          # refresh installed copies and links
sh tools/install-skill.sh --uninstall all       # remove only this skill
```

The installer never overwrites another skill. Start a new agent session after installing.

### Copy or link

- **Default (`--copy`)** copies the self-contained skill. It works in sandboxed agents and agents that ignore symlinks. After `git pull`, refresh it with `sh tools/install-skill.sh --update all`.
- **`--link`** creates a symlink to this repository (`sh tools/install-skill.sh --link claude`). Updates arrive with `git pull`, but the agent must be able to read this repository path.
- **`--update`** keeps each existing install's mode, so copies stay copies and links stay links. Add `--copy` or `--link` to switch the mode, or use `--force` to overwrite an existing install. With `all`, missing targets are skipped.

The skill finds its knowledge base by checking `$BIG_TECH_KB`, then the folder of `SKILL.md`, then its parent and grandparent (`skills/big-tech-architecture-check/SKILL.md` in this repository). If none contains `INDEX.md`, the agent asks for the path.

## Use

Open your project in the agent and call the skill:

| Agent | Call |
|---|---|
| Claude Code | `/big-tech-architecture-check check the payment webhooks` |
| Codex | `$big-tech-architecture-check check the payment webhooks` |
| Other agents | ask in normal words, for example "Use big-tech-architecture-check to review the login and payment webhooks" |

A normal question works too, for example "Check whether one tenant can read another tenant's data." The agent then decides whether to use the skill.

## What you get

The report follows [REPORT-TEMPLATE.md](REPORT-TEMPLATE.md): a short plain-language summary, score, top fixes, a verified Mermaid diagram, a severity-ordered risk table with "What can happen?" ("Was kann passieren?" in German), strengths, and one full check table per entry. See [EXAMPLE-REPORT.md](EXAMPLE-REPORT.md).

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| Signature is verified before parsing | ok (read) | `src/webhook.ts:18` | none |
| Repeated event has no second effect | gap (measured) | `webhook-forgery.sh`, exit 1 | store the event ID with a unique constraint |

This table is an invented example.

## Update and remove

- **Update installed copies and links:** `git pull` in this folder, then `sh tools/install-skill.sh --update all`. The installer refreshes only existing installs and preserves each copy or link mode.
- **Verify an install:** `sh tools/install-skill.sh --check all`.
- **Remove a skill install:** `sh tools/install-skill.sh --uninstall all`, or name targets such as `claude codex`. Foreign folders are never removed. A missing named target reports an error; `--uninstall all` skips targets that were not installed. Links are removed without touching the repository.
- **Switch copy and link:** `sh tools/install-skill.sh --update --link claude` or `--update --copy claude`.
- **Remove a plugin:** use the agent's plugin manager, for example `claude plugin uninstall big-tech-architecture-check@big-tech-architecture` or `codex plugin remove big-tech-architecture-check@big-tech-architecture`.

## Problems

| Problem | Solution |
|---|---|
| The agent does not know the skill | Start a new session. Run `sh tools/install-skill.sh --check all` and check that `big-tech-architecture-check/SKILL.md` opens in the skills folder |
| The installer refuses a folder | A different skill already uses that name. Move it away first; the installer never overwrites foreign folders |
| The skill cannot find the entries | Set `BIG_TECH_KB` to this repository, for example `export BIG_TECH_KB="/path/to/big-tech-architecture"` |
| A plugin command cannot find the marketplace | Check that the agent version supports plugin marketplaces and that the repository is reachable. The shell installer works without a marketplace |
| A test says `unclear` | Nothing was measured. Check server, path and token, see [tests/README.md](../tests/README.md) |
