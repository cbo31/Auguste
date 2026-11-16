"""node_card and rag_search, answered from the docs corpus built by `auguste.docs`.

Search is plain keyword scoring over page titles and summaries. Step 3 replaces it with
an embedding index and adds the user's example scenes.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from auguste import paths

MAX_RESULTS = 6
MAX_PAGE_CHARS = 6000  # ~1.5k tokens of one page
MAX_CARD_LINES = 60


def docs_dir() -> Path | None:
    """The newest docs corpus on this machine, or None if `auguste.docs build` never ran."""
    builds = [path for path in paths.docs_root().glob("*") if (path / "index.json").is_file()]
    return max(builds, key=lambda path: [int(n) for n in re.findall(r"\d+", path.name)], default=None)


@functools.lru_cache(maxsize=1)
def _index(folder: Path) -> list[dict]:
    return json.loads((folder / "index.json").read_text("utf-8"))["pages"]


def node_card(types: list[str], parm_filter: str | None = None) -> str:
    """Cards for `context/type` names such as `sop/scatter`."""
    folder = docs_dir()
    if folder is None:
        return "No docs corpus found. Run: python -m auguste.docs build --hfs <houdini>"
    return "\n".join(_one_card(folder, name, parm_filter) for name in types)


def _one_card(folder: Path, name: str, parm_filter: str | None) -> str:
    context, _, type_name = name.lower().partition("/")
    path = folder / "cards" / context / (type_name.replace("::", "--") + ".md")
    if not path.is_file():
        path = _card_by_type(folder, context, type_name)
    if path is None:
        close = [p["context"] + "/" + p["node_type"] for p in _index(folder)
                 if p["type"] == "node" and type_name.split("::")[-1] in p["node_type"].lower()]  # fmt: skip
        hint = f" Close: {', '.join(close[:8])}" if close else ""
        return f"# {name}: no card.{hint}"
    lines = path.read_text("utf-8").splitlines()
    if parm_filter:
        wanted = parm_filter.lower()
        lines = [line for line in lines if not line.startswith("- ") or wanted in line.lower()]
    return "\n".join(lines[:MAX_CARD_LINES])


def _card_by_type(folder: Path, context: str, type_name: str) -> Path | None:
    """Card of a type given without namespace or version (`rigpose` -> `kinefx::rigpose`)."""
    for page in _index(folder):
        if page["type"] != "node" or page["context"] != context:
            continue
        parts = page["node_type"].lower().split("::")
        if type_name in parts or type_name == page["node_type"].lower():
            path = folder / "cards" / (page["id"].removeprefix("nodes/") + ".md")
            if path.is_file():
                return path
    return None


def rag_search(query: str = "", source: str = "both", id: str | None = None) -> str:  # noqa: A002
    """Search the docs by keywords, or read one page by id."""
    folder = docs_dir()
    if folder is None:
        return "No docs corpus found. Run: python -m auguste.docs build --hfs <houdini>"
    if id:
        return _read_page(folder, id)
    if source == "examples":
        return "No example scenes are indexed yet."
    words = [word for word in re.findall(r"[a-z0-9_]+", query.lower()) if len(word) > 1]
    scored = sorted(((_score(page, words), page) for page in _index(folder)), key=lambda pair: -pair[0])
    hits = [page for score, page in scored[:MAX_RESULTS] if score > 0]
    if not hits:
        return f"No docs page matches '{query}'."
    return "\n".join(f"{page['id']} - {page['title']}: {page['summary'][:140]}" for page in hits)


def _score(page: dict, words: list[str]) -> float:
    title = page["title"].lower()
    name = page["id"].lower().rsplit("/", 1)[-1]
    summary = page["summary"].lower()
    score = 0.0
    for word in words:
        score += 4 * (word == name) + 3 * (word in title.split()) + 2 * (word in name) + (word in summary)
    return score - 0.5 * (page["type"] not in ("node", "page", "vex"))  # nodes and guides first


def _read_page(folder: Path, page_id: str) -> str:
    path = folder / "pages" / f"{page_id}.md"
    if not path.is_file():
        return f"No page with id '{page_id}'."
    text = path.read_text("utf-8").split("---", 2)[-1].strip()
    if len(text) > MAX_PAGE_CHARS:
        text = text[:MAX_PAGE_CHARS] + f"\n[truncated: {len(text)} characters in total]"
    return text
