"""Utilities: HTTP requests, CSV reports and log redaction"""

import csv
import logging
import os
from datetime import datetime

import requests

LOGGER = logging.getLogger("plexorcist")


class Utils:
    """Utilities class"""

    def __init__(self, timeout=30):
        """Init method for the utilities class

        Args:
            timeout (int): Seconds to wait for each HTTP request
        """

        # Get the current date time
        self.current_datetime = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.timeout = timeout

        # Reuse one connection pool for every request in a run
        self.session = requests.Session()

    def write_to_csv(self, num_deleted, gb_reclaimed, csv_path):
        """Writes data to a CSV file"""

        # Create the header row if the file doesn't exist
        file_exists = os.path.isfile(csv_path)
        fieldnames = ["Timestamp", "Number of Shows Deleted", "GB of Space Reclaimed"]

        with open(csv_path, "a", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            if not file_exists:
                writer.writeheader()

            # Write the data row
            writer.writerow(
                {
                    "Timestamp": self.current_datetime,
                    "Number of Shows Deleted": num_deleted,
                    "GB of Space Reclaimed": gb_reclaimed,
                }
            )

        LOGGER.info("Report file has been updated with new values!")

    def make_request(  # pylint: disable=too-many-arguments
        self, url, method="get", headers=None, json=None, *, verify=True
    ):
        """Make an HTTP request

        TLS certificates are verified unless verify=False is passed explicitly.

        Returns:
            requests.Response | None: The response, or None if the request failed
        """

        try:
            response = self.session.request(
                method.upper(),
                url,
                headers=headers,
                json=json,
                timeout=self.timeout,
                verify=verify,
            )
            response.raise_for_status()
            return response
        except requests.exceptions.RequestException as err:
            LOGGER.error("Request failed: %s", err)
            return None


class SecretRedactor(logging.Filter):
    """Logging filter that masks known secrets in every log record"""

    def __init__(self):
        super().__init__()
        self.secrets = set()

    def add(self, *secrets):
        """Register secrets to mask (empty values are ignored)"""

        self.secrets.update(secret for secret in secrets if secret)

    def filter(self, record):
        if self.secrets:
            message = record.getMessage()
            # Replace longest secrets first so a secret containing another is fully hidden
            for secret in sorted(self.secrets, key=len, reverse=True):
                message = message.replace(secret, "***")
            record.msg = message
            record.args = ()
        return True
