#!/usr/bin/env python3
"""Plexorcist: delete watched videos from Plex or Emby

This file is the command-line entry point; the work happens in exorcist.
"""

__version__ = "1.4.1"

import argparse
import os
import sys

from exorcist import EXIT_CONFIG, EXIT_OK, ConfigError, ConfigNotFoundError, wizard
from exorcist.config import CONFIG_FILE_NAME, find_config, read_config
from exorcist.engine import Cleaner
from exorcist.log import LOGGER, REDACTOR, setup_logging, warn_if_readable_by_others
from exorcist.report import REPORT_FILE_NAME

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(SCRIPT_DIR, CONFIG_FILE_NAME)


def parse_args(argv=None):
    """Define and parse command-line args"""

    parser = argparse.ArgumentParser(
        description="Delete watched videos from your Plex or Emby libraries.",
        epilog="Exit codes: 0 success, 1 something failed, 2 configuration problem.",
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--config", action="store_true", help="set up or change the config, step by step"
    )
    actions.add_argument(
        "--check",
        action="store_true",
        help="check the config and the connection to the server, deleting nothing",
    )
    actions.add_argument(
        "--dry-run",
        action="store_true",
        help="list what would be deleted without deleting anything",
    )
    actions.add_argument(
        "--version", action="store_true", help="print the installed version"
    )
    parser.add_argument(
        "--config-file",
        default=os.environ.get("PLEXORCIST_CONFIG", DEFAULT_CONFIG_PATH),
        help=f"path to the config file (default: $PLEXORCIST_CONFIG or {CONFIG_FILE_NAME} "
        "next to this script). The log and report are written next to it",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="also print the log to stderr"
    )
    return parser.parse_args(argv)


def main(argv=None):
    """Command-line entry point

    Exit codes: 0 success, 1 some requests or deletions failed, 2 config error.
    """

    args = parse_args(argv)

    if args.version:
        print(f"Verily, the current installed version is: {__version__}")
        return EXIT_OK

    requested_path = os.path.abspath(args.config_file)
    setup_logging(
        os.path.dirname(requested_path), verbose=args.verbose or args.dry_run or args.check
    )
    if args.config:
        return wizard.run(requested_path)
    return run(args, requested_path)


def run(args, requested_path):
    """Load the config, then clean up (or --dry-run, or --check)

    Returns:
        int: The process exit code
    """

    # Never prompt when unattended (cron); in a terminal, offer setup instead of failing
    can_offer_setup = sys.stdin.isatty() and not args.check
    try:
        config_path = find_config(requested_path)
        config = read_config(config_path)
    except ConfigNotFoundError as err:
        if can_offer_setup:
            return wizard.run(requested_path)
        LOGGER.error(err)
        return EXIT_CONFIG
    except ConfigError as err:
        LOGGER.error(err)
        return EXIT_CONFIG

    REDACTOR.add(*config.secrets())
    warn_if_readable_by_others(config_path)
    if config.missing_settings() and can_offer_setup:
        return wizard.run(config_path)

    plexorcist = Cleaner(
        config,
        dry_run=args.dry_run,
        report_path=os.path.join(os.path.dirname(config_path), REPORT_FILE_NAME),
    )
    return plexorcist.check() if args.check else plexorcist.run()


if __name__ == "__main__":
    sys.exit(main())
