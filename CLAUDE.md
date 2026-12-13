# CLAUDE.md

@AGENTS.md

## Claude Code notes

- Before calling a change to the deletion path done, run the full test suite and pylint, and do a `--dry-run` against a config that points at a fake or test server. Never run Plexorcist without `--dry-run` against a real Plex server unless the user explicitly asks for it.
- Don't read, print or commit `plexorcist.ini`. It holds the user's Plex token and notification keys. Use `plexorcist.example.ini` for examples.
- `plexorcist.log` and `plexorcist_report.csv` in the repo root may be the user's real run history. Leave them alone.
