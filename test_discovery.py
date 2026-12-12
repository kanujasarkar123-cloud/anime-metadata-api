import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from graphql import parse, validate

import airing
import api
import catalog
import graphql_api
import trends
import web
from cache import DAY, MetadataCache


def event(media_id, stamp, episode=1):
    return {"mediaId": media_id, "episode": episode, "airingAt": stamp,
            "media": {"id": media_id, "type": "ANIME", "title": {"userPreferred": "Example"},
                      "coverImage": {"large": "https://example.com/1.jpg"}}}


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "test.db"
        self.app = api.create_app(db)
        self.cache = MetadataCache(db)
        self.enterContext(patch("catalog.SIMKL_KEY", None))

    def request(self, path="/", query=None, params=""):
        raw = json.dumps({"query": query}).encode()
        status = []
        body = self.app({"REQUEST_METHOD": "POST" if query else "GET", "PATH_INFO": path,
                         "QUERY_STRING": params, "wsgi.input": io.BytesIO(raw), "CONTENT_LENGTH": str(len(raw))},
                        lambda s, h: status.append(int(s[:3])))
        return status[0], json.loads(b"".join(body))

    def test_all_examples_and_documentation(self):
        for name, query in web.EXAMPLES.items():
            self.assertEqual(validate(graphql_api.schema, parse(query)), [], name)
            self.assertEqual(web.static("/examples/" + name)[1], query)
        for path in ("/docs", "/docs/compatibility"):
            html = web.static(path)[1]
            self.assertIn("<h1", html)
            self.assertIn("/schema.graphql", html)
        self.assertIsNone(web.static("/examples/../api.py"))

    def test_home_parallel_aliases_fragments_and_filters(self):
        def search(context, args, page, size):
            return {"items": [{"id": 1, "type": "TV", "title": {"english": args["sort"][0]},
                               "status": args.get("status", "FINISHED"), "genres": []}],
                    "total": 1, "hasNext": False}

        with patch("catalog.search_page", side_effect=search) as provider:
            status, body = self.request("/v1/home", params="limit=2")
            self.assertEqual(status, 200)
            self.assertNotIn("errors", body)
            self.assertEqual(len(body["data"]), 6)
            self.assertEqual(provider.call_count, 6)
            self.assertEqual(body["data"]["trending"]["media"][0]["title"]["english"], "TRENDING_DESC")
            self.assertEqual(body["data"]["topRated"]["media"][0]["title"]["english"], "SCORE_DESC")
            query = """{ t:Page { media(sort:SCORE_DESC,format_in:[MOVIE]){id} }
                         a:Page @skip(if:true){media{id}} GenreCollection }"""
            result = self.request(query=query)[1]["data"]
            self.assertNotIn("a", result)
            self.assertEqual(result["t"]["media"], [])
            self.assertIn("Drama", result["GenreCollection"])

    def test_calendar_exclusive_bounds_deduplication_and_page_order(self):
        rows = [event(1, 111), event(1, 111), event(2, 112), event(3, 113), event(4, 114)]
        rows[-1]["media"]["id"] = 999
        query = """{Page(page:2,perPage:1){pageInfo{total hasNextPage}
          airingSchedules(airingAt_greater:111,airingAt_lesser:115,sort:TIME_DESC){
            id mediaId airingAt timeUntilAiring media{title{userPreferred} coverImage{large}} }}}"""
        with patch("airing.fetch_day", return_value=rows) as fetch, patch("graphql_api.time",return_value=115):
            page = self.request(query=query)[1]["data"]["Page"]
            self.assertEqual(page["pageInfo"], {"total": 2, "hasNextPage": False})
            item = page["airingSchedules"][0]
            self.assertEqual(item["mediaId"], 2)
            self.assertEqual(item["timeUntilAiring"], -3)
            self.assertLess(item["id"], 0)
            matched = self.request(query="""{AiringSchedule(mediaId_in:[1,2],episode:1,airingAt:111){mediaId}}""")
            self.assertEqual(matched[1]["data"]["AiringSchedule"]["mediaId"], 1)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(len(airing.schedule(self.cache, {"airingAt":111})), 1)

    def test_calendar_splits_full_pages(self):
        def data(rows):
            return {"success": True, "data": rows}
        with patch("airing.fetch_json", side_effect=[data([event(1,10)] * 50),
                   data([event(1,10)]),data([event(2,90)])]) as provider:
            self.assertEqual(len(airing.fetch_day(1,101)), 2)
            self.assertEqual(provider.call_count, 3)

    def test_default_next_episode_and_nested_schedule(self):
        self.cache.write("profile:21", {"id":21, "nextAiringEpisode":{"airingTime":2000000, "episode":10}},60)
        with patch("airing.fetch_day",return_value=[]), patch("graphql_api.time",return_value=100):
            query = """{Media(id:21){ nextAiringEpisode{id episode}
                  airingSchedule(notYetAired:true){nodes{id episode} pageInfo{total}} }}"""
            item = self.request(query=query)[1]["data"]["Media"]
            self.assertEqual(item["airingSchedule"]["nodes"], [item["nextAiringEpisode"]])
            self.assertEqual(item["nextAiringEpisode"]["episode"], 10)

    def test_invalid_dates_and_bounds(self):
        self.assertEqual(self.request("/v1/schedule",params="date=2026-02-30")[0],400)
        self.assertEqual(self.request("/v1/home",params="limit=200")[0],400)
        q = "{Page{airingSchedules(airingAt_greater:1,airingAt_lesser:900000){id}}}"
        self.assertIn("errors", self.request(query=q)[1])

    def test_trend_history_uses_observations_only(self):
        row = catalog.media({"id":1, "rating":78,"status":"Ongoing","title":{"english":"Show"}})
        self.cache.write("profile:1", row["_raw"], 60)
        self.cache.write("extras:1", {"trending": 13}, 60)
        for day, score in [(1,8),(2,10),(2,13)]:
            with patch("trends.time",return_value=DAY*day):
                trends.observe(self.cache,row,{"trending":score})
        q="""{Page{mediaTrends(mediaId:1,sort:DATE_DESC){date trending media{id}}}
              MediaTrend(mediaId:1,trending_lesser:10){trending}
              Media(id:1){trends{pageInfo{total}}}}"""
        result=self.request(query=q)[1]["data"]
        self.assertEqual([r["trending"] for r in result["Page"]["mediaTrends"]],[13,8])
        self.assertEqual(result["MediaTrend"]["trending"],8)
        self.assertEqual(result["Media"]["trends"]["pageInfo"]["total"],2)
