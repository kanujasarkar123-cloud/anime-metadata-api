"""Read-only GraphQL adapter for anime clients."""
import json
from pathlib import Path

from graphql import (GraphQLError, build_schema, execute_sync, get_argument_values,
                     parse, validate)
from graphql.execution.collect_fields import collect_sub_fields

import catalog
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
    return True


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


def resolve_page(_, info, **args):
    page, size = paging(args)
    # Read the media arguments before resolving pageInfo, regardless of field order.
    fields = collect_sub_fields(schema, info.fragments, info.variable_values, info.return_type, info.field_nodes)
    selections = [nodes[0] for nodes in fields.values() if nodes[0].name.value == "media"]
    if len(selections) > 1:
        raise GraphQLError("Use separate Page aliases for different searches.")
    if not selections:
        return {"pageInfo": page_info(page, size, None, None)}
    params = get_argument_values(info.return_type.fields["media"], selections[0], info.variable_values)
    rows, total, more = lookup(info.context, params, page, size)
    return {"pageInfo": page_info(page, size, total, more), "media": rows}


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
    lookups = 5

    def walk(selection, depth):
        nonlocal remaining, lookups
        if not selection:
            return
        for field in selection.selections:
            remaining -= 1
            if field.kind == "field" and field.name.value in ("Media", "Page", "seasons", "simkl"):
                lookups -= 1
            if remaining < 0 or depth > 16 or lookups < 0:
                raise GraphQLError("Query exceeds complexity limits.")
            if field.kind == "fragment_spread":
                field = fragments.get(field.name.value)
            if field:
                walk(field.selection_set, depth + 1)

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
        result = execute_sync(schema, document, context_value=cache, variable_values=variables,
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
