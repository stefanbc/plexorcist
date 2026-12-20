"""Emby Server

Emby keeps watched status per user, and API keys belong to no user, so the
config names the user whose watched status counts. API reference:
https://dev.emby.media/doc/restapi/index.html
"""

import re
from datetime import datetime, timedelta, timezone

from exorcist.log import LOGGER
from exorcist.providers.base import (
    Library,
    MediaItem,
    MediaProvider,
    User,
    as_int,
    collect_pages,
    dicts,
    path_segment,
)

ISO_DATE = re.compile(
    r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?"
)


def parse_date(value):
    """Unix time from an Emby date such as 2024-01-05T20:31:12.0000000Z, 0 if unreadable

    An unreadable date counts as unknown, which keeps the item when older_than is set.

    datetime.fromisoformat can't read 7 fractional digits before Python 3.11.
    """

    match = ISO_DATE.fullmatch(value.strip()) if isinstance(value, str) else None
    if not match:
        return 0
    zone = match.group(2) or "Z"  # Emby sends UTC
    try:
        moment = datetime.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S")
        offset = timedelta(0)
        if zone != "Z":
            sign = -1 if zone[0] == "-" else 1
            digits = zone[1:].replace(":", "")
            offset = sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
        return int(moment.replace(tzinfo=timezone(offset)).timestamp())
    except (OverflowError, ValueError):  # Such as February 30, or an offset of +25:00
        return 0


def query_items(data):
    """The entries of a response that is either a list or a {"Items": [...]} result"""

    if isinstance(data, dict):
        data = data.get("Items")
    return dicts(data)


class EmbyProvider(MediaProvider):
    """Emby, through its REST API"""

    name = "emby"
    label = "Emby"
    default_url = "http://localhost:8096"
    token_key = "api_key"
    token_label = "Emby API key"
    token_help = "Emby dashboard > Advanced > API Keys"
    needs_user = True

    # A null collection type is a mixed movies and shows library
    LIBRARY_TYPES = frozenset({"movies", "tvshows", "homevideos", "mixed", None})
    ITEM_TYPES = frozenset({"Movie", "Episode"})

    def __init__(self, server, http):
        super().__init__(server, http)
        self.user_id = None

    def auth_headers(self):
        return {"X-Emby-Token": self.server.token}

    def api_url(self, path):
        # The API lives under /emby; accept a configured URL that already has it
        root = self.server.url
        if not root.lower().endswith("/emby"):
            root += "/emby"
        return root + path

    def list_users(self):
        data = self.get_json("/Users/Query")
        if data is None:
            return None
        return [
            User(user_id=str(user["Id"]), name=str(user.get("Name", "")))
            for user in query_items(data)
            if user.get("Id")
        ]

    def prepare(self):
        """Find the configured user (by name, ignoring case, or by id)"""

        users = self.list_users()
        if users is None:
            LOGGER.error("Could not read the list of users from Emby")
            return False
        wanted = self.server.user.strip()
        for user in users:
            if wanted == user.user_id or wanted.casefold() == user.name.casefold():
                self.user_id = user.user_id
                return True
        LOGGER.error(
            "Emby user %r was not found. Users on this server: %s",
            wanted,
            ", ".join(user.name for user in users) or "none",
        )
        return False

    def list_libraries(self):
        data = self.get_json("/Library/VirtualFolders/Query")
        if data is None:
            return None
        return [
            Library(library_id=str(folder["ItemId"]), name=str(folder.get("Name", "")))
            for folder in query_items(data)
            if folder.get("ItemId") and folder.get("CollectionType") in self.LIBRARY_TYPES
        ]

    def fetch_watched(self, library):
        if self.user_id is None:
            raise RuntimeError("prepare() must succeed before fetch_watched()")
        path = f"/Users/{path_segment(self.user_id)}/Items"

        def fetch_page(start):
            data = self.get_json(
                path,
                params={
                    "ParentId": library.library_id,
                    "Recursive": "true",
                    "IncludeItemTypes": "Movie,Episode",
                    "IsPlayed": "true",
                    "Fields": "MediaSources",
                    "EnableImages": "false",
                    "StartIndex": start,
                    "Limit": self.page_size,
                },
            )
            if not isinstance(data, dict):
                if data is not None:
                    LOGGER.error("Emby sent an unexpected response for %s", path)
                return None
            return dicts(data.get("Items")), as_int(data.get("TotalRecordCount"))

        raw_items = collect_pages(fetch_page, lambda item: item.get("Id"), self.page_size)
        if raw_items is None:
            return None
        return [item for item in map(self.to_item, raw_items) if item is not None]

    def to_item(self, data):
        """A MediaItem from an Emby item, or None if it isn't a movie or episode"""

        if data.get("Type") not in self.ITEM_TYPES or not data.get("Id"):
            return None
        user_data = data.get("UserData") if isinstance(data.get("UserData"), dict) else {}
        size = as_int(data.get("Size")) or sum(
            as_int(source.get("Size")) for source in dicts(data.get("MediaSources"))
        )
        return MediaItem(
            item_id=str(data["Id"]),
            title=str(data.get("Name") or ""),
            series=str(data.get("SeriesName") or "") if data["Type"] == "Episode" else "",
            watched=user_data.get("Played") is True,
            last_watched=parse_date(user_data.get("LastPlayedDate")),
            size_bytes=size,
        )

    def delete(self, item):
        response = self.request("delete", f"/Items/{path_segment(item.item_id)}")
        return response is not None
