"""Read-only WSGI API for anime and episode metadata."""
import argparse
import json
import logging
import os
import re
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIServer, make_server

from cache import MetadataCache
from providers import (
    SLUG, NotFound, UpstreamError, just4anime_metadata, reanime_details,
    reanime_episodes, reanime_search,
)

DEFAULT_CACHE = Path(__file__).with_name(".cache") / "metadata.sqlite3"
DETAIL_ROUTE = re.compile(r"/v1/anime/([^/]+)(/episodes)?")
LOGGER = logging.getLogger(__name__)


class BadRequest(Exception):
    pass


def pagination(params, default_limit):
    values = []
    for key, default, minimum, maximum in (("page", 1, 1, 25000), ("limit", default_limit, 1, 50)):
        value = params.get(key, [str(default)])[0]
        if not re.fullmatch(r"[0-9]{1,5}", value) or not minimum <= int(value) <= maximum:
            raise BadRequest(f"{key} must be an integer from {minimum} to {maximum}.")
        values.append(int(value))
    return tuple(values)


def envelope(data, provider, state, **meta):
    return {
        "data": data,
        "meta": {"provider": provider, "cache": state.lower(), **meta},
    }


def dispatch(path, params, cache):
    if path in ("/", "/healthz"):
        return {
            "status": "ok",
            "routes": {
                "search": "/v1/anime?query=One%20Piece",
                "details": "/v1/anime/one-piece-xamk74",
                "episodes": "/v1/anime/one-piece-xamk74/episodes",
                "byAniListId": "/v1/anime/21",
            },
        }, None
    if path == "/v1/anime":
        page, limit = pagination(params, 20)
        query = " ".join(params.get("query", [""])[0].split())
        if len(query) > 150:
            raise BadRequest("query must be at most 150 characters.")
        offset = (page - 1) * limit
        key = json.dumps(["reanime-search", query.casefold(), limit, offset])
        result, cache_state = cache.get(key, 900, lambda: reanime_search(query, limit, offset))
        return envelope(result["items"], "reanime", cache_state, page=page, limit=limit,
                        total=result["total"], hasNextPage=offset + limit < result["total"]), cache_state

    match = DETAIL_ROUTE.fullmatch(path)
    if not match:
        raise NotFound
    identifier, episode_route = match.groups()
    page, limit = pagination(params, 25) if episode_route else (None, None)
    if re.fullmatch(r"[0-9]+", identifier):
        if len(identifier) > 9 or int(identifier) < 1:
            raise BadRequest("AniList ID must be a positive integer up to nine digits.")
        anilist_id = int(identifier)
        bundle, cache_state = cache.get(f"just4anime:v2:{anilist_id}", 1800, lambda: just4anime_metadata(anilist_id))
        data = bundle["episodes" if episode_route else "details"]
        provider = "just4anime"
    elif len(identifier) <= 220 and SLUG.fullmatch(identifier):
        if episode_route:
            data, cache_state = cache.get(f"reanime-episodes:{identifier}", 1800, lambda: reanime_episodes(identifier))
        else:
            data, cache_state = cache.get(f"reanime-details:{identifier}", 21600, lambda: reanime_details(identifier))
        provider = "reanime"
    else:
        raise BadRequest("Use a Re:Anime slug or a positive AniList ID.")

    if episode_route:
        offset = (page - 1) * limit
        return envelope(data[offset:offset + limit], provider, cache_state, page=page, limit=limit,
                        total=len(data), hasNextPage=offset + limit < len(data)), cache_state
    return envelope(data, provider, cache_state), cache_state


def create_app(cache_path=None):
    cache = MetadataCache(cache_path or os.environ.get("ANIME_CACHE_DB", DEFAULT_CACHE))

    def application(environ, start_response):
        path = environ["PATH_INFO"].rstrip("/") or "/"
        method = environ["REQUEST_METHOD"]
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Access-Control-Allow-Origin", "*"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        body = None
        status = "200 OK"
        cache_control = "no-store"
        try:
            if method == "OPTIONS":
                status = "204 No Content"
                headers.append(("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS"))
            elif method not in ("GET", "HEAD"):
                status = "405 Method Not Allowed"
                headers.append(("Allow", "GET, HEAD, OPTIONS"))
                body = {"error": {"code": "method_not_allowed", "message": "Use GET or HEAD."}}
            else:
                query_string = environ.get("QUERY_STRING", "")
                if len(query_string) > 2000:
                    raise BadRequest("The query string is too long.")
                try:
                    params = parse_qs(query_string, keep_blank_values=True, max_num_fields=20)
                except ValueError as exc:
                    raise BadRequest("Too many query parameters.") from exc
                body, cache_state = dispatch(path, params, cache)
                if cache_state:
                    headers.append(("X-Cache", cache_state))
                    cache_control = "public, max-age=15" if cache_state == "STALE" else "public, max-age=60"
        except BadRequest as exc:
            status = "400 Bad Request"
            body = {"error": {"code": "bad_request", "message": str(exc)}}
        except NotFound:
            status = "404 Not Found"
            body = {"error": {"code": "not_found", "message": "The requested anime or route was not found."}}
        except UpstreamError as exc:
            status = "503 Service Unavailable" if exc.retry_after else "502 Bad Gateway"
            if exc.retry_after:
                headers.append(("Retry-After", str(exc.retry_after)))
            body = {"error": {"code": "upstream_unavailable", "message": str(exc)}}
        except Exception:
            LOGGER.exception("Unhandled error while serving %s", path)
            status = "500 Internal Server Error"
            body = {"error": {"code": "internal_error", "message": "The service could not complete the request."}}

        headers.append(("Cache-Control", cache_control))
        content = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if body is not None else b""
        headers.append(("Content-Length", str(len(content))))
        start_response(status, headers)
        return [b"" if method == "HEAD" else content]

    return application


class DevelopmentServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "3000")))
    args = parser.parse_args()
    with make_server(args.host, args.port, create_app(), server_class=DevelopmentServer) as server:
        print(f"Anime metadata API listening at {args.host}:{args.port}", flush=True)
        server.serve_forever()
