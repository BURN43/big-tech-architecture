# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-28

First public release.

### Added

- 89 sourced architecture and security entries with decision rules, limits and checks for your own code.
- Agent skill `big-tech-architecture-check` with read-only review workflow, plain-language report template, verified Mermaid data-flow diagram, severity-ordered risk table and `file:line` evidence.
- 40 selftests with deliberately flawed and clean local example servers, plus reference architecture diagrams and docs.
- Native plugin and extension manifests for Claude Code, Codex, Antigravity, Cursor, Devin, Gemini, Copilot, Kimi, OpenCode, Pi, Qwen, Hermes, Muse and Xcode.
- Shell installer for copy, link and all-agent installs, now with `--check`, `--update` and `--uninstall`. Updates keep the existing copy or link mode, and uninstall never removes a foreign skill folder.
- GitHub Actions CI on Ubuntu running `tools/verify.sh` (docs links, installer tests and all selftests) and gitleaks with an allowlist for invented test values in fixtures.
- Changelog, MIT license, security notes and contribution guide.

### Changed

- `TEST-RESULTS.md` is now a short summary. Full logs are attached to the GitHub release and can be generated locally with `python3 tools/test_report.py --full test-results/TEST-RESULTS-FULL.md`; `test-results/` is ignored by Git to keep the skill payload small.

[1.0.0]: https://github.com/BURN43/big-tech-architecture/releases/tag/v1.0.0
