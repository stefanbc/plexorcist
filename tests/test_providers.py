"""Tests for the Plex and Emby providers (the HTTP layer is mocked)"""

import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from exorcist.providers import PROVIDERS, Library, ServerConfig
from exorcist.providers.base import collect_pages, library_reference, match_library
from exorcist.providers.emby import EmbyProvider, parse_date
from exorcist.providers.plex import PlexProvider
from tests.helpers import response


def plex(responses=None, verify_ssl=True):
    """A PlexProvider whose http.request returns responses in order"""

    http = MagicMock()
    if responses is not None:
        http.request.side_effect = list(responses)
    server = ServerConfig(url="http://plex.local:32400", token="abc123", verify_ssl=verify_ssl)
    return PlexProvider(server, http)


def emby(responses=None):
    """An EmbyProvider whose http.request returns responses in order"""

    http = MagicMock()
    if responses is not None:
        http.request.side_effect = list(responses)
    server = ServerConfig(url="http://emby.local:8096", token="EMBYKEY", user="alice")
    return EmbyProvider(server, http)


def plex_container(**fields):
    """A Plex JSON response"""

    return response({"MediaContainer": fields})


def plex_video(key, kind="movie", **fields):
    """Plex metadata for one video"""

    return {"ratingKey": key, "type": kind, "title": f"t{key}", "viewCount": 1, **fields}


class TestLibraryMatching(unittest.TestCase):
    """match_library and library_reference, shared by the engine and the wizard"""

    def test_reference_is_the_name_unless_ambiguous(self):
        """A name is written only when it can't mean another library"""

        movies, two, other = Library("1", "Movies"), Library("7", "2"), Library("2", "Kids")
        dupe_a, dupe_b = Library("8", "Films"), Library("9", "films")
        libraries = [movies, two, other, dupe_a, dupe_b]
        self.assertEqual(library_reference(movies, libraries), "Movies")
        self.assertEqual(library_reference(two, libraries), "7")  # "2" is Kids' id
        self.assertEqual(library_reference(dupe_a, libraries), "8")
        self.assertEqual(library_reference(dupe_b, libraries), "9")
        for library in libraries:
            reference = library_reference(library, libraries)
            self.assertEqual(match_library(reference, libraries), [library])


class TestRegistry(unittest.TestCase):
    """Every provider declares what the config and wizard need"""

    def test_attributes(self):
        """Names match their registry keys and nothing is left blank"""

        for name, provider in PROVIDERS.items():
            with self.subTest(provider=name):
                self.assertEqual(provider.name, name)
                for attribute in ("label", "default_url", "token_key", "token_label", "token_help"):
                    self.assertTrue(getattr(provider, attribute))


class TestPaging(unittest.TestCase):
    """collect_pages"""

    def test_pages_until_total(self):
        """Pages are requested until total is reached"""

        pages = {0: ([{"id": 0}, {"id": 1}], 3), 2: ([{"id": 2}], 3)}
        items = collect_pages(pages.get, lambda entry: entry["id"], page_size=2)
        self.assertEqual([entry["id"] for entry in items], [0, 1, 2])

    def test_server_ignoring_paging_does_not_loop(self):
        """If the server sends the same full page again, fetching stops"""

        fetch = MagicMock(return_value=([{"id": 1}, {"id": 2}], 0))
        items = collect_pages(fetch, lambda entry: entry["id"], page_size=2)
        self.assertEqual(len(items), 2)
        self.assertEqual(fetch.call_count, 2)

    def test_failed_page(self):
        """One failed page fails the whole library"""

        pages = iter([([{"id": 1}], 0), None])
        self.assertIsNone(collect_pages(lambda _: next(pages), lambda e: e["id"], page_size=1))


class TestPlex(unittest.TestCase):
    """PlexProvider"""

    def test_list_libraries(self):
        """Only movie and show libraries are offered"""

        provider = plex([plex_container(Directory=[
            {"key": "1", "title": "Movies", "type": "movie"},
            {"key": "2", "title": "TV Shows", "type": "show"},
            {"key": "3", "title": "Music", "type": "artist"},
        ])])
        self.assertEqual(
            provider.list_libraries(), [Library("1", "Movies"), Library("2", "TV Shows")]
        )
        call = provider.http.request.call_args
        self.assertEqual(call.args, ("get", "http://plex.local:32400/library/sections"))
        self.assertEqual(call.kwargs["headers"]["X-Plex-Token"], "abc123")
        self.assertEqual(call.kwargs["headers"]["Accept"], "application/json")

    def test_bad_responses_are_failures(self):
        """Invalid JSON or an unexpected shape is a failure, never an empty server"""

        for bad in (response(ValueError("not json")), response([]), response({"x": 1})):
            provider = plex([bad])
            with self.subTest(bad=bad), self.assertLogs("plexorcist", level="ERROR"):
                self.assertIsNone(provider.list_libraries())
        self.assertIsNone(plex([None]).list_libraries())  # The client logged the failure

    def test_fetch_watched(self):
        """Videos become MediaItems; server-side filter and paging headers are sent"""

        provider = plex([plex_container(totalSize=2, Metadata=[
            plex_video("10", lastViewedAt=500, Media=[
                {"Part": [{"size": 1024}, {"size": 1024}]}, {"Part": [{"size": 2048}]}
            ]),
            plex_video("11", kind="episode", grandparentTitle="Show", viewCount=0),
        ])])
        items = provider.fetch_watched(Library("7", "Movies"))

        self.assertEqual([i.item_id for i in items], ["10", "11"])
        self.assertEqual(items[0].size_bytes, 4096)
        self.assertEqual(items[0].last_watched, 500)
        self.assertTrue(items[0].watched)
        self.assertFalse(items[1].watched)  # The real watched state, whatever was asked for
        self.assertEqual(items[1].display_title, "Show - t11")
        call = provider.http.request.call_args
        self.assertEqual(call.args[1], "http://plex.local:32400/library/sections/7/allLeaves")
        self.assertEqual(call.kwargs["params"], {"viewCount>>": 0})
        self.assertEqual(call.kwargs["headers"]["X-Plex-Container-Start"], "0")

    def test_music_and_photos_are_never_items(self):
        """allLeaves of a music library returns tracks: they must not be deleted"""

        provider = plex([plex_container(Metadata=[
            plex_video("1", kind="track"), plex_video("2", kind="photo"), {"type": "movie"},
        ])])
        self.assertEqual(provider.fetch_watched(Library("3", "Music")), [])

    def test_empty_library(self):
        """A library with no videos is an empty list"""

        self.assertEqual(plex([plex_container(size=0)]).fetch_watched(Library("1", "M")), [])

    def test_paging(self):
        """Large libraries are fetched page by page"""

        provider = plex([
            plex_container(totalSize=3, Metadata=[plex_video("1"), plex_video("2")]),
            plex_container(totalSize=3, Metadata=[plex_video("3")]),
        ])
        provider.page_size = 2
        self.assertEqual(len(provider.fetch_watched(Library("1", "M"))), 3)
        starts = [c.kwargs["headers"]["X-Plex-Container-Start"]
                  for c in provider.http.request.call_args_list]
        self.assertEqual(starts, ["0", "2"])

    def test_delete(self):
        """DELETE /library/metadata/<ratingKey>, with the id quoted"""

        provider = plex([response(), None])
        self.assertTrue(provider.delete(provider.to_item(plex_video("42"))))
        self.assertEqual(
            provider.http.request.call_args.args,
            ("delete", "http://plex.local:32400/library/metadata/42"),
        )
        self.assertFalse(provider.delete(provider.to_item(plex_video("../../x"))))
        self.assertTrue(provider.http.request.call_args.args[1].endswith("/metadata/..%2F..%2Fx"))

    def test_failed_pages(self):
        """A failed or malformed page fails the whole library, never an empty one"""

        self.assertIsNone(plex([None]).fetch_watched(Library("1", "M")))
        provider = plex([plex_container(Metadata=[plex_video("1"), plex_video("2")]), None])
        provider.page_size = 2
        self.assertIsNone(provider.fetch_watched(Library("1", "M")))

    def test_defaults_for_optional_steps(self):
        """Plex needs no preparation and has no user choice"""

        self.assertTrue(plex().prepare())
        self.assertEqual(plex().list_users(), [])

    def test_verify_ssl(self):
        """verify_ssl applies to Plex requests"""

        provider = plex([plex_container()], verify_ssl=False)
        provider.list_libraries()
        self.assertIs(provider.http.request.call_args.kwargs["verify"], False)


class TestEmby(unittest.TestCase):
    """EmbyProvider"""

    USERS = response({"Items": [{"Id": "u1", "Name": "Alice"}, {"Id": "u2", "Name": "Bob"}]})

    def test_prepare_finds_user_by_name_or_id(self):
        """The user is matched by name (ignoring case) or id"""

        provider = emby([self.USERS])
        self.assertTrue(provider.prepare())
        self.assertEqual(provider.user_id, "u1")
        self.assertEqual(provider.http.request.call_args.args[1],
                         "http://emby.local:8096/emby/Users/Query")
        self.assertEqual(provider.http.request.call_args.kwargs["headers"]["X-Emby-Token"],
                         "EMBYKEY")

    def test_unknown_user(self):
        """An unknown user stops the run and lists the users"""

        provider = emby([self.USERS])
        provider.server = ServerConfig(url="http://e:8096", token="K", user="Carol")
        with self.assertLogs("plexorcist", level="ERROR") as logs:
            self.assertFalse(provider.prepare())
        self.assertIn("Alice, Bob", logs.output[0])

    def test_list_users_accepts_plain_list(self):
        """Older servers return a plain list"""

        provider = emby([response([{"Id": "u1", "Name": "Alice"}])])
        self.assertEqual(provider.list_users()[0].name, "Alice")

    def test_url_with_emby_suffix(self):
        """A configured URL ending in /emby doesn't get a second one"""

        provider = emby()
        provider.server = ServerConfig(url="https://x.example/emby")
        self.assertEqual(provider.api_url("/Items/1"), "https://x.example/emby/Items/1")

    def test_list_libraries(self):
        """Music and other non-video libraries are left out"""

        provider = emby([response({"Items": [
            {"Name": "Movies", "ItemId": "3", "CollectionType": "movies"},
            {"Name": "Mixed", "ItemId": "4"},
            {"Name": "Music", "ItemId": "5", "CollectionType": "music"},
        ]})])
        self.assertEqual(provider.list_libraries(), [Library("3", "Movies"), Library("4", "Mixed")])

    def test_fetch_watched(self):
        """Items carry their played state, date, series and size"""

        provider = emby([self.USERS, response({"TotalRecordCount": 3, "Items": [
            {"Id": "a", "Type": "Movie", "Name": "Film", "Size": 2048,
             "UserData": {"Played": True, "LastPlayedDate": "2024-01-05T20:31:12.0000000Z"}},
            {"Id": "b", "Type": "Episode", "Name": "Pilot", "SeriesName": "Lost",
             "MediaSources": [{"Size": 100}, {"Size": 50}], "UserData": {"Played": False}},
            {"Id": "c", "Type": "Audio", "Name": "Song", "UserData": {"Played": True}},
        ]})])
        provider.prepare()
        items = provider.fetch_watched(Library("3", "Movies"))

        self.assertEqual([i.item_id for i in items], ["a", "b"])
        self.assertEqual(items[0].size_bytes, 2048)
        self.assertEqual(
            items[0].last_watched,
            int(datetime(2024, 1, 5, 20, 31, 12, tzinfo=timezone.utc).timestamp()),
        )
        self.assertTrue(items[0].watched)
        self.assertFalse(items[1].watched)
        self.assertEqual((items[1].display_title, items[1].size_bytes), ("Lost - Pilot", 150))
        call = provider.http.request.call_args
        self.assertEqual(call.args[1], "http://emby.local:8096/emby/Users/u1/Items")
        self.assertEqual(call.kwargs["params"]["ParentId"], "3")
        self.assertEqual(call.kwargs["params"]["IsPlayed"], "true")

    def test_server_failures(self):
        """Failed or malformed responses are failures, never empty results"""

        self.assertIsNone(emby([None]).list_users())
        self.assertIsNone(emby([None]).list_libraries())
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertFalse(emby([None]).prepare())
        failed = emby([self.USERS, None])  # The HTTP client logged the failure
        failed.prepare()
        self.assertIsNone(failed.fetch_watched(Library("3", "Movies")))
        malformed = emby([self.USERS, response([1, 2])])
        malformed.prepare()
        with self.assertLogs("plexorcist", level="ERROR"):
            self.assertIsNone(malformed.fetch_watched(Library("3", "Movies")))

    def test_fetch_requires_prepare(self):
        """Fetching without a user is a programming error, not an empty library"""

        with self.assertRaises(RuntimeError):
            emby().fetch_watched(Library("1", "M"))

    def test_delete(self):
        """DELETE /emby/Items/<id>"""

        provider = emby([response()])
        self.assertTrue(provider.delete(provider.to_item(
            {"Id": "a", "Type": "Movie", "UserData": {"Played": True}}
        )))
        self.assertEqual(provider.http.request.call_args.args,
                         ("delete", "http://emby.local:8096/emby/Items/a"))

    def test_parse_date(self):
        """ISO dates with or without fractions and zones; junk is 0"""

        base = int(datetime(2024, 1, 5, 20, 31, 12, tzinfo=timezone.utc).timestamp())
        self.assertEqual(parse_date("2024-01-05T20:31:12Z"), base)
        self.assertEqual(parse_date("2024-01-05T20:31:12"), base)
        self.assertEqual(parse_date("2024-01-05T22:31:12.5+02:00"), base)
        for junk in (None, "", "yesterday", 5, "2024-02-30T20:31:12Z", "2024-01-05T20:31:12+25:00"):
            self.assertEqual(parse_date(junk), 0)


if __name__ == "__main__":
    unittest.main()
