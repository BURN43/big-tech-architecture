#!/bin/sh
# Install the skill into coding-agent skill folders. Foreign skills are never overwritten.
# Usage:
#   sh tools/install-skill.sh [--copy|--link] [--force] TARGET [TARGET...]
#   sh tools/install-skill.sh --check TARGET [TARGET...]
#   sh tools/install-skill.sh --list
# Targets: claude codex universal cursor opencode gemini copilot amp cline windsurf hermes xcode all FOLDER
# Default is --copy (self-contained). --link symlinks to this repository and updates with git pull.
R=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
NAME=big-tech-architecture-check
MODE=copy
FORCE=0
CHECK=0
LIST=0
FAIL=0

usage() {
  sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
}

list_targets() {
  cat <<'EOF'
claude      ~/.claude/skills
codex       ~/.codex/skills and ~/.agents/skills
universal   ~/.agents/skills
cursor      ~/.cursor/skills
opencode    ~/.config/opencode/skills
gemini      ~/.gemini/skills
copilot     ~/.copilot/skills
amp         ~/.amp/skills
cline       ~/.cline/skills
windsurf    ~/.codeium/windsurf/skills
hermes      ~/.hermes/skills
xcode       ~/Library/Developer/Xcode/CodingAssistant/codex/skills
all         every supported folder above
FOLDER      your own skills folder, for example /path/to/skills
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --copy) MODE=copy ;;
    --link) MODE=link ;;
    --force) FORCE=1 ;;
    --check) CHECK=1 ;;
    --list) LIST=1 ;;
    -h|--help) usage; exit 0 ;;
    --) shift; break ;;
    -*) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    *) break ;;
  esac
  shift
done

if [ "$LIST" = 1 ]; then list_targets; exit 0; fi
if [ $# -eq 0 ]; then usage >&2; exit 2; fi

is_ours() {
  L=$1
  if [ -L "$L" ] && [ "$(readlink "$L")" = "$R/skills/big-tech-architecture-check" ]; then return 0; fi
  [ -f "$L/SKILL.md" ] && [ -f "$L/INDEX.md" ] && grep -q "^name: $NAME$" "$L/SKILL.md"
}

check_path() {
  L="$1/$NAME"
  if [ ! -e "$L" ] && [ ! -L "$L" ]; then echo "MISSING: $L"; return 1; fi
  if [ ! -f "$L/SKILL.md" ]; then echo "FAIL: $L/SKILL.md missing"; return 1; fi
  if ! grep -q "^name: $NAME$" "$L/SKILL.md"; then echo "FAIL: $L has a different skill name"; return 1; fi
  D=$(CDPATH= cd -P "$(dirname "$L/SKILL.md")" && pwd) || { echo "FAIL: cannot resolve $L"; return 1; }
  if [ -f "$D/INDEX.md" ]; then K=$D
  elif [ -f "$D/../INDEX.md" ]; then K=$(CDPATH= cd "$D/.." && pwd)
  elif [ -f "$D/../../INDEX.md" ]; then K=$(CDPATH= cd "$D/../.." && pwd)
  elif [ -n "${BIG_TECH_KB:-}" ] && [ -f "$BIG_TECH_KB/INDEX.md" ]; then K=$BIG_TECH_KB
  else echo "FAIL: $L cannot find INDEX.md"; return 1
  fi
  if [ -L "$L" ]; then KIND=link; else KIND=copy; fi
  echo "ok ($KIND): $L -> KB $K"
}

process_path() {
  T=$1
  L="$T/$NAME"
  if [ "$CHECK" = 1 ]; then check_path "$T" || FAIL=1; return; fi
  if [ -e "$L" ] || [ -L "$L" ]; then
    if ! is_ours "$L"; then
      echo "Not installed: $L belongs to something else. Move it away first." >&2
      FAIL=1; return
    fi
    if [ "$FORCE" != 1 ]; then
      echo "Already installed: $L (use --force to update or switch between copy and link)"
      check_path "$T" || FAIL=1
      return
    fi
    if [ -L "$L" ]; then rm -f "$L" || { FAIL=1; return; }; else rm -rf "$L" || { FAIL=1; return; }; fi
  fi
  mkdir -p "$T" || { echo "Cannot create $T" >&2; FAIL=1; return; }
  if [ "$MODE" = link ]; then
    if ! ln -s "$R/skills/big-tech-architecture-check" "$L"; then echo "Could not link $L" >&2; FAIL=1; return; fi
    echo "Installed (link): $L -> $R/skills/big-tech-architecture-check"
  else
    TMP="$T/.$NAME.tmp.$$"
    rm -rf "$TMP"
    mkdir -p "$TMP" || { echo "Cannot create $TMP" >&2; FAIL=1; return; }
    if ! (cd "$R" && tar -cf - --exclude .git --exclude .DS_Store .) | (cd "$TMP" && tar -xf -); then
      rm -rf "$TMP"; echo "Could not copy files to $L" >&2; FAIL=1; return
    fi
    if ! cp "$R/skills/big-tech-architecture-check/SKILL.md" "$TMP/SKILL.md"; then rm -rf "$TMP"; FAIL=1; return; fi
    if ! mv "$TMP" "$L"; then rm -rf "$TMP"; echo "Could not move copy to $L" >&2; FAIL=1; return; fi
    echo "Installed (copy): $L"
  fi
  check_path "$T" || FAIL=1
}

handle_target() {
  case "$1" in
    all)
      for n in claude codex universal cursor opencode gemini copilot amp cline windsurf hermes xcode; do
        handle_target "$n"
      done ;;
    claude) process_path "$HOME/.claude/skills" ;;
    codex) process_path "$HOME/.codex/skills"; process_path "$HOME/.agents/skills" ;;
    universal|agents) process_path "$HOME/.agents/skills" ;;
    cursor) process_path "$HOME/.cursor/skills" ;;
    opencode) process_path "$HOME/.config/opencode/skills" ;;
    gemini) process_path "$HOME/.gemini/skills" ;;
    copilot) process_path "$HOME/.copilot/skills" ;;
    amp) process_path "$HOME/.amp/skills" ;;
    cline) process_path "$HOME/.cline/skills" ;;
    windsurf) process_path "$HOME/.codeium/windsurf/skills" ;;
    hermes) process_path "$HOME/.hermes/skills" ;;
    xcode) process_path "$HOME/Library/Developer/Xcode/CodingAssistant/codex/skills" ;;
    */*|.*) process_path "$1" ;;
    *) echo "Unknown target: $1 (try --list)" >&2; usage >&2; FAIL=1 ;;
  esac
}

for TARGET in "$@"; do handle_target "$TARGET"; done
exit "$FAIL"
