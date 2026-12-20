"""Load, validate and write config.yaml

Validation fails closed: anything missing, misspelled or ambiguous raises
ConfigError instead of being guessed at, because a guess could widen what
gets deleted. To that end:

* Every YAML scalar loads as a string and the schema decides its type, so a
  whitelisted movie called Yes, No or 1917 stays that exact title.
* Unknown keys and duplicate keys are errors, so a typo such as 'whitelst'
  can't silently drop the whitelist.
* Lists must be YAML lists: 'whitelist: A, B' is rejected rather than read
  as one title.
"""

import json
import os
import re
import tempfile
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import yaml

from exorcist import ConfigError, ConfigNotFoundError
from exorcist.legacy import read_legacy_ini
from exorcist.log import LOGGER
from exorcist.providers import PROVIDERS, ServerConfig

CONFIG_FILE_NAME = "config.yaml"
LEGACY_FILE_NAME = "plexorcist.ini"  # The 1.x config, migrated on first use
LEGACY_SUFFIX = ".ini"
PLACEHOLDER = re.compile(r"^<.*>$")
TIME_UNITS = {"w": "weeks", "d": "days", "h": "hours", "m": "minutes"}
TRUE_WORDS = {"true", "yes", "on", "1"}
FALSE_WORDS = {"false", "no", "off", "0"}

# Every message, and how many {} placeholders it is formatted with
DEFAULT_MESSAGES = {
    "whitelisted": "{} is whitelisted!",
    "removed": "{} watched videos were removed and {} GB reclaimed:",
    "notification": "Notification sent!",
    "no_videos": "No videos to delete!",
    "dry_run": "[dry run] Would remove: {}",
    "dry_run_summary": "[dry run] {} watched videos would be removed and {} GB reclaimed",
    "delete_failed": "Failed to remove: {}",
}
# Sample arguments of the types each message is formatted with at run time
MESSAGE_ARGS = {
    "whitelisted": ("Title",),
    "removed": (2, 1.5),
    "notification": (),
    "no_videos": (),
    "dry_run": ("Title",),
    "dry_run_summary": (2, 1.5),
    "delete_failed": ("Title",),
}
NOTIFICATION_KEYS = ("pushbullet_key", "ifttt_webhook")
TOP_LEVEL_KEYS = {
    "provider",
    "libraries",
    "whitelist",
    "older_than",
    "timeout",
    "notifications",
    "messages",
    *PROVIDERS,
}


def is_set(value):
    """True if a config value is filled in (not empty and not a <placeholder>)"""

    return bool(value and value.strip()) and not PLACEHOLDER.match(value.strip())


def parse_older_than(value, now=None):
    """Convert an older_than value such as '1w 2d 4h 30m' to a unix timestamp

    Returns 0 when the filter is disabled ('0'). Raises ConfigError on anything
    it does not understand, so a typo can never widen what gets deleted.
    """

    value = value.strip()
    if value == "0":
        return 0
    if not value:
        raise ConfigError(
            "older_than is empty: use 0 to disable it, or a duration such as '7d 12h'"
        )

    delta = {}
    for token in value.split():
        match = re.fullmatch(r"(\d+)([wdhm])", token)
        if not match:
            raise ConfigError(
                f"Invalid older_than value {token!r}: use whole numbers followed by "
                "w, d, h or m (for example '1w 2d 4h 30m'), or 0 to disable it"
            )
        unit = TIME_UNITS[match.group(2)]
        if unit in delta:
            raise ConfigError(f"older_than sets {unit} more than once: {value!r}")
        delta[unit] = int(match.group(1))

    time_ago = (now or datetime.now()) - timedelta(**delta)
    return int(time_ago.timestamp())


def validate_url(value, option):
    """Return a server URL without its trailing slash, or raise ConfigError

    The value is never echoed in the error: it could hold a password.
    """

    try:
        parsed = urllib.parse.urlsplit(value.strip())
        valid = parsed.scheme in ("http", "https") and parsed.hostname and (
            parsed.port is None or parsed.port > 0
        )
    except ValueError:  # Such as http://[broken, or a port that isn't a number
        valid = False
    if valid and (parsed.username or parsed.password):
        raise ConfigError(f"{option} must not contain a user name or password")
    if not valid or parsed.query or parsed.fragment:
        raise ConfigError(f"{option} must be a full address, such as http://localhost:32400")
    return value.strip().rstrip("/")


def validate_webhook(value, option="notifications.ifttt_webhook"):
    """Return an https:// webhook URL, or raise ConfigError (never echoing its key)"""

    try:
        parsed = urllib.parse.urlsplit(value.strip())
        valid = parsed.scheme == "https" and bool(parsed.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ConfigError(f"{option} must be an https:// URL")
    return value.strip()


@dataclass(frozen=True)
class Config:  # pylint: disable=too-many-instance-attributes
    """A validated configuration"""

    provider: str
    servers: dict  # Provider name -> ServerConfig, for every provider
    libraries: tuple = ()
    whitelist: tuple = ()
    older_than: str = "0"
    timeout: int = 30
    pushbullet_key: str = ""
    ifttt_webhook: str = ""
    messages: dict = field(default_factory=dict)  # Only the customized ones

    @property
    def server(self):
        """The settings of the selected provider"""

        return self.servers[self.provider]

    def message(self, key, *args):
        """A user-facing message, customized or the English default"""

        return self.messages.get(key, DEFAULT_MESSAGES[key]).format(*args)

    def missing_settings(self):
        """Settings a run needs that are not filled in yet, as names for people"""

        provider = PROVIDERS[self.provider]
        missing = []
        if not is_set(self.server.token):
            missing.append(f"{self.provider}.{provider.token_key}")
        if provider.needs_user and not is_set(self.server.user):
            missing.append(f"{self.provider}.user")
        if not self.libraries:
            missing.append("libraries")
        return missing

    def secrets(self):
        """Every secret, and every secret part of a webhook URL, for log redaction"""

        secrets = [server.token for server in self.servers.values() if is_set(server.token)]
        if is_set(self.pushbullet_key):
            secrets.append(self.pushbullet_key)
        if is_set(self.ifttt_webhook):
            parsed = urllib.parse.urlparse(self.ifttt_webhook)
            secrets += [self.ifttt_webhook, parsed.path, parsed.query]
            # IFTTT URLs look like .../trigger/<event>/with/key/<key>
            if "/key/" in parsed.path:
                secrets.append(parsed.path.split("/key/", 1)[1].strip("/"))
        return [secret for secret in secrets if secret]


# ────────────────────────────── Reading ──────────────────────────────


class _StrictLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """SafeLoader that builds only text, lists and mappings, and rejects duplicate keys

    No implicit resolvers: every plain scalar is a string. No constructors for
    other types: an explicit tag such as !!int is an error. This also keeps
    PyYAML's int and float constructors unreachable (CVE-2026-142207, slow
    parsing of long sexagesimal numbers such as 1:2:3:...).
    """

    yaml_implicit_resolvers = {}
    yaml_constructors = {}


def _construct_mapping(loader, node):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if not isinstance(key, str):
            raise yaml.constructor.ConstructorError(
                None, None, "keys must be plain text", key_node.start_mark
            )
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                None, None, f"{key!r} is set more than once", key_node.start_mark
            )
        mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


def _reject_tag(loader, node):  # pylint: disable=unused-argument
    raise yaml.constructor.ConstructorError(
        None, None, f"the tag {node.tag} is not allowed: write plain values", node.start_mark
    )


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_SCALAR_TAG, yaml.SafeLoader.construct_yaml_str
)
_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_SEQUENCE_TAG, yaml.SafeLoader.construct_yaml_seq
)
_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)
_StrictLoader.add_constructor(None, _reject_tag)  # Every other tag


def describe_yaml_error(err):
    """Describe a YAML error by line number, without echoing the line (it may hold secrets)"""

    mark = getattr(err, "problem_mark", None)
    problem = getattr(err, "problem", None) or "invalid YAML"
    return f"{problem} on line {mark.line + 1}" if mark else problem


def parse_config(text, source="the config"):
    """Parse and validate the text of a config.yaml

    Raises:
        ConfigError: If the text is not valid YAML or a value is invalid
    """

    try:
        data = yaml.load(text, Loader=_StrictLoader)  # nosec B506: a SafeLoader
    except yaml.YAMLError as err:
        raise ConfigError(f"Cannot parse {source}: {describe_yaml_error(err)}") from None
    if data is None or data == "":
        raise ConfigError(f"{source} is empty")
    return config_from_data(data)


def read_config(path):
    """Read and validate a config.yaml file

    Raises:
        ConfigError: If the file can't be read, is not valid YAML, or a value is invalid
    """

    try:
        with open(path, encoding="utf-8") as config_file:
            text = config_file.read()
    except OSError as err:
        raise ConfigError(f"Cannot read {path}: {err.strerror}") from None
    return parse_config(text, path)


def yaml_path_for(path):
    """The YAML config to use for a --config-file path

    A path to a 1.x .ini file means the .yaml file of the same name next to it.
    """

    root, ext = os.path.splitext(path)
    return root + ".yaml" if ext.lower() == LEGACY_SUFFIX else path


def find_config(path):
    """Return the YAML config file for path, migrating a 1.x plexorcist.ini if needed

    Raises:
        ConfigNotFoundError: If there is neither a YAML nor an INI config
        ConfigError: If an INI config can't be migrated
    """

    yaml_path = yaml_path_for(path)
    if os.path.isfile(yaml_path):
        if path != yaml_path:
            LOGGER.warning(
                "Using %s: %s is no longer read. Point --config-file at the .yaml file.",
                yaml_path,
                path,
            )
        return yaml_path
    legacy_path = _find_legacy(yaml_path)
    if legacy_path:
        migrate_legacy(legacy_path, yaml_path)
        return yaml_path
    raise ConfigNotFoundError(
        f"Config file not found: {yaml_path}\n"
        "Run 'plexorcist.py --config' to create it, or copy config.example.yaml "
        "to config.yaml and fill it in."
    )


def _find_legacy(yaml_path):
    """The 1.x INI file to migrate into yaml_path, if there is one

    Only the INI file of the same name counts, plus plexorcist.ini for the default
    config.yaml, so a missing kids.yaml never picks up another config's settings.
    """

    candidates = [os.path.splitext(yaml_path)[0] + LEGACY_SUFFIX]
    if os.path.basename(yaml_path) == CONFIG_FILE_NAME:
        candidates.append(os.path.join(os.path.dirname(yaml_path), LEGACY_FILE_NAME))
    return next((candidate for candidate in candidates if os.path.isfile(candidate)), None)


def migrate_legacy(ini_path, yaml_path):
    """Convert a 1.x plexorcist.ini into config.yaml (the INI file is kept)"""

    config = config_from_data(read_legacy_ini(ini_path))
    try:
        write_config(yaml_path, config)
    except OSError as err:
        raise ConfigError(
            f"Cannot convert {ini_path}: writing {yaml_path} failed ({err.strerror})"
        ) from None
    LOGGER.warning(
        "Moved your settings from %s to %s. Plexorcist now reads only %s, "
        "so you can delete the old file.",
        ini_path,
        yaml_path,
        os.path.basename(yaml_path),
    )


# ────────────────────────────── Validation ──────────────────────────────


def _mapping(value, option):
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{option} must be a section of 'key: value' lines")
    return value


def _reject_unknown(section, allowed, where):
    unknown = sorted(set(section) - set(allowed))
    if unknown:
        prefix = f"{where}." if where else ""
        raise ConfigError(
            f"Unknown setting {prefix}{unknown[0]}. "
            f"Known settings{' in ' + where if where else ''}: {', '.join(sorted(allowed))}"
        )


def _text(section, key, option, default=""):
    value = section.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ConfigError(f"{option} must be a single value")
    return value.strip()


def _bool(section, key, option, default):
    value = _text(section, key, option, "")
    if not value:
        return default
    if value.lower() in TRUE_WORDS:
        return True
    if value.lower() in FALSE_WORDS:
        return False
    raise ConfigError(f"{option} must be true or false, not {value!r}")


def _int(section, key, option, default, minimum):
    value = _text(section, key, option, "")
    if not value:
        return default
    if not re.fullmatch(r"\d+", value) or int(value) < minimum:
        raise ConfigError(f"{option} must be a whole number of at least {minimum}")
    return int(value)


def _text_list(section, key):
    value = section.get(key)
    if value in (None, ""):
        return ()
    if isinstance(value, str):
        raise ConfigError(
            f"{key} must be a list with one '- entry' per line, not the single "
            f"value {value!r}"
        )
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise ConfigError(f"{key} must be a list of names, one '- entry' per line")
    return tuple(entry.strip() for entry in value if entry.strip())


def _server(provider, section):
    allowed = {"url", provider.token_key, "verify_ssl"}
    if provider.needs_user:
        allowed.add("user")
    _reject_unknown(section, allowed, provider.name)
    url = _text(section, "url", f"{provider.name}.url", provider.default_url)
    return ServerConfig(
        url=validate_url(url, f"{provider.name}.url"),
        token=_text(section, provider.token_key, f"{provider.name}.{provider.token_key}"),
        verify_ssl=_bool(section, "verify_ssl", f"{provider.name}.verify_ssl", True),
        user=_text(section, "user", f"{provider.name}.user"),
    )


def _notifications(section):
    _reject_unknown(section, NOTIFICATION_KEYS, "notifications")
    values = {}
    for key in NOTIFICATION_KEYS:
        value = _text(section, key, f"notifications.{key}")
        values[key] = value if is_set(value) else ""
    if values["ifttt_webhook"]:
        values["ifttt_webhook"] = validate_webhook(values["ifttt_webhook"])
    return values


def _messages(section):
    _reject_unknown(section, DEFAULT_MESSAGES, "messages")
    messages = {}
    for key, text in section.items():
        if not isinstance(text, str):
            raise ConfigError(f"messages.{key} must be a single line of text")
        try:
            text.format(*MESSAGE_ARGS[key])
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            raise ConfigError(
                f"messages.{key} can use at most {len(MESSAGE_ARGS[key])} '{{}}' "
                "placeholders, and no other braces"
            ) from None
        if text != DEFAULT_MESSAGES[key]:
            messages[key] = text
    return messages


def config_from_data(data):
    """Validate parsed YAML (every scalar a string) into a Config

    Raises:
        ConfigError: If anything is missing, unknown or invalid
    """

    data = _mapping(data, "The config file")
    _reject_unknown(data, TOP_LEVEL_KEYS, "")
    provider = _text(data, "provider", "provider").lower()
    if provider not in PROVIDERS:
        raise ConfigError(
            f"provider must be one of: {', '.join(PROVIDERS)} "
            f"(found {provider or 'nothing'})"
        )
    older_than = _text(data, "older_than", "older_than", "0")
    parse_older_than(older_than)  # Validate now; the cutoff is computed at run time

    return Config(
        provider=provider,
        servers={
            name: _server(cls, _mapping(data.get(name), name))
            for name, cls in PROVIDERS.items()
        },
        libraries=_text_list(data, "libraries"),
        whitelist=_text_list(data, "whitelist"),
        older_than=older_than,
        timeout=_int(data, "timeout", "timeout", 30, minimum=1),
        **_notifications(_mapping(data.get("notifications"), "notifications")),
        messages=_messages(_mapping(data.get("messages"), "messages")),
    )


# ────────────────────────────── Writing ──────────────────────────────


def default_config(**changes):
    """A config with every server at its defaults and nothing filled in"""

    values = {
        "provider": "plex",
        "servers": {
            name: ServerConfig(url=cls.default_url) for name, cls in PROVIDERS.items()
        },
        **changes,
    }
    return Config(**values)


def example_config():
    """The config that config.example.yaml shows"""

    return default_config(
        servers={
            name: ServerConfig(
                url=cls.default_url,
                token=f"<your_{name}_{cls.token_key}_here>",
                user="<your_emby_user_name_here>" if cls.needs_user else "",
            )
            for name, cls in PROVIDERS.items()
        },
        libraries=("Movies", "TV Shows"),
        whitelist=("Breaking Bad", "Lost - Pilot"),
        older_than="1d",
    )


def _quote(value):
    """A YAML double-quoted string (JSON strings are valid YAML)"""

    return json.dumps(value, ensure_ascii=False)


def _yaml_list(key, values):
    if not values:
        return [f"{key}: []"]
    return [f"{key}:"] + [f"  - {_quote(value)}" for value in values]


def _server_lines(provider, server):
    lines = [f"{provider.name}:", f"  url: {_quote(server.url)}"]
    lines.append(f"  {provider.token_key}: {_quote(server.token)}")
    if provider.needs_user:
        lines.append(f"  user: {_quote(server.user)}")
    lines += [
        "  # Set to false only for a self-signed certificate you trust",
        f"  verify_ssl: {str(server.verify_ssl).lower()}",
    ]
    return lines


SERVER_COMMENTS = {
    "plex": [
        "# Plex: the server address and your Plex token. Find the token at",
        f"# {PROVIDERS['plex'].token_help}",
    ],
    "emby": [
        "# Emby: the server address, an API key (Emby dashboard > Advanced > API Keys),",
        "# and the user whose watched status counts (a name or a user id)",
    ],
}


def render_config(config):
    """The text of config.yaml for a config, with comments explaining each setting"""

    lines = [
        "# Plexorcist configuration: https://github.com/stefanbc/plexorcist#configuration",
        "# Edit it here, or run: plexorcist.py --config",
        "# It holds secrets: keep it readable only by you (chmod 600 config.yaml).",
        "",
        f"# The media server to clean: {' or '.join(PROVIDERS)}",
        f"provider: {config.provider}",
    ]
    for name, provider in PROVIDERS.items():
        lines += ["", *SERVER_COMMENTS.get(name, [f"# {provider.label}"])]
        lines += _server_lines(provider, config.servers[name])
    lines += [
        "",
        "# The libraries to clean, by name or id",
        *_yaml_list("libraries", config.libraries),
        "",
        "# Titles that are never deleted: a movie, a whole series, or one episode",
        '# written "Series - Episode". Matching ignores case.',
        *_yaml_list("whitelist", config.whitelist),
        "",
        "# Only delete videos last watched longer ago than this, in w(eeks), d(ays),",
        '# h(ours) and m(inutes), for example "1w 2d 4h 30m". "0" deletes them right away.',
        f"older_than: {_quote(config.older_than)}",
        "",
        "# Seconds to wait for each request",
        f"timeout: {config.timeout}",
        "",
        "# Optional: leave empty to turn off",
        "notifications:",
        f"  pushbullet_key: {_quote(config.pushbullet_key)}",
        "  # An IFTTT webhook URL; the message is sent as value1",
        f"  ifttt_webhook: {_quote(config.ifttt_webhook)}",
        "",
        "# Translate or reword any message; the ones left out stay in English. For example:",
        f'#   removed: {_quote(DEFAULT_MESSAGES["removed"])}',
    ]
    if config.messages:
        lines.append("messages:")
        lines += [f"  {key}: {_quote(text)}" for key, text in config.messages.items()]
    else:
        lines.append("messages: {}")
    return "\n".join(lines) + "\n"


def write_private_file(path, text):
    """Write a file atomically, readable only by its owner (it holds secrets)"""

    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as tmp_file:
            tmp_file.write(text)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except BaseException:
        os.unlink(tmp_path)
        raise


def write_config(path, config):
    """Write a config to path, readable only by its owner"""

    write_private_file(path, render_config(config))
