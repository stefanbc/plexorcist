"""Plex Media Server"""

from exorcist.log import LOGGER
from exorcist.providers.base import (
    Library,
    MediaItem,
    MediaProvider,
    as_int,
    collect_pages,
    dicts,
    path_segment,
)


class PlexProvider(MediaProvider):
    """Plex, through its HTTP API with JSON responses"""

    name = "plex"
    label = "Plex"
    default_url = "http://localhost:32400"
    token_key = "token"
    token_label = "Plex token"
    token_help = (
        "https://support.plex.tv/articles/"
        "204059436-finding-an-authentication-token-x-plex-token/"
    )

    LIBRARY_TYPES = frozenset({"movie", "show"})
    # allLeaves returns every leaf of a library: music tracks or photos must
    # never be deleted, even if someone lists such a library
    ITEM_TYPES = frozenset({"movie", "episode"})

    def auth_headers(self):
        return {"X-Plex-Token": self.server.token}

    def _container(self, path, **kwargs):
        """The MediaContainer of a response, or None on failure"""

        data = self.get_json(path, **kwargs)
        if data is None:
            return None
        container = data.get("MediaContainer") if isinstance(data, dict) else None
        if not isinstance(container, dict):
            LOGGER.error("Plex sent an unexpected response for %s", path)
            return None
        return container

    def list_libraries(self):
        container = self._container("/library/sections")
        if container is None:
            return None
        return [
            Library(library_id=str(section["key"]), name=str(section.get("title", "")))
            for section in dicts(container.get("Directory"))
            if section.get("type") in self.LIBRARY_TYPES and section.get("key") is not None
        ]

    def fetch_watched(self, library):
        path = f"/library/sections/{path_segment(library.library_id)}/allLeaves"

        def fetch_page(start):
            container = self._container(
                path,
                params={"viewCount>>": 0},
                headers={
                    "X-Plex-Container-Start": str(start),
                    "X-Plex-Container-Size": str(self.page_size),
                },
            )
            if container is None:
                return None
            return dicts(container.get("Metadata")), as_int(container.get("totalSize"))

        raw_items = collect_pages(fetch_page, lambda item: item.get("ratingKey"), self.page_size)
        if raw_items is None:
            return None
        return [item for item in map(self.to_item, raw_items) if item is not None]

    def to_item(self, metadata):
        """A MediaItem from Plex metadata, or None if it isn't a movie or episode"""

        rating_key = metadata.get("ratingKey")
        if metadata.get("type") not in self.ITEM_TYPES or rating_key in (None, ""):
            return None
        size = sum(
            as_int(part.get("size"))
            for media in dicts(metadata.get("Media"))
            for part in dicts(media.get("Part"))
        )
        return MediaItem(
            item_id=str(rating_key),
            title=str(metadata.get("title") or ""),
            series=str(metadata.get("grandparentTitle") or ""),
            watched=as_int(metadata.get("viewCount")) >= 1,
            last_watched=as_int(metadata.get("lastViewedAt")),
            size_bytes=size,
        )

    def delete(self, item):
        response = self.request("delete", f"/library/metadata/{path_segment(item.item_id)}")
        return response is not None
