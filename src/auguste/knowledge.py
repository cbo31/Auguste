"""node_card and docs pages, read from the corpus built by `auguste.docs`. Search is in `auguste.rag`."""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from auguste import paths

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
        return "No docs corpus yet: it is built when the Auguste panel opens. Use the parm names you know."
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
    else:  # all parms: name, label, type, default and menu are enough; a filter shows the descriptions
        lines = [line.partition("): ")[0] + ")" if line.startswith("- ") and "): " in line else line for line in lines]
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


def read_page(page_id: str) -> str:
    """One docs page by id, capped."""
    folder = docs_dir()
    path = folder / "pages" / f"{page_id}.md" if folder else None
    if path is None or not path.is_file():
        return f"No page with id '{page_id}'."
    text = path.read_text("utf-8").split("---", 2)[-1].strip()
    if len(text) > MAX_PAGE_CHARS:
        text = text[:MAX_PAGE_CHARS] + f"\n[truncated: {len(text)} characters in total]"
    return text
