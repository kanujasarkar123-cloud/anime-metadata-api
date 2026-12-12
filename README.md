# Anime Metadata API

Build an anime homepage, find a title, display its episode list and show upcoming airings. The API accepts AniList-style GraphQL queries and also provides ready-to-use JSON feeds.

[Live guide](https://anime-metadata-api.onrender.com/docs) · [Compatibility by field](COMPATIBILITY.md) · [Schema](schema.graphql) · [Service health](https://anime-metadata-api.onrender.com/healthz)

## Quick start

Send JSON by **POST** to `https://anime-metadata-api.onrender.com/` or `https://anime-metadata-api.onrender.com/graphql`. A client key is unnecessary. Browser requests are allowed. A GET on the root returns health information.

```sh
curl -sS https://anime-metadata-api.onrender.com/graphql \
  -H 'Content-Type: application/json' \
  -d '{"query":"query Find($id:Int!){Media(id:$id,type:ANIME){id title{english romaji} episodes}}","variables":{"id":16498}}'
```

```json
{"data":{"Media":{"id":16498,"title":{"english":"Attack on Titan","romaji":"Shingeki no Kyojin"},"episodes":25}}}
```

A supported operation can use variables, fragments, aliases, directives and operationName. Query the schema with introspection or download the schema above. This is an anime subset. User accounts, personal lists, mutations and manga queries are unavailable. The application makes no direct request to AniList's official GraphQL endpoint.

## Ready-to-use feeds

| Open a live example | What to read |
| --- | --- |
| [Homepage](https://anime-metadata-api.onrender.com/v1/home?limit=8) | Six sections under data. Each contains a media array. limit applies per section and defaults to 8. |
| [Trending](https://anime-metadata-api.onrender.com/v1/trending?page=1&limit=10) | data.Page.media and data.Page.pageInfo. Defaults to ten items. |
| [Today's calendar](https://anime-metadata-api.onrender.com/v1/schedule) | data.Page.airingSchedules. UTC day, 50 entries per page. Supply date=YYYY-MM-DD and page=2 for another date or page. |
| [Search](https://anime-metadata-api.onrender.com/v1/anime?query=One%20Piece&page=1&limit=5) | Re:Anime titles, slugs, AniList IDs and artwork. Omit query to browse. |
| [Series details](https://anime-metadata-api.onrender.com/v1/anime/21) | Profile, artwork, clearLogo and verified SIMKL details when available. |
| [All episodes](https://anime-metadata-api.onrender.com/api/episodes/21) | data.episodes and series artwork in a single response. Large series can exceed 1 MB. |
| [Episode page](https://anime-metadata-api.onrender.com/v1/anime/21/episodes?page=1&limit=10) | data array with meta.total and meta.hasNextPage. Recommended for long series. |
| [One episode](https://anime-metadata-api.onrender.com/api/episodes/21/1) | data.title, description, image, thumbnail, airDate, rating, duration and filler flag. Also available at /v1/anime/21/episodes/1. |
| [Season map](https://anime-metadata-api.onrender.com/v1/anime/20958/seasons) | data.seasons, data.partial and data.branched. |
| [Slug profile](https://anime-metadata-api.onrender.com/v1/anime/one-piece-xamk74) | Re:Anime details. Append /episodes for a paginated episode list. |

Numeric anime IDs are AniList IDs. An episode number is specific to a title. For example, 21/1 means episode 1 of anime 21. The episode routes provide metadata and artwork. A missing image, rating or description can be null. Optional SIMKL, MAL, TVDB and TMDB identifiers come from provider records. There is no direct TMDB integration.

## Run the examples

Each example is a complete GraphQL document. Paste this helper into a browser console or a JavaScript module that supports fetch. It loads the selected document and checks for errors even on HTTP 200 responses.

```js
const base = 'https://anime-metadata-api.onrender.com'
async function anime(name, variables = {}) {
  const source = await fetch(base + '/examples/' + name + '.graphql')
  if (!source.ok) throw new Error('Unknown example')
  const query = await source.text()
  const response = await fetch(base + '/graphql', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, variables })
  })
  const result = await response.json()
  if (!response.ok || result.errors?.length) {
    throw new Error(result.errors?.[0]?.message || 'Request failed')
  }
  return result.data
}
console.log(await anime('search', { q: 'Attack on Titan' }))
```

For production, bundle the query documents with your client. If you want to display successful sections when another section fails, inspect both data and errors before throwing.

## Homepage and trending

There is no single Home field in the published AniList schema. Give each Page an alias and select one collection plus pageInfo per Page. This minimal query loads two sections in one network request.

```graphql
query Discover {
  trending: Page(perPage: 8) {
    media(type: ANIME, sort: [TRENDING_DESC, POPULARITY_DESC], isAdult: false) {
      id title { userPreferred } coverImage { large }
    }
  }
  upcoming: Page(perPage: 8) {
    media(type: ANIME, status: NOT_YET_RELEASED, sort: POPULARITY_DESC, isAdult: false) {
      id title { userPreferred } seasonYear
    }
  }
}
```

The [full home query](examples/home.graphql) adds this season, currently airing, popular all time and top rated. The [trending query](examples/trending.graphql) supports pagination. The GET homepage uses the current UTC quarter. Choose a season explicitly in GraphQL.

```js
const now = new Date()
const season = ['WINTER', 'SPRING', 'SUMMER', 'FALL'][Math.floor(now.getUTCMonth() / 3)]
const home = await anime('home', { season, year: now.getUTCFullYear(), size: 8 })
console.log(home.trending.media, home.popularThisSeason.media)
console.log((await anime('trending', { page: 2 })).Page.pageInfo)
```

**Trending rank** comes from the upstream catalog's sort order. A card can lack a numeric trending value. **Trend history** is separate. Use [history](examples/history.graphql) with an id variable, or query MediaTrend, Page.mediaTrends or Media.trends. The service stores one observation per UTC day when it fetches verified Re:Anime extra fields. It keeps up to 90 days while the local database survives. There is no backfill. A new instance may have only one data point. A query without mediaId searches up to 5,000 recent observations on this instance. Counts for inProgress and episode-level trend activity are unavailable.

## Airing calendar

Use [the calendar query](examples/schedule.graphql) with Unix timestamps in **seconds**. Both bounds are exclusive. For a calendar day in the viewer's local timezone, calculate each midnight independently. This handles clock changes on daylight saving days.

```js
const midnight = new Date()
midnight.setHours(0, 0, 0, 0)
const tomorrow = new Date(midnight)
tomorrow.setDate(tomorrow.getDate() + 1)
const range = { start: midnight.getTime() / 1000 - 1, end: tomorrow.getTime() / 1000 }
const { Page } = await anime('schedule', range)
for (const event of Page.airingSchedules) {
  console.log(event.media.title.userPreferred, event.episode,
              new Date(event.airingAt * 1000).toLocaleString())
}
```

Use pageInfo.hasNextPage to request further pages. Calendar titles often provide only userPreferred. Fetch Media(id: ...) for more title languages or details. For a countdown, subtract the current Unix time from airingAt. Negative timeUntilAiring means the timestamp has passed.

```graphql
query Next($id: Int!) {
  AiringSchedule(mediaId: $id, notYetAired: true, sort: TIME) {
    id episode airingAt timeUntilAiring
  }
  Media(id: $id, type: ANIME) {
    nextAiringEpisode { episode airingAt }
    airingSchedule(notYetAired: true, perPage: 10) {
      nodes { id episode airingAt }
      pageInfo { total hasNextPage }
    }
  }
}
```

- With no dates the service checks the next seven days. Set notYetAired to false for the previous seven days. A single mediaId can also include its next announced episode beyond the default upcoming window.
- Explicit windows may span up to eight days. Split a longer period into smaller requests. Historical coverage varies. For past episodes use the episode routes above.
- Negative schedule IDs are stable local identifiers derived from mediaId, episode and airingAt. They can change on rescheduling. Use mediaId for anime lookups. Schedule ID filters apply only inside the selected time window.
- Available sorting includes TIME, MEDIA_ID, EPISODE, ID and their descending forms. The provider may change release times.

## Search and profiles

Use [search](examples/search.graphql) with a q variable. The [details query](examples/details.graphql) accepts an id. GenreCollection returns the supported genre names.

```graphql
query Browse($page: Int = 1) {
  GenreCollection
  Page(page: $page, perPage: 12) {
    pageInfo { currentPage total lastPage hasNextPage }
    media(type: ANIME, genre: "Action", format: TV, sort: POPULARITY_DESC) {
      id title { english romaji } averageScore
    }
  }
}
```

The provider handles text, season, year, exact format and status, genres and sorting. Additional exclusions, multiple formats, score, popularity, episode count, country and adult filtering can run after provider pagination. Cards can be sparse and totals can precede filtering. The Hentai genre is used when the provider omits isAdult. This is unsuitable as an age gate.

Use a top-level Media query for full fields. Cards and related nodes can lack studios, staff, tags or statistics. Several cover sizes may point to the same file. The service checks SIMKL's reverse ID mapping and skips ambiguous matches. An unavailable optional provider can produce null. Only render remote descriptions as text unless you sanitize HTML.

## Season order

The season map follows anime PREQUEL and SEQUEL links in both directions. It preserves provider labels for numbered seasons and split parts. Connected specials, movies and OVAs can appear. A linked OVA may precede a title labeled Season 1. Use Media.relations for adaptations, side stories and other links.

Follow prequelIds and sequelIds when branched is true. A cycle, fetch failure, time budget or 20-entry traversal cap sets partial to true and leaves isFirst and isLast unknown. Unpublished links cannot be inferred.

## Errors and limits

| Result | Handling |
| --- | --- |
| HTTP 200 with errors | Check errors[].path and render any usable data. A missing Media can include extensions.status 404. |
| HTTP 400 | Check the query, variable types, fields, dates and pagination. |
| REST 404 | Check the route, ID or episode number. |
| REST 502 or 503 | Retry with backoff. Honor Retry-After or GraphQL extensions.retryAfter when present. |

Use page 1–25000 and perPage 1–50. Each GraphQL request allows 64 KiB, 2,000 parser tokens, 500 expanded selections, depth 16 and 10 lookup points. Page costs one, Media costs two, and simkl costs one. Seasons costs three. AiringSchedule, MediaTrend and nested airingSchedule each cost two. Nested trends, airingSchedules and mediaTrends each add one. Split expensive queries when necessary.

The calendar is cached for ten minutes, searches for 15 minutes, episodes for 30 minutes, detail records for six hours and SIMKL for 12 hours. Stale records may be served for up to seven extra days during provider failures. X-Cache appears on selected REST routes. Rate limits and outages at providers can still affect uncached requests.

## Run locally and deploy

Requires Python 3.11 or later. Run from the repository root.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python api.py --port 3000
```

Open http://127.0.0.1:3000/docs. The service needs HTTPS access to reanime.cz, just4anime.live and api.just4anime.live. The GraphQL catalog and calendar use Just4Anime. Re:Anime supplies slug lookups, extra details and a fallback for unfiltered searches. Enable optional SIMKL profile enrichment and fallback by setting SIMKL_CLIENT_ID in the server environment and allowing api.simkl.com. Keep keys out of client code, URLs and Git.

Render uses render.yaml, Gunicorn and /healthz. Set ANIME_CACHE_DB to choose the SQLite path. The free instance sleeps when idle and loses local cache and trend history on restart, spin-down or redeploy. Cold starts take longer. Repeated traffic benefits from caching. There is no unlimited throughput guarantee.
