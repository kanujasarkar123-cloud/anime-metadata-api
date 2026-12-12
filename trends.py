"""Daily observations of verified Re:Anime records available on this instance."""
import json
from contextlib import closing
import sqlite3
from time import time

import airing
import catalog
from cache import DAY


def observe(cache, row, extra):
    count = catalog.number(extra.get("trending"))
    if count is None:
        return
    day = int(time()) // DAY * DAY
    raw = row["_raw"]
    summary = {key: raw.get(key) for key in ("id", "title", "image", "cover", "color", "genres", "malId",
               "rating", "popularity", "type", "status", "releaseDate", "totalEpisodes", "isAdult")}
    point = {"mediaId": row["id"], "date": day, "trending": count, "averageScore": row["averageScore"],
             "popularity": row["popularity"], "releasing": row["status"] == "RELEASING", "raw": summary}
    with closing(sqlite3.connect(cache.path)) as db, db:
        db.execute("DELETE FROM observations WHERE day < ?", (day - 89 * DAY,))
        db.execute("INSERT OR REPLACE INTO observations VALUES (?, ?, ?)",
                   (row["id"], day, json.dumps(point)))


def read(cache, args, detail=None):
    media_id = args.get("mediaId")
    if media_id is not None:
        if detail is None:
            detail = catalog.media(catalog.profile(cache, media_id))
        catalog.extra_fields(cache, detail)
    sql = "SELECT rowid, body FROM observations"
    params = ()
    if media_id is not None:
        sql += " WHERE media_id = ?"
        params = (media_id,)
    sql += " ORDER BY day DESC, media_id LIMIT 5000"
    items = []
    with closing(sqlite3.connect(cache.path)) as db:
        for record_id, body in db.execute(sql, params):
            point = json.loads(body)
            if airing.matches(point, args):
                point["id"] = record_id
                point["media"] = catalog.media(point.pop("raw"))
                point["media"]["_raw"]["trending"] = point["trending"]
                items.append(point)
    return airing.ordered(items, args.get("sort") or ["DATE_DESC"])
