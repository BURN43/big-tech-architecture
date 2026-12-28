#!/bin/sh
# Install, update, check or remove the skill in coding-agent skill folders. Foreign skills are never overwritten.
# Usage:
#   sh tools/install-skill.sh [--copy|--link] [--force] TARGET [TARGET...]
#   sh tools/install-skill.sh --update [--copy|--link] TARGET [TARGET...]
#   sh tools/install-skill.sh --check TARGET [TARGET...]
#   sh tools/install-skill.sh --uninstall TARGET [TARGET...]
#   sh tools/install-skill.sh --list
# Targets: claude codex universal cursor opencode gemini copilot amp cline windsurf hermes xcode all FOLDER
# Default is --copy (self-contained). --link symlinks to this repository and updates with git pull.
# --update keeps each existing install's copy/link mode unless --copy or --link is given.
# --uninstall removes only this skill, never a foreign folder.
R=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
NAME=big-tech-architecture-check
MODE=copy
MODE_SET=0
FORCE=0
ACTION=install
ACTIONS=0
LIST=0
OPTIONAL=0
FAIL=0

set_action() {
  if [ "$ACTIONS" = 1 ]; then
    echo "Choose only one of --check, --update, --uninstall or --list." >&2
    exit 2
  fi
  ACTION=$1
  ACTIONS=1
}

usage() {
  sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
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
    --copy) MODE=copy; MODE_SET=1 ;;
    --link) MODE=link; MODE_SET=1 ;;
    --force) FORCE=1 ;;
    --check) set_action check ;;
    --update) set_action update ;;
    --uninstall|--remove) set_action uninstall ;;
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
  [ -d "$L" ] && [ -f "$L/SKILL.md" ] && [ -f "$L/INDEX.md" ] && grep -q "^name: $NAME$" "$L/SKILL.md"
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

copy_to() {
  T=$1
  L="$T/$NAME"
  TMP="$T/.$NAME.tmp.$$"
  OLD="$T/.$NAME.old.$$"
  rm -rf "$TMP" "$OLD"
  mkdir -p "$TMP" || { echo "Cannot create $TMP" >&2; return 1; }
  if ! (cd "$R" && tar -cf - --exclude .git --exclude .DS_Store --exclude test-results .) | (cd "$TMP" && tar -xf -); then
    rm -rf "$TMP"; echo "Could not copy files to $L" >&2; return 1
  fi
  if ! cp "$R/skills/big-tech-architecture-check/SKILL.md" "$TMP/SKILL.md"; then
    rm -rf "$TMP"; echo "Could not copy SKILL.md to $L" >&2; return 1
  fi
  if [ -e "$L" ] || [ -L "$L" ]; then
    if ! mv "$L" "$OLD"; then rm -rf "$TMP"; echo "Could not replace $L" >&2; return 1; fi
  fi
  if ! mv "$TMP" "$L"; then
    if [ -e "$OLD" ] || [ -L "$OLD" ]; then mv "$OLD" "$L"; fi
    rm -rf "$TMP"; echo "Could not move copy to $L" >&2; return 1
  fi
  rm -rf "$OLD"
  return 0
}

link_to() {
  T=$1
  L="$T/$NAME"
  TARGET="$R/skills/big-tech-architecture-check"
  if [ -L "$L" ] && [ "$(readlink "$L")" = "$TARGET" ]; then return 0; fi
  if [ -e "$L" ] || [ -L "$L" ]; then
    if [ -L "$L" ]; then rm -f "$L" || return 1; else rm -rf "$L" || return 1; fi
  fi
  ln -s "$TARGET" "$L"
}

install_dir() {
  T=$1
  L="$T/$NAME"
  if [ -e "$L" ] || [ -L "$L" ]; then
    if ! is_ours "$L"; then
      echo "Not installed: $L belongs to something else. Move it away first." >&2
      FAIL=1; return
    fi
    if [ "$FORCE" != 1 ]; then
      echo "Already installed: $L (use --update to refresh or --force to overwrite)"
      check_path "$T" || FAIL=1
      return
    fi
  fi
  mkdir -p "$T" || { echo "Cannot create $T" >&2; FAIL=1; return; }
  if [ "$MODE" = link ]; then
    if ! link_to "$T"; then echo "Could not link $L" >&2; FAIL=1; return; fi
    echo "Installed (link): $L -> $R/skills/big-tech-architecture-check"
  else
    if ! copy_to "$T"; then FAIL=1; return; fi
    echo "Installed (copy): $L"
  fi
  check_path "$T" || FAIL=1
}

update_dir() {
  T=$1
  L="$T/$NAME"
  if [ ! -e "$L" ] && [ ! -L "$L" ]; then
    if [ "$OPTIONAL" = 1 ]; then
      echo "Not installed (skipped): $L"
      return
    fi
    echo "Not installed: $L (install it first without --update)" >&2
    FAIL=1; return
  fi
  if ! is_ours "$L"; then
    echo "Not updated: $L belongs to something else. Move it away first." >&2
    FAIL=1; return
  fi
  USE_MODE=$MODE
  if [ "$MODE_SET" != 1 ]; then
    if [ -L "$L" ]; then USE_MODE=link; else USE_MODE=copy; fi
  fi
  mkdir -p "$T" || { echo "Cannot create $T" >&2; FAIL=1; return; }
  if [ "$USE_MODE" = link ]; then
    if ! link_to "$T"; then echo "Could not link $L" >&2; FAIL=1; return; fi
  else
    if ! copy_to "$T"; then FAIL=1; return; fi
  fi
  echo "Updated ($USE_MODE): $L"
  check_path "$T" || FAIL=1
}

uninstall_dir() {
  T=$1
  L="$T/$NAME"
  if [ ! -e "$L" ] && [ ! -L "$L" ]; then
    if [ "$OPTIONAL" = 1 ]; then
      echo "Not installed (skipped): $L"
      return
    fi
    echo "Not installed: $L" >&2
    FAIL=1; return
  fi
  if ! is_ours "$L"; then
    echo "Not removed: $L belongs to something else. Move it away first." >&2
    FAIL=1; return
  fi
  if [ -L "$L" ]; then
    rm -f "$L" || { FAIL=1; return; }
  else
    rm -rf "$L" || { FAIL=1; return; }
  fi
  echo "Uninstalled: $L"
}

check_dir() {
  T=$1
  L="$T/$NAME"
  if [ ! -e "$L" ] && [ ! -L "$L" ]; then echo "MISSING: $L"; FAIL=1; return; fi
  check_path "$T" || FAIL=1
}

process_path() {
  case "$ACTION" in
    check) check_dir "$1" ;;
    update) update_dir "$1" ;;
    uninstall) uninstall_dir "$1" ;;
    *) install_dir "$1" ;;
  esac
}

handle_one() {
  case "$1" in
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

handle_target() {
  case "$1" in
    all)
      for n in claude codex universal cursor opencode gemini copilot amp cline windsurf hermes xcode; do
        if [ "$ACTION" = update ] || [ "$ACTION" = uninstall ]; then OPTIONAL=1; else OPTIONAL=0; fi
        handle_one "$n"
      done
      OPTIONAL=0 ;;
    *) OPTIONAL=0; handle_one "$1" ;;
  esac
}

for TARGET in "$@"; do handle_target "$TARGET"; done
exit "$FAIL"
