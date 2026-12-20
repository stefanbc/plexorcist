"""Tests for the command-line entry point"""

import io
import logging
import os
import unittest
from unittest.mock import patch

import plexorcist
from exorcist import EXIT_CONFIG, EXIT_OK
from exorcist.engine import Cleaner
from exorcist.log import LOGGER, setup_logging
from tests.helpers import CONFIG, POSIX_ONLY, TempDirTestCase


class CliTestCase(TempDirTestCase):
    """Runs main() against a config in a temp folder"""

    def setUp(self):
        super().setUp()
        self.config_path = self.write("config.yaml", CONFIG)

    def tearDown(self):
        for handler in list(LOGGER.handlers):
            LOGGER.removeHandler(handler)
            handler.close()
        LOGGER.propagate = True
        super().tearDown()

    def main(self, *args, tty=False):
        """Run main() quietly, with or without a terminal"""

        with patch("sys.stdin.isatty", return_value=tty), \
                patch("sys.stderr", new_callable=io.StringIO) as err:
            code = plexorcist.main(["--config-file", self.config_path, *args])
        self.stderr = err.getvalue()  # pylint: disable=attribute-defined-outside-init
        return code


class TestMain(CliTestCase):
    """main()"""

    def test_version(self):
        """--version prints the version"""

        with patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(plexorcist.main(["--version"]), EXIT_OK)
        self.assertIn(plexorcist.__version__, out.getvalue())

    def test_runs_cleanup(self):
        """A normal run returns the cleaner's exit code, with the report next to the config"""

        with patch.object(Cleaner, "run", autospec=True, return_value=1) as run:
            self.assertEqual(self.main(), 1)
        engine = run.call_args.args[0]
        self.assertFalse(engine.dry_run)
        self.assertEqual(engine.report_path, os.path.join(self.tmp, "report.csv"))

    def test_dry_run_and_check(self):
        """--dry-run and --check reach the engine"""

        with patch.object(Cleaner, "run", autospec=True, return_value=0) as run:
            self.main("--dry-run")
        self.assertTrue(run.call_args.args[0].dry_run)
        with patch.object(Cleaner, "check", return_value=0) as check:
            self.assertEqual(self.main("--check"), 0)
        check.assert_called_once()

    def test_config_error_exit_code(self):
        """An invalid config exits with 2 and says why"""

        self.write("config.yaml", CONFIG.replace("older_than: 0", "older_than: 1w2d"))
        self.assertEqual(self.main(), EXIT_CONFIG)
        self.assertIn("older_than", self.stderr)

    def test_missing_config_unattended(self):
        """No config and no terminal: exit 2, never a prompt"""

        os.remove(self.config_path)
        with patch("exorcist.wizard.run") as run:
            self.assertEqual(self.main(), EXIT_CONFIG)
        run.assert_not_called()
        self.assertIn("--config", self.stderr)

    def test_missing_config_in_terminal_offers_setup(self):
        """No config in a terminal: the wizard starts instead of an error"""

        os.remove(self.config_path)
        with patch("exorcist.wizard.run", return_value=EXIT_OK) as run:
            self.assertEqual(self.main(tty=True), EXIT_OK)
        run.assert_called_once_with(self.config_path)

    def test_incomplete_config_in_terminal_offers_setup(self):
        """A config without a token, in a terminal, starts the wizard; --check never does"""

        self.write("config.yaml", CONFIG.replace("token: abc123", "token: <token>"))
        with patch("exorcist.wizard.run", return_value=EXIT_OK) as run:
            self.main(tty=True)
            run.assert_called_once()
            self.assertEqual(self.main("--check", tty=True), EXIT_CONFIG)
            run.assert_called_once()

    def test_config_flag(self):
        """--config runs the wizard"""

        with patch("exorcist.wizard.run", return_value=EXIT_OK) as run:
            self.assertEqual(self.main("--config"), EXIT_OK)
        run.assert_called_once_with(self.config_path)

    def test_actions_are_exclusive(self):
        """--check and --dry-run can't be combined"""

        with self.assertRaises(SystemExit), patch("sys.stderr", new_callable=io.StringIO):
            plexorcist.parse_args(["--check", "--dry-run"])


class TestLogging(CliTestCase):
    """Secrets must not reach the logs"""

    def test_secrets_are_redacted(self):
        """Token, Pushbullet key and IFTTT key are masked in the log file"""

        with patch.object(Cleaner, "run", return_value=0):
            self.main()
        LOGGER.error("url: /trigger/plex/with/key/IFTTTKEY abc123 PBKEY")
        for handler in LOGGER.handlers:
            handler.flush()

        text = self.read("plexorcist.log")
        for secret in ("IFTTTKEY", "abc123", "PBKEY"):
            self.assertNotIn(secret, text)
        self.assertIn("***", text)

    @POSIX_ONLY
    def test_warns_when_config_is_readable_by_others(self):
        """A config other users can read gets a chmod hint (it holds secrets)"""

        os.chmod(self.config_path, 0o644)
        with patch.object(Cleaner, "run", return_value=0):
            self.main()
        self.assertIn(f"chmod 600 {self.config_path}", self.stderr)

    def test_unwritable_log_dir_does_not_crash(self):
        """Without a writable log folder, logging falls back to stderr"""

        with patch("sys.stderr", new_callable=io.StringIO) as err:
            setup_logging(os.path.join(self.tmp, "missing", "dir"))
        self.assertIn("Cannot write the log file", err.getvalue())
        self.assertEqual(len(LOGGER.handlers), 1)
        self.assertIsInstance(LOGGER.handlers[0], logging.StreamHandler)


if __name__ == "__main__":
    unittest.main()
