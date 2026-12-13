#!/usr/bin/env python3
"""Main Plexorcist execution file!"""

__version__ = "1.4.0"

import argparse
import configparser
import csv
import getpass
import logging
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
import xml.parsers.expat
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler

import xmltodict

from plexorcist_utils import utils

LOGGER = logging.getLogger("plexorcist")
REDACTOR = utils.SecretRedactor()

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(SCRIPT_DIR, "plexorcist.ini")
EXAMPLE_CONFIG_PATH = os.path.join(SCRIPT_DIR, "plexorcist.example.ini")

EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_CONFIG = 2

PUSHBULLET_URL = "https://api.pushbullet.com/v2/pushes"
PAGE_SIZE = 500
SECRET_OPTIONS = ("token", "pushbullet_key", "ifttt_webhook")
PLACEHOLDER = re.compile(r"^<.*>$")
TIME_UNITS = {"w": "weeks", "d": "days", "h": "hours", "m": "minutes"}
# Every [plex] option, in the order the --config wizard asks for them
CONFIG_OPTIONS = (
    "hostname",
    "port",
    "use_https",
    "verify_ssl",
    "timeout",
    "token",
    "libraries",
    "ifttt_webhook",
    "pushbullet_key",
    "whitelist",
    "older_than",
)

DEFAULT_I18N = {
    "whitelisted": "{} is whitelisted!",
    "removed": "{} watched videos were removed and {} GB reclaimed:",
    "notification": "Notification sent!",
    "ifttt_error": "IFTTT Webhook URL not set!",
    "no_videos": "No videos to delete!",
    "dry_run": "[dry run] Would remove: {}",
    "dry_run_summary": "[dry run] {} watched videos would be removed and {} GB reclaimed",
    "delete_failed": "Failed to remove: {}",
}


class ConfigError(Exception):
    """Raised when the configuration file is missing or invalid"""


def is_set(value):
    """True if a config value is filled in (not empty and not a <placeholder>)"""

    return bool(value and value.strip()) and not PLACEHOLDER.match(value.strip())


def parse_list(value, option="list"):
    """Parse a comma-separated list; entries containing commas can be double-quoted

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


def load_config(config_path):
    """Read and validate the config file into a dictionary"""

    if not os.path.isfile(config_path):
        raise ConfigError(
            f"Config file not found: {config_path}\n"
            "Copy plexorcist.example.ini to plexorcist.ini and fill it in, "
            "or run 'plexorcist.py --config'."
        )

    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(config_path, encoding="utf-8")
    except configparser.Error as err:
        raise ConfigError(
            f"Cannot parse {config_path}: {describe_parse_error(err)}"
        ) from None

    if not parser.has_section("plex"):
        raise ConfigError(f"{config_path} has no [plex] section")

    def get(option, fallback=""):
        return parser.get("plex", option, fallback=fallback).strip()

    def get_bool(option, fallback):
        try:
            return parser.getboolean("plex", option, fallback=fallback)
        except ValueError as err:
            raise ConfigError(f"{option} must be true or false") from err

    try:
        timeout = int(get("timeout", "30"))
        port = int(get("port", "32400"))
    except ValueError as err:
        raise ConfigError("port and timeout must be whole numbers") from err
    if timeout < 1:
        raise ConfigError("timeout must be at least 1 second")
    if not 0 < port < 65536:
        raise ConfigError("port must be between 1 and 65535")

    scheme = "https" if get_bool("use_https", False) else "http"
    i18n = dict(DEFAULT_I18N)
    if parser.has_section("i18n"):
        i18n.update(parser.items("i18n"))

    return {
        "plex_base": f"{scheme}://{get('hostname', 'localhost')}:{port}",
        "plex_token": get("token"),
        "plex_libraries": parse_list(get("libraries"), "libraries"),
        "ifttt_webhook": get("ifttt_webhook"),
        "pushbullet_key": get("pushbullet_key"),
        "whitelist": parse_list(get("whitelist"), "whitelist"),
        "older_than": parse_older_than(get("older_than", "0")),
        "verify_ssl": get_bool("verify_ssl", True),
        "timeout": timeout,
        "i18n": i18n,
    }


def setup_logging(log_dir, verbose=False):
    """Log to a rotating file, and to stderr (warnings only unless verbose)"""

    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    for handler in list(LOGGER.handlers):
        LOGGER.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setLevel(logging.INFO if verbose else logging.WARNING)
    console_handler.setFormatter(logging.Formatter("%(message)s"))
    handlers = [console_handler]

    log_path = os.path.join(log_dir, "plexorcist.log")
    file_error = None
    try:
        file_handler = RotatingFileHandler(
            log_path, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8"
        )
    except OSError as err:
        file_handler, file_error = None, err
    else:
        file_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
            )
        )
        handlers.append(file_handler)

    for handler in handlers:
        handler.addFilter(REDACTOR)
        LOGGER.addHandler(handler)

    if file_error:
        LOGGER.warning("Cannot write the log file %s: %s", log_path, file_error)


def register_secrets(config):
    """Make sure tokens and keys never reach the logs"""

    REDACTOR.add(config.get("plex_token"), config.get("pushbullet_key"))

    webhook = config.get("ifttt_webhook")
    if is_set(webhook):
        parsed = urllib.parse.urlparse(webhook)
        REDACTOR.add(webhook, parsed.path, parsed.query)
        # IFTTT URLs look like .../trigger/<event>/with/key/<key>
        if "/key/" in parsed.path:
            REDACTOR.add(parsed.path.split("/key/", 1)[1].strip("/"))


def parse_container(response):
    """Parse a Plex XML response into its MediaContainer dict

    Returns:
        dict | None: The container ({} if it has no content), or None if the
        response is not valid XML
    """

    try:
        data = xmltodict.parse(response.content, force_list=True) or {}
    except (xml.parsers.expat.ExpatError, ValueError) as err:
        LOGGER.error("Plex sent a response that is not valid XML: %s", err)
        return None
    containers = data.get("MediaContainer") or [None]
    return containers[0] if isinstance(containers[0], dict) else {}


class Plexorcist:
    """Main class for Plexorcist"""

    def __init__(self, config_path=DEFAULT_CONFIG_PATH, dry_run=False):
        """Init method for Plexorcist

        Raises:
            ConfigError: If the config file is missing or invalid
        """

        self.config_path = os.path.abspath(config_path)
        self.reports_file_path = os.path.join(
            os.path.dirname(self.config_path), "plexorcist_report.csv"
        )
        self.dry_run = dry_run
        self.errors = 0

        self.config = load_config(self.config_path)
        register_secrets(self.config)

        self.util = utils.Utils(timeout=self.config["timeout"])
        warn_if_readable_by_others(self.config_path)

    @property
    def i18n(self):
        """Translations, falling back to English for any missing key"""

        return {**DEFAULT_I18N, **self.config.get("i18n", {})}

    def _plex_headers(self, **extra):
        return {"X-Plex-Token": self.config["plex_token"], **extra}

    def plex_request(self, path, **kwargs):
        """Request a Plex API path; verify_ssl applies to Plex requests only"""

        return self.util.make_request(
            url=self.config["plex_base"] + path,
            verify=self.config["verify_ssl"],
            **kwargs,
        )

    def banish(self):
        """The banishing method

        Returns:
            int: The process exit code
        """

        if not is_set(self.config["plex_token"]):
            LOGGER.error(
                "The Plex token is not set. Run 'plexorcist.py --config' to set it."
            )
            return EXIT_CONFIG

        for library_id in self.convert_to_library_ids(self.config["plex_libraries"]):
            videos = self.fetch_videos(library_id)

            if videos is None:
                self.errors += 1
                continue

            self.delete_videos(self.filter_videos(videos))

        return EXIT_ERRORS if self.errors else EXIT_OK

    def convert_to_library_ids(self, libraries):
        """Converts a list of library names or ids to a list of library ids

        Unknown library names are logged and skipped.
        """

        names = [library for library in libraries if not library.isdigit()]
        available_libraries = self.get_available_libraries() if names else []

        library_ids = []
        for library in libraries:
            if library.isdigit():
                library_ids.append(int(library))
                continue

            library_id = self.get_library_id_by_name(library, available_libraries)
            if library_id is None:
                LOGGER.error("Library %r was not found on the Plex server", library)
                self.errors += 1
            else:
                library_ids.append(library_id)

        return library_ids

    def get_available_libraries(self):
        """Returns a list of available Plex libraries"""

        response = self.plex_request("/library/sections", headers=self._plex_headers())

        container = parse_container(response) if response is not None else None
        if container is None:
            LOGGER.error("Could not read the list of libraries from Plex")
            return []

        return container.get("Directory", [])

    def get_library_id_by_name(self, library_name, available_libraries):
        """Returns the library ID for the given library name"""

        for section in available_libraries:
            if section.get("@title", "").lower() == library_name.lower():
                return int(section["@key"])
        return None

    def fetch_videos(self, library_id):
        """Fetch the watched videos of a library, one page at a time

        The server-side viewCount filter only reduces the download size; every
        video is still checked by filter_videos before anything is deleted.

        Returns:
            list | None: The videos, or None if a request failed
        """

        path = f"/library/sections/{library_id}/allLeaves?" + urllib.parse.urlencode(
            {"viewCount>>": 0}
        )
        videos, seen, start = [], set(), 0

        while True:
            response = self.plex_request(
                path,
                headers=self._plex_headers(
                    **{
                        "X-Plex-Container-Start": str(start),
                        "X-Plex-Container-Size": str(PAGE_SIZE),
                    }
                ),
            )
            if response is None:
                return None

            container = parse_container(response)
            if container is None:
                return None
            page = [
                video
                for video in container.get("Video", [])
                if video.get("@key") not in seen
            ]
            seen.update(video.get("@key") for video in page)
            videos.extend(page)
            start += len(page)

            total = int(container.get("@totalSize", 0) or 0)
            # Stop on a short page, when everything was fetched, or if the server
            # ignores paging and sends the same videos again
            if len(page) < PAGE_SIZE or (total and start >= total):
                return videos

    def filter_videos(self, videos):
        """Keep the videos that were watched (and, if set, longer ago than older_than)"""

        older_than = self.config["older_than"]

        def as_int(value):
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0

        def is_watched_video(video):
            if not isinstance(video, dict) or as_int(video.get("@viewCount")) < 1:
                return False
            if older_than == 0:
                return True
            last_viewed = as_int(video.get("@lastViewedAt"))
            return 0 < last_viewed <= older_than

        return [video for video in videos if is_watched_video(video)]

    def get_title(self, video):
        """Get the video title ('Series - Episode' for episodes)"""

        series = video.get("@grandparentTitle", "")
        if series:
            return f"{series} - {video.get('@title', '')}"

        return video.get("@title", "")

    def is_whitelisted(self, video):
        """Check if the video, or its series, is whitelisted (case-insensitive)"""

        whitelist = {item.lower() for item in self.config["whitelist"]}
        title = self.get_title(video)
        candidates = {title, video.get("@title", ""), video.get("@grandparentTitle", "")}
        check = any(
            candidate and candidate.lower() in whitelist for candidate in candidates
        )

        if check:
            LOGGER.info(self.i18n["whitelisted"].format(title))
        return check

    def get_size(self, video):
        """Get the size in MB of every file belonging to the video"""

        total_bytes = 0
        for media in video.get("Media", []):
            for part in media.get("Part", []):
                try:
                    total_bytes += int(part.get("@size", 0))
                except (TypeError, ValueError):
                    pass

        return round(total_bytes / (1024 * 1024), 2)

    def delete_video(self, video):
        """Delete the video

        Returns:
            bool: True if Plex confirmed the deletion
        """

        response = self.plex_request(
            video["@key"], headers=self._plex_headers(), method="delete"
        )
        return response is not None

    def delete_videos(self, watched_videos):
        """Delete watched videos, then report and send a notification"""

        deleted = []
        for video in watched_videos:
            if self.is_whitelisted(video):
                continue

            title = self.get_title(video)
            size = self.get_size(video)

            if self.dry_run:
                LOGGER.info(self.i18n["dry_run"].format(title))
                deleted.append((size, title))
            elif self.delete_video(video):
                deleted.append((size, title))
            else:
                LOGGER.error(self.i18n["delete_failed"].format(title))
                self.errors += 1

        reclaimed_gb = round(sum(size for size, _ in deleted) / 1024, 2)
        deleted_titles = [title for _, title in deleted]

        if self.dry_run:
            LOGGER.info(
                self.i18n["dry_run_summary"].format(len(deleted_titles), reclaimed_gb)
            )
            return

        if deleted_titles:
            LOGGER.info(
                self.i18n["removed"].format(len(deleted_titles), reclaimed_gb)
            )
            LOGGER.info("\n".join(deleted_titles))
        else:
            LOGGER.info(self.i18n["no_videos"])

        try:
            self.util.write_to_csv(
                num_deleted=len(deleted_titles),
                gb_reclaimed=reclaimed_gb,
                csv_path=self.reports_file_path,
            )
        except OSError as err:
            LOGGER.error("Cannot write the report %s: %s", self.reports_file_path, err)
            self.errors += 1

        if deleted_titles:
            self.send_notification(
                deleted_titles=deleted_titles, reclaimed_gb=reclaimed_gb
            )

    def send_notification(self, deleted_titles, reclaimed_gb):
        """Handles the IFTTT / Pushbullet requests"""

        payload = (
            f"{self.i18n['removed'].format(len(deleted_titles), reclaimed_gb)}\n"
            + "\n".join(deleted_titles)
        )

        # Send notification if IFTTT URL is set correctly
        webhook = self.config["ifttt_webhook"]
        webhook_url = urllib.parse.urlparse(webhook)
        if is_set(webhook) and webhook_url.scheme and webhook_url.netloc:
            if self.util.make_request(
                url=webhook, json={"value1": payload}, method="post"
            ):
                LOGGER.info(self.i18n["notification"])
            else:
                self.errors += 1
        else:
            LOGGER.info(self.i18n["ifttt_error"])

        # Send notification via Pushbullet
        if is_set(self.config["pushbullet_key"]):
            if self.util.make_request(
                url=PUSHBULLET_URL,
                headers={"Access-Token": self.config["pushbullet_key"]},
                json={"type": "note", "title": "Plexorcist", "body": payload},
                method="post",
            ):
                LOGGER.info(self.i18n["notification"])
            else:
                self.errors += 1


def _validate_option(option, value):
    """Check a value entered in --config; returns an error message or None"""

    if option == "older_than":
        try:
            parse_older_than(value)
        except ConfigError as err:
            return str(err)
    elif option in ("port", "timeout") and not (value.isdigit() and int(value) > 0):
        return f"{option} must be a whole number above 0"
    elif option == "port" and int(value) > 65535:
        return "port must be between 1 and 65535"
    elif option in ("libraries", "whitelist"):
        try:
            parse_list(value, option)
        except ConfigError as err:
            return str(err)
    elif (
        option in ("use_https", "verify_ssl")
        and value.lower() not in configparser.ConfigParser.BOOLEAN_STATES
    ):
        return f"{option} must be true or false"
    return None


SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
OPTION_RE = re.compile(r"^\s*([^=:#;\s][^=:]*?)\s*[=:]")


def merge_config_lines(lines, new_values):
    """Set [plex] options in the config lines, keeping comments, order and other sections"""

    pending = dict(new_values)
    output, section, plex_end = [], None, None

    for line in lines:
        section_match = SECTION_RE.match(line)
        if section_match:
            if section == "plex":
                plex_end = len(output)
            section = section_match.group(1).strip().lower()
        elif section == "plex":
            option_match = OPTION_RE.match(line)
            option = option_match.group(1).lower() if option_match else None
            if option in pending:
                line = f"{option} = {pending.pop(option)}"
        output.append(line)

    if section == "plex":
        plex_end = len(output)
    if plex_end is None:
        output += ["", "[plex]"]
        plex_end = len(output)

    # Options the file did not have yet go at the end of the [plex] section
    while plex_end > 0 and not output[plex_end - 1].strip():
        plex_end -= 1
    output[plex_end:plex_end] = [f"{key} = {value}" for key, value in pending.items()]
    return output


def write_private_file(path, text):
    """Write a file atomically, readable only by its owner (it holds secrets)"""

    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(text)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except BaseException:
        os.unlink(tmp_path)
        raise


def _write_config_values(config_path, new_values):
    """Update [plex] options of the config file in place"""

    with open(config_path, encoding="utf-8") as config_file:
        lines = config_file.read().splitlines()

    write_private_file(config_path, "\n".join(merge_config_lines(lines, new_values)) + "\n")


def warn_if_readable_by_others(path):
    """Warn when the config file (which holds secrets) is readable by other users"""

    try:
        mode = os.stat(path).st_mode
    except OSError:
        return
    if mode & 0o077:
        LOGGER.warning(
            "%s can be read by other users and contains secrets: run 'chmod 600 %s'",
            path,
            path,
        )


def _read_config_for_wizard(config_path):
    """Create the config if needed and return the [plex] options to ask for

    Raises:
        ConfigError: If the existing file cannot be parsed
    """

    if not os.path.isfile(config_path):
        if os.path.isfile(EXAMPLE_CONFIG_PATH):
            shutil.copyfile(EXAMPLE_CONFIG_PATH, config_path)
        else:
            # Installed without the example (e.g. with pip): start from a bare section
            write_private_file(config_path, "[plex]\n")
    os.chmod(config_path, 0o600)

    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(config_path, encoding="utf-8")
    except configparser.Error as err:
        raise ConfigError(
            f"Cannot parse {config_path}: {describe_parse_error(err)}"
        ) from None

    options = parser.options("plex") if parser.has_section("plex") else []
    return options + [option for option in CONFIG_OPTIONS if option not in options]


def update_config_file(config_path=DEFAULT_CONFIG_PATH):
    """Update the config file via user prompt

    Returns:
        int: The process exit code
    """

    print(
        "\n\nBehold, if thou appendeth the flag 'config' unto thy command,\n"
        + "thou shalt be granted the power to update thy "
        + "configuration file with new values!\n"
    )

    try:
        options = _read_config_for_wizard(config_path)
    except (ConfigError, OSError) as err:
        LOGGER.error(err)
        return EXIT_CONFIG

    new_values = {}
    try:
        for option in options:
            while True:
                prompt = f"\nEnter the new {option} (or press enter to skip): "
                # Secrets are not echoed to the terminal
                read = getpass.getpass if option in SECRET_OPTIONS else input
                value = read(prompt).strip()
                error = _validate_option(option, value) if value else None
                if not error:
                    break
                print(error)
            if value:
                new_values[option] = value
    except (KeyboardInterrupt, EOFError):
        print("\n\nThou hast interrupted the configuration of Plexorcist!")
        return EXIT_CONFIG

    if new_values:
        _write_config_values(config_path, new_values)
        LOGGER.info("Config file has been updated with new values!")
    else:
        LOGGER.info("No changes made to the config file.")

    print(
        "\n\nI thanketh thee for thine input, forsooth, "
        + "and may thy configuration file\n"
        + "be blessed with new values that shall "
        + "bring forth great fruit in thine endeavours!\n\n"
    )
    return EXIT_OK


def parse_args(argv=None):
    """Define and parse command-line args"""

    parser = argparse.ArgumentParser(
        description="Delete watched videos from your Plex libraries."
    )
    parser.add_argument("--config", action="store_true", help="update config file")
    parser.add_argument(
        "--config-file",
        default=os.environ.get("PLEXORCIST_CONFIG", DEFAULT_CONFIG_PATH),
        help="path to the config file (default: $PLEXORCIST_CONFIG or "
        "plexorcist.ini next to this script)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list what would be deleted without deleting anything",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="also print the log to stderr"
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="prints the current installed version",
    )
    return parser.parse_args(argv)


def main(argv=None):
    """Command-line entry point

    Exit codes: 0 success, 1 some requests or deletions failed, 2 config error.
    """

    args = parse_args(argv)

    if args.version:
        print(f"Verily, the current installed version is: {__version__}")
        return EXIT_OK

    config_path = os.path.abspath(args.config_file)
    setup_logging(os.path.dirname(config_path), verbose=args.verbose or args.dry_run)

    if args.config:
        return update_config_file(config_path)

    try:
        plexorcist = Plexorcist(config_path, dry_run=args.dry_run)
    except ConfigError as err:
        LOGGER.error(err)
        return EXIT_CONFIG

    # First run in a terminal: offer to fill in the config instead of failing
    if not is_set(plexorcist.config["plex_token"]) and sys.stdin.isatty():
        return update_config_file(config_path)

    return plexorcist.banish()


if __name__ == "__main__":
    sys.exit(main())
