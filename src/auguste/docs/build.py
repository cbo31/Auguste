"""Build the docs corpus: one Markdown file per help page, one compact card per node type."""

from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path

from auguste.docs.cards import collect_items, name_items, node_card
from auguste.docs.source import HelpSource
from auguste.docs.wiki import INCLUDE, TITLE, Block, find_anchor, inline, parse, render

MAX_INCLUDE_DEPTH = 6
CHARS_PER_TOKEN = 4  # rough estimate, good enough to compare budgets
CONTEXT_SUFFIX = {"out": "ROP", "obj": "OBJ"}
TYPE_CONTEXTS = {"vex": "vex", "hom": "hom", "py": "python", "expression": "expression", "hscript": "hscript"}  # fmt: skip


def build(help_dir: Path, out_dir: Path, version: str, enrichment: dict | None = None) -> dict:
    """Convert the whole help to `out_dir`; return the stats. Safe to re-run."""
    source = HelpSource(help_dir)
    work_dir = out_dir.with_name(out_dir.name + ".tmp")
    shutil.rmtree(work_dir, ignore_errors=True)
    trees: dict[str, Block] = {}
    index, used = [], set()
    stats = {"houdini_version": version, "pages": 0, "cards": 0, "chars": 0, "card_chars": 0,
             "parms": 0, "parms_named": 0, "enriched": bool(enrichment)}  # fmt: skip

    for page_id in source.page_ids():
        root, summary = parse(source.read(page_id))
        meta = page_meta(page_id, root, version)
        if meta is None:
            continue
        resolve_includes(root, page_id, source, trees)
        info = type_info(enrichment, meta)
        parms = collect_items(root, "parameters")
        name_items(parms, info)
        markdown = render_page(meta, summary, root, source.examples(page_id))
        if markdown is None:
            continue
        file_id = unique_id(page_id, used)
        write(work_dir / "pages" / f"{file_id}.md", markdown)
        entry = {**meta, "summary": summary, "tokens": len(markdown) // CHARS_PER_TOKEN}
        if meta["type"] == "node":
            inputs, outputs = collect_items(root, "inputs"), collect_items(root, "outputs")
            card = node_card(meta, summary, parms, inputs, outputs, info)
            write(work_dir / "cards" / f"{file_id.removeprefix('nodes/')}.md", card)
            stats["cards"] += 1
            stats["card_chars"] += len(card)
            stats["parms"] += len(parms)
            stats["parms_named"] += sum(1 for item in parms if item.name)
        stats["pages"] += 1
        stats["chars"] += len(markdown)
        index.append(entry)

    stats["tokens"] = stats["chars"] // CHARS_PER_TOKEN
    stats["card_tokens"] = stats["card_chars"] // CHARS_PER_TOKEN
    write(work_dir / "index.json", json.dumps({"stats": stats, "pages": index}, indent=1))
    shutil.rmtree(out_dir, ignore_errors=True)
    work_dir.rename(out_dir)
    return stats


def page_meta(page_id: str, root: Block, version: str) -> dict | None:
    """YAML header fields of a page; None for fragments and redirects."""
    kind = root.prop("type") or "page"
    if kind == "include" or root.prop("redirect") or page_id.endswith("-"):
        return None  # a trailing '-' marks the page of a superseded node version
    title = next((m[1] for b in root.children if (m := TITLE.match(b.text))), page_id.split("/")[-1])
    meta = {"id": page_id, "title": inline(title), "type": kind}
    if kind == "node":
        context = (root.prop("context") or page_id.split("/")[-2]).lower()
        internal = root.prop("internal") or page_id.split("/")[-1]
        names = [root.prop("namespace"), internal, root.prop("version")]
        meta["title"] = f"{meta['title']} {CONTEXT_SUFFIX.get(context, context.upper())}"
        meta["context"] = context
        # some pages already spell the full `namespace::name::version` in #internal
        meta["node_type"] = internal if "::" in internal else "::".join(n for n in names if n)
    else:
        prefix = next((p for p in TYPE_CONTEXTS if kind.startswith(p)), None)
        meta["context"] = TYPE_CONTEXTS.get(prefix, "other")
    meta["houdini_version"] = version
    return meta


def type_info(enrichment: dict | None, meta: dict) -> dict | None:
    """Hython enrichment entry of a node page, if any."""
    if not enrichment or meta["type"] != "node":
        return None
    exact = enrichment.get(f"{meta['context']}/{meta['node_type']}")
    unversioned = re.sub(r"::[\d.]+$", "", meta["node_type"])
    return exact or enrichment.get(f"{meta['context']}/{unversioned}")


def resolve_includes(root: Block, page_id: str, source: HelpSource, trees: dict, depth: int = 0) -> None:
    """Replace `:include path#anchor:` lines and `#contentfrom:` by the content they name."""
    children: list[Block] = []
    for block in root.children:
        match = INCLUDE.match(block.text) if block.code is None else None
        if match:
            children += included(match[1], page_id, source, trees, depth)
            continue
        if block.code is None:
            resolve_includes(block, page_id, source, trees, depth)
            origin = block.prop("contentfrom")
            if origin:
                for found in included(origin, page_id, source, trees, depth):
                    block.children += found.body()
        children.append(block)
    root.children = children


def included(target: str, page_id: str, source: HelpSource, trees: dict, depth: int) -> list[Block]:
    """Blocks named by an include target such as `/shelf/scatter#includeme`."""
    path, _, anchor = target.partition("#")
    target_id = source.resolve(path, page_id)
    if target_id is None or depth >= MAX_INCLUDE_DEPTH:
        return []
    if target_id not in trees:
        trees[target_id] = parse(source.read(target_id))[0]
        resolve_includes(trees[target_id], target_id, source, trees, depth + 1)
    tree = trees[target_id]
    if not anchor:
        return copy.deepcopy(tree.children)
    blocks = find_anchor(tree, anchor.rstrip("/"))
    if anchor.endswith("/"):  # trailing slash: only what is inside the anchored block
        blocks = [child for block in blocks for child in block.body()]
    return copy.deepcopy(blocks)


def render_page(meta: dict, summary: str, root: Block, examples: list) -> str | None:
    """Full Markdown of a page, YAML header included; None when the page is empty."""
    body = render(root.children)
    if examples:
        body += ["", "## Example files", ""]
        body += [f"- **{name}** (`{path}`): {text}".rstrip(": ") for name, path, text in examples]
    if not summary and not any(body):
        return None
    header = ["---", *(f"{key}: {yaml_value(value)}" for key, value in meta.items()), "---"]
    lines = [*header, "", f"# {meta['title']}", "", summary, "", *body]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def yaml_value(value: str) -> str:
    plain = re.fullmatch(r"[A-Za-z_][\w ./-]*", value)
    return value if plain else json.dumps(value, ensure_ascii=False)


def unique_id(page_id: str, used: set[str]) -> str:
    """File id safe on case-insensitive file systems (Windows, macOS)."""
    file_id = re.sub(r'[<>:"|?*]', "_", page_id)
    while file_id.lower() in used:
        file_id += "_"
    used.add(file_id.lower())
    return file_id


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
