"""Tests for the HTTP client and log redaction"""

import logging
import unittest
from unittest.mock import MagicMock

import requests

from exorcist.http_client import HttpClient
from exorcist.log import SecretRedactor


class TestHttpClient(unittest.TestCase):
    """HttpClient.request"""

    def setUp(self):
        self.client = HttpClient(timeout=5)
        self.client.session = MagicMock()
        self.response = MagicMock(is_redirect=False)
        self.client.session.request.return_value = self.response

    def test_success(self):
        """The session gets the method, timeout and verify, and never follows redirects"""

        result = self.client.request(
            "delete", "http://example.com", headers={"A": "b"}, verify=False
        )

        self.assertIs(result, self.response)
        self.client.session.request.assert_called_once_with(
            "DELETE",
            "http://example.com",
            headers={"A": "b"},
            params=None,
            json=None,
            timeout=5,
            verify=False,
            allow_redirects=False,
        )

    def test_verifies_tls_by_default(self):
        """Certificates are checked unless a caller opts out"""

        self.client.request("get", "https://api.pushbullet.com")
        self.assertIs(self.client.session.request.call_args.kwargs["verify"], True)

    def test_redirect_is_a_failure(self):
        """A redirect would carry the token elsewhere: it is reported, not followed"""

        self.response.is_redirect = True
        self.response.headers = {"Location": "https://elsewhere"}
        with self.assertLogs("plexorcist", level="ERROR") as logs:
            self.assertIsNone(self.client.request("get", "http://example.com"))
        self.assertIn("https://elsewhere", logs.output[0])

    def test_http_error(self):
        """An HTTP error status returns None"""

        self.response.raise_for_status.side_effect = requests.exceptions.HTTPError("404")
        self.response.status_code = 404
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertIsNone(self.client.request("get", "http://example.com"))

    def test_unauthorized_hint(self):
        """A 401 says where to look"""

        self.response.raise_for_status.side_effect = requests.exceptions.HTTPError("401")
        self.response.status_code = 401
        with self.assertLogs("plexorcist", level="ERROR") as logs:
            self.client.request("get", "http://example.com")
        self.assertIn("check the token", logs.output[0])

    def test_connection_error(self):
        """A connection error returns None"""

        self.client.session.request.side_effect = requests.exceptions.ConnectionError("x")
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertIsNone(self.client.request("get", "http://example.com"))

    def test_only_reads_are_retried(self):
        """Retries are mounted for GET only: a DELETE must never run twice"""

        retries = HttpClient().session.get_adapter("https://x").max_retries
        self.assertEqual(retries.allowed_methods, frozenset({"GET"}))
        self.assertGreater(retries.total, 0)


class TestSecretRedactor(unittest.TestCase):
    """SecretRedactor"""

    def test_masks_secrets_in_args(self):
        """Secrets passed as format args are masked too, longest first"""

        redactor = SecretRedactor()
        redactor.add("TOKEN", "", None, "TOKEN-LONGER")
        record = logging.LogRecord(
            "x", logging.ERROR, "", 0, "url %s", ("a/TOKEN-LONGER/TOKEN",), None
        )

        self.assertTrue(redactor.filter(record))
        self.assertEqual(record.getMessage(), "url a/***/***")


if __name__ == "__main__":
    unittest.main()
