"""Tests for loading, validating and writing config.yaml"""

import os
import stat
import unittest
from datetime import datetime
from unittest.mock import patch

from exorcist import ConfigError, ConfigNotFoundError
from exorcist import config as cfg
from exorcist.legacy import parse_list, read_legacy_ini
from exorcist.providers import PROVIDERS
from tests.helpers import CONFIG, POSIX_ONLY, TempDirTestCase, make_config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestParseConfig(unittest.TestCase):
    """Valid configs and their values"""

    def test_values(self):
        """Values are parsed, and only customized messages are kept"""

        config = make_config()
        self.assertEqual(config.provider, "plex")
        self.assertEqual(config.server.url, "http://plex.local:32400")
        self.assertEqual(config.server.token, "abc123")
        self.assertTrue(config.server.verify_ssl)
        self.assertEqual(config.libraries, ("Movies", "2"))
        self.assertEqual(config.whitelist, ("Keep Me", "Title, With Comma"))
        self.assertEqual(config.timeout, 30)
        self.assertEqual(config.message("removed", 2, 1.5), "2 removed, 1.5 GB")
        self.assertEqual(config.message("no_videos"), "No videos to delete!")
        self.assertEqual(config.servers["emby"].url, "http://localhost:8096")

    def test_scalars_stay_text(self):
        """Titles such as Yes, No, 1917 or 007 are kept exactly (no YAML type guessing)"""

        config = make_config(CONFIG.replace("- Keep Me", "- Yes\n  - No\n  - 1917\n  - 007\n  - ~"))
        self.assertEqual(config.whitelist[:5], ("Yes", "No", "1917", "007", "~"))

    def test_trailing_slash_and_https(self):
        """URLs lose their trailing slash; https and verify_ssl are kept"""

        config = make_config(CONFIG.replace(
            "url: http://plex.local:32400", "url: https://plex.local:32400/\n  verify_ssl: no"
        ))
        self.assertEqual(config.server.url, "https://plex.local:32400")
        self.assertFalse(config.server.verify_ssl)

    def test_placeholders_are_unset(self):
        """Placeholder notifications are turned off; a placeholder token is missing"""

        config = make_config(cfg.render_config(cfg.example_config()))
        self.assertEqual(config.pushbullet_key, "")
        self.assertIn("plex.token", config.missing_settings())

    def test_missing_settings_per_provider(self):
        """Emby also needs a user"""

        config = make_config("provider: emby\nlibraries: [Movies]\nemby:\n  api_key: K\n")
        self.assertEqual(config.missing_settings(), ["emby.user"])
        self.assertEqual(make_config().missing_settings(), [])

    def test_secrets(self):
        """Tokens, keys and the parts of the IFTTT URL are all secrets"""

        secrets = make_config().secrets()
        for secret in ("abc123", "PBKEY", "IFTTTKEY", "/trigger/plex/with/key/IFTTTKEY"):
            self.assertIn(secret, secrets)


class TestInvalidConfig(unittest.TestCase):
    """Anything wrong raises ConfigError instead of being guessed at"""

    def assert_invalid(self, text, *expected):
        """text must raise a ConfigError mentioning every expected string"""

        with self.assertRaises(ConfigError) as ctx:
            cfg.parse_config(text)
        for part in expected:
            self.assertIn(part, str(ctx.exception))
        return ctx.exception

    def test_unknown_keys(self):
        """A misspelled key can't silently drop a setting"""

        self.assert_invalid(CONFIG.replace("whitelist:", "whitelst:"), "whitelst")
        self.assert_invalid(CONFIG.replace("token:", "tokn:"), "plex.tokn")
        self.assert_invalid(CONFIG + "plex_extra: 1\n", "plex_extra")

    def test_duplicate_keys(self):
        """A second whitelist would silently replace the first"""

        self.assert_invalid(CONFIG + "whitelist:\n  - Other\n", "set more than once")

    def test_list_written_as_text(self):
        """'whitelist: A, B' is not read as one title"""

        self.assert_invalid(
            CONFIG.replace("whitelist:\n  - Keep Me\n  - Title, With Comma", "whitelist: A, B"),
            "must be a list",
        )

    def test_nested_list_entries(self):
        """Entries must be plain names"""

        self.assert_invalid(CONFIG.replace("- Keep Me", "- [a, b]"), "list of names")

    def test_provider(self):
        """The provider must be known and set"""

        self.assert_invalid(CONFIG.replace("provider: plex", "provider: kodi"), "plex, emby")
        self.assert_invalid(CONFIG.replace("provider: plex", ""), "found nothing")

    def test_urls(self):
        """Server and webhook URLs are checked; passwords are never echoed"""

        for url in ("plex.local:32400", "ftp://x", "http://", "http://x:99999", "http://x?a=1"):
            with self.subTest(url=url):
                self.assert_invalid(CONFIG.replace("http://plex.local:32400", url), "plex.url")
        error = self.assert_invalid(
            CONFIG.replace("http://plex.local", "http://me:SECRETPW@plex.local"), "user name"
        )
        self.assertNotIn("SECRETPW", str(error))
        # Invalid in another way too: still never echoed
        for url in ("http://me:SECRETPW@plex.local:bad", "http://me:SECRETPW@x?q=1"):
            error = self.assert_invalid(CONFIG.replace("http://plex.local:32400", url), "plex.url")
            self.assertNotIn("SECRETPW", str(error))
        # Unparseable URLs are config errors, not tracebacks
        self.assert_invalid(CONFIG.replace("http://plex.local:32400", "http://[broken"), "plex.url")
        webhook = "https://maker.ifttt.com/trigger/plex/with/key/IFTTTKEY"
        for broken in ("https://[broken", "https://"):
            with self.subTest(webhook=broken):
                self.assert_invalid(CONFIG.replace(webhook, broken), "https://")
        error = self.assert_invalid(
            CONFIG.replace("https://maker", "http://maker"), "https://"
        )
        self.assertNotIn("IFTTTKEY", str(error))

    def test_numbers_and_booleans(self):
        """timeout must be a positive whole number, verify_ssl a boolean"""

        for value in ("0", "-5", "1.5", "soon"):
            with self.subTest(value=value):
                self.assert_invalid(CONFIG + f"timeout: {value}\n", "timeout")
        self.assert_invalid(
            CONFIG.replace("token: abc123", "token: abc123\n  verify_ssl: maybe"), "true or false"
        )

    def test_older_than(self):
        """A typo in older_than never means 'now'"""

        self.assert_invalid(CONFIG.replace("older_than: 0", "older_than: 1w2d"), "older_than")
        self.assert_invalid(CONFIG.replace("older_than: 0", 'older_than: ""'), "older_than")

    def test_messages(self):
        """Unknown messages and placeholders that would crash a run are rejected"""

        self.assert_invalid(CONFIG.replace("removed:", "remvoed:"), "remvoed")
        self.assert_invalid(CONFIG.replace('"{} removed, {} GB"', '"{} {} {}"'), "at most 2")
        self.assert_invalid(CONFIG.replace('"{} removed, {} GB"', '"{name}"'), "removed")
        # Valid with text, but the count is a number at run time: caught at load time
        self.assert_invalid(CONFIG.replace('"{} removed, {} GB"', '"{0[0]} removed"'), "removed")
        self.assert_invalid(CONFIG.replace('"{} removed, {} GB"', '"{0.upper} gone"'), "removed")

    def test_syntax_errors_do_not_leak_secrets(self):
        """YAML errors give a line number, never the line itself"""

        error = self.assert_invalid('provider: plex\nplex:\n  token: "SECRET\n', "line")
        self.assertNotIn("SECRET", str(error))
        self.assertIsNone(error.__cause__)

    def test_values_of_the_wrong_kind(self):
        """Lists where text belongs, and keys that aren't text, are rejected"""

        self.assert_invalid(CONFIG + "timeout: [30]\n", "timeout must be a single value")
        self.assert_invalid(
            CONFIG.replace('removed: "{} removed, {} GB"', "removed: [a]"), "single line"
        )
        self.assert_invalid("? [a, b]\n: c\n", "plain text")

    def test_explicit_tags_are_rejected(self):
        """Only text, lists and mappings: !!int, !!float and other tags are errors

        This also keeps PyYAML's int constructor, which parses long sexagesimal
        numbers in quadratic time (CVE-2026-142207), unreachable.
        """

        for tag in ("!!int", "!!float", "!!bool", "!!timestamp", "!!binary", "!custom"):
            with self.subTest(tag=tag):
                self.assert_invalid(CONFIG + f"timeout: {tag} 30\n", "not allowed")
        self.assert_invalid(CONFIG + "timeout: !!int " + "1:" * 20000 + "1\n", "not allowed")

    def test_sexagesimal_looking_values_stay_text(self):
        """A plain 1:2:3 value is text, never a base-60 number"""

        long_value = "1:" * 20000 + "1"
        config = make_config(CONFIG.replace("- Keep Me", f"- {long_value}\n  - 1:30"))
        self.assertEqual(config.whitelist[:2], (long_value, "1:30"))

    def test_wrong_shapes(self):
        """Empty files, top-level lists and scalar sections are rejected"""

        self.assert_invalid("", "empty")
        self.assert_invalid("- a\n", "key: value")
        self.assert_invalid(CONFIG.replace("plex:\n  url", "plex: x\nignored:\n  url"), "plex")


class TestOlderThan(unittest.TestCase):
    """older_than parsing must never silently widen what is deleted"""

    now = datetime(2026, 1, 10, 12, 0, 0)

    def test_valid_values(self):
        """All units are applied"""

        expected = datetime(2026, 1, 2, 7, 30, 0).timestamp()
        self.assertEqual(cfg.parse_older_than("1w 1d 4h 30m", now=self.now), expected)

    def test_disabled(self):
        """0 disables the filter"""

        self.assertEqual(cfg.parse_older_than("0"), 0)

    def test_invalid_values(self):
        """Typos raise instead of meaning 'now'"""

        for value in ["", "30", "1.5d", "1y", "d", "1d 1d", "-1d"]:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                cfg.parse_older_than(value)


class TestWriting(TempDirTestCase):
    """Rendering and writing the file"""

    def test_round_trip(self):
        """A rendered config reads back identically, odd characters included"""

        config = make_config(
            whitelist=('Quote " and \\ backslash', "Ünïcödé: #hash", "- dash", "Yes"),
            messages={"removed": "Gone: {} ({} GB)"},
            ifttt_webhook="https://maker.ifttt.com/x",
        )
        self.assertEqual(cfg.parse_config(cfg.render_config(config)), config)

    def test_example_file_is_current(self):
        """config.example.yaml is what render_config(example_config()) writes"""

        with open(os.path.join(ROOT, "config.example.yaml"), encoding="utf-8") as file:
            self.assertEqual(
                file.read(),
                cfg.render_config(cfg.example_config()),
                "Regenerate it: python -c \"from exorcist.config import *; "
                "print(render_config(example_config()), end='')\" > config.example.yaml",
            )

    def test_every_provider_has_a_section(self):
        """Adding a provider puts it in the rendered file"""

        text = cfg.render_config(cfg.default_config())
        for name in PROVIDERS:
            self.assertIn(f"\n{name}:\n", text)

    def test_unreadable_file(self):
        """A file that can't be read is a ConfigError, not a traceback"""

        with self.assertRaises(ConfigError):
            cfg.read_config(os.path.join(self.tmp, "missing.yaml"))

    def test_failed_write_leaves_nothing_behind(self):
        """If the final rename fails, the old file stays and no temp file is left"""

        path = self.write("config.yaml", CONFIG)
        with patch("os.replace", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            cfg.write_config(path, make_config())
        self.assertEqual(self.read("config.yaml"), CONFIG)
        self.assertEqual(os.listdir(self.tmp), ["config.yaml"])

    @POSIX_ONLY
    def test_written_privately(self):
        """Config files are written 0600"""

        path = os.path.join(self.tmp, "config.yaml")
        cfg.write_config(path, make_config())
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


class TestFindConfig(TempDirTestCase):
    """Finding the YAML file, and migrating a 1.x INI file"""

    INI = """[plex]
hostname = plex.local
port = 32400
use_https = yes
token = abc123
libraries = Movies, "Kids, Family"
whitelist = Keep Me
older_than = 2d
pushbullet_key = <your_pushbullet_api_key_here>

[i18n]
removed = {} gone, {} GB
ifttt_error = IFTTT Webhook URL not set!
whitelisted = {} is whitelisted!
"""

    def test_yaml_is_used(self):
        """An existing YAML file is returned as is"""

        path = self.write("config.yaml", CONFIG)
        self.assertEqual(cfg.find_config(path), path)

    def test_missing(self):
        """Neither file: a ConfigNotFoundError that says how to create one"""

        with self.assertRaises(ConfigNotFoundError) as ctx:
            cfg.find_config(os.path.join(self.tmp, "config.yaml"))
        self.assertIn("--config", str(ctx.exception))

    def test_migrates_ini(self):
        """A 1.x INI file is converted, kept, and gives the same settings"""

        ini_path = self.write("plexorcist.ini", self.INI)
        yaml_path = os.path.join(self.tmp, "config.yaml")
        with self.assertLogs("plexorcist", level="WARNING"):
            self.assertEqual(cfg.find_config(yaml_path), yaml_path)

        config = cfg.read_config(yaml_path)
        self.assertTrue(os.path.isfile(ini_path))
        self.assertEqual(config.provider, "plex")
        self.assertEqual(config.server.url, "https://plex.local:32400")
        self.assertEqual(config.server.token, "abc123")
        self.assertEqual(config.libraries, ("Movies", "Kids, Family"))
        self.assertEqual(config.whitelist, ("Keep Me",))
        self.assertEqual(config.older_than, "2d")
        self.assertEqual(config.pushbullet_key, "")
        self.assertEqual(config.messages, {"removed": "{} gone, {} GB"})

    def test_ini_path_is_redirected(self):
        """--config-file x.ini migrates to x.yaml beside it, then uses that"""

        ini_path = self.write("plexorcist.ini", self.INI)
        with self.assertLogs("plexorcist", level="WARNING"):
            yaml_path = cfg.find_config(ini_path)
        self.assertEqual(os.path.basename(yaml_path), "plexorcist.yaml")
        with self.assertLogs("plexorcist", level="WARNING") as logs:
            cfg.find_config(ini_path)
        self.assertIn("no longer read", logs.output[0])

    def test_other_configs_never_use_plexorcist_ini(self):
        """A missing kids.ini or kids.yaml is not replaced by plexorcist.ini's settings"""

        self.write("plexorcist.ini", self.INI)
        for name in ("kids.ini", "kids.yaml"):
            with self.subTest(name=name), self.assertRaises(ConfigNotFoundError):
                cfg.find_config(os.path.join(self.tmp, name))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "kids.yaml")))

    def test_migration_write_failure_is_a_config_error(self):
        """If config.yaml can't be written, migration fails with exit code 2, not a traceback"""

        self.write("plexorcist.ini", self.INI)
        with patch("exorcist.config.write_config", side_effect=PermissionError(13, "denied")), \
                self.assertRaises(ConfigError) as ctx:
            cfg.find_config(os.path.join(self.tmp, "config.yaml"))
        self.assertIn("denied", str(ctx.exception))

    def test_invalid_ini_is_not_migrated(self):
        """A 1.x file with an invalid value fails closed and writes nothing"""

        self.write("plexorcist.ini", self.INI.replace("older_than = 2d", "older_than = 1w2d"))
        with self.assertRaises(ConfigError):
            cfg.find_config(os.path.join(self.tmp, "config.yaml"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "config.yaml")))

    def test_unparseable_ini_does_not_leak_secrets(self):
        """INI syntax errors report line numbers, not the line contents"""

        self.write("plexorcist.ini", "[plex]\nhostname = x\nSECRETTOKEN-without-equals\n")
        with self.assertRaises(ConfigError) as ctx:
            cfg.find_config(os.path.join(self.tmp, "config.yaml"))
        self.assertNotIn("SECRETTOKEN", str(ctx.exception))
        self.assertIn("line 3", str(ctx.exception))


class TestLegacyIni(TempDirTestCase):
    """Reading 1.x INI files fails closed too"""

    def assert_invalid(self, text, expected):
        """An INI file with text must raise a ConfigError mentioning expected"""

        path = self.write("plexorcist.ini", text)
        with self.assertRaises(ConfigError) as ctx:
            read_legacy_ini(path)
        self.assertIn(expected, str(ctx.exception))

    def test_invalid_files(self):
        """Missing sections, bad numbers, bad booleans and duplicates are errors"""

        self.assert_invalid("[other]\na = b\n", "no [plex] section")
        self.assert_invalid("[plex]\nport = http\n", "port")
        self.assert_invalid("[plex]\nuse_https = maybe\n", "true or false")
        self.assert_invalid("[plex]\ntoken = a\ntoken = b\n", "DuplicateOptionError on line 3")
        with self.assertRaises(ConfigError):
            read_legacy_ini(os.path.join(self.tmp, "missing.ini"))

    def test_lists(self):
        """1.x comma lists: quotes, line breaks, and malformed values"""

        self.assertEqual(parse_list(""), [])
        self.assertEqual(parse_list('a,\n"b, c"\nd'), ["a", "b, c", "d"])
        for value in ['"Keep Me, Other', 'a, "b" c']:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                parse_list(value, "whitelist")


if __name__ == "__main__":
    unittest.main()
