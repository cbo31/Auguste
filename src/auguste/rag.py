"""Search over the user's example scenes and the Houdini docs, and the context the loop
puts in front of each request: the user's examples first, then node cards.

Keyword search with SQLite FTS5, from the standard library: requests are written in
English, so no embedding model is needed (ADR 0004). The index lives in memory and is
rebuilt when the example summaries or the docs corpus change.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading

from auguste import knowledge, paths

MAX_RESULTS = 6
MAX_EXAMPLES = 2  # examples put in front of a request
MAX_CARDS = 4  # node cards put in front of a request
CARD_CONTEXTS = ("sop", "obj", "lop")  # when a name exists in several, the first one wins
CHARS_PER_TOKEN = 3.5  # specs and parm names are denser than prose
KINDS = {"examples": ("example",), "docs": ("node", "page"), "both": ("example", "node", "page")}
STOPWORDS = frozenset(
    "the and for with from into onto called named new that this then are can will not all "
    "create make build add set use using want need please node nodes network scene houdini setup".split()
)
_lock = threading.RLock()
_cache: dict = {}


def context(text: str, budget_tokens: int) -> str:
    """What the loop reads for the model before it answers: examples, then node cards."""
    budget = int(budget_tokens * CHARS_PER_TOKEN)
    blocks = []
    examples, covered = [], set()
    for row in search(text, KINDS["examples"], MAX_EXAMPLES, min_matches=2):
        entry = _state()["examples"][row["id"]]
        full, short = _example_text(entry, spec=True), _example_text(entry, spec=False)
        chosen = full if len(full) <= budget else short
        if len(chosen) <= budget:
            examples.append(chosen)
            budget -= len(chosen)
            covered |= set(entry["node_types"]) if chosen is full else set()
    if examples:
        blocks.append("<examples>\n" + "\n".join(examples) + "\n</examples>")
    cards = []
    for name in named_nodes(text):
        if name.split("/")[-1].split("-")[0] in covered:  # the example already shows this type in use
            continue
        card = knowledge.node_card([name])
        if len(card) <= budget:
            cards.append(card)
            budget -= len(card)
    if cards:
        blocks.append("<cards>\n" + "\n".join(cards) + "\n</cards>")
    return "\n".join(blocks)


def rag_search(query: str = "", source: str = "both", id: str | None = None) -> str:  # noqa: A002
    """The model's own search: example scenes and docs by keywords, or one result by id."""
    if id:
        entry = _state()["examples"].get(id)
        return _example_text(entry, spec=True) if entry else knowledge.read_page(id)
    rows = search(query, KINDS.get(source, KINDS["both"]), MAX_RESULTS)
    if not rows:
        return f"Nothing matches '{query}'."
    return "\n".join(f"{row['id']} - {row['title']}: {row['body'][:140]}" for row in rows)


def search(query: str, kinds: tuple, limit: int, min_matches: int = 1) -> list[dict]:
    """Best rows for the words of `query`. `min_matches`: how many different words must be found."""
    stems = _stems(query)
    if not stems:
        return []
    match = " OR ".join(f'"{stem}"*' for stem in stems)
    marks = ",".join("?" * len(kinds))
    sql = (f"select kind, id, title, body from items where items match ? and kind in ({marks}) "
           "order by bm25(items, 0, 0, 4.0, 1.0) limit ?")  # fmt: skip
    with _lock:
        found = _state()["db"].execute(sql, (match, *kinds, limit * 4)).fetchall()
    rows = [dict(zip(("kind", "id", "title", "body"), row)) for row in found]
    needed = min(min_matches, len(stems))
    return [row for row in rows if _matches(row, stems) >= needed][:limit]


def named_nodes(text: str) -> list[str]:
    """Node types the request names word for word: `noisy heightfield` -> sop/heightfield, sop/heightfield_noise.

    Deliberately strict. A card that is not needed is paid again on every model call, and a
    request that names no node type is better served by the user's examples.
    """
    roots = {_root(word) for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOPWORDS}
    best: dict[str, tuple] = {}
    for page in _state()["pages"]:
        if page["type"] != "node" or page["context"] not in CARD_CONTEXTS:
            continue
        name = page["id"].rsplit("/", 1)[-1]
        base = re.sub(r"-[\d.]+$", "", name)  # scatter-2.0 -> scatter
        tokens = re.findall(r"[a-z0-9]+", base)
        if tokens and all(_root(token) in roots for token in tokens):
            rank = (CARD_CONTEXTS.index(page["context"]), -len(name), name)
            if base not in best or rank < best[base][0]:
                best[base] = (rank, len(tokens), f"{page['context']}/{name}")
    ordered = sorted(best.values(), key=lambda found: (-found[1], found[0]))  # the most specific names first
    return [name for _, _, name in ordered[:MAX_CARDS]]


def _root(word: str) -> str:
    """A word without its ending, so `noisy` equals `noise` and `points` equals `point`."""
    for ending in ("ing", "ed", "es", "s", "y", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def _stems(query: str) -> list[str]:
    """Search words without their last letter, so `noisy` finds `noise` and `bricks` finds `brick`."""
    words = [word for word in re.findall(r"[a-z0-9]+", query.lower()) if len(word) > 2 and word not in STOPWORDS]
    return list(dict.fromkeys(word[:-1] if len(word) > 4 else word for word in words))


def _matches(row: dict, stems: list[str]) -> int:
    words = re.findall(r"[a-z0-9]+", f"{row['title']} {row['body']}".lower())
    return sum(any(word.startswith(stem) for word in words) for stem in stems)


def _example_text(entry: dict, spec: bool) -> str:
    lines = [f"## {entry['id']}", entry["summary"]]
    if entry["notes"]:
        lines.append("notes: " + " | ".join(entry["notes"]))
    if spec:
        lines.append("spec: " + json.dumps(entry["spec"], separators=(",", ":")))
    else:
        lines.append(f"spec: too long to show here, read it with rag_search(id='{entry['id']}')")
    return "\n".join(lines)


def _state() -> dict:
    """The in-memory index and the example entries, rebuilt when a source file changes."""
    with _lock:
        folder = knowledge.docs_dir()
        files = sorted((paths.examples_dir() / ".index").glob("*.json"))
        stamp = (str(folder), tuple((path.name, path.stat().st_mtime) for path in files))
        if _cache.get("stamp") != stamp:
            entries = [entry for path in files for entry in json.loads(path.read_text("utf-8"))]
            rows = [("example", entry["id"], f"{entry['file']} {' '.join(entry['node_types'])}",
                     f"{entry['summary']} {' '.join(entry['notes'])}") for entry in entries]  # fmt: skip
            pages = json.loads((folder / "index.json").read_text("utf-8"))["pages"] if folder else []
            rows += [("node" if page["type"] == "node" else "page", page["id"],
                      f"{page['title']} {page['id'].rsplit('/', 1)[-1]}", page["summary"]) for page in pages]  # fmt: skip
            db = sqlite3.connect(":memory:", check_same_thread=False)
            db.execute("create virtual table items using fts5(kind unindexed, id unindexed, title, body)")
            db.executemany("insert into items values (?, ?, ?, ?)", rows)
            _cache.update(stamp=stamp, db=db, pages=pages, examples={entry["id"]: entry for entry in entries})
        return _cache
