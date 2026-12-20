"""The cleanup run: fetch -> filter -> whitelist -> delete -> report -> notify

Nothing here knows which media server it talks to: the provider turns the
server's API into Library and MediaItem objects.
"""

from exorcist import EXIT_CONFIG, EXIT_ERRORS, EXIT_OK
from exorcist.config import parse_older_than
from exorcist.http_client import HttpClient
from exorcist.log import LOGGER
from exorcist.notify import send_notifications
from exorcist.providers import PROVIDERS, create_provider
from exorcist.report import append_report

BYTES_PER_GB = 1024**3


class Cleaner:
    """Deletes watched videos from the configured libraries of one media server"""

    def __init__(self, config, *, http=None, provider=None, dry_run=False, report_path=None):
        """
        Args:
            config (Config): A validated config
            http (HttpClient): Optional; built from the config when omitted
            provider (MediaProvider): Optional; built from the config when omitted
            dry_run (bool): Only log what would be deleted
            report_path (str): The CSV report; None writes no report
        """

        self.config = config
        self.dry_run = dry_run
        self.report_path = report_path
        self.errors = 0
        self.http = http or HttpClient(timeout=config.timeout)
        self.provider = provider or create_provider(config.provider, config.server, self.http)
        self.whitelist = {title.casefold() for title in config.whitelist}

    @property
    def label(self):
        """The media server's name, for people"""

        return PROVIDERS[self.config.provider].label

    def run(self):
        """Run the cleanup

        Returns:
            int: The process exit code
        """

        if not self._has_required_settings():
            return EXIT_CONFIG
        libraries = self.connect()
        if libraries is None:
            return EXIT_ERRORS

        cutoff = parse_older_than(self.config.older_than)
        removed = []
        for library in libraries:
            items = self.provider.fetch_watched(library)
            if items is None:
                LOGGER.error("Could not read the library %r from %s", library.name, self.label)
                self.errors += 1
                continue
            removed += self.remove(self.select(items, cutoff))

        self.finish(removed)
        return EXIT_ERRORS if self.errors else EXIT_OK

    def check(self):
        """Check the config and the connection without deleting anything

        Returns:
            int: The process exit code
        """

        if not self._has_required_settings():
            return EXIT_CONFIG
        LOGGER.info("Config is valid. Connecting to %s at %s", self.label, self.config.server.url)
        libraries = self.connect()
        if libraries is None:
            return EXIT_ERRORS
        LOGGER.info(
            "Connected to %s. Libraries to clean: %s",
            self.label,
            ", ".join(library.name for library in libraries) or "none",
        )
        return EXIT_ERRORS if self.errors else EXIT_OK

    def _has_required_settings(self):
        missing = self.config.missing_settings()
        if missing:
            LOGGER.error(
                "Not set up yet: %s missing. Run 'plexorcist.py --config' to set it up.",
                ", ".join(missing),
            )
        return not missing

    def connect(self):
        """Sign in and find the configured libraries

        Returns:
            list[Library] | None: The libraries found, or None if the server failed
        """

        if not self.provider.prepare():
            self.errors += 1
            return None
        available = self.provider.list_libraries()
        if available is None:
            LOGGER.error("Could not read the list of libraries from %s", self.label)
            self.errors += 1
            return None
        return self.resolve_libraries(available)

    def resolve_libraries(self, available):
        """Match the configured libraries (ids or names, ignoring case) to the server's

        Unknown or ambiguous names are logged, counted as errors and skipped.
        """

        chosen = []
        for wanted in self.config.libraries:
            matches = [library for library in available if library.library_id == wanted]
            matches = matches or [
                library for library in available if library.name.casefold() == wanted.casefold()
            ]
            if len(matches) != 1:
                problem = "matches several libraries: use its id" if matches else "was not found"
                LOGGER.error(
                    "Library %r %s on %s. Libraries there: %s",
                    wanted,
                    problem,
                    self.label,
                    ", ".join(f"{lib.name} (id {lib.library_id})" for lib in available) or "none",
                )
                self.errors += 1
            elif matches[0] not in chosen:
                chosen.append(matches[0])
        return chosen

    def select(self, items, cutoff):
        """The items to delete: watched, last watched before cutoff (0: any time), not whitelisted

        This client-side check runs on every item, whatever the server was asked for.
        """

        def old_enough(item):
            return cutoff == 0 or 0 < item.last_watched <= cutoff

        return [
            item
            for item in items
            if item.watched and old_enough(item) and not self.is_whitelisted(item)
        ]

    def is_whitelisted(self, item):
        """Is the movie, the series or 'Series - Episode' on the whitelist (ignoring case)?"""

        candidates = (item.title, item.series, item.display_title)
        if any(candidate and candidate.casefold() in self.whitelist for candidate in candidates):
            LOGGER.info(self.config.message("whitelisted", item.display_title))
            return True
        return False

    def remove(self, items):
        """Delete the items (or only log them in a dry run)

        Returns:
            list[MediaItem]: The items the server confirmed as deleted
        """

        removed = []
        for item in items:
            if self.dry_run:
                LOGGER.info(self.config.message("dry_run", item.display_title))
                removed.append(item)
            elif self.provider.delete(item):
                removed.append(item)
            else:
                LOGGER.error(self.config.message("delete_failed", item.display_title))
                self.errors += 1
        return removed

    def finish(self, removed):
        """Log, report and notify what this run deleted"""

        reclaimed_gb = round(sum(item.size_bytes for item in removed) / BYTES_PER_GB, 2)
        titles = [item.display_title for item in removed]

        if self.dry_run:
            LOGGER.info(self.config.message("dry_run_summary", len(titles), reclaimed_gb))
            return

        summary = self.config.message("removed", len(titles), reclaimed_gb)
        if titles:
            LOGGER.info("%s\n%s", summary, "\n".join(titles))
        else:
            LOGGER.info(self.config.message("no_videos"))

        if self.report_path:
            try:
                append_report(self.report_path, len(titles), reclaimed_gb)
            except OSError as err:
                LOGGER.error("Cannot write the report %s: %s", self.report_path, err)
                self.errors += 1

        if titles:
            self.errors += send_notifications(
                self.http, self.config, f"{summary}\n" + "\n".join(titles)
            )
