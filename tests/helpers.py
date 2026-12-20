"""Shared test helpers: configs, fake responses and a fake provider"""

import dataclasses
import logging
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock

from exorcist.config import parse_config
from exorcist.log import LOGGER
from exorcist.providers import Library, MediaItem, MediaProvider

POSIX_ONLY = unittest.skipIf(os.name == "nt", "POSIX file permissions")

CONFIG = """
provider: plex
plex:
  url: http://plex.local:32400
  token: abc123
libraries:
  - Movies
  - "2"
whitelist:
  - Keep Me
  - Title, With Comma
older_than: 0
notifications:
  pushbullet_key: PBKEY
  ifttt_webhook: https://maker.ifttt.com/trigger/plex/with/key/IFTTTKEY
messages:
  removed: "{} removed, {} GB"
"""

EMBY_CONFIG = """
provider: emby
emby:
  url: http://emby.local:8096
  api_key: EMBYKEY
  user: Alice
libraries: [Movies]
"""


def make_config(text=CONFIG, **changes):
    """A validated Config from YAML text, with optional field changes"""

    return dataclasses.replace(parse_config(text), **changes)


def response(json_data=None, status=200, content=b""):
    """A fake successful requests.Response"""

    mock = MagicMock()
    mock.status_code = status
    mock.content = content
    if isinstance(json_data, Exception):
        mock.json.side_effect = json_data
    else:
        mock.json.return_value = json_data
    return mock


def item(item_id="1", title="Movie", **fields):
    """A watched MediaItem of 1 GB"""

    values = {"watched": True, "last_watched": 100, "size_bytes": 1024**3}
    values.update(fields)
    return MediaItem(item_id=item_id, title=title, **values)


class FakeProvider(MediaProvider):
    """A provider whose server is a few Python lists"""

    name = "plex"
    label = "Fake"

    def __init__(self, libraries=None, items=None):
        super().__init__(server=None, http=None)
        if libraries is None:
            libraries = [Library("1", "Movies"), Library("2", "TV Shows")]
        self.libraries = libraries
        self.items = items or {}  # library id -> list of MediaItem, or None to fail
        self.deleted = []
        self.failing_deletes = set()
        self.ready = True

    def auth_headers(self):
        return {}

    def prepare(self):
        return self.ready

    def list_libraries(self):
        return self.libraries

    def fetch_watched(self, library):
        return self.items.get(library.library_id, [])

    def delete(self, item):  # pylint: disable=redefined-outer-name
        if item.item_id in self.failing_deletes:
            return False
        self.deleted.append(item.item_id)
        return True


class TempDirTestCase(unittest.TestCase):
    """A test with its own temp folder, and quiet logs"""

    def setUp(self):
        # Keep log output out of the test run (Python's last-resort handler prints warnings)
        if not LOGGER.handlers:
            LOGGER.addHandler(logging.NullHandler())
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write(self, name, text):
        """Write a file in the temp folder and return its path"""

        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
        return path

    def read(self, name):
        """Read a file from the temp folder"""

        with open(os.path.join(self.tmp, name), encoding="utf-8") as file:
            return file.read()
