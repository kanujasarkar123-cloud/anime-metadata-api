"""Static documentation and reusable operations for the public read-only endpoints."""
import io
import json
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path

import markdown

import graphql_api

ROOT = Path(__file__).parent
EXAMPLES = {file.name: file.read_text() for file in (ROOT / "examples").glob("*.graphql")}
SCHEMA = (ROOT / "schema.graphql").read_text()


@lru_cache(maxsize=2)
def documentation(path):
    source = ROOT / ("README.md" if path == "/docs" else "COMPATIBILITY.md")
    text = source.read_text().replace("](COMPATIBILITY.md)", "](/docs/compatibility)")
    text = text.replace("](README.md)", "](/docs)").replace("](examples/", "](/examples/")
    text = text.replace("](schema.graphql)", "](/schema.graphql)")
    body = markdown.markdown(text, extensions=["fenced_code", "tables", "toc", "sane_lists"])
    return (ROOT / "docs.html").read_text().replace("<!--CONTENT-->", body)


def static(path):
    if path in ("/docs", "/docs/compatibility"):
        return "text/html", documentation(path)
    if path == "/schema.graphql":
        return "text/plain", SCHEMA
    if path.startswith("/examples/") and path[10:] in EXAMPLES:
        return "text/plain", EXAMPLES[path[10:]]
    return None


def feed(path, params, cache):
    today = datetime.now(timezone.utc).date()
    name = path.split("/")[-1]
    size = int(params.get("limit", [8 if name == "home" else 10])[0])
    page = int(params.get("page", [1])[0])
    if not 1 <= size <= 50 or not 1 <= page <= 25000:
        raise ValueError
    variables = {"size": size, "page": page}
    if name == "schedule":
        day = date.fromisoformat(params.get("date", [today.isoformat()])[0])
        start = (day - date(1970, 1, 1)).days * 86400
        if start <= 0 or start + 86400 > 2147483647:
            raise ValueError
        variables.update(start=start - 1, end=start + 86400)
    elif name == "home":
        variables.update(year=today.year, season=["WINTER", "SPRING", "SUMMER", "FALL"][(today.month - 1) // 3])
    raw = json.dumps({"query": EXAMPLES[name + ".graphql"], "variables": variables}).encode()
    return graphql_api.handle({"wsgi.input": io.BytesIO(raw), "CONTENT_LENGTH": str(len(raw))}, cache)
