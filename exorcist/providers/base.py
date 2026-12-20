"""The interface every media server provider implements, and the data it returns

A provider turns one server's API into Library and MediaItem objects. Everything
that decides what gets deleted lives in the engine and works the same for all
providers, so a provider only has to:

    list_libraries()        the libraries that can hold movies or episodes
    fetch_watched(library)  the watched movies and episodes in one library
    delete(item)            delete one item; True only if the server confirmed it
    prepare()               optional one-time setup before a run (Emby: find the user)
"""

import urllib.parse
from abc import ABC, abstractmethod
from dataclasses import dataclass

from exorcist.log import LOGGER

PAGE_SIZE = 500


@dataclass(frozen=True)
class ServerConfig:
    """How to reach and sign in to one media server"""

    url: str
    token: str = ""
    verify_ssl: bool = True
    user: str = ""  # Only for providers with needs_user (Emby)


@dataclass(frozen=True)
class Library:
    """A library on the server"""

    library_id: str
    name: str


@dataclass(frozen=True)
class User:
    """A user account on the server"""

    user_id: str
    name: str


@dataclass(frozen=True)
class MediaItem:  # pylint: disable=too-many-instance-attributes
    """A movie or an episode, the same shape for every provider"""

    item_id: str
    title: str
    series: str = ""  # Empty for movies
    watched: bool = False
    last_watched: int = 0  # Unix time, 0 when unknown
    size_bytes: int = 0

    @property
    def display_title(self):
        """'Series - Episode' for episodes, the title for movies"""

        return f"{self.series} - {self.title}" if self.series else self.title


class MediaProvider(ABC):
    """Base class for media server providers

    Subclasses set the class attributes below, which the config file, the
    setup wizard and the log messages use, and implement the abstract methods.
    """

    name = ""  # The value of 'provider' in the config file
    label = ""  # Shown to people
    default_url = ""
    token_key = "token"  # The config key that holds the secret
    token_label = "token"
    token_help = ""  # Where to find the token
    needs_user = False  # Watched status is per user and the token has no user
    page_size = PAGE_SIZE

    def __init__(self, server, http):
        """
        Args:
            server (ServerConfig): Where the server is and how to sign in
            http (HttpClient): The shared HTTP client
        """

        self.server = server
        self.http = http

    @abstractmethod
    def auth_headers(self):
        """Headers that sign a request in"""

    def api_url(self, path):
        """The full URL of an API path"""

        return self.server.url + path

    def request(self, method, path, *, params=None, headers=None):
        """Call the server's API; verify_ssl applies to this server only

        Returns:
            requests.Response | None: The response, or None if the request failed
        """

        return self.http.request(
            method,
            self.api_url(path),
            headers={**self.auth_headers(), "Accept": "application/json", **(headers or {})},
            params=params,
            verify=self.server.verify_ssl,
        )

    def get_json(self, path, *, params=None, headers=None):
        """GET an API path and decode its JSON

        Returns:
            dict | list | None: The data, or None if the request failed or the
            response is not JSON. Callers treat None as a failure, never as empty.
        """

        response = self.request("get", path, params=params, headers=headers)
        if response is None:
            return None
        try:
            return response.json()
        except ValueError:
            LOGGER.error("%s sent a response that is not valid JSON for %s", self.label, path)
            return None

    def prepare(self):
        """Get ready for a run. Returns False (after logging why) if it can't"""

        return True

    def list_users(self):
        """The server's users, for providers with needs_user

        Returns:
            list[User] | None: The users, or None if the request failed
        """

        return []

    @abstractmethod
    def list_libraries(self):
        """The libraries that can hold movies or episodes

        Returns:
            list[Library] | None: The libraries, or None if the request failed
        """

    @abstractmethod
    def fetch_watched(self, library):
        """The watched movies and episodes of a library

        The engine checks each item again, so a server-side filter is only an
        optimization: items must carry their real watched state.

        Returns:
            list[MediaItem] | None: The items, or None if a request failed
        """

    @abstractmethod
    def delete(self, item):
        """Delete an item

        Returns:
            bool: True only if the server confirmed the deletion
        """


def match_library(wanted, libraries):
    """The libraries a configured entry means: an exact id, otherwise names ignoring case

    The engine uses exactly one match and skips an entry with none or several.
    """

    by_id = [library for library in libraries if library.library_id == wanted]
    return by_id or [
        library for library in libraries if library.name.casefold() == wanted.casefold()
    ]


def library_reference(library, libraries):
    """How to write a library in the config: its name, unless that could mean another one"""

    if match_library(library.name, libraries) == [library]:
        return library.name
    return library.library_id


def path_segment(value):
    """Quote an id for use in a URL path, so a bad id can't change the path"""

    return urllib.parse.quote(str(value), safe="")


def as_int(value):
    """An int, or 0 when the value is missing or not a whole number"""

    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def dicts(value):
    """The dicts in a JSON list (anything else is ignored)"""

    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def collect_pages(fetch_page, item_key, page_size):
    """Fetch every page of a paged API

    Args:
        fetch_page: Called with the start offset; returns (items, total) or None
        item_key: Returns the id of an item, to drop items a server sends twice
        page_size: The page size requested from the server

    Returns:
        list[dict] | None: All items, or None if a page failed
    """

    items, seen, start = [], set(), 0
    while True:
        page = fetch_page(start)
        if page is None:
            return None
        raw_items, total = page
        new_items = [item for item in raw_items if item_key(item) not in seen]
        seen.update(item_key(item) for item in new_items)
        items.extend(new_items)
        start += len(raw_items)
        # Stop on a short page, when everything was fetched, or if the server
        # ignores paging and sends the same items again
        if len(raw_items) < page_size or not new_items or (total and start >= total):
            return items
