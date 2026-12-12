# Anime Metadata API

A read-only JSON API for anime search, profiles, artwork, and episode metadata. Search and slug requests use Re:Anime's public search API and public page data. Numeric AniList-ID requests use Just4Anime's public episode metadata API. Both return IDs originating in their own catalog responses. The service makes no direct request to AniList. [Re:Anime search JSON](https://reanime.cz/api/v1/search?q=One%20Piece&limit=2&offset=0) · [Just4Anime title JSON](https://just4anime.live/api/episodes/21)

## GraphQL

Send JSON to **POST https://anime-metadata-api.onrender.com/** or **POST /graphql**. Use standard GraphQL variables, aliases, named operations and fragments. For example, send this body with Content-Type set to application/json.

```json
{
  "query": "query Details($id: Int!) { Media(id: $id, type: ANIME) { id title { english romaji } description coverImage { large } episodes relations { edges { relationType node { id title { english } } } } simkl { id overview rating } } }",
  "variables": { "id": 16498 }
}
```

For a paginated search, put this operation in the query field.

```graphql
query Search($search: String, $page: Int) {
  Page(page: $page, perPage: 10) {
    pageInfo { currentPage lastPage hasNextPage total }
    media(search: $search, type: ANIME, sort: [SEARCH_MATCH]) {
      id idMal title { english romaji native } coverImage { large }
      status format seasonYear episodes averageScore genres
    }
  }
}
```

The read-only anime subset is documented in [schema.graphql](schema.graphql). Accounts, mutations, manga searches and some AniList fields and filters are unavailable. Catalog summaries on Page and nested relation nodes have fewer fields. Use a top-level Media(id: ...) for full details including simkl and seasons. Several cover sizes can point to the same available image. The provider determines sorting, totals and filter coverage. Where summaries omit the adult flag, the Hentai genre is a best-effort fallback for isAdult. This is unsuitable as an age gate, and totals precede local filtering. Queries support up to 50 items per page, 64 KiB per request and five combined Media, Page, simkl and seasons selections.

Just4Anime supplies primary GraphQL search and profiles. Re:Anime supplies unfiltered search fallback and additional fields such as source, staff, studios and rankings after an ID match. SIMKL supplies optional details and a profile fallback. The server checks that the selected SIMKL result maps back to the requested AniList ID. Missing or ambiguous matches return null. No TMDB credentials are needed. Image URLs and external IDs can originate from the providers' own mappings.

## Seasons and relations

Use GET /v1/anime/20958/seasons or query Media(id:20958) { seasons { partial branched seasons { id label format prequelIds sequelIds isCurrent isFirst isLast } } }. The service follows anime PREQUEL and SEQUEL links in both directions, so connected movies, OVAs and specials can appear. A label preserves the provider's season or split-part name when available. Other relations remain in Media.relations. Follow the IDs when branched is true. The order follows links and does not imply a unique viewing order across branches. The service flags partial results on a failed traversal, cycle, 20-entry cap or time budget. First and last flags are null on partial results. Missing upstream links cannot be inferred.

## Run locally

Requires Python 3.11+ and HTTPS access to reanime.cz, just4anime.live and api.just4anime.live. To enable SIMKL, set SIMKL_CLIENT_ID in the server environment and allow api.simkl.com. In Render, use the service Environment settings. Keep the value out of files, URLs and client code.

```sh
python -m pip install -r requirements.txt
python api.py
```

The development server listens on 127.0.0.1:3000 by default. Set PORT or use --port to change it. Set ANIME_CACHE_DB to change the default database path, .cache/metadata.sqlite3 in this project. For other deployments, api.create_app is a WSGI application factory.

## Deploy to Render

Connect a Git repository containing this directory at its root to a Render Blueprint. The included `render.yaml` defines a free Python web service, starts Gunicorn on Render's `PORT`, and uses `/healthz` for health checks. For a monorepo, set `rootDir` to the path containing `api.py` and `requirements.txt`. [Render Blueprints](https://render.com/docs/blueprint-spec)

The free instance can sleep after 15 minutes without traffic. Its local SQLite cache survives repeated requests while the instance is running, and is lost on restart, spin-down, or redeploy. A paid service with persistent storage is an option if cache retention and startup latency matter. [Render free service limits](https://render.com/docs/free)

## Endpoints

| Request | Response |
| --- | --- |
| POST / or /graphql | GraphQL anime queries |
| GET /v1/anime/20958/seasons | Linked story entries and provider season labels |
| GET /api/episodes/21 | Full episode list in data.episodes with series artwork and titles |
| GET /api/episodes/21/1 or /v1/anime/21/episodes/1 | Single episode by number, including description, image and thumbnail when supplied |
| GET /healthz | Service status and sample routes |
| GET /v1/anime?query=One%20Piece&page=1&limit=5 | Re:Anime catalog matches with slugs, AniList IDs, titles, cover art, and basic metadata. Omit query to browse. |
| GET /v1/anime/one-piece-xamk74 | Re:Anime profile with synopsis, formats, statistics, artwork, and IDs |
| GET /v1/anime/one-piece-xamk74/episodes?page=1&limit=5 | Re:Anime episode titles, air dates, and available descriptions or filler and recap flags |
| GET /v1/anime/21 | Profile by AniList ID through Just4Anime, including a clear-logo URL when the source has one |
| GET /v1/anime/21/episodes?page=1&limit=5 | Episode metadata by AniList ID through Just4Anime, including thumbnails and durations when supplied |

Most REST title and list responses wrap the payload in data and show provider and cache in meta. Paginated responses also give page, limit, total, and hasNextPage. The episode list may include upcoming entries. Optional fields can be null, and the two providers differ in their coverage. Clear art and clear logos use distinct artwork types. The API only returns metadata and artwork references.

```sh
curl -fsS 'http://127.0.0.1:3000/v1/anime?query=One%20Piece&limit=2'
curl -fsS 'http://127.0.0.1:3000/v1/anime/21'
```

## Cache behavior

GraphQL profiles and season hints stay fresh for 6 hours and SIMKL profiles for 12 hours. GraphQL caches underlying records and returns no-store for POST responses. Search stays fresh for 15 minutes, Re:Anime profiles for 6 hours, and episode lists and numeric lookups for 30 minutes. Numeric details and episodes share the same cached fetch. Repeated requests return X-Cache: HIT. On a provider failure, a saved response can be served for seven days after its fresh lifetime, with X-Cache: STALE. Fresh misses are limited to four concurrent provider requests per process, and the client honors upstream Retry-After. The public cache headers also allow a CDN to absorb repeated reads.

Upstream coverage and availability can change. For sustained traffic, use a production WSGI server and a CDN, and confirm metadata and artwork reuse terms with the providers.

## Verify offline

```sh
python -m unittest -v
```
