<div align="center">

# 👻 Plexorcist

**Banish your binge-watching ghosts.**<br>
Plexorcist automatically deletes watched movies and episodes from your **Plex** or **Emby** server, so your disk stops being a graveyard of things you've already seen.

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
> Plexorcist **permanently deletes media files** through your media server's API. Run it only on a server you are authorized to manage, start with `--dry-run`, and keep a whitelist for anything precious. The author can't be held responsible for lost data.

## ✨ Features

| Feature | What it does |
| --- | --- |
| 📺 **Plex and Emby** | Pick your media server during setup; switch any time with one line |
| 🧙 **Guided setup** | A wizard that tests the connection and lets you pick libraries from a list |
| 🎬 **Movies & TV shows** | Clean any number of libraries, by name or id |
| 🛡️ **Whitelist** | Protect movies, whole series or single episodes |
| ⏳ **Grace period** | Delete only what you watched more than `1w 2d 4h 30m` ago |
| 🔍 **Dry run & check** | See exactly what would go, or just test the connection, before anything is deleted |
| 🔔 **Notifications** | Pushbullet and IFTTT webhooks |
| 📊 **Reports** | A CSV log of every run: date, videos removed, GB reclaimed |
| 📝 **Logging** | A rotating log file, with tokens and keys masked |
| 🌍 **I18N** | Every message is configurable ([feeling fancy?](https://github.com/stefanbc/plexorcist/wiki/I18N-King-James-Version)) |
| 🤖 **Cron-friendly** | Never prompts when unattended, meaningful exit codes |

## 🚀 Quick start

You need Python 3.10 or newer, and one of these:

- **Plex:** your [Plex token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).
- **Emby:** an API key (Emby dashboard → *Advanced* → *API Keys*), and the name of the Emby user whose watched videos should go.

Then run the installer:

```bash
curl -fsSL https://raw.githubusercontent.com/stefanbc/plexorcist/main/plexorcist.sh | bash
```

It downloads the latest release into `./plexorcist`, then walks you through everything:

1. **Set up.** Choose Plex or Emby, enter the server address and your token. Plexorcist connects right away and tells you if something is wrong.
2. **Pick libraries.** Choose them from the list your server sends back.
3. **Decide what to keep.** Set a grace period and a whitelist.
4. **Preview.** A dry run lists what would be deleted. Nothing is deleted.
5. **Schedule.** Pick when it runs (every night, every 6 hours, or weekly), or skip this.

That's it. To change a setting later, run the wizard again or edit `config.yaml`:

```bash
cd plexorcist
.venv/bin/python plexorcist.py --config    # the wizard again (Enter keeps each current value)
.venv/bin/python plexorcist.py --check     # test the settings and the connection
.venv/bin/python plexorcist.py --dry-run   # preview, deletes nothing
```

<details>
<summary>Prefer to install manually?</summary>

```bash
git clone https://github.com/stefanbc/plexorcist.git
cd plexorcist
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python plexorcist.py --config     # creates config.yaml
```

Schedule it with `crontab -e`, for example every night at 3 AM:

```cron
0 3 * * * /path/to/plexorcist/.venv/bin/python /path/to/plexorcist/plexorcist.py
```

Or install it as a command with `pip install .`, then run `plexorcist --config-file /path/to/config.yaml`.
</details>

## ⚙️ Configuration

All settings live in `config.yaml`, next to `plexorcist.py`. The wizard writes it for you, with a comment above every setting, and you can edit it in any text editor. [`config.example.yaml`](config.example.yaml) shows a complete file. It holds secrets, so the installer and the wizard make it readable only by you (`chmod 600`).

```yaml
provider: plex          # or: emby

plex:
  url: "http://localhost:32400"
  token: "your-plex-token"

emby:
  url: "http://localhost:8096"
  api_key: "your-emby-api-key"
  user: "alice"         # whose watched status counts

libraries:
  - "Movies"
  - "TV Shows"

whitelist:
  - "Breaking Bad"
  - "Lost - Pilot"

older_than: "1w"
```

Both server sections can stay in the file. Only the one named by `provider` is used, so switching servers is a one-line change.

| Setting | Default | Description |
| --- | --- | --- |
| `provider` | — | **Required.** `plex` or `emby` |
| `plex.url` | `http://localhost:32400` | Plex server address. Use `https://` whenever Plex runs on another machine |
| `plex.token` | — | **Required for Plex.** Your Plex token |
| `emby.url` | `http://localhost:8096` | Emby server address. `/emby` is added for you |
| `emby.api_key` | — | **Required for Emby.** An API key |
| `emby.user` | — | **Required for Emby.** The user (name or id) whose watched status counts |
| `<server>.verify_ssl` | `true` | Verify the TLS certificate. Turn off only for a self-signed certificate you trust |
| `libraries` | — | **Required.** The libraries to clean, by name or id |
| `whitelist` | — | Titles that are never deleted (see below) |
| `older_than` | `"0"` | Only delete videos last watched longer ago than this. Units: `w` `d` `h` `m`, e.g. `"1w 2d"`. `"0"` deletes them on the next run |
| `timeout` | `30` | Seconds to wait for each request |
| `notifications.pushbullet_key` | — | Optional [Pushbullet access token](https://www.pushbullet.com/#settings/account) |
| `notifications.ifttt_webhook` | — | Optional IFTTT webhook URL (`https://`). The message is sent as `value1` |
| `messages` | — | Reword or translate any message. The ones you leave out stay in English |

**Whitelist rules.** Matching ignores case. An entry can be:

- a movie title (`The Matrix`)
- a series title, which protects every episode (`Breaking Bad`)
- a single episode, written `Series - Episode` (`Lost - Pilot`)

**Plexorcist is strict about the file**, because a misread setting could delete the wrong things. A misspelled setting (`whitelst:`), a setting written twice, or a list written on one line (`whitelist: A, B`) stops the run with exit code `2` and a message that says what to fix. Lists always take one `- entry` per line. Titles are read exactly as written, so a movie called `Yes` or `1917` needs no quotes.

## 🧰 Usage

```text
plexorcist.py [--config | --check | --dry-run | --version] [-v] [--config-file PATH]
```

| Flag | What it does |
| --- | --- |
| *(none)* | Delete watched videos, write the report and send notifications |
| `--config` | The setup wizard. It tests the connection and keeps any value you don't change |
| `--check` | Check the settings and the connection, and list the libraries that would be cleaned. Deletes nothing |
| `--dry-run` | List what would be deleted, without deleting, reporting or notifying |
| `-v`, `--verbose` | Also print the log to the terminal |
| `--config-file PATH` | Use another config file. You can also set `$PLEXORCIST_CONFIG`. The log and report are written next to it |
| `--version` | Print the installed version |

Run without a config from a terminal, Plexorcist starts the wizard. From cron it never prompts. It logs the problem and exits with code `2` instead.

**Exit codes** (for cron and monitoring):

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Something failed: the server, a library, a deletion or a notification. Check `plexorcist.log` |
| `2` | Configuration problem: missing file, missing token, or an invalid value |

Errors are also printed to stderr, so cron will email them to you.

## 🧠 How it decides what to delete

A video is deleted only when **all** of these are true:

1. ✅ It is a movie or an episode in one of the configured `libraries`. Music and photos are never touched.
2. ✅ It has been watched.
3. ✅ It was last watched before `older_than`, when `older_than` is set.
4. ✅ Neither the movie, the series nor the episode is on the `whitelist`.

Plexorcist checks every video itself, even though it asks the server for watched videos only. It counts a video as deleted only after the server confirms the deletion. Failed deletions are logged and left out of the report and notifications.

> [!IMPORTANT]
> **Watched status belongs to one account.** On Plex, it's the account that owns the token. On Emby, it's the `user` you configured. If other people share your server, a video *that account* watched gets deleted even if *they* haven't seen it yet. Use the whitelist or `older_than` to give them time.

## 🔄 Updating

```bash
./plexorcist/plexorcist.sh            # interactive menu: update or check
./plexorcist/plexorcist.sh --check    # is there a new version, and what's in it?
./plexorcist/plexorcist.sh --update   # show what changed, then update
```

Before updating, the script shows the [changelog](CHANGELOG.md) entries between your version and the new one, with anything you need to do yourself listed first. It backs up the current version (`.backup-vX.Y.Z.tar.gz`), never touches your settings, logs or reports, and checks the connection afterwards. It can also fix a cron job that still uses the old Python. To roll back, run `--update --version X.Y.Z`. Add `-y` to accept the defaults without prompts. Even then, it never edits your crontab on its own.

> [!NOTE]
> **Upgrading from 1.x:** your `plexorcist.ini` is converted to `config.yaml` automatically: by the updater, or by the next run if you update another way. The old file is kept, but no longer read, so delete it once you've checked the new one. `plexorcist_report.csv` becomes `report.csv`, history included. Your cron job needs no change.
>
> **Upgrading from 1.3.x:** run the script with the virtual environment's Python (`.venv/bin/python`). The updater offers to fix your cron job for you. The 1.3.x updater stops partway with `syntax error near unexpected token '}'` because it overwrites itself. Your files are already updated by then, so run `./plexorcist/plexorcist.sh --update` once more to finish.

## 📂 Files

| File | Purpose |
| --- | --- |
| `config.yaml` | Your settings (never committed, never overwritten by updates) |
| `config.example.yaml` | A complete example with every setting |
| `plexorcist.log` | Rotating log (1 MB × 3 files) |
| `report.csv` | One row per run: timestamp, videos removed, GB reclaimed |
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
