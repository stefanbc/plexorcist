"""Tests for the cleanup run, with a fake provider"""

import os
import unittest
from unittest.mock import MagicMock, patch

from exorcist import EXIT_CONFIG, EXIT_ERRORS, EXIT_OK
from exorcist.engine import Cleaner
from exorcist.notify import PUSHBULLET_URL, send_notifications
from exorcist.providers import Library
from tests.helpers import FakeProvider, TempDirTestCase, item, make_config, response


class EngineTestCase(TempDirTestCase):
    """A Plexorcist with a fake provider and a mocked HTTP client"""

    def setUp(self):
        super().setUp()
        self.http = self.provider = self.report_path = None

    def make(self, provider=None, **config_changes):
        """Build a Plexorcist; notifications go to self.http"""

        self.http = MagicMock()
        self.http.request.return_value = response()
        self.provider = provider or FakeProvider()
        self.report_path = os.path.join(self.tmp, "report.csv")
        return Cleaner(
            make_config(**config_changes),
            http=self.http,
            provider=self.provider,
            report_path=self.report_path,
        )


class TestSelect(EngineTestCase):
    """Choosing what to delete"""

    def test_only_watched(self):
        """Unwatched items are never selected, whatever the server sent"""

        engine = self.make()
        selected = engine.select([item("1"), item("2", watched=False)], cutoff=0)
        self.assertEqual([i.item_id for i in selected], ["1"])

    def test_older_than(self):
        """Items watched after the cutoff, or with no date, are kept"""

        engine = self.make()
        items = [
            item("old", last_watched=999),
            item("edge", last_watched=1000),
            item("recent", last_watched=1001),
            item("nodate", last_watched=0),
        ]
        self.assertEqual([i.item_id for i in engine.select(items, 1000)], ["old", "edge"])

    def test_whitelist(self):
        """Matches the title, the series or 'Series - Episode', ignoring case"""

        engine = self.make(whitelist=("keep me", "Show - Pilot", "title, with comma", "STRASSE"))
        self.assertTrue(engine.is_whitelisted(item(title="Keep Me")))
        self.assertTrue(engine.is_whitelisted(item(title="X", series="KEEP ME")))
        self.assertTrue(engine.is_whitelisted(item(title="Pilot", series="Show")))
        self.assertTrue(engine.is_whitelisted(item(title="Title, With Comma")))
        self.assertTrue(engine.is_whitelisted(item(title="Straße")))  # casefold
        self.assertFalse(engine.is_whitelisted(item(title="Other", series="Show")))

    def test_empty_whitelist_protects_nothing(self):
        """A movie has no series: an empty series must not match"""

        self.assertFalse(self.make(whitelist=()).is_whitelisted(item(title="Movie")))


class TestLibraries(EngineTestCase):
    """Matching configured libraries"""

    def test_names_and_ids(self):
        """Names ignore case, ids match exactly, duplicates are dropped"""

        engine = self.make(libraries=("movies", "2", "Movies"))
        self.assertEqual(
            engine.resolve_libraries(self.provider.libraries),
            [Library("1", "Movies"), Library("2", "TV Shows")],
        )
        self.assertEqual(engine.errors, 0)

    def test_unknown_and_ambiguous(self):
        """Unknown or ambiguous names are skipped and counted as errors"""

        engine = self.make(libraries=("Moviez", "Kids", "TV Shows"))
        available = [Library("1", "Kids"), Library("2", "kids"), Library("3", "TV Shows")]
        with self.assertLogs("plexorcist", level="ERROR") as logs:
            self.assertEqual(engine.resolve_libraries(available), [Library("3", "TV Shows")])
        self.assertEqual(engine.errors, 2)
        self.assertIn("was not found", logs.output[0])
        self.assertIn("matches several", logs.output[1])


class TestBanish(EngineTestCase):
    """The full run"""

    def test_deletes_reports_and_notifies_once(self):
        """Watched, non-whitelisted items of every library are deleted; one report, one message"""

        provider = FakeProvider(items={
            "1": [item("a", "Gone"), item("b", "Keep Me")],
            "2": [item("c", "Pilot", series="Show")],
        })
        engine = self.make(provider)

        self.assertEqual(engine.run(), EXIT_OK)
        self.assertEqual(provider.deleted, ["a", "c"])
        self.assertEqual(self.read("report.csv").splitlines()[1].split(",")[1:], ["2", "2.0"])
        bodies = [c.kwargs["json"] for c in self.http.request.call_args_list]
        self.assertEqual(len(bodies), 2)  # IFTTT and Pushbullet, once for the whole run
        self.assertEqual(bodies[0], {"value1": "2 removed, 2.0 GB\nGone\nShow - Pilot"})

    def test_failed_delete_is_not_counted(self):
        """A failed DELETE is an error, and stays out of the report and notifications"""

        provider = FakeProvider(items={"1": [item("a", "Stuck")]})
        provider.failing_deletes.add("a")
        engine = self.make(provider)

        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(engine.run(), EXIT_ERRORS)
        self.assertEqual(self.read("report.csv").splitlines()[1].split(",")[1:], ["0", "0.0"])
        self.http.request.assert_not_called()

    def test_failed_library_does_not_stop_others(self):
        """A library that can't be read is skipped; the next one is still cleaned"""

        provider = FakeProvider(items={"1": None, "2": [item("c")]})
        engine = self.make(provider)
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(engine.run(), EXIT_ERRORS)
        self.assertEqual(provider.deleted, ["c"])

    def test_dry_run_has_no_side_effects(self):
        """No DELETE, no report row, no notification"""

        provider = FakeProvider(items={"1": [item("a", "Would Go")]})
        engine = self.make(provider)
        engine.dry_run = True

        with self.assertLogs("plexorcist", level="INFO") as logs:
            self.assertEqual(engine.run(), EXIT_OK)
        self.assertEqual(provider.deleted, [])
        self.assertFalse(os.path.exists(self.report_path))
        self.http.request.assert_not_called()
        self.assertTrue(any("Would Go" in line for line in logs.output))

    def test_adopts_1x_report(self):
        """A 1.x plexorcist_report.csv is renamed, so its history continues"""

        self.write("plexorcist_report.csv", "Timestamp,Number of Shows Deleted,GB\nold,1,1.0\n")
        self.make().run()
        self.assertEqual(self.read("report.csv").splitlines()[1], "old,1,1.0")
        self.assertEqual(len(self.read("report.csv").splitlines()), 3)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "plexorcist_report.csv")))

    def test_nothing_to_delete(self):
        """A zero row is still written; no notification is sent"""

        engine = self.make()
        self.assertEqual(engine.run(), EXIT_OK)
        self.assertEqual(len(self.read("report.csv").splitlines()), 2)
        self.http.request.assert_not_called()

    def test_unwritable_report(self):
        """An unwritable report is an error; notifications still go out"""

        engine = self.make(FakeProvider(items={"1": [item("a")]}))
        with patch("exorcist.engine.append_report", side_effect=PermissionError("ro")), \
                self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(engine.run(), EXIT_ERRORS)
        self.assertEqual(self.http.request.call_count, 2)

    def test_missing_settings_do_not_prompt(self):
        """An unset token is a config error, never a prompt or a request"""

        engine = self.make(libraries=())
        with patch("builtins.input") as mock_input, self.assertLogs("plexorcist", "ERROR"):
            self.assertEqual(engine.run(), EXIT_CONFIG)
        mock_input.assert_not_called()

    def test_provider_not_ready(self):
        """If prepare fails (Emby: unknown user), nothing is fetched"""

        provider = FakeProvider(items={"1": [item("a")]})
        provider.ready = False
        self.assertEqual(self.make(provider).run(), EXIT_ERRORS)
        self.assertEqual(provider.deleted, [])

    def test_server_failures(self):
        """If the library list can't be read, nothing is fetched and the run fails"""

        provider = FakeProvider(items={"1": [item("a")]})
        provider.libraries = None
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(self.make(provider).run(), EXIT_ERRORS)
        self.assertEqual(provider.deleted, [])
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(self.make(provider).check(), EXIT_ERRORS)

    def test_check_without_settings(self):
        """--check reports missing settings as a config problem"""

        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(self.make(libraries=()).check(), EXIT_CONFIG)

    def test_check(self):
        """--check connects and resolves libraries, and deletes nothing"""

        provider = FakeProvider(items={"1": [item("a")]})
        with self.assertLogs("plexorcist", level="INFO") as logs:
            self.assertEqual(self.make(provider).check(), EXIT_OK)
        self.assertEqual(provider.deleted, [])
        self.assertIn("Movies, TV Shows", logs.output[-1])


class TestNotifications(EngineTestCase):
    """IFTTT and Pushbullet"""

    def test_sends_both(self):
        """Both services get the message; Pushbullet gets its key"""

        self.make()
        failures = send_notifications(self.http, make_config(), "hello")
        calls = self.http.request.call_args_list
        self.assertEqual(failures, 0)
        self.assertEqual(calls[0].kwargs["json"], {"value1": "hello"})
        self.assertEqual(calls[1].args, ("post", PUSHBULLET_URL))
        self.assertEqual(calls[1].kwargs["headers"], {"Access-Token": "PBKEY"})

    def test_always_verify_tls(self):
        """verify_ssl=false for the media server never weakens notifications"""

        self.make()
        send_notifications(self.http, make_config(), "hello")
        for call in self.http.request.call_args_list:
            self.assertTrue(call.kwargs.get("verify", True))

    def test_unset_services_send_nothing(self):
        """Unset services are skipped"""

        self.make()
        config = make_config(pushbullet_key="", ifttt_webhook="")
        self.assertEqual(send_notifications(self.http, config, "hello"), 0)
        self.http.request.assert_not_called()

    def test_failures_are_counted(self):
        """A failed notification is counted, not raised"""

        self.make()
        self.http.request.return_value = None
        self.assertEqual(send_notifications(self.http, make_config(), "hello"), 2)


if __name__ == "__main__":
    unittest.main()
