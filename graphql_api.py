"""Read-only GraphQL adapter for anime clients."""
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from time import time
from types import SimpleNamespace

from graphql import (GraphQLError, build_schema, execute_sync, get_argument_values,
                     parse, validate)
from graphql.execution.collect_fields import collect_fields, collect_sub_fields

import catalog
import airing
import trends
from providers import NotFound, UpstreamError, plain_text

schema = build_schema(Path(__file__).with_name("schema.graphql").read_text())


def paging(args):
    page, size = args.get("page"), args.get("perPage")
    page, size = 1 if page is None else page, 50 if size is None else size
    if not 1 <= page <= 25000 or not 1 <= size <= 50:
        raise GraphQLError("Use page 1–25000 and perPage 1–50.")
    return page, size


def page_info(page, size, total, more):
    return {"currentPage": page, "perPage": size, "total": total, "hasNextPage": more,
            "lastPage": (total + size - 1) // size if total is not None else None}


def accepts(row, args):
    if row["type"] != "ANIME":
        return False
    if args.get("isAdult") is not None:
        adult = row["isAdult"]
        if adult is None:
            adult = "Hentai" in (row["genres"] or [])
        if adult != args["isAdult"]:
            return False
    if set(args.get("genre_not_in") or []) & set(row.get("genres") or []):
        return False
    if args.get("genre") and args["genre"] not in (row.get("genres") or []):
        return False
    filters = {k: v for k, v in args.items() if k.split("_")[0] in
               {"id", "format", "status", "episodes", "averageScore", "popularity", "countryOfOrigin"}}
    return airing.matches(row, filters)


def lookup(cache, args, page, size):
    if args.get("type") == "MANGA":
        raise GraphQLError("Only anime queries are supported.")
    media_id = args.get("id")
    if media_id is not None:
        if not 1 <= media_id <= 999999999:
            raise GraphQLError("Invalid anime ID.")
        try:
            row = catalog.media(catalog.profile(cache, media_id))
        except NotFound:
            return [], 0, False
        matches = accepts(row, args) and all(
            args.get(key) is None or row[key] == args[key]
            for key in ("season", "seasonYear", "format", "status"))
        return ([row] if page == 1 and matches else []), int(matches), False
    if len(args.get("search") or "") > 150:
        raise GraphQLError("Search terms are limited to 150 characters.")
    result = catalog.search_page(cache, args, page, size)
    rows = [catalog.media(item) for item in result["items"][:size]]
    for row in rows:
        row["_card"] = True
    return [r for r in rows if r["id"] and accepts(r, args)], result["total"], result["hasNext"]


def resolve_media(_, info, **args):
    cache = info.context
    rows, _, _ = lookup(cache, args, 1, 1 if args.get("id") else 5)
    for row in rows:
        if args.get("id") is None:
            row = catalog.media(catalog.profile(cache, row["id"]))
        if accepts(row, args):
            row["_detail"] = True
            return row
    raise GraphQLError("Not Found.", extensions={"status": 404})


page_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="home")


def resolve_page(_, info, **args):
    ctx = info.context
    if ctx.pages is None:
        # Resolve independent aliased shelves concurrently. Respect @include and @skip.
        ctx.pages = {}
        fields = collect_fields(schema, info.fragments, info.variable_values, schema.query_type,
                                info.operation.selection_set)
        groups = {alias: nodes for alias, nodes in fields.items() if nodes[0].name.value == "Page"}
        if len(groups) > 1:
            for alias, nodes in groups.items():
                ctx.pages[alias] = page_pool.submit(page_data, info, nodes)
    if info.path.key in ctx.pages:
        return ctx.pages[info.path.key].result()
    return page_data(info, info.field_nodes)


def page_data(info, nodes):
    args = get_argument_values(schema.query_type.fields["Page"], nodes[0], info.variable_values)
    page, size = paging(args)
    # Read the media arguments before resolving pageInfo, regardless of field order.
    fields = collect_sub_fields(schema, info.fragments, info.variable_values, info.return_type, nodes)
    selections = [nodes[0] for nodes in fields.values()
                  if nodes[0].name.value in ("media", "airingSchedules", "mediaTrends")]
    if len(selections) > 1:
        raise GraphQLError("Use separate Page aliases for different collections.")
    if not selections:
        return {"pageInfo": page_info(page, size, None, None)}
    selection = selections[0]
    name = selection.name.value
    params = get_argument_values(info.return_type.fields[name], selection, info.variable_values)
    if name == "media":
        rows, total, more = lookup(info.context, params, page, size)
    else:
        items = collection(info.context, name, params)
        total, more = len(items), page * size < len(items)
        rows = items[(page - 1) * size:page * size]
    return {"pageInfo": page_info(page, size, total, more), name: rows}


def collection(context, name, params, detail=None):
    if name == "airingSchedules":
        return airing.schedule(context, params, detail, context.now)
    return trends.read(context, params, detail)


def first_event(_, info, **args):
    name = "airingSchedules" if info.field_name == "AiringSchedule" else "mediaTrends"
    rows = collection(info.context, name, args)
    return rows[0] if rows else None


def media_connection(row, info, **args):
    if not row.get("_detail"):
        return None
    params = {k: v for k, v in args.items() if k not in ("page", "perPage")}
    params["mediaId"] = row["id"]
    name = "airingSchedules" if info.field_name == "airingSchedule" else "mediaTrends"
    items = collection(info.context, name, params, row)
    return connections([{"node": item, "id": item.get("id")} for item in items], args)


def next_airing(row, info):
    ctx = info.context
    if not row.get("_card"):
        return airing.next_entry(row, ctx.now)
    if row["status"] in ("FINISHED", "CANCELLED"):
        return None
    if ctx.upcoming is None:
        ctx.upcoming = {}
        for item in airing.schedule(ctx, {"notYetAired": True}, now=ctx.now):
            ctx.upcoming.setdefault(item["mediaId"], item)
    return ctx.upcoming.get(row["id"])


def connections(edges, args=None):
    result = {}
    if args is not None:
        page, size = paging(args)
        result["pageInfo"] = page_info(page, size, len(edges), page * size < len(edges))
        edges = edges[(page - 1) * size:page * size]
    return {**result, "edges": edges, "nodes": [e["node"] for e in edges]}


def relations(row, info):
    if "relations" not in row["_raw"]:
        return None
    return connections([{"node": catalog.media(r), "relationType": r.get("relationType")}
                        for r in catalog.relation_rows(row["_raw"])])


def person(row):
    return {"id": row.get("id"), "name": row.get("name"), "languageV2": row.get("language"),
            "image": {"large": row.get("image"), "medium": row.get("image")}}


def characters(row, info, **args):
    edges = [{"role": c.get("role"), "node": person(c), "actors": c.get("voiceActors") or []}
             for c in row["_raw"].get("characters") or [] if not args.get("role") or args["role"] == c.get("role")]
    for key in reversed(args.get("sort") or []):
        edges.sort(key=lambda e: e["node"]["id"] if key.startswith("ID") else
                   {"MAIN": 0, "SUPPORTING": 1}.get(e["role"], 2), reverse=key.endswith("_DESC"))
    return connections(edges, args)


def actors(edge, info, language=None):
    return [person(a) for a in edge["actors"] if not language or (a.get("language") or "").upper() == language]


def recommendations(row, info, **args):
    return connections([{"node": {"mediaRecommendation": catalog.media(r)}}
                        for r in row["_raw"].get("recommendations") or []], args)


def extras(row, info):
    if "_extras" not in row:
        row["_extras"] = catalog.extra_fields(info.context, row) if row.get("_detail") else {}
    return row["_extras"]


def extra_field(row, info, **args):
    if info.field_name in ("trending", "favourites") and row["_raw"].get(info.field_name) is not None:
        return row["_raw"][info.field_name]
    return extras(row, info).get(info.field_name)


def staff(row, info, **args):
    return connections([{"role": member.get("role"), "node": {"id": member.get("id"),
                        "name": {"full": member.get("name"), "userPreferred": member.get("name")}}}
                        for member in extras(row, info).get("staff") or []], args)


def studios(row, info, **args):
    studios = extras(row, info).get("studios")
    if studios:
        return connections([{"node": s, "isMain": s.get("is_main")} for s in studios
                            if args.get("isMain") is None or s.get("is_main") == args["isMain"]])
    if args.get("isMain") is False:
        return None
    return connections([{"node": {"name": name}} for name in row["_raw"].get("studios") or []])


def simkl(row, info):
    if row.get("_detail"):
        return row["_raw"].get("_simkl") or catalog.simkl_details(info.context, row["id"])


def seasons(row, info):
    if row.get("_detail"):
        return catalog.season_map(info.context, row["id"])


GENRES = ["Action", "Adventure", "Comedy", "Drama", "Ecchi", "Fantasy", "Hentai", "Horror",
          "Mahou Shoujo", "Mecha", "Music", "Mystery", "Psychological", "Romance", "Sci-Fi",
          "Slice of Life", "Sports", "Supernatural", "Thriller"]

schema.query_type.fields["GenreCollection"].resolve = lambda _, info: GENRES
for field in ("AiringSchedule", "MediaTrend"):
    schema.query_type.fields[field].resolve = first_event
for field in ("airingSchedule", "trends"):
    schema.get_type("Media").fields[field].resolve = media_connection
schema.get_type("Media").fields["nextAiringEpisode"].resolve = next_airing
schema.query_type.fields["Media"].resolve = resolve_media
schema.query_type.fields["Page"].resolve = resolve_page
schema.get_type("CharacterEdge").fields["voiceActors"].resolve = actors
for field in ("meanScore", "trending", "favourites", "source", "hashtag", "externalLinks", "rankings"):
    schema.get_type("Media").fields[field].resolve = extra_field
for resolver in (relations, characters, recommendations, studios, simkl, seasons, staff):
    schema.get_type("Media").fields[resolver.__name__].resolve = resolver
schema.get_type("Media").fields["description"].resolve = (
    lambda row, info, asHtml=False: row["description"] if asHtml else plain_text(row["description"]))


def check_cost(document):
    fragments = {d.name.value: d for d in document.definitions if d.kind == "fragment_definition"}
    remaining = 500
    lookups = 10

    def walk(selection, depth, parent=None):
        nonlocal remaining, lookups
        if not selection:
            return
        for field in selection.selections:
            remaining -= 1
            if field.kind == "field":
                lookups -= {"Media": 2, "Page": 1, "seasons": 0 if parent == "seasons" else 3, "simkl": 1, "AiringSchedule": 2,
                            "MediaTrend": 2, "airingSchedule": 2, "trends": 1,
                            "airingSchedules": 1, "mediaTrends": 1}.get(field.name.value, 0)
            if remaining < 0 or depth > 16 or lookups < 0:
                raise GraphQLError("Query exceeds complexity limits.")
            if field.kind == "fragment_spread":
                field = fragments.get(field.name.value)
            if field:
                walk(field.selection_set, depth + 1, field.name.value if field.kind == "field" else parent)

    for definition in document.definitions:
        if definition.kind == "operation_definition":
            walk(definition.selection_set, 1)


def handle(environ, cache):
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
        if not 0 < size <= 65536:
            raise GraphQLError("Send a JSON body of up to 64 KiB.")
        payload = json.loads(environ["wsgi.input"].read(size))
        if not isinstance(payload, dict) or not isinstance(payload.get("query"), str):
            raise GraphQLError("Expected a GraphQL query string.")
        variables, operation = payload.get("variables"), payload.get("operationName")
        if variables is not None and not isinstance(variables, dict):
            raise GraphQLError("variables must be an object.")
        if operation is not None and not isinstance(operation, str):
            raise GraphQLError("operationName must be a string.")
        document = parse(payload["query"], max_tokens=2000)
        check_cost(document)
        errors = validate(schema, document, max_errors=5)
        if errors:
            return "400 Bad Request", {"errors": [error.formatted for error in errors]}
        context = SimpleNamespace(get=cache.get, path=cache.path, now=int(time()), upcoming=None, pages=None)
        result = execute_sync(schema, document, context_value=context, variable_values=variables,
                              operation_name=operation)
        response = result.formatted
        for error, formatted in zip(result.errors or [], response.get("errors", [])):
            original = error.original_error
            if isinstance(original, NotFound):
                formatted["message"] = "Not Found."
            elif isinstance(original, UpstreamError):
                formatted["message"] = str(original)
                formatted["extensions"] = {"retryAfter": original.retry_after}
            elif original and not isinstance(original, GraphQLError):
                formatted["message"] = "Could not resolve this field."
        return "200 OK", response
    except GraphQLError as error:
        return "400 Bad Request", {"errors": [error.formatted]}
    except (ValueError, RecursionError):
        return "400 Bad Request", {"errors": [{"message": "Invalid or overly nested JSON or query."}]}
