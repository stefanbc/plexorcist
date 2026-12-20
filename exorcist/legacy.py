"""Read the plexorcist.ini of Plexorcist 1.x, so it can be migrated to config.yaml

Only migration uses this module. Remove it once 1.x configs are no longer
supported. It returns data shaped like config.yaml, which then goes
through the same validation as any YAML config.
"""

import configparser
import csv

from exorcist import ConfigError

# Messages 1.x had that no longer exist
DROPPED_MESSAGES = {"ifttt_error"}


def parse_list(value, option="list"):
    """Parse a 1.x comma-separated list; entries containing commas can be double-quoted

    Line breaks (INI continuation lines) separate entries like commas. A malformed
    value, such as an unclosed quote, raises ConfigError: guessing could drop
    titles from the whitelist and get them deleted.
    """

    value = ",".join(value.splitlines())
    if value.count('"') % 2:
        raise ConfigError(f"{option} has an unclosed double quote: {value!r}")
    try:
        row = next(csv.reader([value], skipinitialspace=True, strict=True), [])
    except csv.Error as err:
        raise ConfigError(f"{option} is not a valid comma-separated list: {err}") from err
    return [item.strip() for item in row if item.strip()]


def describe_parse_error(err):
    """Describe a configparser error without echoing file contents (they hold secrets)"""

    if isinstance(err, configparser.ParsingError):
        lines = ", ".join(str(lineno) for lineno, _ in err.errors)
        return f"syntax error on line {lines}"
    lineno = getattr(err, "lineno", None)
    where = f" on line {lineno}" if lineno else ""
    return f"{type(err).__name__}{where}"


def read_legacy_ini(path):
    """Read a 1.x plexorcist.ini into the shape of config.yaml

    Raises:
        ConfigError: If the file can't be parsed or a value is invalid
    """

    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as ini_file:
            parser.read_file(ini_file)
    except configparser.Error as err:
        raise ConfigError(f"Cannot parse {path}: {describe_parse_error(err)}") from None
    except OSError as err:
        raise ConfigError(f"Cannot read {path}: {err.strerror}") from None

    if not parser.has_section("plex"):
        raise ConfigError(f"{path} has no [plex] section")

    def get(option, fallback=""):
        return parser.get("plex", option, fallback=fallback).strip()

    def get_bool(option, fallback):
        try:
            return parser.getboolean("plex", option, fallback=fallback)
        except ValueError as err:
            raise ConfigError(f"{option} in {path} must be true or false") from err

    try:
        port = int(get("port", "32400"))
    except ValueError as err:
        raise ConfigError(f"port in {path} must be a whole number") from err
    scheme = "https" if get_bool("use_https", False) else "http"
    messages = {}
    if parser.has_section("i18n"):
        messages = {
            key: value
            for key, value in parser.items("i18n")
            if key not in DROPPED_MESSAGES
        }

    return {
        "provider": "plex",
        "plex": {
            "url": f"{scheme}://{get('hostname', 'localhost')}:{port}",
            "token": get("token"),
            "verify_ssl": str(get_bool("verify_ssl", True)).lower(),
        },
        "libraries": parse_list(get("libraries"), "libraries"),
        "whitelist": parse_list(get("whitelist"), "whitelist"),
        "older_than": get("older_than", "0"),
        "timeout": get("timeout", "30"),
        "notifications": {
            "pushbullet_key": get("pushbullet_key"),
            "ifttt_webhook": get("ifttt_webhook"),
        },
        "messages": messages,
    }
