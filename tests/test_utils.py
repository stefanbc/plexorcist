"""Tests for the utilities module"""

import logging
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock

import requests

from plexorcist_utils import utils


class TestUtils(unittest.TestCase):
    """Test class for Utils"""

    def setUp(self):
        self.utils = utils.Utils(timeout=5)
        self.utils.session = MagicMock()

    def test_write_to_csv(self):
        """Header is written once, rows are appended"""

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        csv_path = os.path.join(tmp, "report.csv")

        self.utils.write_to_csv(5, 10.5, csv_path)
        self.utils.write_to_csv(1, 2.0, csv_path)

        with open(csv_path, "r", encoding="utf-8") as csv_file:
            lines = csv_file.read().splitlines()

        self.assertEqual(
            lines[0], "Timestamp,Number of Shows Deleted,GB of Space Reclaimed"
        )
        self.assertEqual(lines[1], f"{self.utils.current_datetime},5,10.5")
        self.assertEqual(len(lines), 3)

    def test_make_request_success(self):
        """The session is called with method, timeout and verify"""

        mock_response = MagicMock()
        self.utils.session.request.return_value = mock_response

        result = self.utils.make_request(
            url="http://example.com", method="delete", headers={"A": "b"}, verify=False
        )

        self.assertIs(result, mock_response)
        self.utils.session.request.assert_called_once_with(
            "DELETE",
            "http://example.com",
            headers={"A": "b"},
            json=None,
            timeout=5,
            verify=False,
        )

    def test_make_request_verifies_tls_by_default(self):
        """Certificates are checked unless a caller opts out"""

        self.utils.make_request(url="https://api.pushbullet.com")
        self.assertIs(self.utils.session.request.call_args.kwargs["verify"], True)

    def test_make_request_http_error(self):
        """An HTTP error status returns None"""

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError("404")
        self.utils.session.request.return_value = mock_response

        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertIsNone(self.utils.make_request(url="http://example.com"))

    def test_make_request_connection_error(self):
        """A connection error returns None"""

        self.utils.session.request.side_effect = requests.exceptions.ConnectionError("x")

        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertIsNone(self.utils.make_request(url="http://example.com"))


class TestSecretRedactor(unittest.TestCase):
    """Test class for SecretRedactor"""

    def test_masks_secrets_in_args(self):
        """Secrets passed as format args are masked too"""

        redactor = utils.SecretRedactor()
        redactor.add("TOKEN", "", None, "TOKEN-LONGER")
        record = logging.LogRecord(
            "x", logging.ERROR, "", 0, "url %s", ("a/TOKEN-LONGER/TOKEN",), None
        )

        self.assertTrue(redactor.filter(record))
        self.assertEqual(record.getMessage(), "url a/***/***")


if __name__ == "__main__":
    unittest.main()
