<div align="center">

# 👻 Plexorcist

**Banish your binge-watching ghosts.**<br>
Plexorcist automatically deletes watched movies and episodes from your Plex Media Server, so your disk stops being a graveyard of things you've already seen.

[![Tests](https://github.com/stefanbc/plexorcist/actions/workflows/testing.yml/badge.svg)](https://github.com/stefanbc/plexorcist/actions/workflows/testing.yml)
[![Pylint](https://github.com/stefanbc/plexorcist/actions/workflows/pylint.yml/badge.svg)](https://github.com/stefanbc/plexorcist/actions/workflows/pylint.yml)
[![CodeQL](https://github.com/stefanbc/plexorcist/actions/workflows/github-code-scanning/codeql/badge.svg)](https://github.com/stefanbc/plexorcist/actions/workflows/github-code-scanning/codeql)
[![Maintainability](https://qlty.sh/gh/stefanbc/projects/plexorcist/maintainability.svg)](https://qlty.sh/gh/stefanbc/projects/plexorcist)
[![Code Coverage](https://qlty.sh/gh/stefanbc/projects/plexorcist/coverage.svg)](https://qlty.sh/gh/stefanbc/projects/plexorcist)
[![codecov](https://codecov.io/gh/stefanbc/plexorcist/branch/main/graph/badge.svg?token=V78UV6TNSM)](https://codecov.io/gh/stefanbc/plexorcist)
[![Known Vulnerabilities](https://snyk.io/test/github/stefanbc/plexorcist/badge.svg)](https://snyk.io/test/github/stefanbc/plexorcist)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
[![License](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[Quick start](#-quick-start) · [Configuration](#%EF%B8%8F-configuration) · [Usage](#-usage) · [How it decides](#-how-it-decides-what-to-delete) · [Wiki](https://github.com/stefanbc/plexorcist/wiki)

</div>

> [!WARNING]
> Plexorcist **permanently deletes media files** through the Plex API. Run it only on a server you are authorized to manage, start with `--dry-run`, and keep a whitelist for anything precious. The author can't be held responsible for lost data.

## ✨ Features

| Feature | What it does |
| --- | --- |
| 🎬 **Movies & TV shows** | Clean any number of libraries, by name or id |
| 🛡️ **Whitelist** | Protect movies, whole series or single episodes |
| ⏳ **Grace period** | Delete only what you watched more than `1w 2d 4h 30m` ago |
| 🔍 **Dry run** | See exactly what would go before anything is deleted |
| 🔔 **Notifications** | Pushbullet and IFTTT webhooks |
| 📊 **Reports** | A CSV log of every run: date, videos removed, GB reclaimed |
| 📝 **Logging** | A rotating log file, with tokens and keys masked |
| 🌍 **I18N** | Every message is configurable ([feeling fancy?](https://github.com/stefanbc/plexorcist/wiki/I18N-King-James-Version)) |
| 🤖 **Cron-friendly** | Never prompts when unattended, meaningful exit codes |

## 🚀 Quick start

**1. Install.** This downloads the latest release into `./plexorcist`, sets up a virtual environment, and walks you through configuration, a dry run and scheduling:

```bash
curl -fsSL https://raw.githubusercontent.com/stefanbc/plexorcist/main/plexorcist.sh | bash
cd plexorcist
```

<details>
<summary>Prefer to install manually?</summary>

```bash
git clone https://github.com/stefanbc/plexorcist.git
cd plexorcist
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp plexorcist.example.ini plexorcist.ini && chmod 600 plexorcist.ini
```

Or install it as a command with `pip install .`, then run `plexorcist --config-file /path/to/plexorcist.ini`.
</details>

**2. Configure.** The wizard asks for each setting. Tokens and keys are not echoed to the screen.

```bash
.venv/bin/python plexorcist.py --config
```

You'll need your [Plex token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).

**3. Preview.** Nothing is deleted:

```bash
.venv/bin/python plexorcist.py --dry-run
```

**4. Schedule it.** For example, every night at 3 AM with `crontab -e`:

```cron
0 3 * * * /path/to/plexorcist/.venv/bin/python /path/to/plexorcist/plexorcist.py
```

## ⚙️ Configuration

All settings live in `plexorcist.ini`, next to the script. Start from [`plexorcist.example.ini`](plexorcist.example.ini). The file holds secrets, so keep it `chmod 600`. The installer and `--config` already set that for you.

| Option | Default | Description |
| --- | --- | --- |
| `hostname` | `localhost` | Plex server host |
| `port` | `32400` | Plex server port |
| `use_https` | `false` | Connect over HTTPS. Recommended whenever Plex runs on another machine |
| `verify_ssl` | `true` | Verify the TLS certificate. Turn off only for a self-signed certificate you trust |
| `timeout` | `30` | Seconds to wait for each request |
| `token` | — | **Required.** Your Plex token |
| `libraries` | — | Comma-separated library names or ids, e.g. `Movies, TV Shows, 3` |
| `whitelist` | — | Comma-separated titles that are never deleted (see below) |
| `older_than` | `0` | Only delete videos last watched longer ago than this. Units: `w` `d` `h` `m`, e.g. `1w 2d`. `0` disables it |
| `pushbullet_key` | — | Optional [Pushbullet access token](https://www.pushbullet.com/#settings/account) |
| `ifttt_webhook` | — | Optional IFTTT webhook URL. The message is sent as `value1` |

**Whitelist rules.** Matching ignores case. An entry can be:

- a movie title (`The Matrix`)
- a series title, which protects every episode (`Breaking Bad`)
- a single episode, written `Series - Episode` (`Lost - Pilot`)

Titles that contain a comma must be wrapped in double quotes:

```ini
whitelist = Breaking Bad, "Crazy, Stupid, Love", Lost - Pilot
```

Translations go in the `[i18n]` section. Any message you leave out falls back to English.

## 🧰 Usage

```text
plexorcist.py [--dry-run] [-v] [--config] [--config-file PATH] [--version]
```

| Flag | What it does |
| --- | --- |
| *(none)* | Delete watched videos, write the report and send notifications |
| `--dry-run` | List what would be deleted, without deleting, reporting or notifying |
| `-v`, `--verbose` | Also print the log to the terminal |
| `--config` | Interactive wizard that updates `plexorcist.ini` and keeps your comments |
| `--config-file PATH` | Use another config file. You can also set `$PLEXORCIST_CONFIG`. The log and report are written next to it |
| `--version` | Print the installed version |

**Exit codes** (for cron and monitoring):

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Something failed: a library, a deletion or a notification. Check `plexorcist.log` |
| `2` | Configuration problem: missing file, missing token, or an invalid value |

Errors are also printed to stderr, so cron will email them to you.

## 🧠 How it decides what to delete

A video is deleted only when **all** of these are true:

1. ✅ It is in one of the configured `libraries`.
2. ✅ It has been watched (`viewCount ≥ 1`).
3. ✅ It was last watched before `older_than`, when `older_than` is set.
4. ✅ Neither the movie, the series nor the episode is on the `whitelist`.

Plexorcist counts a video as deleted only after Plex confirms the deletion. Failed deletions are logged and left out of the report and notifications.

> [!IMPORTANT]
> **Watch status belongs to the account that owns the token.** If other people share your server, a video *you* watched gets deleted even if *they* haven't seen it yet. Use the whitelist or `older_than` to give them time.

## 🔄 Updating

```bash
./plexorcist/plexorcist.sh            # interactive menu: update or check
./plexorcist/plexorcist.sh --check    # is there a new version, and what's in it?
./plexorcist/plexorcist.sh --update   # show what changed, then update
```

Before updating, the script shows the [changelog](CHANGELOG.md) entries between your version and the new one, with anything you need to do yourself listed first. It backs up the current version (`.backup-vX.Y.Z.tar.gz`) and never touches `plexorcist.ini`, logs or reports. It can also fix a cron job that still uses the old Python. To roll back, run `--update --version X.Y.Z`. Add `-y` to accept the defaults without prompts. Even then, it never edits your crontab on its own.

> [!NOTE]
> **Upgrading from 1.3.x:** the config template is now `plexorcist.example.ini`, and your own `plexorcist.ini` is no longer part of the download, so updates can't overwrite it. Run the script with the virtual environment's Python (`.venv/bin/python`). The updater offers to fix your cron job for you. The `pushbullet.py` and `configparser` packages are no longer needed. The 1.3.x updater stops partway with `syntax error near unexpected token '}'` because it overwrites itself. Your files are already updated by then, so run `./plexorcist/plexorcist.sh --update` once more to finish.

## 📂 Files

| File | Purpose |
| --- | --- |
| `plexorcist.ini` | Your configuration (never committed, never overwritten by updates) |
| `plexorcist.log` | Rotating log (1 MB × 3 files) |
| `plexorcist_report.csv` | One row per library per run: timestamp, videos removed, GB reclaimed |
| `.backup-vX.Y.Z.tar.gz` | The code from before your last update, for rolling back by hand |

## 🤝 Contributing

Contributions are always welcome! Start with [CONTRIBUTING.md](CONTRIBUTING.md), and please follow the [code of conduct](CODE_OF_CONDUCT.md). AI coding agents can find project conventions in [AGENTS.md](AGENTS.md).

```bash
python -m unittest discover    # tests
pylint $(git ls-files '*.py')  # lint (10.00/10)
```

## 👥 Contributors

[<img src="https://github.com/stefanbc.png" width="60px;" alt="stefanbc"/><br /><sub><a href="https://github.com/stefanbc">stefanbc</a></sub>](https://github.com/stefanbc/plexorcist)

## 📄 License

[Apache License 2.0](LICENSE)
