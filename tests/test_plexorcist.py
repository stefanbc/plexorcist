"""Tests for the main Plexorcist execution file"""

import io
import logging
import os
import shutil
import stat
import tempfile
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

import plexorcist
from plexorcist import ConfigError, Plexorcist

CONFIG = """[plex]
hostname = plex.local
port = 32400
token = abc123
libraries = Movies, 2
ifttt_webhook = https://maker.ifttt.com/trigger/plex/with/key/IFTTTKEY
pushbullet_key = PBKEY
whitelist = Keep Me, "Title, With Comma"
older_than = 0

[i18n]
removed = {} removed, {} GB
"""

SECTIONS_XML = (
    b'<MediaContainer><Directory title="Movies" key="1"/>'
    b'<Directory title="TV Shows" key="2"/></MediaContainer>'
)


def response(content=b""):
    """A fake successful response"""

    mock = MagicMock()
    mock.content = content
    return mock


def video(key="/library/metadata/1", title="Movie", **attrs):
    """A video as xmltodict returns it"""

    data = {"@key": key, "@title": title, "@viewCount": "1", "@lastViewedAt": "100"}
    data.update({f"@{name}": value for name, value in attrs.items()})
    data.setdefault("Media", [{"Part": [{"@size": str(1024**3)}]}])
    return data


class PlexorcistTestCase(unittest.TestCase):
    """Base class: a Plexorcist instance with its own config in a temp dir"""

    config_text = CONFIG

    def setUp(self):
        # Keep log output out of the test run (Python's last-resort handler prints warnings)
        if not plexorcist.LOGGER.handlers:
            plexorcist.LOGGER.addHandler(logging.NullHandler())
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.config_path = os.path.join(self.tmp, "plexorcist.ini")
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write(self.config_text)

    def make(self, **kwargs):
        """Build a Plexorcist with a mocked HTTP layer"""

        instance = Plexorcist(self.config_path, **kwargs)
        instance.util.make_request = MagicMock(return_value=response())
        return instance


class TestConfig(PlexorcistTestCase):
    """Config loading and validation"""

    def test_load_config(self):
        """Values are parsed, i18n falls back to defaults for missing keys"""

        config = plexorcist.load_config(self.config_path)

        self.assertEqual(config["plex_base"], "http://plex.local:32400")
        self.assertEqual(config["plex_libraries"], ["Movies", "2"])
        self.assertEqual(config["whitelist"], ["Keep Me", "Title, With Comma"])
        self.assertEqual(config["i18n"]["removed"], "{} removed, {} GB")
        self.assertEqual(config["i18n"]["no_videos"], "No videos to delete!")
        self.assertTrue(config["verify_ssl"])
        self.assertEqual(config["timeout"], 30)

    def test_use_https(self):
        """use_https switches the Plex URL scheme"""

        text = CONFIG.replace("port = 32400", "port = 32400\nuse_https = yes")
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write(text)

        config = plexorcist.load_config(self.config_path)
        self.assertEqual(config["plex_base"], "https://plex.local:32400")

    def test_percent_sign_in_values(self):
        """Values containing % do not break parsing"""

        text = CONFIG.replace("PBKEY", "PB%KEY")
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write(text)

        self.assertEqual(plexorcist.load_config(self.config_path)["pushbullet_key"], "PB%KEY")

    def test_missing_config_file(self):
        """A missing file raises a helpful ConfigError"""

        with self.assertRaises(ConfigError) as ctx:
            plexorcist.load_config(os.path.join(self.tmp, "nope.ini"))
        self.assertIn("plexorcist.example.ini", str(ctx.exception))

    def test_empty_whitelist(self):
        """An empty whitelist is an empty list, not ['']"""

        self.assertEqual(plexorcist.parse_list(""), [])
        self.assertEqual(plexorcist.parse_list(" , a ,"), ["a"])

    def test_malformed_whitelist_is_rejected(self):
        """An unclosed quote must not merge titles and drop their protection"""

        for value in ['"Keep Me, Other', 'Keep Me, Ot"her', 'a, "b" c']:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                plexorcist.parse_list(value, "whitelist")

    def test_multiline_list(self):
        """INI continuation lines separate entries"""

        self.assertEqual(
            plexorcist.parse_list("Keep Me,\nOther\nThird"), ["Keep Me", "Other", "Third"]
        )

    def test_multiline_whitelist_in_file(self):
        """A whitelist spread over continuation lines loads"""

        text = CONFIG.replace(
            'whitelist = Keep Me, "Title, With Comma"', "whitelist = Keep Me\n    Other"
        )
        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write(text)
        self.assertEqual(
            plexorcist.load_config(self.config_path)["whitelist"], ["Keep Me", "Other"]
        )

    def test_parse_error_does_not_leak_secrets(self):
        """Syntax errors report line numbers, not the line contents"""

        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write("[plex]\nhostname = x\nSECRETTOKEN-without-equals\n")
        with self.assertRaises(ConfigError) as ctx:
            plexorcist.load_config(self.config_path)
        self.assertNotIn("SECRETTOKEN", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertIn("line 3", str(ctx.exception))

    def test_invalid_timeout_and_port(self):
        """Non-positive timeouts and out-of-range ports are config errors"""

        for old, new in [("port = 32400", "port = 32400\ntimeout = 0"),
                         ("port = 32400", "port = 32400\ntimeout = -5"),
                         ("port = 32400", "port = 70000")]:
            with open(self.config_path, "w", encoding="utf-8") as config_file:
                config_file.write(CONFIG.replace(old, new))
            with self.subTest(new=new), self.assertRaises(ConfigError):
                plexorcist.load_config(self.config_path)

    def test_is_set(self):
        """Placeholders and blanks count as not set"""

        self.assertFalse(plexorcist.is_set(""))
        self.assertFalse(plexorcist.is_set("<your_plex_token_here>"))
        self.assertTrue(plexorcist.is_set("o.abc-123"))


class TestOlderThan(unittest.TestCase):
    """older_than parsing must never silently widen what is deleted"""

    now = datetime(2026, 1, 10, 12, 0, 0)

    def test_valid_values(self):
        """All units are applied"""

        expected = datetime(2026, 1, 2, 7, 30, 0).timestamp()
        self.assertEqual(
            plexorcist.parse_older_than("1w 1d 4h 30m", now=self.now), expected
        )

    def test_disabled(self):
        """0 disables the filter"""

        self.assertEqual(plexorcist.parse_older_than("0"), 0)

    def test_invalid_values(self):
        """Typos raise instead of meaning 'now'"""

        for value in ["", "30", "1.5d", "1y", "d", "1d 1d", "-1d"]:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                plexorcist.parse_older_than(value)


class TestLibraries(PlexorcistTestCase):
    """Library lookups"""

    def test_convert_to_library_ids(self):
        """Names are resolved, ids are kept"""

        instance = self.make()
        instance.util.make_request.return_value = response(SECTIONS_XML)

        self.assertEqual(instance.convert_to_library_ids(["movies", "2"]), [1, 2])

    def test_numeric_ids_skip_lookup(self):
        """No request is made when every library is an id"""

        instance = self.make()
        self.assertEqual(instance.convert_to_library_ids(["3", "4"]), [3, 4])
        instance.util.make_request.assert_not_called()

    def test_unknown_library_is_skipped(self):
        """An unknown name is skipped and counted as an error, never None"""

        instance = self.make()
        instance.util.make_request.return_value = response(SECTIONS_XML)

        self.assertEqual(instance.convert_to_library_ids(["Moviez", "TV Shows"]), [2])
        self.assertEqual(instance.errors, 1)

    def test_get_available_libraries_bad_xml(self):
        """A malformed response is logged and treated as no libraries"""

        instance = self.make()
        instance.util.make_request.return_value = response(b"<MediaContainer><oops")
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(instance.get_available_libraries(), [])

    def test_get_available_libraries_empty_server(self):
        """A server with no libraries returns an empty list"""

        instance = self.make()
        instance.util.make_request.return_value = response(b"<MediaContainer/>")
        self.assertEqual(instance.get_available_libraries(), [])


class TestFetchVideos(PlexorcistTestCase):
    """Fetching library contents"""

    def test_empty_library(self):
        """A library with no videos returns an empty list instead of crashing"""

        instance = self.make()
        instance.util.make_request.return_value = response(
            b'<MediaContainer size="0"></MediaContainer>'
        )
        self.assertEqual(instance.fetch_videos(1), [])

    def test_malformed_or_empty_xml(self):
        """Bad XML is a failure (None), never an empty library"""

        instance = self.make()
        for body in (b"", b"not xml", b"<MediaContainer><Video"):
            instance.util.make_request.return_value = response(body)
            with self.subTest(body=body), self.assertLogs("plexorcist", level="ERROR"):
                self.assertIsNone(instance.fetch_videos(1))

    def test_plex_requests_use_verify_ssl(self):
        """verify_ssl=false applies to Plex requests"""

        instance = self.make()
        instance.config["verify_ssl"] = False
        instance.util.make_request.return_value = response(b"<MediaContainer/>")
        instance.fetch_videos(1)
        self.assertIs(instance.util.make_request.call_args.kwargs["verify"], False)

    def test_failed_request(self):
        """A failed request returns None"""

        instance = self.make()
        instance.util.make_request.return_value = None
        self.assertIsNone(instance.fetch_videos(1))

    def test_server_side_filter(self):
        """The request asks Plex for watched videos only"""

        instance = self.make()
        instance.util.make_request.return_value = response(b"<MediaContainer/>")
        instance.fetch_videos(7)

        url = instance.util.make_request.call_args.kwargs["url"]
        self.assertTrue(url.startswith("http://plex.local:32400/library/sections/7/allLeaves?"))
        self.assertIn("viewCount%3E%3E=0", url)

    def test_paging(self):
        """Pages are requested until totalSize is reached"""

        def page(start, count, total):
            items = "".join(
                f'<Video key="/k/{i}" title="t{i}" viewCount="1"/>'
                for i in range(start, start + count)
            )
            return response(
                f'<MediaContainer totalSize="{total}">{items}</MediaContainer>'.encode()
            )

        instance = self.make()
        with patch.object(plexorcist, "PAGE_SIZE", 2):
            instance.util.make_request.side_effect = [page(0, 2, 3), page(2, 1, 3)]
            videos = instance.fetch_videos(1)

        self.assertEqual([v["@key"] for v in videos], ["/k/0", "/k/1", "/k/2"])
        starts = [
            c.kwargs["headers"]["X-Plex-Container-Start"]
            for c in instance.util.make_request.call_args_list
        ]
        self.assertEqual(starts, ["0", "2"])

    def test_server_ignoring_paging_does_not_loop(self):
        """If Plex returns the same full page again, fetching stops"""

        content = (
            b'<MediaContainer><Video key="/k/1" viewCount="1"/>'
            b'<Video key="/k/2" viewCount="1"/></MediaContainer>'
        )
        instance = self.make()
        instance.util.make_request.side_effect = lambda **_: response(content)
        with patch.object(plexorcist, "PAGE_SIZE", 2):
            videos = instance.fetch_videos(1)

        self.assertEqual(len(videos), 2)
        self.assertEqual(instance.util.make_request.call_count, 2)


class TestFiltering(PlexorcistTestCase):
    """Choosing which videos to delete"""

    def test_filter_watched(self):
        """Only watched videos are kept"""

        instance = self.make()
        videos = [video(), video(viewCount="0"), {"@title": "no count"}, "junk"]
        self.assertEqual(len(instance.filter_videos(videos)), 1)

    def test_filter_older_than(self):
        """Videos watched after the threshold, or with no date, are kept"""

        instance = self.make()
        instance.config["older_than"] = 1000
        videos = [
            video(key="old", lastViewedAt="999"),
            video(key="edge", lastViewedAt="1000"),
            video(key="recent", lastViewedAt="1001"),
            video(key="nodate", lastViewedAt=""),
        ]
        kept = [v["@key"] for v in instance.filter_videos(videos)]
        self.assertEqual(kept, ["old", "edge"])

    def test_get_title(self):
        """Episodes get the series prefix, movies do not"""

        instance = self.make()
        self.assertEqual(
            instance.get_title(video(title="Pilot", grandparentTitle="Show")),
            "Show - Pilot",
        )
        self.assertEqual(instance.get_title(video(title="Film")), "Film")

    def test_is_whitelisted(self):
        """Matches title, series or 'Series - Episode', ignoring case"""

        instance = self.make()
        instance.config["whitelist"] = ["keep me", "Show - Pilot", "title, with comma"]

        self.assertTrue(instance.is_whitelisted(video(title="Keep Me")))
        self.assertTrue(instance.is_whitelisted(video(title="X", grandparentTitle="KEEP ME")))
        self.assertTrue(instance.is_whitelisted(video(title="Pilot", grandparentTitle="Show")))
        self.assertTrue(instance.is_whitelisted(video(title="Title, With Comma")))
        self.assertFalse(instance.is_whitelisted(video(title="Other")))

    def test_empty_whitelist_protects_nothing(self):
        """A movie with no series is not whitelisted by an empty whitelist"""

        instance = self.make()
        instance.config["whitelist"] = []
        self.assertFalse(instance.is_whitelisted(video(title="Movie")))

    def test_get_size_counts_every_part(self):
        """All parts of all media versions are counted"""

        instance = self.make()
        item = video(Media=None)
        item["Media"] = [
            {"Part": [{"@size": str(1024**2)}, {"@size": str(1024**2)}]},
            {"Part": [{"@size": str(2 * 1024**2)}]},
        ]
        self.assertEqual(instance.get_size(item), 4.0)
        self.assertEqual(instance.get_size({}), 0.0)


class TestDeletion(PlexorcistTestCase):
    """Deleting, reporting and notifying"""

    def setUp(self):
        super().setUp()
        self.instance = self.make()
        self.instance.util.write_to_csv = MagicMock()
        self.instance.send_notification = MagicMock()

    def test_deletes_and_reports(self):
        """Watched, non-whitelisted videos are deleted and reported"""

        self.instance.delete_videos([video(title="Gone"), video(title="Keep Me")])

        delete_calls = self.instance.util.make_request.call_args_list
        self.assertEqual(len(delete_calls), 1)
        self.assertEqual(delete_calls[0].kwargs["method"], "delete")
        self.assertEqual(
            delete_calls[0].kwargs["url"], "http://plex.local:32400/library/metadata/1"
        )
        self.instance.util.write_to_csv.assert_called_once_with(
            num_deleted=1, gb_reclaimed=1.0, csv_path=self.instance.reports_file_path
        )
        self.instance.send_notification.assert_called_once_with(
            deleted_titles=["Gone"], reclaimed_gb=1.0
        )

    def test_failed_delete_is_not_reported(self):
        """A failed DELETE is not counted as deleted"""

        self.instance.util.make_request.return_value = None
        self.instance.delete_videos([video(title="Stuck")])

        self.instance.util.write_to_csv.assert_called_once_with(
            num_deleted=0, gb_reclaimed=0.0, csv_path=self.instance.reports_file_path
        )
        self.instance.send_notification.assert_not_called()
        self.assertEqual(self.instance.errors, 1)

    def test_report_failure_does_not_stop_notification(self):
        """An unwritable report is logged; notifications still go out"""

        self.instance.util.write_to_csv.side_effect = PermissionError("read-only")
        self.instance.delete_videos([video(title="Gone")])

        self.instance.send_notification.assert_called_once()
        self.assertEqual(self.instance.errors, 1)

    def test_nothing_to_delete(self):
        """A zero row is still written, no notification is sent"""

        self.instance.delete_videos([])

        self.instance.util.write_to_csv.assert_called_once()
        self.instance.send_notification.assert_not_called()

    def test_dry_run(self):
        """Dry run deletes, writes and notifies nothing"""

        self.instance.dry_run = True
        with self.assertLogs("plexorcist", level="INFO") as logs:
            self.instance.delete_videos([video(title="Would Go")])

        self.instance.util.make_request.assert_not_called()
        self.instance.util.write_to_csv.assert_not_called()
        self.instance.send_notification.assert_not_called()
        self.assertTrue(any("Would Go" in line for line in logs.output))


class TestNotifications(PlexorcistTestCase):
    """IFTTT and Pushbullet"""

    def test_sends_both(self):
        """Both services are called with the summary"""

        instance = self.make()
        instance.send_notification(["Video 1", "Video 2"], 0.5)

        calls = instance.util.make_request.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].kwargs["json"], {"value1": "2 removed, 0.5 GB\nVideo 1\nVideo 2"})
        self.assertEqual(calls[1].kwargs["url"], plexorcist.PUSHBULLET_URL)
        self.assertEqual(calls[1].kwargs["headers"], {"Access-Token": "PBKEY"})
        self.assertEqual(calls[1].kwargs["json"]["type"], "note")

    def test_notifications_always_verify_tls(self):
        """verify_ssl=false for Plex never weakens Pushbullet or IFTTT"""

        instance = self.make()
        instance.config["verify_ssl"] = False
        instance.send_notification(["Video"], 1.0)

        for call in instance.util.make_request.call_args_list:
            self.assertTrue(call.kwargs.get("verify", True))

    def test_placeholders_send_nothing(self):
        """Unset services are skipped without crashing"""

        instance = self.make()
        instance.config["ifttt_webhook"] = "<your_ifttt_webhook_url_here>"
        instance.config["pushbullet_key"] = "<your_pushbullet_api_key_here>"
        instance.send_notification(["Video"], 1.0)

        instance.util.make_request.assert_not_called()
        self.assertEqual(instance.errors, 0)

    def test_failed_notification_counts_as_error(self):
        """A failed notification is counted, not raised"""

        instance = self.make()
        instance.util.make_request.return_value = None
        instance.send_notification(["Video"], 1.0)
        self.assertEqual(instance.errors, 2)


class TestBanish(PlexorcistTestCase):
    """The full run"""

    def test_empty_library_does_not_stop_others(self):
        """An empty library is skipped and the next one is still processed"""

        instance = self.make()
        instance.config["plex_libraries"] = ["1", "2"]
        instance.delete_videos = MagicMock()
        instance.util.make_request.side_effect = [
            response(b"<MediaContainer/>"),
            response(b'<MediaContainer><Video key="/k" title="x" viewCount="1"/></MediaContainer>'),
        ]

        self.assertEqual(instance.banish(), plexorcist.EXIT_OK)
        self.assertEqual(instance.delete_videos.call_count, 2)
        self.assertEqual(len(instance.delete_videos.call_args_list[1].args[0]), 1)

    def test_failed_library_sets_exit_code(self):
        """A failed fetch makes the run exit with an error"""

        instance = self.make()
        instance.config["plex_libraries"] = ["1"]
        instance.util.make_request.return_value = None
        self.assertEqual(instance.banish(), plexorcist.EXIT_ERRORS)

    def test_missing_token_does_not_prompt(self):
        """A placeholder token is a config error, not an interactive prompt"""

        instance = self.make()
        instance.config["plex_token"] = "<your_plex_token_here>"
        with patch("builtins.input") as mock_input:
            self.assertEqual(instance.banish(), plexorcist.EXIT_CONFIG)
        mock_input.assert_not_called()
        instance.util.make_request.assert_not_called()


class TestLogging(PlexorcistTestCase):
    """Secrets must not reach the logs"""

    def test_secrets_are_redacted(self):
        """Token, Pushbullet key and IFTTT key are masked"""

        self.make()
        plexorcist.setup_logging(self.tmp)
        self.addCleanup(plexorcist.setup_logging, self.tmp)  # release handlers
        plexorcist.LOGGER.error(
            "Max retries exceeded with url: /trigger/plex/with/key/IFTTTKEY abc123 PBKEY"
        )
        for handler in plexorcist.LOGGER.handlers:
            handler.flush()

        with open(os.path.join(self.tmp, "plexorcist.log"), encoding="utf-8") as log:
            text = log.read()
        for secret in ("IFTTTKEY", "abc123", "PBKEY"):
            self.assertNotIn(secret, text)
        self.assertIn("***", text)

    def test_unwritable_log_dir_does_not_crash(self):
        """Without a writable log folder, logging falls back to stderr"""

        with patch("sys.stderr", new_callable=io.StringIO) as err:
            plexorcist.setup_logging(os.path.join(self.tmp, "missing", "dir"))
        self.assertIn("Cannot write the log file", err.getvalue())
        self.assertEqual(len(plexorcist.LOGGER.handlers), 1)

    def tearDown(self):
        for handler in list(plexorcist.LOGGER.handlers):
            plexorcist.LOGGER.removeHandler(handler)
            handler.close()
        plexorcist.LOGGER.propagate = True
        super().tearDown()


class TestConfigWizard(PlexorcistTestCase):
    """The --config prompt"""

    def test_updates_values_keeps_comments_and_hides_secrets(self):
        """Values are replaced in place, new options are appended, file is 0600"""

        with open(self.config_path, "a", encoding="utf-8") as config_file:
            config_file.write("; trailing comment\n")
        answers = iter(["newhost", "", "", "", "2d", "", "", "60"])

        with patch("builtins.input", side_effect=lambda _: next(answers)), patch(
            "getpass.getpass", side_effect=["NEWTOKEN", "", ""]
        ) as mock_getpass, patch("sys.stdout", new_callable=io.StringIO):
            result = plexorcist.update_config_file(self.config_path)

        self.assertEqual(result, plexorcist.EXIT_OK)
        self.assertEqual(mock_getpass.call_count, 3)  # token, ifttt_webhook, pushbullet_key
        with open(self.config_path, encoding="utf-8") as config_file:
            text = config_file.read()
        self.assertIn("hostname = newhost", text)
        self.assertIn("token = NEWTOKEN", text)
        self.assertIn("older_than = 2d", text)
        self.assertIn("timeout = 60", text)
        self.assertIn("; trailing comment", text)
        self.assertIn("[i18n]", text)
        self.assertEqual(plexorcist.load_config(self.config_path)["timeout"], 60)
        self.assertEqual(stat.S_IMODE(os.stat(self.config_path).st_mode), 0o600)

    def test_invalid_older_than_is_asked_again(self):
        """An invalid older_than is rejected and asked again"""

        answers = iter(["", "", "", "", "1x", "3h", "", "", ""])
        with patch("builtins.input", side_effect=lambda _: next(answers)), patch(
            "getpass.getpass", return_value=""
        ), patch("sys.stdout", new_callable=io.StringIO) as out:
            plexorcist.update_config_file(self.config_path)

        self.assertIn("Invalid older_than", out.getvalue())
        self.assertGreater(plexorcist.load_config(self.config_path)["older_than"], 0)

    def test_merge_without_plex_section(self):
        """A file with no [plex] section gets one"""

        merged = plexorcist.merge_config_lines(["[i18n]", "a = b"], {"token": "t"})
        self.assertEqual(merged, ["[i18n]", "a = b", "", "[plex]", "token = t"])

    def test_merge_keeps_blank_line_before_next_section(self):
        """New options go before the blank line separating sections"""

        merged = plexorcist.merge_config_lines(
            ["[plex]", "port = 1", "", "[i18n]"], {"port": "2", "timeout": "9"}
        )
        self.assertEqual(merged, ["[plex]", "port = 2", "timeout = 9", "", "[i18n]"])

    def test_skipping_everything_still_makes_file_private(self):
        """Even with no changes the config ends up 0600"""

        os.chmod(self.config_path, 0o644)
        with patch("builtins.input", return_value=""), patch(
            "getpass.getpass", return_value=""
        ), patch("sys.stdout", new_callable=io.StringIO):
            plexorcist.update_config_file(self.config_path)
        self.assertEqual(stat.S_IMODE(os.stat(self.config_path).st_mode), 0o600)

    def test_unparseable_config_is_reported_safely(self):
        """A broken file exits with 2 instead of a traceback showing its lines"""

        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write("[plex]\nSECRET-no-equals\n")
        with patch("sys.stdout", new_callable=io.StringIO), self.assertLogs(
            "plexorcist", level="ERROR"
        ) as logs:
            result = plexorcist.update_config_file(self.config_path)
        self.assertEqual(result, plexorcist.EXIT_CONFIG)
        self.assertNotIn("SECRET", "".join(logs.output))

    def test_works_without_example_file(self):
        """pip installs have no example file: the wizard still builds a full config"""

        os.remove(self.config_path)
        answers = {
            "token": "TOK",
            "libraries": "Movies",
            "older_than": "1d",
        }

        def ask(prompt):
            option = prompt.split("new ", 1)[1].split(" ", 1)[0]
            return answers.get(option, "")

        with patch.object(plexorcist, "EXAMPLE_CONFIG_PATH", os.path.join(self.tmp, "none.ini")), \
                patch("builtins.input", side_effect=ask), \
                patch("getpass.getpass", side_effect=ask), \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(plexorcist.update_config_file(self.config_path), plexorcist.EXIT_OK)

        config = plexorcist.load_config(self.config_path)
        self.assertEqual(config["plex_token"], "TOK")
        self.assertEqual(config["plex_libraries"], ["Movies"])
        self.assertGreater(config["older_than"], 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.config_path).st_mode), 0o600)

    def test_eof_does_not_crash(self):
        """Running --config with no terminal exits cleanly"""

        with patch("builtins.input", side_effect=EOFError), patch(
            "sys.stdout", new_callable=io.StringIO
        ):
            self.assertEqual(
                plexorcist.update_config_file(self.config_path), plexorcist.EXIT_CONFIG
            )

    def test_creates_config_from_example(self):
        """A missing config is created from the example file"""

        os.remove(self.config_path)
        with patch("builtins.input", return_value=""), patch(
            "getpass.getpass", return_value=""
        ), patch("sys.stdout", new_callable=io.StringIO):
            plexorcist.update_config_file(self.config_path)

        self.assertTrue(os.path.isfile(self.config_path))


class TestMain(PlexorcistTestCase):
    """Command-line entry point"""

    def setUp(self):
        super().setUp()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def tearDown(self):
        for handler in list(plexorcist.LOGGER.handlers):
            plexorcist.LOGGER.removeHandler(handler)
            handler.close()
        plexorcist.LOGGER.propagate = True
        super().tearDown()

    def test_version(self):
        """--version prints the version"""

        with patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(plexorcist.main(["--version"]), 0)
        self.assertIn(plexorcist.__version__, out.getvalue())

    def test_config_error_exit_code(self):
        """An invalid config exits with code 2"""

        with open(self.config_path, "w", encoding="utf-8") as config_file:
            config_file.write(CONFIG.replace("older_than = 0", "older_than = 1w2d"))
        self.assertEqual(
            plexorcist.main(["--config-file", self.config_path]), plexorcist.EXIT_CONFIG
        )

    def test_runs_banish(self):
        """A normal run returns banish's exit code"""

        with patch.object(Plexorcist, "banish", return_value=1) as mock_banish:
            self.assertEqual(plexorcist.main(["--config-file", self.config_path]), 1)
        mock_banish.assert_called_once()

    def test_dry_run_flag(self):
        """--dry-run reaches the instance"""

        with patch.object(Plexorcist, "banish", autospec=True, return_value=0) as banish:
            plexorcist.main(["--config-file", self.config_path, "--dry-run"])
        self.assertTrue(banish.call_args.args[0].dry_run)


if __name__ == "__main__":
    unittest.main()
