"""Tests for the setup wizard, driven by scripted answers"""

import os
import stat
import unittest
from unittest.mock import MagicMock, patch

from exorcist import EXIT_CONFIG, EXIT_OK
from exorcist import wizard
from exorcist.config import read_config
from exorcist.providers import Library, User
from tests.helpers import CONFIG, POSIX_ONLY, TempDirTestCase


class ScriptedPrompter(wizard.Prompter):
    """A Prompter that reads from lists of answers and records what it prints"""

    def __init__(self, answers, secrets=()):
        self.answers = list(answers)
        self.secrets = list(secrets)
        self.output = []
        self.questions = []
        super().__init__(self._read, self._read_secret, self.output.append)

    def _read(self, prompt):
        self.questions.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def _read_secret(self, prompt):
        self.questions.append(prompt)
        if not self.secrets:
            raise EOFError
        return self.secrets.pop(0)

    @property
    def text(self):
        """Everything printed"""

        return "\n".join(self.output)


def fake_server(libraries=None, users=None):
    """Patch create_provider so the wizard 'connects' to a fake server"""

    provider = MagicMock()
    provider.list_libraries.return_value = (
        [Library("1", "Movies"), Library("2", "TV Shows"), Library("3", "Kids")]
        if libraries is None else libraries
    )
    provider.list_users.return_value = users
    return patch("exorcist.wizard.create_provider", return_value=provider)


class TestWizard(TempDirTestCase):
    """plexorcist.py --config"""

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.tmp, "config.yaml")

    def run_wizard(self, prompter):
        """Run the wizard against self.path"""

        return wizard.run(self.path, prompter=prompter, http=MagicMock())

    def test_first_setup_plex(self):
        """A new user picks Plex, signs in, picks libraries and saves"""

        prompter = ScriptedPrompter(
            answers=[
                "1",                         # Plex
                "http://192.168.1.5:32400",  # address
                "1, 3",                      # libraries
                "",                          # keep the 1d grace period
                "y", "Lost", "Dune", "",     # protect two titles
                "",                          # save
            ],
            secrets=["TOKEN", "", ""],       # token, no Pushbullet, no IFTTT
        )
        with fake_server():
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)

        config = read_config(self.path)
        self.assertEqual(config.provider, "plex")
        self.assertEqual(config.server.url, "http://192.168.1.5:32400")
        self.assertEqual(config.server.token, "TOKEN")
        self.assertEqual(config.libraries, ("Movies", "Kids"))
        self.assertEqual(config.whitelist, ("Lost", "Dune"))
        self.assertEqual(config.older_than, "1d")
        self.assertEqual(config.missing_settings(), [])
        self.assertIn("Connected to Plex: found 3 libraries", prompter.text)
        self.assertNotIn("TOKEN", prompter.text)  # Secrets are never printed

    def test_first_setup_emby(self):
        """Emby also asks whose watched status counts, from the server's users"""

        prompter = ScriptedPrompter(
            answers=["2", "", "2", "1", "0", "n", ""],
            secrets=["EMBYKEY", "", ""],
        )
        users = [User("u1", "Alice"), User("u2", "Bob")]
        with fake_server(users=users):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)

        config = read_config(self.path)
        self.assertEqual(config.provider, "emby")
        self.assertEqual(config.server.url, "http://localhost:8096")
        self.assertEqual(config.server.token, "EMBYKEY")
        self.assertEqual(config.server.user, "Bob")
        self.assertEqual(config.libraries, ("Movies",))
        self.assertEqual(config.older_than, "0")

    def test_ambiguous_library_names_are_saved_as_ids(self):
        """A library named like another's id, or sharing a name, is saved by id"""

        libraries = [Library("7", "2"), Library("2", "Kids"), Library("8", "Films"),
                     Library("9", "films")]
        prompter = ScriptedPrompter(answers=["1", "", "1, 2, 4", "", "n", ""],
                                    secrets=["T", "", ""])
        with fake_server(libraries=libraries):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)
        self.assertEqual(read_config(self.path).libraries, ("7", "Kids", "9"))

    def test_single_emby_user_is_picked(self):
        """With one user on the server there is nothing to choose"""

        prompter = ScriptedPrompter(answers=["2", "", "1", "", "n", ""], secrets=["K", "", ""])
        with fake_server(libraries=[Library("1", "Movies")], users=[User("u1", "Alice")]):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)
        self.assertEqual(read_config(self.path).server.user, "Alice")
        self.assertIn("found 1 library with", prompter.text)
        self.assertIn("the only user", prompter.text)

    def test_change_keeps_current_values(self):
        """Pressing Enter everywhere keeps the existing config, secrets included"""

        self.write("config.yaml", CONFIG)
        before = read_config(self.path)
        prompter = ScriptedPrompter(
            answers=["", "", "", "", "", ""], secrets=["", "", ""]
        )
        libraries = [Library("1", "Movies"), Library("2", "TV Shows")]
        with fake_server(libraries=libraries):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)

        after = read_config(self.path)
        self.assertEqual(after.server, before.server)
        self.assertEqual(after.whitelist, before.whitelist)
        self.assertEqual(after.pushbullet_key, "PBKEY")
        self.assertEqual(after.messages, before.messages)
        self.assertEqual(after.libraries, ("Movies", "TV Shows"))  # "2" was the id of TV Shows

    def test_invalid_answers_are_asked_again(self):
        """Bad addresses, numbers and durations are explained and asked again"""

        prompter = ScriptedPrompter(
            answers=["9", "1", "plex.local", "http://plex.local:32400",
                     "", "1", "1x", "3h", "n", ""],
            secrets=["T", "", "http://not-https", "https://", ""],
        )
        with fake_server():
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)
        self.assertIn("Enter a number from 1 to 2", prompter.text)
        self.assertIn("It must be a full address", prompter.text)
        self.assertIn("Enter one or more numbers", prompter.text)
        self.assertIn("Invalid older_than", prompter.text)
        self.assertEqual(prompter.text.count("It must be an https:// URL"), 2)
        self.assertEqual(read_config(self.path).older_than, "3h")

    def test_connection_failure_can_continue(self):
        """If the server can't be reached, libraries are typed in by hand"""

        prompter = ScriptedPrompter(
            answers=["1", "", "n", "Movies", "", "", "n", ""], secrets=["T", "", ""]
        )
        provider = MagicMock()
        provider.list_libraries.return_value = None
        with patch("exorcist.wizard.create_provider", return_value=provider):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)
        self.assertIn("Could not connect", prompter.text)
        self.assertEqual(read_config(self.path).libraries, ("Movies",))

    def test_offline_emby_with_https(self):
        """Offline: the TLS question, a typed user, and re-asked empty answers"""

        prompter = ScriptedPrompter(
            answers=[
                "2", "https://emby.example",  # Emby over https
                "maybe", "n",                 # an invalid yes/no, then: don't verify TLS
                "n",                          # don't retry the connection
                "", "bob",                    # a user is required; typed by hand
                "", "Films", "",              # at least one library is required
                "", "n", "",
            ],
            secrets=["", "KEY", "", ""],      # the API key is required
        )
        provider = MagicMock()
        provider.list_libraries.return_value = None
        with patch("exorcist.wizard.create_provider", return_value=provider):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)

        config = read_config(self.path)
        self.assertEqual(config.server.url, "https://emby.example")
        self.assertFalse(config.server.verify_ssl)
        self.assertEqual(config.server.user, "bob")
        self.assertEqual(config.libraries, ("Films",))
        provider.list_users.assert_not_called()  # No second failing request
        for message in ("This is required", "answer y or n", "A user is required",
                        "at least one library"):
            self.assertIn(message, prompter.text)

    def test_offline_keeps_libraries_and_replaces_whitelist(self):
        """Offline, current libraries can be kept; the whitelist can be replaced"""

        self.write("config.yaml", CONFIG)
        prompter = ScriptedPrompter(
            answers=["", "", "n", "", "", "n", "New Title", "", ""], secrets=["", "", ""]
        )
        provider = MagicMock()
        provider.list_libraries.return_value = None
        with patch("exorcist.wizard.create_provider", return_value=provider):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)
        config = read_config(self.path)
        self.assertEqual(config.libraries, ("Movies", "2"))
        self.assertEqual(config.whitelist, ("New Title",))

    def test_failed_save(self):
        """A file that can't be written is reported with exit code 2"""

        prompter = ScriptedPrompter(answers=["1", "", "1", "", "n", ""], secrets=["T", "", ""])
        with fake_server(), patch("exorcist.wizard.write_config", side_effect=OSError("ro")), \
                self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(self.run_wizard(prompter), EXIT_CONFIG)

    def test_interrupt_saves_nothing(self):
        """Ctrl+C (or no terminal) leaves the file as it was"""

        self.write("config.yaml", CONFIG)
        prompter = ScriptedPrompter(answers=["1"], secrets=[])
        with fake_server():
            self.assertEqual(self.run_wizard(prompter), EXIT_CONFIG)
        self.assertEqual(self.read("config.yaml"), CONFIG)
        self.assertIn("Nothing was saved", prompter.text)

    def test_declining_to_save(self):
        """Answering no at the summary writes nothing"""

        prompter = ScriptedPrompter(
            answers=["1", "", "1", "", "n", "n"], secrets=["T", "", ""]
        )
        with fake_server():
            self.assertEqual(self.run_wizard(prompter), EXIT_CONFIG)
        self.assertFalse(os.path.exists(self.path))

    def test_invalid_existing_config_is_not_overwritten(self):
        """A config the wizard can't read is reported, not replaced"""

        self.write("config.yaml", "provider: kodi\n")
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertEqual(self.run_wizard(ScriptedPrompter([])), EXIT_CONFIG)
        self.assertEqual(self.read("config.yaml"), "provider: kodi\n")

    def test_migrates_ini_first(self):
        """Run on a 1.x install, the wizard starts from the old settings"""

        self.write("plexorcist.ini", "[plex]\nhostname = old.host\ntoken = OLD\nlibraries = 2\n")
        prompter = ScriptedPrompter(answers=["", "", "", "", "n", ""], secrets=["", "", ""])
        with fake_server(), self.assertLogs("plexorcist", level="WARNING"):
            self.assertEqual(self.run_wizard(prompter), EXIT_OK)
        config = read_config(self.path)
        self.assertEqual(config.server.url, "http://old.host:32400")
        self.assertEqual(config.server.token, "OLD")

    @POSIX_ONLY
    def test_saved_privately(self):
        """The saved file is readable only by its owner"""

        prompter = ScriptedPrompter(answers=["1", "", "1", "", "n", ""], secrets=["T", "", ""])
        with fake_server():
            self.run_wizard(prompter)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
