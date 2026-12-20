"""The CSV report: one row per run"""

import csv
import os
from datetime import datetime

from exorcist.log import LOGGER

REPORT_FILE_NAME = "report.csv"
LEGACY_REPORT_FILE_NAME = "plexorcist_report.csv"  # 1.x name: renamed on first write
FIELDS = ("Timestamp", "Number of Shows Deleted", "GB of Space Reclaimed")


def append_report(path, removed, reclaimed_gb, now=None):
    """Append a row to the report, creating it with a header row if needed

    Raises:
        OSError: If the report can't be written
    """

    legacy_path = os.path.join(os.path.dirname(path), LEGACY_REPORT_FILE_NAME)
    if not os.path.exists(path) and os.path.isfile(legacy_path):
        os.replace(legacy_path, path)  # Keep the history of 1.x runs
        LOGGER.info("Renamed the report %s to %s", legacy_path, path)

    is_new = not os.path.isfile(path)
    with open(path, "a", newline="", encoding="utf-8") as report_file:
        writer = csv.writer(report_file)
        if is_new:
            writer.writerow(FIELDS)
        writer.writerow(
            [(now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S"), removed, reclaimed_gb]
        )
    LOGGER.info("Report file has been updated with new values!")
