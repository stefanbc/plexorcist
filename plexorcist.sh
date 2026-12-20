#!/usr/bin/env bash
# Plexorcist installer and updater.
#
#   Install:  curl -fsSL https://raw.githubusercontent.com/stefanbc/plexorcist/main/plexorcist.sh | bash
#   Update:   ./plexorcist/plexorcist.sh --update
#   Check:    ./plexorcist/plexorcist.sh --check
#   Help:     ./plexorcist/plexorcist.sh --help
#
# Your config.yaml (or 1.x plexorcist.ini), logs and reports are never overwritten.

set -euo pipefail

REPO="stefanbc/plexorcist"
API_URL="https://api.github.com/repos/${REPO}/releases/latest"
ARCHIVE_URL="${PLEXORCIST_ARCHIVE_URL:-https://github.com/${REPO}/archive/refs/tags/v%s.zip}"
RAW_URL="${PLEXORCIST_RAW_URL:-https://raw.githubusercontent.com/${REPO}/v%s}"

MODE=""
ASSUME_YES=0
TARGET_VERSION=""
INSTALL_DIR=""
WORK_DIR=""
trap '[[ -n "$WORK_DIR" ]] && rm -rf "$WORK_DIR"' EXIT

# ────────────────────────────── Look & feel ──────────────────────────────

if [[ -t 1 && "${NO_COLOR:-}" == "" ]]; then
  BOLD=$'\e[1m' DIM=$'\e[2m' RESET=$'\e[0m'
  RED=$'\e[31m' GREEN=$'\e[32m' YELLOW=$'\e[33m' BLUE=$'\e[34m' MAGENTA=$'\e[35m' CYAN=$'\e[36m'
  FANCY=1
else
  BOLD="" DIM="" RESET="" RED="" GREEN="" YELLOW="" BLUE="" MAGENTA="" CYAN=""
  FANCY=0
fi

# Prompts read from the terminal, so they work even when piped from curl
if [[ -r /dev/tty ]] && { exec 3</dev/tty; } 2>/dev/null; then
  INTERACTIVE=1
else
  INTERACTIVE=0
fi

banner() {
  printf '%s' "$MAGENTA"
  cat <<'EOF'

    .-.     ____  _                         _     _
   (o o)   |  _ \| | _____  _____  _ __ ___(_)___| |_
   | O \   | |_) | |/ _ \ \/ / _ \| '__/ __| / __| __|
    \   \  |  __/| |  __/>  < (_) | | | (__| \__ \ |_
     `~~~' |_|   |_|\___/_/\_\___/|_|  \___|_|___/\__|

EOF
  printf '%s' "$RESET"
  printf '    %sBanishing your binge-watching ghosts since 2023%s\n\n' "$DIM" "$RESET"
}

title()   { printf '\n%s%s▌ %s%s\n' "$BOLD" "$BLUE" "$1" "$RESET"; }
ok()      { printf '  %s✔%s %s\n' "$GREEN" "$RESET" "$1"; }
warn()    { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$1"; }
note()    { printf '  %s%s%s\n' "$DIM" "$1" "$RESET"; }
die()     { printf '\n  %s✖ %s%s\n\n' "$RED" "$1" "$RESET" >&2; exit 1; }

# Run a command with a spinner; show its output only if it fails
run_step() {
  local label="$1"; shift
  local log; log=$(mktemp)
  if [[ "$FANCY" == 1 ]]; then
    "$@" >"$log" 2>&1 &
    local pid=$! i=0
    local frames=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
    while kill -0 "$pid" 2>/dev/null; do
      printf '\r  %s%s%s %s' "$CYAN" "${frames[i++ % ${#frames[@]}]}" "$RESET" "$label"
      sleep 0.1
    done
    if wait "$pid"; then
      printf '\r  %s✔%s %s\n' "$GREEN" "$RESET" "$label"
      rm -f "$log"; return 0
    fi
    printf '\r  %s✖%s %s\n' "$RED" "$RESET" "$label"
  else
    printf '  … %s\n' "$label"
    if "$@" >"$log" 2>&1; then rm -f "$log"; return 0; fi
  fi
  sed 's/^/      /' "$log" | tail -15 >&2
  rm -f "$log"
  die "$label failed."
}

# ask "Question" default(y/n) → returns 0 for yes
ask() {
  local question="$1" default="$2" hint reply
  [[ "$default" == y ]] && hint="Y/n" || hint="y/N"
  if [[ "$ASSUME_YES" == 1 || "$INTERACTIVE" == 0 ]]; then
    [[ "$default" == y ]]; return
  fi
  printf '  %s?%s %s %s[%s]%s ' "$MAGENTA" "$RESET" "$question" "$DIM" "$hint" "$RESET"
  read -r reply <&3 || reply=""
  reply="${reply:-$default}"
  [[ "$reply" =~ ^[Yy] ]]
}

# choose "Question" "default index" option... → sets CHOICE (1-based)
choose() {
  local question="$1" default="$2"; shift 2
  local i=1 reply
  CHOICE="$default"
  if [[ "$ASSUME_YES" == 1 || "$INTERACTIVE" == 0 ]]; then return; fi
  printf '  %s?%s %s\n' "$MAGENTA" "$RESET" "$question"
  for option in "$@"; do
    if [[ "$i" == "$default" ]]; then
      printf '    %s%d)%s %s %s(default)%s\n' "$CYAN" "$i" "$RESET" "$option" "$DIM" "$RESET"
    else
      printf '    %s%d)%s %s\n' "$CYAN" "$i" "$RESET" "$option"
    fi
    i=$((i + 1))
  done
  while true; do
    printf '    %s›%s ' "$MAGENTA" "$RESET"
    read -r reply <&3 || reply=""
    reply="${reply:-$default}"
    if [[ "$reply" =~ ^[0-9]+$ ]] && (( reply >= 1 && reply <= $# )); then
      CHOICE="$reply"; return
    fi
    note "Please enter a number between 1 and $#."
  done
}

# A box sized to its longest line
box() {
  local width=0 line rule
  for line in "$@"; do (( ${#line} > width )) && width=${#line}; done
  rule=$(printf '─%.0s' $(seq 1 $((width + 2))))
  printf '\n  %s╭%s╮%s\n' "$GREEN" "$rule" "$RESET"
  for line in "$@"; do
    printf '  %s│%s %-*s %s│%s\n' "$GREEN" "$RESET" "$width" "$line" "$GREEN" "$RESET"
  done
  printf '  %s╰%s╯%s\n\n' "$GREEN" "$rule" "$RESET"
}

usage() {
  cat <<EOF
${BOLD}Plexorcist installer${RESET}

Usage: plexorcist.sh [command] [options]

Commands:
  (none)            Install into ./plexorcist and set it up (or update an existing install)
  --update          Update an existing install, showing what changed first
  --check           Show the installed and latest versions, and what's new

Options:
  --dir PATH        Install folder (default: ./plexorcist, or this script's folder)
  --version X.Y.Z   Install or update to a specific version (e.g. to roll back)
  -y, --yes         Don't ask; accept the defaults (also used without a terminal)
  -h, --help        Show this help

Your config.yaml, logs and reports are never overwritten.
EOF
}

# ────────────────────────────── Helpers ──────────────────────────────

version_gt() { [[ "$1" != "$2" && "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" == "$1" ]]; }

latest_version() {
  curl -fsSL "$API_URL" 2>/dev/null | grep -o '"tag_name": *"[^"]*"' | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' || true
}

installed_version() {
  [[ -f "$INSTALL_DIR/plexorcist.py" ]] || return 0
  grep -m1 -oE '__version__ = "[0-9]+\.[0-9]+\.[0-9]+"' "$INSTALL_DIR/plexorcist.py" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' || true
}

# Print the changelog entries newer than $1 and up to $2, formatted
show_changelog() {
  local from="$1" to="$2" changelog include=0 shown=0 line version
  # shellcheck disable=SC2059
  changelog=$(curl -fsSL "$(printf "$RAW_URL" "$to")/CHANGELOG.md" 2>/dev/null) || changelog=""
  if [[ -z "$changelog" ]]; then
    note "No changelog available. Release notes: https://github.com/${REPO}/releases"
    return
  fi

  while IFS= read -r line; do
    if [[ "$line" =~ ^##\ \[([0-9]+\.[0-9]+\.[0-9]+)\](.*)$ ]]; then
      version="${BASH_REMATCH[1]}"
      if version_gt "$version" "$from" && ! version_gt "$version" "$to"; then
        include=1; shown=1
        printf '\n  %s%s◆ v%s%s  %s%s%s\n' "$BOLD" "$CYAN" "$version" "$RESET" \
          "$DIM" "${BASH_REMATCH[2]# - }" "$RESET"
      else
        include=0
      fi
      continue
    fi
    [[ "$include" == 1 ]] || continue
    case "$line" in
      "### Upgrading"*)    printf '\n    %s%s⚠  Before you upgrade%s\n' "$BOLD" "$YELLOW" "$RESET" ;;
      "### Features"*)     printf '\n    %s✨ Features%s\n' "$BOLD" "$RESET" ;;
      "### Improvements"*) printf '\n    %s🔧 Improvements%s\n' "$BOLD" "$RESET" ;;
      "### Fixes"*)        printf '\n    %s🐛 Fixes%s\n' "$BOLD" "$RESET" ;;
      "### "*)             printf '\n    %s%s%s\n' "$BOLD" "${line#\#\#\# }" "$RESET" ;;
      "- "*)
        line="${line#- }"
        # Highlight `code` spans
        line=$(printf '%s' "$line" | sed -E "s/\`([^\`]+)\`/${CYAN}\1${RESET}/g")
        printf '      %s•%s %s\n' "$DIM" "$RESET" "$line" | fold -s -w 96 | sed '2,$s/^/        /'
        ;;
    esac
  done <<<"$changelog"

  [[ "$shown" == 1 ]] || note "No changelog entries between v$from and v$to."
}

# shellcheck disable=SC2329  # called through run_step
download() {
  local version="$1" dest="$2"
  # shellcheck disable=SC2059
  curl -fsSL "$(printf "$ARCHIVE_URL" "$version")" -o "$dest/plexorcist.zip"
  unzip -qq "$dest/plexorcist.zip" -d "$dest"
  [[ -d "$dest/plexorcist-${version}" ]]
}

# shellcheck disable=SC2329  # called through run_step
install_deps() {
  python3 -m venv "$INSTALL_DIR/.venv"
  "$INSTALL_DIR/.venv/bin/python" -m pip install -q --upgrade pip
  "$INSTALL_DIR/.venv/bin/python" -m pip install -q -r "$INSTALL_DIR/requirements.txt"
}

# Back up the code only. The config (secrets), logs and reports are never touched by
# an update, so they stay out of the archive, which is private to the user anyway.
# Only the two newest backups are kept.
# shellcheck disable=SC2329  # called through run_step
make_backup() {
  local backup="$1"
  (
    umask 077
    tar -czf "$backup" -C "$INSTALL_DIR" \
      --exclude ./.venv --exclude './.backup-*' --exclude ./config.yaml --exclude ./plexorcist.ini \
      --exclude './plexorcist.log*' --exclude ./report.csv --exclude ./plexorcist_report.csv .
  )
  chmod 600 "$backup"
  # shellcheck disable=SC2012  # backup names are ours: no odd characters
  ls -t "$INSTALL_DIR"/.backup-v*.tar.gz 2>/dev/null | tail -n +3 | while IFS= read -r old; do
    rm -f "$old"
  done
}

# The 1.3.x updater unzipped each release next to the install as plexorcist-X.Y.Z and
# could stop halfway, because it overwrote itself while running. List those folders.
# Only an exact plexorcist-X.Y.Z name counts (not plexorcist-1.4.0-backup), and anything
# that looks used is skipped: a .venv, a log, a report, a config.yaml, a configured
# plexorcist.ini (release templates hold a <placeholder> token) or a git checkout or worktree.
leftover_folders() {
  local dir
  for dir in "$(dirname "$INSTALL_DIR")"/plexorcist-*; do
    [[ "$(basename "$dir")" =~ ^plexorcist-[0-9]+\.[0-9]+\.[0-9]+$ ]] || continue
    [[ -d "$dir" && -f "$dir/plexorcist.py" && "$dir" != "$INSTALL_DIR" ]] || continue
    [[ -e "$dir/.venv" || -e "$dir/.git" || -e "$dir/plexorcist.log" ]] && continue
    [[ -e "$dir/plexorcist_report.csv" || -e "$dir/report.csv" || -e "$dir/config.yaml" ]] && continue
    ini_token_is_set "$dir" && continue
    printf '%s\n' "$dir"
  done
  return 0
}

# Is the installed version 2.x or later? It keeps its code in exorcist/ and its settings
# in config.yaml. 'plexorcist.sh --update --version 1.x' rolls back to the 1.x layout,
# so the steps below look at what is installed instead of assuming the newest layout.
is_v2() { grep -q '^from exorcist' "$INSTALL_DIR/plexorcist.py" 2>/dev/null; }

# Files and folders that older versions had and the installed version doesn't.
# 1.x files are only removed from a 2.x install, so a rollback to 1.x keeps working.
old_files() {
  printf '%s\n' utils test_plexorcist.py
  if is_v2; then
    printf '%s\n' plexorcist_utils plexorcist.example.ini tests/test_plexorcist.py tests/test_utils.py
  fi
}

# An update that didn't finish: no working .venv, or files from older versions still
# there. Leftover folders don't count: removing them is optional, and a user may keep them.
unfinished_update() {
  local old modules="requests, xmltodict"
  is_v2 && modules="requests, yaml"
  "$INSTALL_DIR/.venv/bin/python" -c "import $modules" >/dev/null 2>&1 || return 0
  while IFS= read -r old; do
    [[ -e "$INSTALL_DIR/$old" ]] && return 0
  done <<<"$(old_files)"
  return 1
}

remove_old_files() {
  local dir old
  while IFS= read -r old; do rm -rf "${INSTALL_DIR:?}/$old"; done <<<"$(old_files)"
  while IFS= read -r dir; do
    [[ -n "$dir" ]] || continue
    if ask "Remove $dir, left over from an earlier update?" y; then
      rm -rf "$dir"
      ok "Removed $dir"
    else
      note "Kept $dir"
    fi
  done <<<"$(leftover_folders)"
}

# ini_token_is_set folder: does that 1.x install's plexorcist.ini hold a real token?
ini_token_is_set() {
  local ini="$1/plexorcist.ini"
  [[ -f "$ini" ]] && grep -qE '^[[:space:]]*token[[:space:]]*=[[:space:]]*[^<[:space:]]' "$ini"
}

can_prompt() { [[ "$INTERACTIVE" == 1 && "$ASSUME_YES" == 0 ]]; }

# Run plexorcist.py; it reads the terminal when there is one, so the wizard can ask
run_plexorcist() {
  if [[ "$INTERACTIVE" == 1 ]]; then
    "$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/plexorcist.py" "$@" <&3
  else
    "$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/plexorcist.py" "$@" </dev/null
  fi
}

# Make sure Plexorcist is set up and can reach the media server. 'plexorcist.py --check'
# exits 0 when it can, 1 when the server can't be reached, and 2 when the config is
# missing or incomplete; it also converts a 1.x plexorcist.ini to config.yaml.
# Sets CONFIG_STATUS to that exit code.
setup_config() {
  CONFIG_STATUS=2
  if ! is_v2; then
    setup_legacy_config
    return
  fi
  if [[ -f "$INSTALL_DIR/config.yaml" || -f "$INSTALL_DIR/plexorcist.ini" ]]; then
    note "Checking your settings and the connection to your media server…"
    CONFIG_STATUS=0; run_plexorcist --check || CONFIG_STATUS=$?
  fi

  if [[ "$CONFIG_STATUS" == 2 ]]; then
    if can_prompt && ask "Set up Plexorcist now? It takes about a minute." y; then
      note "You'll pick Plex or Emby, sign in, and choose the libraries to clean."
      if run_plexorcist --config; then
        CONFIG_STATUS=0; run_plexorcist --check || CONFIG_STATUS=$?
      fi
    fi
  fi

  # Seed the example only when there are no settings at all: a 1.x plexorcist.ini that
  # couldn't be converted (see the error above) must stay the one that gets converted
  if [[ ! -f "$INSTALL_DIR/config.yaml" && ! -f "$INSTALL_DIR/plexorcist.ini" ]]; then
    (umask 077; cp "$INSTALL_DIR/config.example.yaml" "$INSTALL_DIR/config.yaml")
    ok "Created config.yaml from the example (readable only by you)"
  fi
  if [[ -f "$INSTALL_DIR/config.yaml" ]]; then chmod 600 "$INSTALL_DIR/config.yaml"; fi

  case "$CONFIG_STATUS" in
    0) ok "Plexorcist is set up and connected." ;;
    1) warn "Plexorcist can't reach your media server, or a library is missing (see above)."
       note "Fix it with: $INSTALL_DIR/.venv/bin/python $INSTALL_DIR/plexorcist.py --config" ;;
    *) warn "Plexorcist isn't set up yet. Nothing will be deleted until it is."
       if [[ ! -f "$INSTALL_DIR/config.yaml" ]]; then
         note "Fix the problem above in $INSTALL_DIR/plexorcist.ini, then run:"
         note "$INSTALL_DIR/.venv/bin/python $INSTALL_DIR/plexorcist.py --check"
       else
         note "Set it up with: $INSTALL_DIR/.venv/bin/python $INSTALL_DIR/plexorcist.py --config"
         note "or edit $INSTALL_DIR/config.yaml by hand."
       fi ;;
  esac
}

# Setup for a 1.x install (after 'plexorcist.sh --update --version 1.x'): it reads
# plexorcist.ini and has no --check, so only offer its own --config wizard
setup_legacy_config() {
  if [[ ! -f "$INSTALL_DIR/plexorcist.ini" && -f "$INSTALL_DIR/plexorcist.example.ini" ]]; then
    (umask 077; cp "$INSTALL_DIR/plexorcist.example.ini" "$INSTALL_DIR/plexorcist.ini")
    ok "Created plexorcist.ini from the example (readable only by you)"
  fi
  if ! ini_token_is_set "$INSTALL_DIR" && can_prompt &&
    ask "Your Plex token isn't set yet. Run the configuration wizard now?" y; then
    run_plexorcist --config || true
  fi
  if ini_token_is_set "$INSTALL_DIR"; then
    CONFIG_STATUS=0
  else
    note "Configure it with: $INSTALL_DIR/.venv/bin/python $INSTALL_DIR/plexorcist.py --config"
  fi
}

offer_dry_run() {
  [[ "$CONFIG_STATUS" == 0 ]] || return 0
  if ask "Preview what would be deleted? (a dry run: nothing is deleted)" y; then
    title "Dry run"
    run_plexorcist --dry-run || true
  fi
}

offer_cron() {
  command -v crontab >/dev/null 2>&1 || return 0
  local python="$INSTALL_DIR/.venv/bin/python" script="$INSTALL_DIR/plexorcist.py"
  local current schedule line
  current=$(crontab -l 2>/dev/null | grep 'plexorcist.py' || true)

  title "Schedule"
  if [[ -n "$current" ]]; then
    note "Current cron job:"
    printf '    %s%s%s\n' "$DIM" "$current" "$RESET"
    if [[ "$current" == *"$python $script"* ]]; then
      ok "It already uses Plexorcist's virtual environment."
      return 0
    fi
    warn "It doesn't use $python, so it won't find the new dependencies."
  fi

  # Changing someone's crontab always needs a human at the keyboard
  if [[ "$ASSUME_YES" == 1 || "$INTERACTIVE" == 0 ]]; then
    note "To schedule it, add this to 'crontab -e':"
    printf '    %s0 3 * * * %s %s%s\n' "$CYAN" "$python" "$script" "$RESET"
    return 0
  fi

  local schedules=("0 3 * * *" "0 */6 * * *" "0 3 * * 0")
  local labels=("Every night at 3:00" "Every 6 hours" "Every Sunday at 3:00")
  local default=4
  if [[ -n "$current" ]]; then
    # Offer to keep the user's own schedule, with the command fixed, as the default
    schedules=("$(awk 'NR==1 {print $1, $2, $3, $4, $5}' <<<"$current")" "${schedules[@]}")
    labels=("Same schedule, fixed command (${schedules[0]})" "${labels[@]}")
    default=1
  fi
  choose "When should Plexorcist run?" "$default" "${labels[@]}" \
    "$([[ -n "$current" ]] && echo "Leave my cron job as it is" || echo "Don't schedule it")"
  if (( CHOICE > ${#schedules[@]} )); then
    note "Leaving cron alone."
    return 0
  fi
  schedule="${schedules[CHOICE - 1]}"

  line="$schedule $python $script"
  printf '    %s%s%s\n' "$CYAN" "$line" "$RESET"
  if ask "Write this to your crontab$([[ -n "$current" ]] && echo ", replacing the old Plexorcist job")?" y; then
    # Read the whole crontab first, so the user's other jobs can't be lost mid-write
    local others
    others=$(crontab -l 2>/dev/null | grep -v 'plexorcist.py' || true)
    printf '%s\n' ${others:+"$others"} "$line" | crontab -
    ok "Cron job saved (your other cron jobs are unchanged)."
  fi
}

# ────────────────────────────── Commands ──────────────────────────────

preflight() {
  title "Checking your system"
  local cmd
  for cmd in curl unzip python3; do
    command -v "$cmd" >/dev/null 2>&1 || die "'$cmd' is required. Please install it and try again."
  done
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
    die "Python 3.10 or newer is required (found $(python3 -V 2>&1))."
  python3 -c 'import venv, ensurepip' 2>/dev/null ||
    die "Python's venv module is missing (on Debian/Ubuntu: sudo apt install python3-venv)."
  ok "curl, unzip and $(python3 -V 2>&1) are available"

  if [[ -z "$TARGET_VERSION" ]]; then
    TARGET_VERSION=$(latest_version)
    [[ -n "$TARGET_VERSION" ]] || die "Couldn't reach GitHub to find the latest release (offline or rate-limited?). Try again later."
  fi
  ok "Latest release: ${BOLD}v${TARGET_VERSION}${RESET}"
}

cmd_check() {
  local installed; installed=$(installed_version)
  [[ -n "$installed" ]] || die "No Plexorcist install found in $INSTALL_DIR."
  TARGET_VERSION="${TARGET_VERSION:-$(latest_version)}"
  [[ -n "$TARGET_VERSION" ]] || die "Couldn't reach GitHub to find the latest release."

  title "Version check"
  printf '  Installed  %sv%s%s\n  Latest     %sv%s%s\n' "$BOLD" "$installed" "$RESET" "$BOLD" "$TARGET_VERSION" "$RESET"
  if version_gt "$TARGET_VERSION" "$installed"; then
    title "What's new"
    show_changelog "$installed" "$TARGET_VERSION"
    printf '\n  Update with: %s%s/plexorcist.sh --update%s\n\n' "$CYAN" "$INSTALL_DIR" "$RESET"
  else
    printf '\n  %s✔ You are up to date.%s\n' "$GREEN" "$RESET"
    if unfinished_update; then
      warn "But the last update didn't finish. Complete it with: $INSTALL_DIR/plexorcist.sh --update"
    fi
    echo
  fi
}

cmd_install() {
  [[ ! -e "$INSTALL_DIR" ]] || die "$INSTALL_DIR already exists. Use --update, or --dir to pick another folder."
  preflight
  title "Install"
  note "Plexorcist v$TARGET_VERSION will be installed into $INSTALL_DIR"
  ask "Continue?" y || die "Installation cancelled."

  WORK_DIR=$(mktemp -d)
  run_step "Downloading Plexorcist v$TARGET_VERSION" download "$TARGET_VERSION" "$WORK_DIR"
  mv "$WORK_DIR/plexorcist-$TARGET_VERSION" "$INSTALL_DIR"
  ok "Unpacked into $INSTALL_DIR"
  run_step "Installing dependencies into .venv" install_deps
  chmod +x "$INSTALL_DIR/plexorcist.py" "$INSTALL_DIR/plexorcist.sh"

  title "Set up"
  setup_config
  offer_dry_run
  offer_cron
  finish "Plexorcist v$TARGET_VERSION is installed!"
}

cmd_update() {
  local installed; installed=$(installed_version)
  [[ -n "$installed" ]] || die "No Plexorcist install found in $INSTALL_DIR. Run without --update to install."
  preflight

  title "Update"
  printf '  Installed  %sv%s%s\n  Available  %sv%s%s\n' "$BOLD" "$installed" "$RESET" "$BOLD" "$TARGET_VERSION" "$RESET"

  if [[ "$installed" == "$TARGET_VERSION" ]]; then
    printf '\n  %s✔ You already have v%s.%s\n' "$GREEN" "$installed" "$RESET"
    if unfinished_update; then
      warn "But the last update didn't finish: dependencies or cleanup are missing."
      ask "Finish it now? Nothing is downloaded, and your settings are untouched." y ||
        die "Nothing was changed."
      finish_update "Finished the update to v$installed!"
      return
    fi
    ask "Reinstall it anyway (repairs files and dependencies)?" n || { echo; exit 0; }
  elif version_gt "$installed" "$TARGET_VERSION"; then
    warn "v$TARGET_VERSION is older than your v$installed: this is a downgrade."
  else
    title "What's new since v$installed"
    show_changelog "$installed" "$TARGET_VERSION"
    echo
  fi

  ask "Update to v$TARGET_VERSION now?" y || die "Update cancelled. Nothing was changed."

  local backup
  WORK_DIR=$(mktemp -d)
  run_step "Downloading Plexorcist v$TARGET_VERSION" download "$TARGET_VERSION" "$WORK_DIR"

  local source="$WORK_DIR/plexorcist-$TARGET_VERSION"
  # Never ship a config, log or report over the user's own
  rm -f "$source/config.yaml" "$source/plexorcist.ini" "$source/plexorcist.log" \
    "$source/report.csv" "$source/plexorcist_report.csv"

  backup="$INSTALL_DIR/.backup-v$installed.tar.gz"
  run_step "Backing up v$installed to $(basename "$backup")" make_backup "$backup"
  cp -R "$source"/. "$INSTALL_DIR/"
  ok "Updated the files (your settings, logs and reports are untouched)"
  note "Something wrong? Restore the old version with: tar -xzf $backup -C $INSTALL_DIR"
  finish_update "Updated from v$installed to v$TARGET_VERSION!"
}

# The part of an update that runs on the files already in place
finish_update() {
  run_step "Updating dependencies in .venv" install_deps
  remove_old_files
  chmod +x "$INSTALL_DIR/plexorcist.py" "$INSTALL_DIR/plexorcist.sh"
  if [[ -f "$INSTALL_DIR/plexorcist.ini" ]]; then chmod 600 "$INSTALL_DIR/plexorcist.ini"; fi
  title "Settings"
  setup_config
  offer_cron
  finish "$1"
}

finish() {
  local settings="config.yaml" check="Check       .venv/bin/python plexorcist.py --check"
  if ! is_v2; then settings="plexorcist.ini" check=""; fi
  box "$1" "" \
    "cd $INSTALL_DIR" \
    "" \
    "Settings    $settings (or: .venv/bin/python plexorcist.py --config)" \
    ${check:+"$check"} \
    "Preview     .venv/bin/python plexorcist.py --dry-run" \
    "Run         .venv/bin/python plexorcist.py" \
    "Update      ./plexorcist.sh --update" \
    "" \
    "Docs        https://github.com/${REPO}#readme"
}

# ────────────────────────────── Main ──────────────────────────────

main() {
while [[ $# -gt 0 ]]; do
  case "$1" in
    --update) MODE=update ;;
    --check) MODE=check ;;
    --install) MODE=install ;;
    --dir) INSTALL_DIR="${2:?--dir needs a path}"; shift ;;
    --version) TARGET_VERSION="${2:?--version needs X.Y.Z}"; shift
      [[ "$TARGET_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "--version must look like 1.4.0" ;;
    -y|--yes) ASSUME_YES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "Unknown option: $1" ;;
  esac
  shift
done

# Default folder: this script's own folder when run from an install, else ./plexorcist
if [[ -z "$INSTALL_DIR" ]]; then
  SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
  if [[ -n "$SCRIPT_DIR" && -f "$SCRIPT_DIR/plexorcist.py" ]]; then
    INSTALL_DIR="$SCRIPT_DIR"
  else
    INSTALL_DIR="$PWD/plexorcist"
  fi
fi
INSTALL_DIR="${INSTALL_DIR%/}"
[[ "$INSTALL_DIR" == /* ]] || INSTALL_DIR="$PWD/$INSTALL_DIR"

[[ "$MODE" == check ]] || banner

if [[ -z "$MODE" ]]; then
  if [[ -f "$INSTALL_DIR/plexorcist.py" ]]; then
    note "Found Plexorcist v$(installed_version) in $INSTALL_DIR"
    if [[ "$INTERACTIVE" == 0 && "$ASSUME_YES" == 0 ]]; then
      # Nobody to ask: only look, never change an install unasked
      MODE=check
    else
      choose "What would you like to do?" 1 "Update it" "Check for a new version" "Quit"
      case "$CHOICE" in 1) MODE=update ;; 2) MODE=check ;; *) exit 0 ;; esac
    fi
  else
    MODE=install
  fi
fi

if [[ "$MODE" == update && -d "$INSTALL_DIR/.git" ]]; then
  die "$INSTALL_DIR is a git clone: update it with 'git pull' instead."
fi

case "$MODE" in
  install) cmd_install ;;
  update) cmd_update ;;
  check) cmd_check ;;
esac
}

# Everything runs from inside main, and the script exits on the same line:
# --update replaces this very file, and bash must not read the new copy halfway.
main "$@"; exit
