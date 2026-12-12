"""Map public provider records to anime metadata and explicit story links."""
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from graphlib import CycleError, TopologicalSorter
from time import monotonic, time
from urllib.parse import urlencode

from providers import REANIME, NotFound, UpstreamError, fetch_json, plain_text

META = "https://api.just4anime.live/api/v1/meta"
SIMKL = "https://api.simkl.com"
SIMKL_KEY = os.environ.get("SIMKL_CLIENT_ID")
SEASON_LIMIT = 20
season_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="seasons")
STATUS = {
    "completed": "FINISHED", "ended": "FINISHED", "finished": "FINISHED",
    "ongoing": "RELEASING", "releasing": "RELEASING", "aired": "RELEASING",
    "not yet aired": "NOT_YET_RELEASED", "not yet released": "NOT_YET_RELEASED",
    "upcoming": "NOT_YET_RELEASED", "cancelled": "CANCELLED", "hiatus": "HIATUS",
}


def number(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def simkl_profile(media_id):
    headers = {"simkl-api-key": SIMKL_KEY, "Content-Type": "application/json"}
    rows = fetch_json(f"{SIMKL}/search/id?anilist={media_id}", headers=headers, expected_type=list, timeout=4)
    candidates = {number((row.get("ids") or {}).get("simkl")) for row in rows
                  if isinstance(row, dict) and row.get("type") == "anime"}
    candidates.discard(None)
    if len(candidates) != 1:
        raise NotFound
    simkl_id = candidates.pop()
    data = fetch_json(f"{SIMKL}/anime/{simkl_id}?extended=full", headers=headers, timeout=4)
    ids = data.get("ids") or {}
    if number(ids.get("anilist")) != media_id or number(ids.get("simkl")) != simkl_id:
        raise NotFound
    return {
        "id": simkl_id, "anilistId": media_id, "malId": number(ids.get("mal")),
        "tmdbId": number(ids.get("tmdb")), "tvdbId": number(ids.get("tvdb")),
        "title": data.get("title"), "english": data.get("en_title"),
        "overview": plain_text(data.get("overview")), "year": data.get("year"),
        "rating": ((data.get("ratings") or {}).get("simkl") or {}).get("rating"),
        "runtime": data.get("runtime"), "genres": data.get("genres") or [],
        "episodes": data.get("total_episodes"), "status": data.get("status"),
        "format": data.get("anime_type"), "country": data.get("country"),
        "studios": [s["name"] for s in data.get("studios") or [] if s.get("name")],
    }


def simkl_details(cache, media_id):
    if not SIMKL_KEY:
        return None
    try:
        return cache.get(f"simkl:{media_id}", 43200, lambda: simkl_profile(media_id))[0]
    except (NotFound, UpstreamError):
        return None


def raw_profile(media_id):
    result = fetch_json(f"{META}/anilist/info/{media_id}", timeout=6)
    raw = (result.get("data") or {}).get("anilist")
    if not isinstance(raw, dict) or number(raw.get("id")) != media_id:
        raise UpstreamError("The catalog returned a mismatched anime profile.")
    return raw


def profile(cache, media_id):
    try:
        return cache.get(f"profile:{media_id}", 21600, lambda: raw_profile(media_id))[0]
    except (NotFound, UpstreamError):
        fallback = simkl_details(cache, media_id)
        if not fallback:
            raise
        return {
            "id": media_id, "malId": fallback["malId"],
            "title": {"romaji": fallback["title"], "english": fallback["english"]},
            "description": fallback["overview"], "releaseDate": fallback["year"],
            "status": fallback["status"], "type": fallback["format"],
            "duration": fallback["runtime"], "genres": fallback["genres"],
            "totalEpisodes": fallback["episodes"], "studios": fallback["studios"],
            "countryOfOrigin": fallback["country"], "_simkl": fallback,
        }


def media(raw):
    title = dict(raw.get("title") or {})
    title["userPreferred"] = title.get("userPreferred") or title.get("romaji") or title.get("english") or title.get("native")
    format_name = (raw.get("type") or raw.get("format") or "").upper().replace(" ", "_")
    if format_name not in {"TV", "TV_SHORT", "MOVIE", "SPECIAL", "OVA", "ONA", "MUSIC", "MANGA", "NOVEL", "ONE_SHOT"}:
        format_name = None
    kind = "MANGA" if format_name in {"MANGA", "NOVEL", "ONE_SHOT"} else "ANIME"
    status = STATUS.get(str(raw.get("status")).lower().replace("_", " "))
    anime_id = number(raw.get("id") or raw.get("anilist_id") or raw.get("anilistId"))
    art = raw.get("cover_image") or {}
    cover = raw.get("image") or art.get("extra_large") or art.get("large")
    airing = raw.get("nextAiringEpisode")
    if isinstance(airing, dict) and airing.get("airingTime"):
        timestamp = airing["airingTime"]
        airing = {"airingAt": timestamp, "episode": airing.get("episode"), "mediaId": anime_id,
                  "timeUntilAiring": max(0, timestamp - int(time()))}
    duration = str(raw.get("duration") or "").removesuffix("m")
    trailer = raw.get("trailer")
    if isinstance(trailer, dict) and isinstance(trailer.get("id"), str):
        trailer = {**trailer, "id": trailer["id"].strip()}
    count = raw.get("plannedEpisodes") if "plannedEpisodes" in raw else raw.get("episodes", raw.get("totalEpisodes"))
    year = number(raw.get("releaseDate") or raw.get("season_year") or raw.get("year"))
    return {
        "_raw": raw, "id": anime_id, "idMal": number(raw.get("malId")), "title": title,
        "type": kind, "format": format_name or None, "status": status,
        "description": raw.get("description"), "seasonYear": year, "season": raw.get("season"),
        "episodes": number(count) or None, "duration": number(duration),
        "coverImage": {"extraLarge": cover, "large": art.get("large") or cover,
                       "medium": art.get("medium") or cover, "color": art.get("color") or raw.get("color")},
        "bannerImage": raw.get("cover"), "genres": raw.get("genres"), "synonyms": raw.get("synonyms"),
        "averageScore": number(raw.get("average_score") or raw.get("rating")),
        "popularity": number(raw.get("popularity")), "countryOfOrigin": raw.get("countryOfOrigin"),
        "isAdult": raw.get("isAdult"), "isLicensed": raw.get("isLicensed"), "trailer": trailer,
        "startDate": raw.get("startDate") or ({"year": year} if year else None), "endDate": raw.get("endDate"),
        "tags": raw.get("tags"), "nextAiringEpisode": airing,
        "siteUrl": f"https://anilist.co/{kind.lower()}/{anime_id}" if anime_id else None,
    }


def search_page(cache, params, page, per_page):
    query = (params.get("search") or "").strip()
    if len(query) > 150:
        raise ValueError("Search terms are limited to 150 characters.")
    sort = params.get("sort") or []
    genres = [g for g in params.get("genre_in") or [] if g]
    if params.get("genre"):
        genres = [*genres, params["genre"]]
    filters = {"page": page, "perPage": per_page}
    for key, value in (("query", query), ("format", params.get("format")), ("season", params.get("season")),
                       ("year", params.get("seasonYear")), ("status", params.get("status"))):
        if value:
            filters[key] = value
    if not params.get("format") and len(params.get("format_in") or []) == 1:
        filters["format"] = params["format_in"][0]
    if not params.get("status") and len(params.get("status_in") or []) == 1:
        filters["status"] = params["status_in"][0]
    if sort:
        filters["sort"] = json.dumps(sort, separators=(",", ":"))
    if genres:
        filters["genres"] = json.dumps(genres, separators=(",", ":"))
    encoded = urlencode(filters)

    def load():
        result = fetch_json(f"{META}/anilist/advanced-search?{encoded}")
        data = result.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise UpstreamError("Invalid search response.")
        for item in data["results"]:
            if params.get("season") and not item.get("season"):
                item["season"] = params["season"]
        return {"items": data["results"], "total": number(data.get("totalResults")), "hasNext": data.get("hasNextPage")}

    try:
        return cache.get(f"page:{encoded}", 900, load)[0]
    except UpstreamError:
        if sort or genres or any(k in filters for k in ("format", "season", "year", "status")):
            raise
        args = urlencode({"q": query, "limit": per_page, "offset": (page - 1) * per_page})
        data = cache.get(f"search-backup:{args}", 900, lambda: fetch_json(f"{REANIME}/api/v1/search?{args}"))[0]
        return {"items": data["results"], "total": data["total"], "hasNext": page * per_page < data["total"]}


def relation_rows(raw):
    return [r for r in raw.get("relations") or [] if isinstance(r, dict) and number(r.get("id"))]


def season_map(cache, media_id):
    """Follow explicit anime links in both directions. Keep branches and incomplete data visible."""
    def hints():
        data = fetch_json(f"{META}/seasons/{media_id}", timeout=4).get("data") or {}
        return data.get("seasons") or []

    try:
        candidates = cache.get(f"season-hints:{media_id}", 21600, hints)[0]
    except (NotFound, UpstreamError):
        candidates = []
    labels = {number(row.get("anilistId")): (row.get("label") or {}).get("english") for row in candidates}
    head = profile(cache, media_id)
    nodes = {media_id: head}
    fetched = {}
    parents, children = defaultdict(set), defaultdict(set)
    truncated = False
    deadline = monotonic() + 12
    # The provider's season list can omit specials. Only traverse confirmed edges.
    pending = {media_id}
    while pending:
        if len(fetched) >= SEASON_LIMIT or monotonic() > deadline:
            truncated = True
            break
        batch = sorted(pending)[:min(3, SEASON_LIMIT - len(fetched))]
        futures = {key: season_pool.submit(profile, cache, key) for key in batch if key != media_id}
        for key in batch:
            pending.discard(key)
            try:
                raw = head if key == media_id else futures[key].result(timeout=max(.1, deadline - monotonic()))
            except (NotFound, UpstreamError, TimeoutError):
                truncated = True
                fetched[key] = None
                continue
            fetched[key] = nodes[key] = raw
            if not isinstance(raw.get("relations"), list):
                truncated = True
            for rel in relation_rows(raw):
                other = number(rel["id"])
                kind = rel.get("relationType")
                if kind not in ("PREQUEL", "SEQUEL") or other == key or media(rel)["type"] != "ANIME":
                    continue
                if other not in nodes and len(nodes) >= SEASON_LIMIT:
                    truncated = True
                    continue
                nodes.setdefault(other, rel)
                before, after = (other, key) if kind == "PREQUEL" else (key, other)
                parents[after].add(before)
                children[before].add(after)
                if other not in fetched:
                    pending.add(other)
    try:
        order = list(TopologicalSorter({key: sorted(parents[key]) for key in nodes}).static_order())
    except CycleError:
        truncated = True
        order = sorted(nodes, key=lambda k: (number(nodes[k].get("releaseDate")) or 9999, k))
    entries = []
    for key in order:
        item = media(nodes[key])
        loaded = isinstance((fetched.get(key) or {}).get("relations"), list)
        entries.append({
            "id": key, "anilistId": key, "title": item["title"], "format": item["format"],
            "label": labels.get(key), "year": item["seasonYear"], "episodes": item["episodes"],
            "status": item["status"], "coverImage": item["coverImage"], "isCurrent": key == media_id,
            "prequelIds": sorted(parents[key]), "sequelIds": sorted(children[key]),
            "isFirst": not parents[key] if loaded and not truncated else None,
            "isLast": not children[key] if loaded and not truncated else None,
        })
    return {"anilistId": media_id, "seasons": entries, "partial": truncated,
            "branched": any(len(ids) > 1 for ids in [*parents.values(), *children.values()])}


def extra_fields(cache, row):
    """Use the title only to find candidates. Verify the ID on both search and detail."""
    from providers import page_fields, reanime_search
    from trends import observe

    def load():
        query = row["title"].get("english") or row["title"].get("romaji")
        if not query:
            raise NotFound
        matches = [item for item in reanime_search(query, 20, 0)["items"] if item["anilistId"] == row["id"]]
        if len(matches) != 1:
            raise NotFound
        slug = matches[0]["slug"]
        doc = fetch_json(f"{REANIME}/anime/{slug}/__data.json", timeout=5)
        raw = page_fields(doc, "anime").get("anime") or {}
        if number(raw.get("anilist_id")) != row["id"]:
            raise NotFound
        result = {
            "meanScore": raw.get("mean_score"), "source": raw.get("source"), "hashtag": raw.get("hashtag"),
            "trending": raw.get("trending"), "favourites": raw.get("favourites"),
            "externalLinks": raw.get("external_links"), "studios": raw.get("studios"),
            "staff": raw.get("staff"),
            "rankings": [{**r, "allTime": r.get("all_time"), "season": r.get("season") or None,
                          "year": r.get("year") or None} for r in raw.get("rankings") or []],
        }

        observe(cache, row, result)
        return result

    try:
        return cache.get(f"extras:{row['id']}", 21600, load)[0]
    except (UpstreamError, NotFound):
        return {}
