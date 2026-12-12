# Anime Metadata API

A read-only JSON API for anime search, profiles, artwork, and episode metadata. Search and slug requests use Re:Anime's public search API and public page data. Numeric AniList-ID requests use Just4Anime's public episode metadata API. Both return IDs originating in their own catalog responses. The service makes no direct request to AniList. [Re:Anime search JSON](https://reanime.cz/api/v1/search?q=One%20Piece&limit=2&offset=0) · [Just4Anime title JSON](https://just4anime.live/api/episodes/21)

## Run locally

Requires Python 3.11+ with its standard library and HTTP access to reanime.cz and just4anime.live.

```sh
cd /workspace/anime-metadata-api
python api.py
```

The development server listens on 127.0.0.1:3000 by default. Set PORT or use --port to change it. Set ANIME_CACHE_DB to change the default database path, .cache/metadata.sqlite3 in this project. For other deployments, api.create_app is a WSGI application factory.

## Deploy to Render

Connect a Git repository containing this directory at its root to a Render Blueprint. The included `render.yaml` defines a free Python web service, starts Gunicorn on Render's `PORT`, and uses `/healthz` for health checks. For a monorepo, set `rootDir` to the path containing `api.py` and `requirements.txt`. [Render Blueprints](https://render.com/docs/blueprint-spec)

The free instance can sleep after 15 minutes without traffic. Its local SQLite cache survives repeated requests while the instance is running, and is lost on restart, spin-down, or redeploy. A paid service with persistent storage is an option if cache retention and startup latency matter. [Render free service limits](https://render.com/docs/free)

## Endpoints

| Request | Response |
| --- | --- |
| GET /healthz | Service status and sample routes |
| GET /v1/anime?query=One%20Piece&page=1&limit=5 | Re:Anime catalog matches with slugs, AniList IDs, titles, cover art, and basic metadata. Omit query to browse. |
| GET /v1/anime/one-piece-xamk74 | Re:Anime profile with synopsis, formats, statistics, artwork, and IDs |
| GET /v1/anime/one-piece-xamk74/episodes?page=1&limit=5 | Re:Anime episode titles, air dates, and available descriptions or filler and recap flags |
| GET /v1/anime/21 | Profile by AniList ID through Just4Anime, including a clear-logo URL when the source has one |
| GET /v1/anime/21/episodes?page=1&limit=5 | Episode metadata by AniList ID through Just4Anime, including thumbnails and durations when supplied |

Successful title and list responses wrap the payload in data and show provider and cache in meta. Paginated responses also give page, limit, total, and hasNextPage. The episode list may include upcoming entries. Optional fields can be null, and the two providers differ in their coverage. Clear art and clear logos use distinct artwork types. The API only returns metadata and artwork references.

```sh
curl -fsS 'http://127.0.0.1:3000/v1/anime?query=One%20Piece&limit=2'
curl -fsS 'http://127.0.0.1:3000/v1/anime/21'
```

## Cache behavior

Search stays fresh for 15 minutes, Re:Anime profiles for 6 hours, and episode lists and numeric lookups for 30 minutes. Numeric details and episodes share the same cached fetch. Repeated requests return X-Cache: HIT. On a provider failure, a saved response can be served for seven days after its fresh lifetime, with X-Cache: STALE. Fresh misses are limited to four concurrent provider requests per process, and the client honors upstream Retry-After. The public cache headers also allow a CDN to absorb repeated reads.

Upstream coverage and availability can change. For sustained traffic, use a production WSGI server and a CDN, and confirm metadata and artwork reuse terms with the providers.

## Verify offline

```sh
python -m unittest -v
```
