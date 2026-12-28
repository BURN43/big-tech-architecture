# Install Big Tech Architecture Check with your agent

If you are a coding agent asked to install this skill, follow these steps. Do not change the user's project files.

1. Clone this repository into a temporary folder:

   ```sh
   tmp="$(mktemp -d)"
   git clone --depth 1 https://github.com/BURN43/big-tech-architecture.git "$tmp/repo"
   ```

2. Install the self-contained skill for the current agent, or for all supported agents on the machine:

   ```sh
   sh "$tmp/repo/tools/install-skill.sh" all
   ```

   If you know the exact agent, you can install only for it instead:

   | Agent | Target |
   |---|---|
   | Claude Code | `claude` |
   | Codex | `codex` |
   | Cursor | `cursor` |
   | OpenCode | `opencode` |
   | Gemini CLI | `gemini` |
   | GitHub Copilot CLI | `copilot` |
   | Amp | `amp` |
   | Cline | `cline` |
   | Windsurf | `windsurf` |
   | Hermes Agent | `hermes` |
   | Xcode Codex assistant | `xcode` |
   | Any other `SKILL.md` agent | `universal` or `/path/to/skills` |

   For example: `sh "$tmp/repo/tools/install-skill.sh" claude`. The installer copies the whole skill and knowledge base into the agent's skills folder and never overwrites a foreign skill.

3. Check the install:

   ```sh
   sh "$tmp/repo/tools/install-skill.sh" --check all
   ```

   Every line must say `ok` and point to a folder that contains `INDEX.md`.

   Later, after a `git pull`, refresh installed copies and links with `sh tools/install-skill.sh --update all`. Remove them with `sh tools/install-skill.sh --uninstall all`.

4. Remove the temporary clone and tell the user to start a new agent session. Then use the skill by name:

   - Claude Code: `/big-tech-architecture-check check the payment webhooks`
   - Codex: `$big-tech-architecture-check check the payment webhooks`
   - Other agents: "Use big-tech-architecture-check to review the login and payment webhooks"

Do not run the tests in `tests/` against live systems. Do not ask for secrets in chat. If the clone needs GitHub access, ask the user to sign in to GitHub or use a repository they can access.

For native plugin installs and troubleshooting, see [docs/INSTALL.md](docs/INSTALL.md).
