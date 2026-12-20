"""Logging: the plexorcist logger, a rotating log file, and secret redaction"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

LOGGER = logging.getLogger("plexorcist")
LOG_FILE_NAME = "plexorcist.log"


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


REDACTOR = SecretRedactor()


def setup_logging(log_dir, verbose=False):
    """Log to a rotating file, and to stderr (warnings only unless verbose)"""

    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    for handler in list(LOGGER.handlers):
        LOGGER.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setLevel(logging.INFO if verbose else logging.WARNING)
    console_handler.setFormatter(logging.Formatter("%(message)s"))
    handlers = [console_handler]

    log_path = os.path.join(log_dir, LOG_FILE_NAME)
    file_error = None
    try:
        file_handler = RotatingFileHandler(
            log_path, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8"
        )
    except OSError as err:
        file_handler, file_error = None, err
    else:
        file_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
            )
        )
        handlers.append(file_handler)

    for handler in handlers:
        handler.addFilter(REDACTOR)
        LOGGER.addHandler(handler)

    if file_error:
        LOGGER.warning("Cannot write the log file %s: %s", log_path, file_error)


def warn_if_readable_by_others(path):
    """Warn when the config file (which holds secrets) is readable by other users"""

    if os.name == "nt":  # Windows has no POSIX permission bits to check
        return
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return
    if mode & 0o077:
        LOGGER.warning(
            "%s can be read by other users and contains secrets: run 'chmod 600 %s'",
            path,
            path,
        )
