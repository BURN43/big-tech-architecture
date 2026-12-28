# Big Tech Architecture

[![CI](https://github.com/BURN43/big-tech-architecture/actions/workflows/ci.yml/badge.svg)](https://github.com/BURN43/big-tech-architecture/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Agent Skill](https://img.shields.io/badge/agent%20skill-SKILL.md-2ea44f)](skills/big-tech-architecture-check/SKILL.md)

How companies like Stripe, Slack, GitHub, Netflix and Cloudflare solve the hard parts of running a SaaS, turned into rules you can check in your own code.

- **89 entries**, one problem each, summarized from public engineering articles and official docs. Every entry names its sources.
- **Checks in the entries:** searches for your code, and where possible a test you run against your local server.
- **An agent skill** that picks the matching entries, checks a project read-only and reports a plain-language summary, Mermaid diagram, severity-ordered risk table and `file:line` evidence.
- **Cross-agent installation** for Claude Code, Codex, Cursor, OpenCode, Gemini, Copilot, Amp, Cline, Windsurf, Hermes, Xcode and other agents that read `SKILL.md` folders.
- **Architecture diagrams** of a large SaaS: an overview, a small setup to start with, and one picture each for request, payment, login, outage, async, database scaling and security.

## Table of Contents

- [How it works](#how-it-works)
- [Installation](#installation)
  - [Let your agent install it](#let-your-agent-install-it)
  - [All agents at once](#all-agents-at-once)
  - [Claude Code](#claude-code)
  - [Codex App and Codex CLI](#codex-app-and-codex-cli)
  - [Antigravity](#antigravity)
  - [Cursor](#cursor)
  - [Devin CLI](#devin-cli)
  - [Factory Droid](#factory-droid)
  - [Gemini CLI](#gemini-cli)
  - [GitHub Copilot CLI](#github-copilot-cli)
  - [Kimi Code](#kimi-code)
  - [OpenCode](#opencode)
  - [Pi](#pi)
  - [Qwen Code](#qwen-code)
  - [Hermes Agent](#hermes-agent)
  - [Muse](#muse)
  - [Other agents and custom folders](#other-agents-and-custom-folders)
- [Quick start](#quick-start)
- [What you get](#what-you-get)
- [Architecture](#architecture)
- [Results](#results)
- [What is where](#what-is-where)
- [Quality and limits](#quality-and-limits)
- [Contributing and license](#contributing-and-license)

## How it works

1. The agent inventories the repository from code, config, dependencies, migrations and tests first. Docs and ADRs are only hints. Then it reads [INDEX.md](INDEX.md) and picks the entries that match your project. A whole-system review checks every entry; a focused question stays limited to its area and is labeled as such.
2. It runs each entry's checks read-only, or a local dynamic test when you allow it, and records `ok`, `gap` or `unclear` with `file:line` evidence. Before reporting, it rechecks every gap against the cited code and callers; guesses stay `unclear`.
3. It writes a report using [docs/REPORT-TEMPLATE.md](docs/REPORT-TEMPLATE.md): three to five plain-language sentences, score, top fixes, a code-verified Mermaid diagram, a risk table ordered by severity with **What can happen?**, strengths, per-entry check tables and what was not checked. See [docs/EXAMPLE-REPORT.md](docs/EXAMPLE-REPORT.md).

## Installation

Installation differs by agent. Install the skill separately for each agent you use, or use the one-command installer for all supported folders. Native commands fetch this repository from GitHub; the shell installer needs `git`, `sh` and `tar`. No configuration is needed after installing; the skill finds its knowledge base next to `SKILL.md` or in the repository root.

### Let your agent install it

Open your coding agent and paste this message:

```text
Fetch and follow the installation instructions from https://raw.githubusercontent.com/BURN43/big-tech-architecture/main/INSTALL.md
```

The agent clones the repository, installs the skill for itself or for all supported agents, checks the install and tells you to start a new session. The same instructions are in [INSTALL.md](INSTALL.md).

### All agents at once

```sh
git clone https://github.com/BURN43/big-tech-architecture.git
cd big-tech-architecture
sh tools/install-skill.sh all
sh tools/install-skill.sh --check all
```

The installer copies a self-contained skill into each supported skills folder, so it also works when an agent ignores symlinks or cannot read outside its skills folder. Existing foreign skills are never overwritten. Use `--link` for a symlink that updates with `git pull`; details and per-agent target names are in [docs/INSTALL.md](docs/INSTALL.md).

### Claude Code

Install as a plugin from this repository's marketplace:

```text
/plugin marketplace add BURN43/big-tech-architecture
/plugin install big-tech-architecture-check@big-tech-architecture
```

Or copy the skill into `~/.claude/skills/` with `sh tools/install-skill.sh claude`.

### Codex App and Codex CLI

Codex CLI:

```sh
codex plugin marketplace add BURN43/big-tech-architecture
codex plugin add big-tech-architecture-check@big-tech-architecture
```

In the Codex App, open Plugins if this marketplace is configured, or use the CLI commands above. For a self-contained skill in `~/.codex/skills/` and `~/.agents/skills/`, run `sh tools/install-skill.sh codex`.

### Antigravity

Install the plugin from this repository:

```sh
agy plugin install https://github.com/BURN43/big-tech-architecture
```

Reinstall with the same command to update.

### Cursor

Copy the skill into Cursor's skills folder from a checkout:

```sh
git clone https://github.com/BURN43/big-tech-architecture.git
cd big-tech-architecture
sh tools/install-skill.sh cursor
```

The repository also includes a Cursor plugin manifest (`.cursor-plugin/plugin.json`).

### Devin CLI

Install the plugin from this repository:

```sh
devin plugins install BURN43/big-tech-architecture
```

Update with `devin plugins update big-tech-architecture-check`.

### Factory Droid

Register the marketplace and install the plugin:

```sh
droid plugin marketplace add https://github.com/BURN43/big-tech-architecture
droid plugin install big-tech-architecture-check@big-tech-architecture
```

### Gemini CLI

Install the extension:

```sh
gemini extensions install https://github.com/BURN43/big-tech-architecture
```

Update later with `gemini extensions update big-tech-architecture`.

### GitHub Copilot CLI

Copy the skill into Copilot's skills folder from a checkout:

```sh
git clone https://github.com/BURN43/big-tech-architecture.git
cd big-tech-architecture
sh tools/install-skill.sh copilot
```

### Kimi Code

In Kimi Code, open `/plugins` and install from this repository:

```text
/plugins install https://github.com/BURN43/big-tech-architecture
```

The repository includes a Kimi plugin manifest (`.kimi-plugin/plugin.json`).

### OpenCode

Tell OpenCode to fetch and follow the setup instructions:

```text
Fetch and follow instructions from https://raw.githubusercontent.com/BURN43/big-tech-architecture/main/.opencode/INSTALL.md
```

The short version is `git clone https://github.com/BURN43/big-tech-architecture.git`, then `sh tools/install-skill.sh opencode` in the checkout. Details: [.opencode/INSTALL.md](.opencode/INSTALL.md).

### Pi

Install as a Pi package from this repository:

```sh
pi install git:github.com/BURN43/big-tech-architecture
```

### Qwen Code

Qwen Code installs Claude Code marketplaces directly:

```sh
qwen extensions install BURN43/big-tech-architecture
```

Update later with `qwen extensions update big-tech-architecture`.

### Hermes Agent

Install as a Hermes plugin from this repository:

```sh
hermes plugins install BURN43/big-tech-architecture --enable
```

Restart active Hermes sessions afterwards. You can also copy the skill into `~/.hermes/skills/` with `sh tools/install-skill.sh hermes`.

### Muse

From a local checkout:

```sh
muse plugins install ./
muse plugins approve big-tech-architecture-check
```

Restart active Muse sessions afterwards.

### Other agents and custom folders

Any agent that reads `SKILL.md` folders can use the installer with its skills directory:

```sh
git clone https://github.com/BURN43/big-tech-architecture.git
cd big-tech-architecture
sh tools/install-skill.sh /path/to/skills
```

Built-in targets: `claude`, `codex`, `universal`, `cursor`, `opencode`, `gemini`, `copilot`, `amp`, `cline`, `windsurf`, `hermes`, `xcode`, `all`. Run `sh tools/install-skill.sh --list` to see every folder, or read [docs/INSTALL.md](docs/INSTALL.md) for copy versus link mode, updates and troubleshooting.

## Quick start

**Look something up:** open [INDEX.md](INDEX.md), find your problem, read that one entry.

**Test your local server:**

```sh
bash tests/ratelimit.sh http://localhost:3000/api/login
```

**See a test find a flaw, without a project of your own:**

```sh
python3 tests/fixtures/server.py bad 19200     # terminal 1: example server with known flaws
bash tests/ratelimit.sh http://127.0.0.1:19200/login    # terminal 2
```

Start it with `good` instead of `bad` for the control run.

> Run the tests only against local servers or your own test systems, never against live or third-party systems.

## What you get

The report follows [REPORT-TEMPLATE.md](docs/REPORT-TEMPLATE.md): a short plain-language summary, score, top fixes, a verified Mermaid diagram, a severity-ordered risk table with "What can happen?" ("Was kann passieren?" in German), strengths, and one full check table per entry. See [EXAMPLE-REPORT.md](docs/EXAMPLE-REPORT.md).

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| Signature is verified before parsing | ok (read) | `src/webhook.ts:18` | none |
| Repeated event has no second effect | gap (measured) | `webhook-forgery.sh`, exit 1 | store the event ID with a unique constraint |

This table is an invented example.

Call it in your project with `/big-tech-architecture-check check the payment webhooks` in Claude Code, `$big-tech-architecture-check check the payment webhooks` in Codex, or a normal question such as "Use big-tech-architecture-check to review my login and payment webhooks" in other agents.

## Architecture

[![Overview: clients, edge, gateway, cells and shared services](diagrams/overview.png)](diagrams/overview.png)

> **This is a map for learning, not a building plan.** 83 components only pay off with very high load and several teams. A new SaaS needs about a dozen: see [Start small](#start-small).

### Start small

[![What a new SaaS needs](diagrams/start-small.png)](diagrams/start-small.png)

[ARCHITECTURE.md](ARCHITECTURE.md#at-the-start-or-only-at-scale) says when each further part is worth it.

### One picture per topic

Click a line to open its diagram.

<details>
<summary><b>One request</b>: from the browser to the database</summary>
<br>

[![One request](diagrams/flow-request.png)](diagrams/flow-request.png)

</details>

<details>
<summary><b>Payment</b>: charge, provider webhook, ledger, errors, reconciliation</summary>
<br>

[![Payment](diagrams/flow-payment.png)](diagrams/flow-payment.png)

</details>

<details>
<summary><b>Login</b>: password, MFA, SSO, password reset</summary>
<br>

[![Login](diagrams/flow-login.png)](diagrams/flow-login.png)

</details>

<details>
<summary><b>Outage</b>: a region fails: who decides, in which order, what can be lost</summary>
<br>

[![Outage](diagrams/flow-outage.png)](diagrams/flow-outage.png)

</details>

<details>
<summary><b>Async</b>: separate queues and workers, limits per customer</summary>
<br>

[![Async](diagrams/async.png)](diagrams/async.png)

</details>

<details>
<summary><b>Database scaling</b>: pool, replicas, shards, standby, backup</summary>
<br>

[![Database scaling](diagrams/database-scaling.png)](diagrams/database-scaling.png)

</details>

<details>
<summary><b>Security</b>: attack and protection per layer</summary>
<br>

[![Security](diagrams/security-map.png)](diagrams/security-map.png)

</details>

**Everything on one page:** [full architecture with all 83 components](diagrams/ultra-saas-full.png). It is tall, so open it on its own and zoom in. More: [how the parts work together](ARCHITECTURE.md), [all diagram files](diagrams/README.md).

## Results

| Result | Exit code | Meaning |
|---|---|---|
| ok | 0 | The test measured the behavior and found no gap |
| gap | 1 | The test found a flaw |
| unclear | 2 | Nothing was measured, for example server off, wrong path or missing token. This is not ok |

A search without a hit is also `unclear`. It only means that this spelling was not found.

- **[Report template](docs/REPORT-TEMPLATE.md):** required structure: plain-language summary, Mermaid diagram, severity-ordered risk table with "What can happen?" ("Was kann passieren?" in German), per-entry checks, limits.
- **[Example report](docs/EXAMPLE-REPORT.md):** what the skill delivers, with plain-language summary, diagram, gaps, evidence and fixes.
- **[Test results](TEST-RESULTS.md):** every selftest, what it checks and its result. The full output of each test is attached to the [GitHub releases](https://github.com/BURN43/big-tech-architecture/releases) and can be generated locally with `python3 tools/test_report.py --full`.

## What is where

| Path | Content |
|---|---|
| [INDEX.md](INDEX.md) | Entry point: problem, entry, risk, keywords, test |
| [COMPONENTS.md](COMPONENTS.md) | SaaS building blocks and the entries that cover them |
| [TOPICS.md](TOPICS.md) | Topics by area, including open ones |
| [ARCHITECTURE.md](ARCHITECTURE.md), [diagrams/](diagrams/README.md) | Reference architecture as PNG, HTML and Mermaid |
| `entries/` | The knowledge entries |
| [tests/](tests/README.md) | Tests, example servers and selftests |
| [docs/INSTALL.md](docs/INSTALL.md) | Install for Claude, Codex, Cursor, OpenCode, Gemini, Copilot and other agents |
| [tools/install-skill.sh](tools/install-skill.sh) | Installer with copy, link, update, uninstall, check and all-agent targets |
| [tools/verify.sh](tools/verify.sh) | Local checks: docs, installer tests and selftests |
| [docs/REPORT-TEMPLATE.md](docs/REPORT-TEMPLATE.md) | Required report structure and style rules |
| [docs/EXAMPLE-REPORT.md](docs/EXAMPLE-REPORT.md) | Report on the example server |
| [TEST-RESULTS.md](TEST-RESULTS.md) | Summary of all selftests, generated by `tools/test_report.py` |
| [skills/big-tech-architecture-check/SKILL.md](skills/big-tech-architecture-check/SKILL.md) | The skill for coding agents |
| [skill-router/](skill-router/SKILL.md) | Optional skill that combines this repository with other design and security skills |
| [QUALITY.md](QUALITY.md) | Quality bar and how entries are scored |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to add or change an entry |

## Quality and limits

- Every entry must reach 8 out of 10 in the [rubric](QUALITY.md). The entries were written and reviewed by AI agents, and the reviewer was never the author.
- The tests were checked against bundled example servers with built-in flaws and against control servers without them. They were not run against real accounts at Stripe, Okta, Cloudflare or similar services.
- The large diagrams are a reference, not a building plan. A small SaaS needs little of it, see [Start small](#start-small). [ARCHITECTURE.md](ARCHITECTURE.md) says what to build from the start and what to add only at scale.
- Company articles describe one point in time. Check versions, limits and prices in the current docs before you rely on them.
- This is not a certification, a penetration test or legal advice.

This project is not affiliated with the companies it mentions. The summaries are written in our own words. Names and linked articles belong to their owners.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) for adding or changing entries, [CHANGELOG.md](CHANGELOG.md) for releases and [SECURITY.md](SECURITY.md) for reporting flaws. Run all checks locally with `sh tools/verify.sh`. GitHub Actions runs the same checks on Ubuntu for every push and pull request.

[MIT](LICENSE). It covers the texts, tests, tools and diagrams of this repository, not the linked articles.
