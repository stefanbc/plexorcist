#!/usr/bin/env bash
# Plexorcist installer.
#   install:  curl -fsSL https://raw.githubusercontent.com/stefanbc/plexorcist/main/plexorcist.sh | bash
#   update:   ./plexorcist.sh --update   (run from the folder that contains ./plexorcist)
#   check:    ./plexorcist.sh --check
# Your plexorcist.ini is never overwritten.

set -euo pipefail

REPO="stefanbc/plexorcist"
TARGET="plexorcist"
MODE="${1:-install}"

if [[ -t 1 ]]; then
  GREEN=$(tput setaf 2 2>/dev/null || true)
  RED=$(tput setaf 1 2>/dev/null || true)
  RESET=$(tput sgr0 2>/dev/null || true)
else
  GREEN="" RED="" RESET=""
fi

step() { echo "${GREEN}$1${RESET} $2"; }
fail() { echo "${RED}Error:${RESET} $1" >&2; exit 1; }

for cmd in curl unzip python3; do
  command -v "$cmd" >/dev/null 2>&1 || fail "'$cmd' is required but not installed."
done

VERSION=$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" |
  grep -o '"tag_name": *"[^"]*"' | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' || true)
[[ -n "$VERSION" ]] || fail "Could not find the latest release (GitHub API unreachable or rate-limited). Try again later."

if [[ "$MODE" == "--check" ]]; then
  INSTALLED_FILE="./plexorcist.py"
  [[ -f "$INSTALLED_FILE" ]] || INSTALLED_FILE="./${TARGET}/plexorcist.py"
  [[ -f "$INSTALLED_FILE" ]] || fail "plexorcist.py not found here or in ./${TARGET}."
  INSTALLED_VERSION=$(grep -m1 -oE '__version__ = "[0-9]+\.[0-9]+\.[0-9]+"' "$INSTALLED_FILE" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
  if [[ "$INSTALLED_VERSION" == "$VERSION" ]]; then
    step "Up to date:" "Plexorcist ${INSTALLED_VERSION} is the latest version."
  else
    step "Update available:" "installed ${INSTALLED_VERSION}, latest ${VERSION}. Run: ./plexorcist.sh --update"
  fi
  exit 0
fi

case "$MODE" in
  install)
    [[ ! -e "$TARGET" ]] || fail "./${TARGET} already exists. To update it, run: ./plexorcist.sh --update" ;;
  --update)
    [[ -d "$TARGET" ]] || fail "./${TARGET} not found. Run this from the folder that contains it." ;;
  *)
    fail "Unknown option '$MODE'. Use no option to install, --update or --check." ;;
esac

WORK_DIR=$(mktemp -d)
trap 'rm -rf "$WORK_DIR"' EXIT

step "Step 1:" "Downloading Plexorcist v${VERSION} ..."
curl -fsSL "https://github.com/${REPO}/archive/refs/tags/v${VERSION}.zip" -o "$WORK_DIR/plexorcist.zip"

step "Step 2:" "Unpacking ..."
unzip -qq "$WORK_DIR/plexorcist.zip" -d "$WORK_DIR"
SOURCE_DIR="$WORK_DIR/plexorcist-${VERSION}"
[[ -d "$SOURCE_DIR" ]] || fail "Unexpected archive layout."

if [[ "$MODE" == "--update" ]]; then
  step "Step 3:" "Updating files in ./${TARGET} (plexorcist.ini, logs and reports are kept) ..."
  # Never ship a config over the user's own
  rm -f "$SOURCE_DIR/plexorcist.ini"
  cp -R "$SOURCE_DIR"/. "./${TARGET}/"
else
  step "Step 3:" "Installing into ./${TARGET} ..."
  mv "$SOURCE_DIR" "./${TARGET}"
fi

cd "$TARGET"

if [[ ! -f plexorcist.ini && -f plexorcist.example.ini ]]; then
  cp plexorcist.example.ini plexorcist.ini
  chmod 600 plexorcist.ini
fi

step "Step 4:" "Installing dependencies into ./${TARGET}/.venv ..."
python3 -m venv .venv || fail "Could not create a virtual environment (on Debian/Ubuntu: sudo apt install python3-venv)."
.venv/bin/python -m pip install -qq --upgrade pip
.venv/bin/python -m pip install -qq -r requirements.txt

chmod +x plexorcist.py

step "Done!" "Plexorcist ${VERSION} is installed in $(pwd)"
cat <<EOF

Next steps:
  1. Configure:        cd $(pwd) && .venv/bin/python plexorcist.py --config
  2. Preview safely:   .venv/bin/python plexorcist.py --dry-run
  3. Schedule (cron):  0 3 * * * $(pwd)/.venv/bin/python $(pwd)/plexorcist.py
EOF
