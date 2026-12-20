---
name: release
description: Cut a new Plexorcist release end to end - pick the version, bump __version__, draft release notes from the commits since the last tag, run the preflight checks, tag vX.Y.Z on main, publish the GitHub release and verify the installer picks it up. Use this whenever the user wants to release, ship, publish, tag or "cut" a version of Plexorcist, bump the version number, write release notes or a changelog for a release, or asks why the installer still downloads an old version - even if they don't say the word "release".
---

# Releasing Plexorcist

Users get Plexorcist through `plexorcist.sh`. The installer asks the GitHub API for the **latest release** and downloads `archive/refs/tags/vX.Y.Z.zip`. `--check` compares that tag with `__version__` in `plexorcist.py`, and `--check` and `--update` show users the entries of `CHANGELOG.md` *at that tag* that are newer than their version. So a release has four parts that must agree:

1. the `__version__` string
2. a dated `## [X.Y.Z] - YYYY-MM-DD` entry in `CHANGELOG.md`
3. a `vX.Y.Z` tag on `main`
4. a published (not draft, not prerelease) GitHub release for that tag If any of them is missing or wrong, users either don't get the update or get told about one that doesn't exist.

Every release reaches real users, and the installer deletes nothing but the code it replaces. Still, a bad release is hard to take back once people have updated, so **stop and get the user's explicit go-ahead before each step that leaves this machine**: opening the version-bump pull request, merging it, pushing the tag, and publishing the release. Show exactly what will happen each time.

## Conventions (from the existing history)

- Tags are lightweight, named `vX.Y.Z`, on a commit on `main`.
- Version bumps are their own commit, titled `Version bump` (or `Release vX.Y.Z`), merged into `main` through a pull request. A ruleset on `main` refuses direct pushes, so don't push to `main`, and never try to get around the rule.
- The GitHub release title is just the tag (`v1.4.0`).
- Release notes use these sections, in this order, leaving out any that are empty:
  - `### Upgrading` for anything users must do by hand. Only include it when needed.
  - `### Features` for new things users can do.
  - `### Improvements` for things that got better: performance, security, installer, docs.
  - `### Fixes` for bugs fixed.

  Bullets are short and written for people who run Plexorcist, not for contributors. Say "`--dry-run` shows what would be deleted", not "added dry_run kwarg to Plexorcist.__init__".

## GitHub access

Use `gh` with an account that can write to `stefanbc/plexorcist`. If the active account can't (an error such as "Enterprise Managed User" or "Resource not accessible"), check `gh auth status` for another logged-in account that owns the repo. Run the commands with its token for that shell only, so the user's active account stays as it is:

```bash
export GH_TOKEN=$(gh auth token --user <account-with-access>)
```

Don't run `gh auth switch`. It changes the user's global setup.

Merging a PR that changes `.github/workflows/` needs a token with the `workflow` scope. If `gh pr merge` refuses with "without `workflow` scope", and the PR is only behind `main`, have it updated first (`gh pr update-branch`, or `@dependabot rebase` for Dependabot PRs), then merge again. Otherwise ask the user to merge it in the browser.

## Steps

### 1. Understand what's being released

```bash
git fetch --tags origin
LAST=$(git tag --list 'v*' --sort=-v:refname | head -1)
git log --no-merges --format='%h %s%n%b' "$LAST"..origin/main
git diff --stat "$LAST"..origin/main
```

Read the commits **and** skim the diff for anything user-facing that the messages don't mention: new or renamed config options, changed defaults, new CLI flags, changes to the installer, renamed files, dependency changes. Check whether open PRs are meant to go in first (`gh pr list`). If the user mentions one, it has to be merged before you continue.

### 2. Propose the version

Follow semantic versioning from the user's point of view:

- **Major** (`2.0.0`): existing setups stop working without manual changes, such as a removed option or a different config format with no fallback.
- **Minor** (`1.4.0`): new features or options, or a behaviour change with a safe default or an upgrade path.
- **Patch** (`1.4.1`): only fixes, with no new options.

Present the proposed version with a one-line reason, plus the draft release notes (step 3), and let the user confirm or change both. The user decides the number.

### 3. Draft the release notes and the changelog entry

`CHANGELOG.md` usually already has a `## [X.Y.Z] - Unreleased` entry that contributors filled in. Start from it, add anything user-facing from step 1 that's missing, and drop anything that isn't user-facing. If there's no entry yet, write one. The changelog entry and the GitHub release notes have the same content. The format matters because the installer parses it: one `## [X.Y.Z] - YYYY-MM-DD` heading per release, newest first, with `###` section headings and `- ` bullets.

Write them in the format above. Put anything that needs action from upgrading users in `### Upgrading`, for example a renamed config file, a new required option, or a different way to run the script (`.venv/bin/python`). Missing that section is how upgrades break silently for cron users. Save the notes to a temp file (`$TMPDIR/plexorcist-vX.Y.Z-notes.md`), because `gh release create --notes-file` uses it later.

### 4. Bump the version through a pull request

Start from an up-to-date `main` with a clean tree, on a release branch:

```bash
git switch main && git pull --ff-only
git switch -c release-vX.Y.Z
sed -i.bak -E 's/^__version__ = "[0-9]+\.[0-9]+\.[0-9]+"/__version__ = "X.Y.Z"/' plexorcist.py && rm plexorcist.py.bak
git diff   # only the __version__ line should change
```

In the same commit, change the changelog heading to `## [X.Y.Z] - <today's date, YYYY-MM-DD>` and make sure the entry matches the approved notes. If the README or `config.example.yaml` mention the version or the upgrade (for example an "Upgrading from 1.3.x" note), update them too. Commit as `Version bump`, ending the message with the attribution trailer the session asks for.

**Ask before opening the PR.** Then push the branch and open it, titled `Release vX.Y.Z`, with the release notes as the body and the attribution line the session asks for at the end:

```bash
git push -u origin release-vX.Y.Z
gh pr create --repo stefanbc/plexorcist --base main --head release-vX.Y.Z --title "Release vX.Y.Z" --body-file <notes plus attribution>
```

Wait for its checks (`gh pr checks <number> --watch`). **Ask before merging**, then merge it with a merge commit and update your local `main`:

```bash
gh pr merge <number> --repo stefanbc/plexorcist --merge --delete-branch
git switch main && git pull --ff-only
```

The release is tagged on that merge commit, which is the tip of `origin/main` at that point. If anything else was merged into `main` in the meantime, stop and look at what came in before going on.

### 5. Wait for CI, then run preflight

CI (tests and pylint on Python 3.10–3.14, plus shellcheck) runs again on the merge commit on `main`. Wait for every run on that commit to finish without polling in a tight loop, for example `gh run watch` on each run for that commit. Preflight treats a run that's still going as not green. Then run the checks, with a Python that has the dependencies (for example the repo's `.venv`):

```bash
PYTHON=.venv/bin/python bash .claude/skills/release/scripts/preflight.sh X.Y.Z
```

It's read-only. It checks:
- the branch and sync state
- that `__version__` matches, `CHANGELOG.md` has a dated entry for the version, and the tag is free and newer than the last one
- that the files the installer needs are tracked, and neither `config.yaml` nor `plexorcist.ini` is (otherwise updates would overwrite users' configs)
- the unit tests, pylint and the installer's syntax
- CI on `origin/main`

Every line must say `ok` before you tag. If something fails, fix it on a branch or in a follow-up commit, or ask the user. Don't tag around a failure.

### 6. Tag and publish

Show the user the tag, the commit it points to, and the final notes, and **ask before running**:

```bash
git tag vX.Y.Z origin/main
git push origin vX.Y.Z
gh release create vX.Y.Z --repo stefanbc/plexorcist --title vX.Y.Z --notes-file "$TMPDIR/plexorcist-vX.Y.Z-notes.md" --latest
```

Don't create a draft or a prerelease. The installer ignores both, so users would never see the update.

### 7. Verify like a user

```bash
gh release view --repo stefanbc/plexorcist --json tagName,isLatest,isDraft,isPrerelease
curl -fsSL https://api.github.com/repos/stefanbc/plexorcist/releases/latest | grep '"tag_name"'
```

Both must show `vX.Y.Z`. Then do a real install in a throwaway directory. This proves the archive layout, the dependencies and the generated config all work:

```bash
cd "$(mktemp -d)" && curl -fsSL https://raw.githubusercontent.com/stefanbc/plexorcist/main/plexorcist.sh | bash
./plexorcist/.venv/bin/python plexorcist/plexorcist.py --version   # prints X.Y.Z
ls plexorcist/config.yaml                                            # created from the example
./plexorcist/plexorcist.sh --check --version <previous X.Y.Z>       # optional: see the changelog users will see
```

Run it without a terminal (`</dev/null`) so it takes the defaults.

Then test an update the way existing users run it: with **the previous version's own `plexorcist.sh`**, not the new one. Users update with the script they already have, so a bug in an old updater only shows up this way. That's how the 1.3.x updater crash on 1.4.0 was found. In another throwaway directory, unzip the previous release's archive as `plexorcist/`, the way its installer laid it out, then run its updater:

```bash
D=$(mktemp -d) && cd "$D"
curl -fsSL -o old.zip https://github.com/stefanbc/plexorcist/archive/refs/tags/v<previous>.zip
unzip -qq old.zip && rm old.zip && mv plexorcist-<previous> plexorcist
python3 -m venv shim                     # 1.3.x updaters run a bare `pip install`: keep it out of the system Python
PATH="$D/shim/bin:$PATH" ./plexorcist/plexorcist.sh --update -y </dev/null   # 1.3.x: run `bash plexorcist/plexorcist.sh --update` from $D
```

Check that it finishes without errors, that the user's settings survived (a 1.x `plexorcist.ini` is converted to `config.yaml` on the first run, and the INI file is kept), and that `.venv/bin/python plexorcist.py --version` prints the new version. If the old updater breaks, it can't be fixed after the fact. Tell the user, add the manual steps to the release notes (`gh release edit`), and make the next installer able to repair the result.

Remove the throwaway directory afterwards.

### 8. Report

Tell the user:
- the release URL
- the version and the commit it points to
- the verification results
- anything they still have to do themselves, such as updating the [wiki](https://github.com/stefanbc/plexorcist/wiki) when options or setup changed, or announcing the release

## If something goes wrong

- **Wrong notes:** edit them with `gh release edit vX.Y.Z --notes-file ...`. This is safe at any time.
- **Tag on the wrong commit, release not yet published:** delete the tag locally and remotely, then retag. Once the release is published, prefer a new patch release over moving a tag that users may already have downloaded. Ask the user before deleting any published tag or release.
- **Installer still sees the old version:** the release is probably a draft or prerelease, or not marked latest. Fix it with `gh release edit vX.Y.Z --draft=false --prerelease=false --latest`.
