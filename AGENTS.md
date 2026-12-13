# AGENTS.md

Guidance for AI coding agents working on Plexorcist. Humans: see [CONTRIBUTING.md](CONTRIBUTING.md).

## What this is

A small Python 3.10+ script, meant for cron, that **permanently deletes** watched videos from Plex Media Server libraries through the Plex HTTP API, then writes a CSV report and sends optional Pushbullet or IFTTT notifications. It's distributed as a release zip that `plexorcist.sh` installs, and it can also be installed with `pip install .` (entry point `plexorcist = plexorcist:main`).

## Layout

| Path | Contents |
| --- | --- |
| `plexorcist.py` | Everything user-facing: config loading and validation (`load_config`, `parse_older_than`, `parse_list`), the `Plexorcist` class (fetch → filter → whitelist → delete → report → notify), the `--config` wizard, CLI and logging setup |
| `plexorcist_utils/utils.py` | `Utils` (one `requests.Session`, CSV report) and `SecretRedactor` (a logging filter) |
| `plexorcist.example.ini` | Config template, with every option documented. `plexorcist.ini` is git-ignored and holds the user's secrets |
| `plexorcist.sh` | Installer and updater. It must never overwrite `plexorcist.ini` |
| `tests/` | `unittest` suites. Every test builds its config in a temp dir |

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pylint coverage
.venv/bin/python -m unittest discover          # all tests
.venv/bin/python -m unittest tests.test_plexorcist.TestOlderThan   # one class
.venv/bin/pylint $(git ls-files '*.py')         # must be 10.00/10 (CI enforces it)
bash -n plexorcist.sh                           # CI also runs shellcheck
```

CI tests Python 3.10–3.14. Don't use syntax newer than 3.10.

## Rules that protect users' data

This tool deletes files that can't be recovered. Any change that touches the deletion path must keep these invariants, and each one has tests:

1. **Fail closed.** An invalid or ambiguous config raises `ConfigError` (exit code 2). It never silently widens what gets deleted. For example, an `older_than` typo must not mean "now".
2. **Count only confirmed deletions.** `delete_video` returns `True` only when Plex returned a success status. Failures go to `self.errors` and stay out of the report and notifications.
3. **Server-side filters are only an optimization.** `fetch_videos` asks Plex for `viewCount>>=0`, but `filter_videos` still checks every video on the client. Don't remove the client-side checks.
4. **`--dry-run` has no side effects:** no DELETE, no CSV row, no notification.
5. **Never prompt when unattended.** `banish()` returns an exit code. Interactive prompts happen only in `main()` when `sys.stdin.isatty()`, or with `--config`.
6. **One bad library doesn't stop the others.** Empty libraries, unknown names and failed requests are logged and skipped.

## Conventions

- **Secrets.** Every token, key or webhook goes through `register_secrets()` so `SecretRedactor` masks it in the logs. Never log a URL that can contain a secret without that. Config files are written with `write_private_file()` (atomic, 0600).
- **Placeholders.** Values like `<your_plex_token_here>` count as unset. Use `is_set()`, not truthiness.
- **Plex XML.** Parse it with `parse_container(response)`. It returns `None` for malformed XML, which callers must treat as a failure, never as an empty library. Elements may be missing, and with `force_list=True` every child is a list.
- **HTTP.** Plex calls go through `Plexorcist.plex_request()`, which applies `verify_ssl`. Every other request (Pushbullet, IFTTT) keeps the default `verify=True`.
- **Lists in the config** (`libraries`, `whitelist`) go through `parse_list()`, which is strict: a malformed value raises `ConfigError` instead of being guessed at.
- **Logging.** Use the `plexorcist` logger (`LOGGER`), never the root logger or `print` (except in the `--config` wizard and `--version`). User-facing messages are configurable: add new ones to `DEFAULT_I18N` **and** `plexorcist.example.ini`.
- **Exit codes.** `EXIT_OK` (0), `EXIT_ERRORS` (1), `EXIT_CONFIG` (2). Increment `self.errors` for anything that failed at runtime.
- **New config options** need a fallback default in `load_config` (existing users' files won't have them), an entry in `plexorcist.example.ini`, a row in the README config table, and an entry in the `--config` wizard if it isn't in the example file.
- **Tests** use `PlexorcistTestCase.make()`, which mocks `util.make_request`. Never read or write the real `plexorcist.ini`, `plexorcist.log` or `plexorcist_report.csv` from a test. Add a regression test for every bug fix.
- **Dependencies** stay minimal: `requests` and `xmltodict`. Call HTTP APIs, like Pushbullet, directly instead of adding SDKs. Keep `requirements.txt` and `pyproject.toml` in sync.
- **Changelog.** Add user-facing changes to the top entry of `CHANGELOG.md` (`## [X.Y.Z] - Unreleased`, under `### Upgrading` / `### Features` / `### Improvements` / `### Fixes`). `plexorcist.sh` parses these headings to show users what changed when they update, so keep the format exact.
- **Releases.** Use the `release` skill (`.claude/skills/release`). It bumps `__version__` (which the installer's `--check` greps), dates the changelog entry, tags `vX.Y.Z` and publishes the GitHub release the installer downloads.
- **Installer** (`plexorcist.sh`). All code lives in functions and runs via `main "$@"; exit`, because `--update` overwrites the running file. Prompts read from fd 3 (`/dev/tty`), so they work under `curl | bash`. With no terminal, or with `-y`, the script must take safe defaults and never edit the user's crontab. It must pass `shellcheck`.
- **Tone.** The playful archaic English in CLI messages is intentional. Keep it in the wizard banners, and keep log messages plain.
