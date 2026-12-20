#!/usr/bin/env bash
# ok/bad/info always succeed, so "A && ok || bad" is a safe if-then-else here.
# shellcheck disable=SC2015
# Read-only release checks for Plexorcist. Changes nothing, pushes nothing.
# Usage: preflight.sh <new-version>      e.g. preflight.sh 1.4.0
# Exit 0 when every check passes; otherwise prints each failure and exits 1.

set -uo pipefail

NEW="${1:-}"
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || { echo "Not inside a git repository"; exit 1; }
cd "$ROOT" || exit 1

FAILURES=0
ok()   { echo "  ok    $1"; }
bad()  { echo "  FAIL  $1"; FAILURES=$((FAILURES + 1)); }
info() { echo "  info  $1"; }

[[ "$NEW" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Usage: $0 X.Y.Z"; exit 1; }

echo "Repository"
BRANCH=$(git branch --show-current)
[[ "$BRANCH" == "main" ]] && ok "on main" || bad "on '$BRANCH', releases are cut from main"
[[ -z "$(git status --porcelain)" ]] && ok "working tree clean" || bad "uncommitted changes"
git fetch -q --tags origin main 2>/dev/null || bad "could not fetch origin"
if [[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main 2>/dev/null)" ]]; then
  ok "main matches origin/main"
else
  bad "main differs from origin/main (pull or push first)"
fi

echo "Version"
CURRENT=$(grep -m1 -oE '__version__ = "[0-9]+\.[0-9]+\.[0-9]+"' plexorcist.py | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
LAST_TAG=$(git tag --list 'v*' --sort=-v:refname | head -1)
info "last tag is ${LAST_TAG:-none}, releasing $NEW"
[[ "$CURRENT" == "$NEW" ]] && ok "plexorcist.py __version__ is $NEW" \
  || bad "plexorcist.py __version__ is $CURRENT, not $NEW (bump it before tagging)"
CHANGELOG_LINE=$(grep -m1 -E "^## \[$NEW\]" CHANGELOG.md 2>/dev/null || true)
if [[ "$CHANGELOG_LINE" =~ ^##\ \[$NEW\]\ -\ [0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  ok "CHANGELOG.md has a dated entry for $NEW"
elif [[ -n "$CHANGELOG_LINE" ]]; then
  bad "CHANGELOG.md entry for $NEW is not dated: '$CHANGELOG_LINE' (use '## [$NEW] - YYYY-MM-DD')"
else
  bad "CHANGELOG.md has no '## [$NEW] - YYYY-MM-DD' entry (the updater shows it to users)"
fi
if git rev-parse -q --verify "refs/tags/v$NEW" >/dev/null; then
  bad "tag v$NEW already exists"
else
  ok "tag v$NEW is free"
fi
HIGHEST=$(printf '%s\n%s\n' "${LAST_TAG#v}" "$NEW" | sort -V | tail -1)
[[ "$HIGHEST" == "$NEW" && "${LAST_TAG#v}" != "$NEW" ]] && ok "$NEW is newer than ${LAST_TAG:-nothing}" || bad "$NEW is not newer than $LAST_TAG"
if [[ -n "$LAST_TAG" ]]; then
  COUNT=$(git rev-list --count "$LAST_TAG"..HEAD)
  [[ "$COUNT" -gt 0 ]] && info "$COUNT commits since $LAST_TAG" || bad "no commits since $LAST_TAG"
fi

echo "Release archive (what the installer downloads)"
FILES=$(git ls-files)
for required in plexorcist.py plexorcist.sh requirements.txt config.example.yaml CHANGELOG.md exorcist/engine.py exorcist/providers/plex.py exorcist/providers/emby.py; do
  grep -qx "$required" <<<"$FILES" && ok "contains $required" || bad "missing $required"
done
for private in config.yaml plexorcist.ini; do
  grep -qx "$private" <<<"$FILES" && bad "$private is tracked: updates would overwrite users' configs" || ok "$private not tracked"
done

echo "Checks"
PY=${PYTHON:-python3}
[[ -z "${PYTHON:-}" && -x .venv/bin/python ]] && PY=.venv/bin/python
if "$PY" -c "import requests, yaml" 2>/dev/null; then
  "$PY" -m unittest discover -q >"${TMPDIR:-/tmp}"/plexorcist-preflight-tests.log 2>&1 \
    && ok "unit tests pass" || bad "unit tests fail (see ${TMPDIR:-/tmp}/plexorcist-preflight-tests.log)"
  if "$PY" -m pylint --version >/dev/null 2>&1; then
    # shellcheck disable=SC2046
    "$PY" -m pylint $(git ls-files '*.py') >"${TMPDIR:-/tmp}"/plexorcist-preflight-pylint.log 2>&1 \
      && ok "pylint 10.00/10" || bad "pylint below 10 (see ${TMPDIR:-/tmp}/plexorcist-preflight-pylint.log)"
  else
    info "pylint not installed for $PY, skipped (CI still enforces it)"
  fi
else
  bad "requests/yaml not importable by $PY (create .venv and pip install -r requirements.txt)"
fi
bash -n plexorcist.sh && ok "plexorcist.sh syntax" || bad "plexorcist.sh has syntax errors"
if command -v shellcheck >/dev/null; then
  shellcheck plexorcist.sh >/dev/null && ok "shellcheck" || bad "shellcheck reports problems"
fi

echo "CI on origin/main"
if command -v gh >/dev/null; then
  SHA=$(git rev-parse origin/main)
  STATES=$(gh run list --commit "$SHA" --json name,conclusion,status \
    -q '.[] | "\(.name)=\(.status)/\(.conclusion)"' 2>/dev/null) || STATES=""
  if [[ -z "$STATES" ]]; then
    info "no CI runs visible for ${SHA:0:7} (gh account without access?)"
  elif grep -qvE '=completed/(success|skipped|neutral)$' <<<"$STATES"; then
    bad "CI not green for ${SHA:0:7}: $(tr '\n' ' ' <<<"$STATES")"
  else
    ok "CI green for ${SHA:0:7}"
  fi
else
  info "gh not installed, CI status not checked"
fi

echo
if [[ "$FAILURES" -eq 0 ]]; then
  echo "Preflight passed for v$NEW."
else
  echo "Preflight found $FAILURES problem(s)."
  exit 1
fi
