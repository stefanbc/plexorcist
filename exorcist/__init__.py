"""Plexorcist's internals: config, media server providers, and the cleanup engine

Module map:
    config        load, validate and write config.yaml
    legacy        read the old plexorcist.ini, so it can be migrated
    providers     one module per media server (Plex, Emby), behind one interface
    engine        fetch -> filter -> whitelist -> delete -> report -> notify
    wizard        the interactive setup (plexorcist.py --config)
    http_client   the shared HTTP session
    log           logging setup and secret redaction
    notify        Pushbullet and IFTTT
    report        the CSV report
"""

EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_CONFIG = 2


class ConfigError(Exception):
    """The configuration is missing or invalid (exit code 2)"""


class ConfigNotFoundError(ConfigError):
    """There is no configuration file yet"""
