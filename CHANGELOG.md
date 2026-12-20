# Changelog

All notable changes to Plexorcist. Versions follow [semantic versioning](https://semver.org/).
`plexorcist.sh --update` shows the entries between your version and the new one, so keep the format: one `## [X.Y.Z] - YYYY-MM-DD` heading per release, newest first.

## [2.0.0] - 2026-12-20

### Upgrading

- Settings now live in `config.yaml` instead of `plexorcist.ini`. Your `plexorcist.ini` is converted automatically on the next run, or when you finish this update with `./plexorcist/plexorcist.sh --update`. The old file is kept but no longer read: delete it once you've checked `config.yaml`. Your cron job needs no change.
- The report is now `report.csv`, with one row per run instead of one per library. Your `plexorcist_report.csv` is renamed on the next run, history included.
- The config is stricter. A misspelled setting, a setting written twice, or a list written on one line now stops the run with exit code `2` and says what to fix. Lists take one `- entry` per line. YAML tags such as `!!int` are not accepted: write plain values.
- `xmltodict` is no longer needed. The dependencies are `requests` and `PyYAML`, and the updater installs them.
- The `ifttt_error` message no longer exists: when no notification service is set, nothing is logged.

### Features

- Emby support. Choose `provider: plex` or `provider: emby`; both servers' settings can stay in the file.
- The setup wizard is rewritten. It tests the connection as you go, lists your server's libraries (and Emby users) to pick from, explains each setting, and shows a summary before saving. Pressing Enter keeps the current value, and Ctrl+C saves nothing.
- The installer starts the wizard on a new install, then checks the connection before offering a dry run and a schedule.
- `--check` tests the settings and the connection and lists the libraries that would be cleaned, without deleting anything.
- Running `plexorcist.py` in a terminal before it is set up starts the wizard instead of failing.

### Improvements

- One notification per run, listing every library's deletions, instead of one per library.
- Server addresses are a single `url`, which also supports reverse proxies with a path, such as `https://example.com/emby`.
- Requests to the media server never follow redirects, which would forward your token. Reads are retried when the server is briefly unavailable; deletions never are.
- A wrong token now says so (`check the token or API key`), and an unknown library or user lists the ones the server has.
- Messages in `messages` are checked when the config loads, so a bad placeholder can't crash a run after videos were deleted.
- The IFTTT webhook must be an `https://` URL, because it carries your key.
- Plex is read as JSON, which is smaller and faster than XML.

### Fixes

- A library name that matches two libraries is skipped with an error instead of using the first one.
- Whitelist matching handles accented and special characters correctly (`Straße` matches `STRASSE`).

## [1.4.1] - 2026-12-13

### Fixes

- `plexorcist.sh --update` finishes an update that stopped halfway, such as the one the 1.3.x updater leaves behind when it stops with `syntax error near unexpected token '}'`. It sets up `.venv`, removes files from older versions, offers to delete unused leftover `plexorcist-X.Y.Z` folders next to your install, and offers to fix your cron job. Your `plexorcist.ini` is untouched.
- `plexorcist.sh --check` tells you when the last update didn't finish.

## [1.4.0] - 2026-12-13

### Upgrading

- The config template is now `plexorcist.example.ini`, and your `plexorcist.ini` is no longer part of the download, so updates never overwrite it. If you installed by hand, copy the template to `plexorcist.ini` once.
- Dependencies are installed into `plexorcist/.venv`. Point your cron job at `plexorcist/.venv/bin/python plexorcist/plexorcist.py`.
- `pushbullet.py` and `configparser` are no longer needed. The only dependencies are `requests` and `xmltodict`.
- Python 3.10 or newer is required.
- `older_than`, `whitelist`, `libraries`, `port` and `timeout` are now validated. A value that used to be silently misread now stops the run with exit code 2 and a message explaining what to fix.

### Features

- `--dry-run` shows exactly what would be deleted, without deleting anything.
- `-v` / `--verbose` prints the log to the terminal. Errors always go to stderr, so cron emails them.
- `--config-file PATH` (or `$PLEXORCIST_CONFIG`) uses a config file stored elsewhere.
- Exit codes for monitoring: `0` success, `1` something failed, `2` configuration problem.
- New options: `use_https`, `verify_ssl` and `timeout`.
- `older_than` accepts weeks (`1w 2d`).
- The whitelist ignores case, matches movies, whole series or single episodes, and accepts titles with commas in double quotes.
- Install as a command with `pip install .`.

### Improvements

- Only videos Plex confirmed as deleted are counted in the report and notifications.
- Tokens and keys are masked in the log, and the config file is kept readable only by you.
- `verify_ssl` applies only to Plex. Pushbullet and IFTTT always verify certificates.
- Faster on big libraries: Plex is asked only for watched videos, results come in pages, and connections are reused.
- `--config` hides secrets as you type, keeps your comments, and checks every value.
- The installer and updater are interactive, show what changed, and never touch your config.
- The rewritten README covers every option.

### Fixes

- Runs no longer crash when Pushbullet isn't configured.
- A typo in `older_than` (such as `1w2d` or `30`) no longer deletes every watched video right away.
- An empty whitelist no longer protects every movie.
- An empty library, a malformed Plex response or an unknown library name no longer stops the other libraries.
- Cron runs with a missing token no longer crash on an interactive prompt.
- Reclaimed space counts every file of a video, not just the first.
- Config values containing `%` no longer break parsing.

## [1.3.6] - 2023-05-31

### Features

- Added Pushbullet support via API key

## [1.3.5] - 2023-05-09

### Features

- Added new CSV reporting (timestamp, number of files deleted and reclaimed space)
- Update / check version of Plexorcist via bash script

### Improvements

- Refactored main code. Added new util files with unit tests.
- Refactored the install script. It is much more user friendly now.

## [1.3.4] - 2023-05-03

### Improvements

- Refactored code to reduce complexity
- Added check for Plex Token before starting the script
- Handled keyboard interruption during config process
- Added base file for tests and included new workflows

## [1.3.3] - 2023-04-25

### Features

- You can now configure Plexorcist just by running `./plexorcist.py --config`
- Output the current installed version using `./plexorcist.py --version`

### Fixes

- Linting issues and small refactoring

## [1.3.2] - 2023-04-25

### Improvements

- Refactored code to reduce cognitive complexity

## [1.3.1] - 2023-04-21

### Fixes

- Fixes issues with install file
- Fixes file paths when running Plexorcist via a cronjob

## [1.3.0] - 2023-04-21

### Features

- Added functionality to delete videos older than a set time

### Improvements

- Refactored and reduced complexity of code

## [1.2.0] - 2023-04-21

### Improvements

- Refactored the code to reduce complexity
- Added single command for installation
- Added support for multiple libraries

## [1.1.0] - 2023-04-20

### Features

- Improved logging using Python built-in module

### Fixes

- Added linting action and linted the whole project
- Refactored the whole code to be more functional

## [1.0.0] - 2023-04-20

### Features

- Support for Movies or TV Shows
- JSON config file
- I18N (via config file)
- Log file with automatic cleanup, timestamps, titles and reclaimed space
- IFTTT integration (via webhook)
- Movies or TV Shows whitelist
- Dry run the script and output the result in console
- Requests error handling
