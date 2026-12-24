"""Export example hip files to compact summaries for the RAG.

Run with hython, as its own process, so the scene open in Houdini is never touched:

    hython ingest.py <examples folder> [--force]

Each hip becomes `<folder>/.index/<file name>.json`: one entry per root network (/obj,
/stage...) with a one-line summary, the sticky notes and box labels, and the network as
a build_network spec, so the agent can rebuild an example almost as it is.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import hou

ROOTS = ("/obj", "/stage", "/out", "/mat", "/tasks", "/ch", "/img")
HIP_SUFFIXES = (".hip", ".hipnc", ".hiplc")
CODE_PARMS = ("snippet", "python", "code", "script")
MAX_PARMS = 40  # changed parms kept per node
MAX_KEYS = 20
MAX_TEXT = 300
MAX_CODE = 3000
FOLDERS = (hou.parmTemplateType.Folder, hou.parmTemplateType.FolderSet)


def ingest_folder(folder: Path, force: bool = False) -> dict:
    """Export every hip of `folder` that is newer than its summary. Returns what was done."""
    index = folder / ".index"
    index.mkdir(parents=True, exist_ok=True)
    hips = sorted(path for path in folder.iterdir() if path.suffix in HIP_SUFFIXES)
    done = {"indexed": [], "up_to_date": [], "failed": {}}
    for hip in hips:
        target = index / f"{hip.name}.json"
        if not force and target.is_file() and target.stat().st_mtime >= hip.stat().st_mtime:
            done["up_to_date"].append(hip.name)
            continue
        try:
            hou.hipFile.load(str(hip), suppress_save_prompt=True, ignore_load_warnings=True)
            target.write_text(json.dumps(scene_entries(hip.name), separators=(",", ":")), "utf-8")
            done["indexed"].append(hip.name)
        except (hou.Error, OSError) as error:
            done["failed"][hip.name] = " ".join(str(error).split())[:200]
    kept = {f"{hip.name}.json" for hip in hips}
    for stale in index.glob("*.json"):  # summaries of hips the user removed
        if stale.name not in kept:
            stale.unlink()
    return done


def scene_entries(file_name: str) -> list[dict]:
    """One entry per non-empty root network of the scene that is loaded now."""
    entries = []
    for root in ROOTS:
        node = hou.node(root)
        if node is None or not node.children():
            continue
        nodes = [node_spec(child) for child in node.children()]
        notes = _notes(node)
        entries.append({
            "id": f"{file_name}:{root}",
            "file": file_name,
            "summary": "; ".join(_chain(child) for child in node.children())[:600],
            "notes": notes,
            "node_types": sorted(_types(nodes)),
            "spec": {"parent": root, "nodes": nodes},
        })  # fmt: skip
    return entries


def node_spec(node: hou.Node) -> dict:
    """A node as a build_network spec: type, name, inputs, changed parms, code, children."""
    spec: dict = {"type": node.type().name(), "name": node.name()}
    inputs = _inputs(node)
    if inputs:
        spec["inputs"] = inputs
    parms = {}
    for parm in node.parms():
        if parm.isAtDefault() or parm.parmTemplate().type() in FOLDERS or len(parms) >= MAX_PARMS:
            continue
        if parm.name() in CODE_PARMS and "code" not in spec:
            spec["code"] = parm.unexpandedString()[:MAX_CODE]
        else:
            parms[parm.name()] = _parm_value(parm)
    if parms:
        spec["parms"] = parms
    flags = [flag for flag, test in (("bypass", "isBypassed"), ("template", "isTemplateFlagSet"))
             if getattr(node, test, lambda: False)()]  # fmt: skip
    if getattr(node, "isDisplayFlagSet", lambda: False)() and node.parent().path() not in ROOTS:
        flags.append("display")
    if flags:
        spec["flags"] = flags
    if node.comment():
        spec["comment"] = node.comment()[:MAX_TEXT]
    if node.children() and not node.isLockedHDA():  # the inside of an asset is not the user's setup
        spec["children"] = [node_spec(child) for child in node.children()]
    return spec


def _inputs(node: hou.Node) -> list:
    """Sources in input order: a sibling's name, `inputN` for a subnet input, {from, output}, or None."""
    connections = node.inputConnections()
    sources: list = [None] * (max((c.inputIndex() for c in connections), default=-1) + 1)
    for connection in connections:
        item, source = connection.inputItem(), connection.inputNode()
        if isinstance(item, hou.SubnetIndirectInput):
            sources[connection.inputIndex()] = f"input{item.number() + 1}"
        elif source is not None and connection.outputIndex() > 0:
            sources[connection.inputIndex()] = {"from": source.name(), "output": connection.outputIndex()}
        elif source is not None:
            sources[connection.inputIndex()] = source.name()
    return sources


def _parm_value(parm: hou.Parm):
    """The value in the form build_network takes: a scalar, {expr} or {keys}."""
    keyframes = parm.keyframes()
    if len(keyframes) > 1:
        return {"keys": [[key.frame(), round(key.value(), 4)] for key in keyframes[:MAX_KEYS]]}
    if keyframes:
        try:
            python = parm.expressionLanguage() == hou.exprLanguage.Python
            return {"expr": parm.expression(), **({"language": "python"} if python else {})}
        except hou.Error:
            pass
    value = parm.unexpandedString() if isinstance(parm.eval(), str) else parm.eval()
    if isinstance(value, float):
        return round(value, 4)
    return value[:MAX_TEXT] if isinstance(value, str) else value


def _chain(node: hou.Node) -> str:
    """`terrain (geo): heightfield > heightfield_noise`: a network in one line."""
    inside = [] if node.isLockedHDA() else [child.type().name().split("::")[0] for child in node.children()]
    unique = list(dict.fromkeys(inside))  # keep the order, drop the repeats
    return f"{node.name()} ({node.type().name()})" + (f": {' > '.join(unique[:25])}" if unique else "")


def _notes(root: hou.Node) -> list[str]:
    """Sticky notes and network box labels, at any depth: they carry the user's intent."""
    found = []
    for network in (root, *root.allSubChildren(recurse_in_locked_nodes=False)):
        if not network.isNetwork():
            continue
        found += [" ".join(note.text().split())[:MAX_TEXT] for note in network.stickyNotes() if note.text().strip()]
        for box in network.networkBoxes():
            if box.comment().strip():
                names = ", ".join(node.name() for node in box.nodes()[:12])
                found.append(f"{box.comment().strip()}: {names}"[:MAX_TEXT])
    return found[:30]


def _types(nodes: list[dict]) -> set[str]:
    found = set()
    for node in nodes:
        found.add(node["type"].split("::")[0])
        found |= _types(node.get("children") or [])
    return found


if __name__ == "__main__":
    arguments = [value for value in sys.argv[1:] if value != "--force"]
    if len(arguments) != 1 or not Path(arguments[0]).is_dir():
        sys.exit("usage: hython ingest.py <examples folder> [--force]")
    print(json.dumps(ingest_folder(Path(arguments[0]), force="--force" in sys.argv)))
