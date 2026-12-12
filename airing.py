"""Normalize the public calendar. Keep provider windows independent of client paging."""
from concurrent.futures import ThreadPoolExecutor
from time import time
from urllib.parse import urlencode
from zlib import crc32

from graphql import GraphQLError

import catalog
from cache import DAY
from providers import JUST4ANIME, UpstreamError, fetch_json

pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="calendar")
SORT_FIELDS = {"TIME": "airingAt", "EPISODE": "episode", "ID": "id", "MEDIA_ID": "mediaId",
               "DATE": "date", "SCORE": "averageScore", "TRENDING": "trending", "POPULARITY": "popularity"}


def matches(row, args):
    for key, expected in args.items():
        if expected is None or key in ("sort", "notYetAired"):
            continue
        name, _, op = key.partition("_")
        value = row.get(name)
        if op == "not":
            if value == expected:
                return False
        elif op == "in":
            if value not in expected:
                return False
        elif op == "not_in":
            if value in expected:
                return False
        elif op == "greater":
            if value is None or value <= expected:
                return False
        elif op == "lesser":
            if value is None or value >= expected:
                return False
        elif value != expected:
            return False
    return True


def ordered(items, sorts):
    for sort in reversed(sorts):
        if not sort:
            continue
        field = SORT_FIELDS[sort.removesuffix("_DESC")]
        items.sort(key=lambda item: item.get(field) if item.get(field) is not None else -1,
                   reverse=sort.endswith("_DESC"))
    return items


def fetch_day(start, end, depth=0):
    params = urlencode({"airingAt_greater": start - 1, "airingAt_lesser": end,
                        "perPage": 50, "sort": "TIME"})
    result = fetch_json(f"{JUST4ANIME}/api/schedule?{params}", timeout=6)
    rows = result.get("data")
    if not result.get("success") or not isinstance(rows, list):
        raise UpstreamError("Calendar data unavailable.")
    if len(rows) >= 50:
        # The upstream calendar does not support page offsets.
        if depth >= 3:
            raise UpstreamError("Calendar window exceeded the provider's result limit.")
        mid = (start + end) // 2
        return fetch_day(start, mid, depth + 1) + fetch_day(mid, end, depth + 1)
    return [r for r in rows if isinstance(r, dict) and start <= (r.get("airingAt") or 0) < end]


def calendar_day(cache, start):
    return cache.get(f"calendar:{start}", 600, lambda: fetch_day(start, start + DAY))[0]


def entry(media_id, episode, stamp, media, now):
    # This provider omits schedule IDs. Use a stable, explicitly local namespace.
    local_id = -1 - (crc32(f"{media_id}:{episode}:{stamp}".encode()) & 0x7fffffff)
    return {"id": local_id, "mediaId": media_id, "episode": episode, "airingAt": stamp,
            "timeUntilAiring": stamp - now, "media": media}


def normalize(raw, now):
    media_id = catalog.number(raw.get("mediaId"))
    episode = catalog.number(raw.get("episode"))
    item = raw.get("media") or {}
    if not media_id or episode is None or catalog.number(item.get("id")) != media_id:
        return None
    if item.get("type") != "ANIME":
        return None
    cover = item.get("coverImage") or {}
    media = catalog.media({**item, "type": item.get("format"), "image": cover.get("extraLarge"),
                           "cover": item.get("bannerImage"), "rating": item.get("averageScore")})
    media["coverImage"] = {**media["coverImage"], **cover}
    return entry(media_id, episode, raw["airingAt"], media, now)


def next_entry(row, now):
    airing = row.get("nextAiringEpisode") or {}
    stamp, episode = airing.get("airingAt"), airing.get("episode")
    if stamp and stamp > now and episode is not None:
        return entry(row["id"], episode, stamp, {**row, "_detail": False}, now)


def schedule(cache, args, detail=None, now=None):
    now = int(time()) if now is None else now
    exact = args.get("airingAt")
    low, high = args.get("airingAt_greater"), args.get("airingAt_lesser")
    default = low is None and high is None and exact is None
    if exact is not None:
        start, end = exact, exact + 1
    elif default:
        start = now - 7 * DAY if args.get("notYetAired") is False else now
        end = start + 7 * DAY
    else:
        start = low + 1 if low is not None else high - 7 * DAY
        end = high if high is not None else start + 7 * DAY
    if start < 0 or end <= start or end - start > 8 * DAY:
        raise GraphQLError("Use a nonempty calendar range of up to eight days in Unix seconds.")
    days = range(start // DAY * DAY, end, DAY)
    events = {}
    for day in pool.map(lambda day: calendar_day(cache, day), days):
        for raw in day:
            if start <= raw["airingAt"] < end:
                item = normalize(raw, now)
                if item:
                    events[(item["mediaId"], item["episode"], item["airingAt"])] = item
    if default and args.get("mediaId") and args.get("notYetAired") is not False:
        if detail is None:
            detail = catalog.media(catalog.profile(cache, args["mediaId"]))
        upcoming = next_entry(detail, now)
        if upcoming:
            events[(upcoming["mediaId"], upcoming["episode"], upcoming["airingAt"])] = upcoming
    future = args.get("notYetAired")
    rows = [r for r in events.values() if matches(r, args) and
            (future is None or (r["airingAt"] > now) == future)]
    return ordered(rows, args.get("sort") or ["TIME"])
