import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import api
from cache import MetadataCache
from providers import NotFound, UpstreamError, just4anime_metadata, page_fields


class MetadataTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "metadata.sqlite3"

    def test_page_data_only_reads_requested_fields(self):
        document = {"nodes": [None, {"type": "data", "data": [
            {"anime": 1, "episodeSources": 20, "error": -1},
            {"anime_id": 2, "anilist_id": 3},
            "one-piece-xamk74",
            21,
        ]}]}
        self.assertEqual(
            page_fields(document, "anime", "error"),
            {"anime": {"anime_id": "one-piece-xamk74", "anilist_id": 21}, "error": None},
        )
        with self.assertRaises(UpstreamError):
            page_fields(document, "episodeSources")

    def test_stale_data_survives_restart_and_provider_failure(self):
        cache = MetadataCache(self.db)
        cache.write("reanime:21", {"anilistId": 21}, -1)

        def rate_limited():
            raise UpstreamError("Rate limited", 30)

        saved, state = MetadataCache(self.db).get("reanime:21", 60, rate_limited)
        self.assertEqual((saved, state), ({"anilistId": 21}, "STALE"))
        with self.assertRaises(UpstreamError):
            cache.get("reanime:22", 60, rate_limited)

    def test_missing_resource_is_cached_briefly(self):
        cache = MetadataCache(self.db)

        def missing():
            raise NotFound

        with self.assertRaises(NotFound):
            cache.get("missing", 60, missing)
        with self.assertRaises(NotFound):
            cache.get("missing", 60, lambda: self.fail("Cache should avoid a second miss."))

    def test_id_details_and_episodes_share_the_provider_request(self):
        app = api.create_app(self.db)
        bundle = {"details": {"anilistId": 21}, "episodes": [{"number": 1}, {"number": 2}]}
        calls = []

        def get(path, query=""):
            response = {}

            def respond(status, headers):
                response.update(status=status, headers=dict(headers))

            body = b"".join(app(
                {"PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": "GET"}, respond,
            ))
            return response, json.loads(body)

        def provider(anilist_id):
            calls.append(anilist_id)
            return bundle

        with patch("catalog.SIMKL_KEY", None), patch.object(api, "just4anime_metadata", side_effect=provider):
            first, details = get("/v1/anime/21")
            second, episodes = get("/v1/anime/21/episodes", "page=2&limit=1")
        self.assertEqual(calls, [21])
        self.assertEqual(first["headers"]["X-Cache"], "MISS")
        self.assertEqual(second["headers"]["X-Cache"], "HIT")
        self.assertEqual(details["data"], {"anilistId": 21})
        self.assertEqual(episodes["data"], [{"number": 2}])
        self.assertFalse(episodes["meta"]["hasNextPage"])

    def test_numeric_lookup_distinguishes_unknown_ids_from_upcoming_titles(self):
        missing = {"success": True, "data": {"id": "999999999", "episodes": []}, "meta": {"resolver": "not_found"}}
        with patch("providers.fetch_json", return_value=missing), self.assertRaises(NotFound):
            just4anime_metadata(999999999)
        upcoming = {"success": True, "data": {"id": "171630", "title": "THE ONE PIECE", "episodes": []}}
        with patch("providers.fetch_json", return_value=upcoming):
            result = just4anime_metadata(171630)
        self.assertEqual(result["details"]["title"]["display"], "THE ONE PIECE")
        self.assertEqual(result["episodes"], [])


if __name__ == "__main__":
    unittest.main()
