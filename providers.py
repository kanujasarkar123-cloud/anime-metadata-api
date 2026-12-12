"""Read and normalize the two sites' public metadata."""
import json
import re
from email.utils import parsedate_to_datetime
from functools import cache
from html import unescape
from threading import Lock
from time import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

REANIME = "https://reanime.cz"
JUST4ANIME = "https://just4anime.live"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_BYTES = 4 * 1024 * 1024
_cooldowns = {}
_cooldown_lock = Lock()


class NotFound(Exception):
    pass


class UpstreamError(Exception):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        before, after = urlsplit(req.full_url), urlsplit(newurl)
        if (before.scheme, before.netloc) != (after.scheme, after.netloc):
            raise UpstreamError("The metadata provider redirected to a different origin.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def retry_seconds(header):
    try:
        return max(1, int(header))
    except (ValueError, TypeError):
        try:
            return max(1, int(parsedate_to_datetime(header).timestamp() - time()))
        except (ValueError, TypeError, OverflowError):
            return 60


def fetch_json(url, *, headers=None, expected_type=dict, timeout=10):
    host = urlsplit(url).hostname
    with _cooldown_lock:
        remaining = _cooldowns.get(host, 0) - time()
    if remaining > 0:
        raise UpstreamError("The metadata provider asked clients to retry later.", int(remaining) + 1)

    request = Request(url, headers={"Accept": "application/json", "User-Agent": "AnimeMetadataAPI/1.0", **(headers or {})})
    try:
        with build_opener(SameOriginRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise UpstreamError("The metadata provider response exceeded the size limit.")
        result = json.loads(raw)
    except HTTPError as exc:
        with exc:
            if exc.code == 404:
                raise NotFound from exc
            if exc.code in (429, 503):
                retry_after = retry_seconds(exc.headers.get("Retry-After"))
                with _cooldown_lock:
                    _cooldowns[host] = max(_cooldowns.get(host, 0), time() + retry_after)
                raise UpstreamError("The metadata provider asked clients to retry later.", retry_after) from exc
            raise UpstreamError(f"The metadata provider returned HTTP {exc.code}.") from exc
    except (URLError, OSError, ValueError) as exc:
        raise UpstreamError("The metadata provider did not return usable JSON.") from exc
    if not isinstance(result, expected_type):
        raise UpstreamError("The metadata provider response format changed.")
    return result


def page_fields(document, *fields):
    """Read selected fields from the flattened data used by Re:Anime's SvelteKit pages."""
    try:
        for node in reversed(document["nodes"]):
            if not isinstance(node, dict) or node.get("type") != "data":
                continue
            values = node["data"]
            root = values[0]
            if not isinstance(root, dict) or fields[0] not in root:
                continue

            @cache
            def resolve(index):
                if type(index) is not int:
                    raise ValueError("invalid reference")
                if index in (-1, -3, -4, -5):
                    return None
                if index == -6:
                    return 0
                if index < 0 or index >= len(values):
                    raise ValueError("invalid reference")
                item = values[index]
                if isinstance(item, dict):
                    return {key: resolve(ref) for key, ref in item.items()}
                if isinstance(item, list):
                    return [resolve(ref) for ref in item]
                return item

            return {key: resolve(root[key]) for key in fields if key in root}
    except (KeyError, IndexError, TypeError, ValueError, RecursionError) as exc:
        raise UpstreamError("Re:Anime changed its public page data format.") from exc
    raise UpstreamError("Re:Anime did not return the requested page data.")


def text(value):
    return value.strip() or None if isinstance(value, str) else None


def plain_text(value):
    if not text(value):
        return None
    value = re.sub(r"<br\s*/?>|</p>", "\n", value, flags=re.I)
    return unescape(re.sub(r"<[^<>]*>", "", value)).strip() or None


def positive_int(value):
    return value if type(value) is int and value > 0 else None


def names(value):
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def image_url(value):
    if isinstance(value, str) and value.startswith("https://"):
        return value
    return None


def title_object(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {
        "english": text(raw.get("english")),
        "romaji": text(raw.get("romaji")),
        "native": text(raw.get("native")),
        "display": text(raw.get("user_preferred") or raw.get("english") or raw.get("romaji") or raw.get("native")),
    }


def reanime_summary(anime):
    if not isinstance(anime, dict):
        raise UpstreamError("Re:Anime returned an invalid title record.")
    slug = anime.get("anime_id")
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        raise UpstreamError("Re:Anime returned a title without a usable slug.")
    cover = anime.get("cover_image") or {}
    return {
        "slug": slug,
        "anilistId": positive_int(anime.get("anilist_id")),
        "title": title_object(anime.get("title")),
        "format": text(anime.get("format")),
        "status": text(anime.get("status")),
        "year": positive_int(anime.get("season_year")),
        "season": text(anime.get("season")),
        "genres": names(anime.get("genres")),
        "episodeCount": positive_int(anime.get("episodes_total") or anime.get("episodes")),
        "averageScore": positive_int(anime.get("average_score")),
        "coverImage": image_url(cover.get("extra_large") or cover.get("large") or cover.get("medium")),
    }


def reanime_search(query, limit, offset):
    params = {"limit": limit, "offset": offset}
    if query:
        params["q"] = query
    result = fetch_json(f"{REANIME}/api/v1/search?{urlencode(params)}")
    rows, total = result.get("results"), result.get("total")
    if not isinstance(rows, list) or type(total) is not int or total < 0:
        raise UpstreamError("Re:Anime changed its search response format.")
    return {"items": [reanime_summary(row) for row in rows], "total": total}


def normalized_artwork(rows, kind_key):
    return [
        {"type": row[kind_key], "url": row["url"], "source": text(row.get("source"))}
        for row in rows or []
        if isinstance(row, dict) and text(row.get(kind_key)) and image_url(row.get("url"))
    ]


def artwork_by_type(artwork, *kinds):
    return next((image["url"] for image in artwork if image["type"].lower() in kinds), None)


def reanime_details(slug):
    page = page_fields(fetch_json(f"{REANIME}/anime/{slug}/__data.json"), "anime", "error")
    anime = page["anime"]
    if anime is None and str(page.get("error")).lower() == "anime not found":
        raise NotFound
    summary = reanime_summary(anime)
    artwork = normalized_artwork(anime.get("artworks"), "image_type")
    return {
        **summary,
        "malId": positive_int(anime.get("mal_id")),
        "tmdbId": positive_int(anime.get("themoviedb_id")),
        "description": plain_text(anime.get("description")),
        "aliases": names(anime.get("synonyms")),
        "bannerImage": image_url(anime.get("banner_image")) or artwork_by_type(artwork, "banner"),
        "clearLogo": artwork_by_type(artwork, "clearlogo", "clear_logo", "logo"),
        "artwork": artwork,
        "studios": [studio["name"] for studio in anime.get("studios") or [] if isinstance(studio, dict) and text(studio.get("name"))],
        "startDate": anime.get("start_date"),
        "endDate": anime.get("end_date"),
        "nextAiringEpisode": anime.get("next_airing_episode"),
        "sourceUrl": f"{REANIME}/anime/{summary['slug']}",
    }


def reanime_episodes(slug):
    url = f"{REANIME}/watch/{slug}/__data.json?ep=1"
    page = page_fields(fetch_json(url), "anime", "episodes", "episodeDescs", "error")
    if page["anime"] is None and str(page.get("error")).lower() == "anime not found":
        raise NotFound
    entries = page.get("episodes")
    if not isinstance(entries, list):
        raise UpstreamError("Re:Anime did not return episode metadata.")
    descriptions = (page.get("episodeDescs") or {}).get("descs") or {}
    return [
        {
            "number": row.get("number", row.get("episode_number")),
            "title": text(row.get("title")),
            "description": plain_text(descriptions.get(str(row.get("number", row.get("episode_number"))))),
            "airDate": text(row.get("aired")),
            "isFiller": row.get("is_filler", row.get("filler")),
            "isRecap": row.get("is_recap", row.get("recap")),
        }
        for row in entries
        if isinstance(row, dict) and type(row.get("number", row.get("episode_number"))) in (int, float)
    ]


def just4anime_metadata(anilist_id):
    result = fetch_json(f"{JUST4ANIME}/api/episodes/{anilist_id}")
    meta = result.get("meta")
    if isinstance(meta, dict) and meta.get("resolver") == "not_found":
        raise NotFound
    anime = result.get("data")
    if not isinstance(anime, dict) or result.get("success") is not True or str(anime.get("id")) != str(anilist_id):
        raise UpstreamError("Just4Anime did not return the requested metadata.")
    artwork = normalized_artwork(anime.get("images"), "coverType")
    episodes = anime.get("episodes")
    if not isinstance(episodes, list):
        raise UpstreamError("Just4Anime did not return episode metadata.")
    title = title_object({"english": anime.get("title"), "romaji": anime.get("titleRomaji"), "native": anime.get("titleJa")})
    if title["display"] is None:
        raise UpstreamError("Just4Anime returned an anime record without a title.")
    return {
        "details": {
            "slug": None,
            "anilistId": anilist_id,
            "malId": positive_int(anime.get("malId")),
            "tmdbId": positive_int(anime.get("tmdbId")),
            "title": title,
            "description": plain_text(anime.get("description")),
            "format": text(anime.get("format")),
            "status": text(anime.get("status")),
            "year": positive_int(anime.get("year")),
            "genres": names(anime.get("genres")),
            "episodeCount": positive_int(anime.get("anilistEpisodeCount") or anime.get("totalEpisodes")),
            "coverImage": artwork_by_type(artwork, "poster"),
            "bannerImage": artwork_by_type(artwork, "banner"),
            "clearLogo": artwork_by_type(artwork, "clearlogo", "clear_logo", "logo"),
            "artwork": artwork,
            "studios": names(anime.get("studios")),
            "nextAiringEpisode": anime.get("nextAiringEpisode"),
            "sourceUrl": f"{JUST4ANIME}/api/episodes/{anilist_id}",
        },
        "episodes": [
            {
                "number": row["number"],
                "title": text(row.get("title")),
                "description": plain_text(row.get("description")),
                "airDate": text(row.get("airDate")),
                "isFiller": row.get("isFiller"),
                "thumbnail": image_url(row.get("image")),
                "image": image_url(row.get("image")),
                "id": row.get("id"),
                "titleJa": text(row.get("titleJa")),
                "season": row.get("season"),
                "rating": row.get("rating"),
                "hasAired": row.get("hasAired"),
                "tmdbEpisodeId": positive_int(row.get("tmdb_episode_id")),
                "duration": row.get("duration"),
            }
            for row in episodes
            if isinstance(row, dict) and type(row.get("number")) in (int, float)
        ],
    }
