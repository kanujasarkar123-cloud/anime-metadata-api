import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import api
import catalog
from cache import MetadataCache
from providers import NotFound, UpstreamError


class GraphQLTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "db"
        self.app = api.create_app(path)
        self.cache = MetadataCache(path)
        self.enterContext(patch("catalog.SIMKL_KEY", None))

    def request(self, path, payload=None):
        body = json.dumps(payload).encode()
        environ = {"PATH_INFO": path, "REQUEST_METHOD": "POST" if payload else "GET",
                   "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body)}
        status = []
        result = self.app(environ, lambda s, headers: status.append(s))
        return int(status[0][:3]), json.loads(b"".join(result))

    def test_compatible_query_variables_alias_fragment_and_relations(self):
        self.cache.write("profile:12", {"id": "12", "status": "Completed", "title": {"english": "Title"},
                         "relations": [{"id": "13", "type": "TV", "relationType": "SEQUEL"}]}, 60)
        query = """query Details($id: Int!) {
          anime: Media(id: $id, type: ANIME) { ...Fields relations { edges { relationType(version: 2) node { id } } } }
        } fragment Fields on Media { id title { english } status }"""
        status, data = self.request("/", {"query": query, "variables": {"id": 12}, "operationName": "Details"})
        self.assertEqual(status, 200)
        self.assertEqual(data, {"data": {"anime": {"id": 12, "status": "FINISHED", "title": {"english": "Title"},
            "relations": {"edges": [{"relationType": "SEQUEL", "node": {"id": 13}}]}}}})

    def test_page_info_before_media_and_summaries_avoid_extra_requests(self):
        response = {"items": [{"id": "1", "title": {"romaji": "Test"}}, {"id": "2", "isAdult": True}],
                    "total": 5, "hasNext": True}
        with patch("catalog.search_page", return_value=response) as lookup, patch("catalog.simkl_details") as simkl:
            status, data = self.request("/graphql", {"query": """query($q:String){Page(page:2,perPage:2){
              pageInfo { total lastPage } media(search:$q,isAdult:false){id simkl{id} title{userPreferred}}
            }}""", "variables": {"q": "Test"}})
        self.assertEqual(status, 200)
        self.assertEqual(data["data"]["Page"], {"pageInfo": {"total": 5, "lastPage": 3},
                        "media": [{"id": 1, "simkl": None, "title": {"userPreferred": "Test"}}]})
        self.assertEqual(lookup.call_args.args[1:], ({"search": "Test", "isAdult": False}, 2, 2))
        simkl.assert_not_called()

    def test_limits_and_invalid_fields(self):
        for q in ("{ Media(id:3) { unknown } }", "{ Page { ...F } } fragment F on Page { ...F }",
                  "{ " + " ".join(f"a{i}:Media(id:{i}){{id}}" for i in range(6)) + " }"):
            status, response = self.request("/", {"query": q})
            self.assertEqual(status, 400)
            self.assertIn("errors", response)

    def test_episode_route_has_image_description_and_exact_number(self):
        self.cache.write("just4anime:v3:1", {"details": {"title": {"english": "A", "display": "A",
            "romaji": "A", "native": None}, "artwork": []}, "episodes": [
            {"number": 3, "description": "Plot", "image": "https://example.org/cover.jpg"}]}, 60)
        episode = self.request("/api/episodes/1")[1]["data"]["episodes"][0]
        self.assertEqual(self.request("/v1/anime/1/episodes/3")[1]["data"], episode)
        self.assertEqual(self.request("/api/episodes/1/1")[0], 404)

    def test_seasons_traverse_both_ways_and_skip_side_stories(self):
        self.cache.write("season-hints:2", [{"anilistId": "2", "label": {"english": "Season 2"}}], 60)
        for i, edges in [(1, [(2, "SEQUEL")]), (2, [(1, "PREQUEL"), (3, "SEQUEL"), (4, "SIDE_STORY")]),
                         (3, [(2, "PREQUEL")])]:
            self.cache.write(f"profile:{i}", {"id": i, "type": "TV", "relations": [
                {"id": j, "type": "TV", "relationType": kind} for j, kind in edges]}, 60)
        result = self.request("/v1/anime/2/seasons")[1]["data"]
        self.assertFalse(result["partial"])
        self.assertEqual([s["id"] for s in result["seasons"]], [1, 2, 3])
        self.assertTrue(result["seasons"][-1]["isLast"])
        self.assertEqual(result["seasons"][1]["label"], "Season 2")
        self.cache.write("profile:3", None, 60)
        result = catalog.season_map(self.cache, 2)
        self.assertTrue(result["partial"])
        self.assertIsNone(result["seasons"][-1]["isLast"])

    def test_simkl_lookup_requires_exact_reverse_match(self):
        results = [{"type": "anime", "ids": {"simkl": 77}}]
        for reverse in ("12", "13"):
            data = {"ids": {"simkl": 77, "anilist": reverse}, "title": "Example"}
            with patch("catalog.SIMKL_KEY", "unit-test"), patch("catalog.fetch_json", side_effect=[results, data]) as req:
                if reverse == "12":
                    self.assertEqual(catalog.simkl_profile(12)["id"], 77)
                else:
                    with self.assertRaises(NotFound):
                        catalog.simkl_profile(12)
                self.assertTrue(all(call.args[0].startswith("https://api.simkl.com/") and
                                    "unit-test" not in call.args[0] for call in req.call_args_list))

    def test_simkl_fallback(self):
        self.cache.write("simkl:12", {"id": 88, "title": "Fallback", "malId": 2, "english": "Title",
                         "overview": "Plot", "year": 2002, "status": "ended", "format": "tv", "runtime": 20,
                         "genres": [], "episodes": 2, "studios": [], "country": "JP"}, 60)
        with patch("catalog.SIMKL_KEY", "unit-test"), patch("catalog.raw_profile", side_effect=UpstreamError("offline")):
            data = self.request("/", {"query": "{ Media(id:12) {id title{romaji} simkl{id} format} }"})[1]
            self.assertEqual(data["data"]["Media"], {"id": 12, "title": {"romaji": "Fallback"},
                            "simkl": {"id": 88}, "format": "TV"})
