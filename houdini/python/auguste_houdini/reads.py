"""Read-only actions: scene_summary, inspect_nodes, verify. Results are compact on purpose."""

from __future__ import annotations

import hou

MAX_LISTED = 30  # nodes, attributes or errors listed before "+N more"
MAX_PARMS = 40
MAX_TEXT = 200
ROOTS = ("/obj", "/stage", "/out", "/mat", "/tasks", "/ch", "/img")


def scene_summary() -> dict:
    """Hip file, frame range, selection and top-level networks with error counts."""
    start, end = hou.playbar.frameRange()
    summary = {
        "hip": hou.hipFile.basename(),
        "unsaved_changes": hou.hipFile.hasUnsavedChanges(),
        "frame": hou.frame(),
        "range": [start, end],
        "fps": hou.fps(),
        "selected": [node.path() for node in hou.selectedNodes()[:10]],
        "networks": {},
    }
    for root in ROOTS:
        node = hou.node(root)
        if node is None or not node.children():
            continue
        children = node.children()
        summary["networks"][root] = _capped([_child_line(child) for child in children])
    return summary


def _child_line(node: hou.Node) -> str:
    inside = _own_children(node)
    bad = sum(1 for child in inside if child.errors())
    detail = f", {len(inside)} nodes" if inside else ""
    return f"{node.name()} ({node.type().name()}{detail}{f', {bad} in error' if bad else ''})"


def inspect_nodes(paths: list[str], include: list[str] | None = None) -> dict:
    """Compact state of nodes. `include` adds geometry, children, cook_time, all_parms, keyframes, code."""
    include = set(include or [])
    result = {}
    for node in _resolve(paths)[:MAX_LISTED]:
        result[node.path()] = _node_info(node, include)
    missing = [path for path in paths if "*" not in path and hou.node(path) is None]
    if missing:
        result["not_found"] = missing
    return result


def _resolve(paths: list[str]) -> list[hou.Node]:
    nodes: list[hou.Node] = []
    for path in paths:
        if "*" in path:
            parent_path, _, pattern = path.rpartition("/")
            parent = hou.node(parent_path or "/")
            nodes += list(parent.glob(pattern)) if parent else []
        elif hou.node(path) is not None:
            nodes.append(hou.node(path))
    return nodes


def _node_info(node: hou.Node, include: set) -> dict:
    info: dict = {"type": node.type().name()}
    inputs = [source.name() if source else None for source in node.inputs()]
    if inputs:
        info["inputs"] = inputs
    flags = [name for name, test in (("display", "isDisplayFlagSet"), ("render", "isRenderFlagSet"),
                                     ("bypass", "isBypassed")) if getattr(node, test, lambda: False)()]  # fmt: skip
    if flags:
        info["flags"] = flags
    if node.comment():
        info["comment"] = node.comment()[:MAX_TEXT]
    parms = _parm_values(node, changed_only="all_parms" not in include, keys="keyframes" in include)
    if parms:
        info["parms"] = parms
    info.update(_problems(node))
    if "code" in include:
        code = {p.name(): p.unexpandedString() for p in node.parms() if p.name() in ("snippet", "python", "code")}
        info.update(code)
    if "geometry" in include:
        info["geometry"] = geometry_stats(node)
    if "children" in include:
        info["children"] = _capped([_wiring_line(child) for child in node.children()], 200)
    if "cook_time" in include:
        timed = sorted(_own_children(node) or [node], key=_cook_ms, reverse=True)
        info["slowest_ms"] = {n.path(): round(_cook_ms(n), 1) for n in timed[:10] if _cook_ms(n) > 0}
    return info


def _parm_values(node: hou.Node, changed_only: bool, keys: bool) -> dict:
    values: dict = {}
    for parm in node.parms():
        if changed_only and parm.isAtDefault():
            continue
        if parm.parmTemplate().type() in (hou.parmTemplateType.Folder, hou.parmTemplateType.FolderSet):
            continue
        if len(values) >= MAX_PARMS:
            values["..."] = "more parms not shown"
            break
        values[parm.name()] = _parm_value(parm, keys)
    return values


def _parm_value(parm: hou.Parm, keys: bool):
    keyframes = parm.keyframes()
    if keyframes and keys:
        return {"keys": [[key.frame(), key.value()] for key in keyframes[:MAX_LISTED]]}
    try:
        if keyframes:
            return "=" + parm.expression()
    except hou.Error:
        return f"animated, {len(keyframes)} keys"
    value = parm.unexpandedString() if isinstance(parm.eval(), str) else parm.eval()
    if isinstance(value, float):
        return round(value, 4)
    return value[:MAX_TEXT] if isinstance(value, str) else value


def _wiring_line(node: hou.Node) -> str:
    sources = ", ".join(source.name() if source else "-" for source in node.inputs())
    error = " ERROR" if node.errors() else ""
    return f"{node.name()} ({node.type().name()})" + (f" <- {sources}" if sources else "") + error


def _cook_ms(node: hou.Node) -> float:
    try:
        return float(node.lastCookTime())
    except (hou.Error, AttributeError):
        return 0.0


def _problems(node: hou.Node) -> dict:
    problems = {}
    for kind in ("errors", "warnings"):
        messages = getattr(node, kind)()
        if messages:
            problems[kind] = [" ".join(message.split())[:MAX_TEXT] for message in messages[:3]]
    return problems


def geometry_stats(node: hou.Node) -> dict | str:
    """Counts, bounding box and attributes of a SOP's geometry, or a USD stage summary for a LOP."""
    if hasattr(node, "stage"):
        return _stage_stats(node)
    node = _output_node(node)
    geometry = node.geometry() if hasattr(node, "geometry") else None
    if geometry is None:
        return "no geometry"
    box = geometry.boundingBox()
    stats: dict = {
        "points": geometry.intrinsicValue("pointcount"),
        "prims": geometry.intrinsicValue("primitivecount"),
        "bbox": [[round(v, 3) for v in box.minvec()], [round(v, 3) for v in box.maxvec()]],
    }
    for label, attribs in (("point", geometry.pointAttribs()), ("prim", geometry.primAttribs()),
                           ("detail", geometry.globalAttribs())):  # fmt: skip
        names = [f"{a.name()}:{a.dataType().name().lower()}{a.size()}" for a in attribs]
        if names:
            stats[f"{label}_attribs"] = _capped(names)
    groups = [g.name() for g in geometry.pointGroups()] + [g.name() for g in geometry.primGroups()]
    if groups:
        stats["groups"] = _capped(groups)
    kinds: dict[str, int] = {}
    for prim in geometry.prims()[:2000]:
        kinds[prim.type().name()] = kinds.get(prim.type().name(), 0) + 1
    stats["prim_types"] = kinds
    return stats


def _stage_stats(node: hou.Node) -> dict | str:
    stage = node.stage()
    if stage is None:
        return "no stage"
    by_type: dict[str, list[str]] = {}
    for prim in stage.Traverse():
        by_type.setdefault(str(prim.GetTypeName()) or "untyped", []).append(str(prim.GetPath()))
    listed = ("Camera", "RenderSettings", "Material", "DomeLight", "DistantLight", "RectLight", "SphereLight")
    stats: dict = {"prim_counts": {kind: len(paths) for kind, paths in by_type.items()}}
    for kind in listed:
        if kind in by_type:
            stats[kind] = _capped(by_type[kind], 10)
    return stats


def verify(paths: list[str], frame: float | None = None) -> dict:
    """Cook nodes (optionally at a frame) and report errors, warnings and geometry counts."""
    if frame is not None:
        hou.setFrame(frame)
    nodes = _resolve(paths)
    result = network_check(nodes, cook=True)
    if frame is not None:
        result["frame"] = frame
    missing = [path for path in paths if "*" not in path and hou.node(path) is None]
    if missing:
        result["not_found"] = missing
    return result


def network_check(nodes: list[hou.Node], cook: bool = True) -> dict:
    """Errors and warnings of the nodes and everything inside them, plus output counts."""
    problems: dict = {}
    outputs: dict = {}
    for node in nodes:
        if cook:
            _cook(node)
        stats = geometry_stats(node)
        for inner in (node, *_own_children(node)):
            found = _problems(inner)
            if found and len(problems) < MAX_LISTED:
                problems[inner.path()] = found
        if isinstance(stats, dict):
            outputs[node.path()] = {k: stats[k] for k in ("points", "prims", "bbox", "prim_counts") if k in stats}
    result: dict = {"healthy": not any("errors" in p for p in problems.values())}
    if problems:
        result["problems"] = problems
    if outputs:
        shown = list(outputs)[-5:]  # the last nodes are the ones that matter after a build
        result["output"] = {path: outputs[path] for path in shown}
    return result


def _own_children(node: hou.Node) -> tuple:
    """Everything inside a node, without the internals of locked assets (not the user's to fix)."""
    return node.allSubChildren(recurse_in_locked_nodes=False)


def _cook(node: hou.Node) -> None:
    """Cook a node, or the displayed node of a network; failures show up in errors()."""
    try:
        _output_node(node).cook(force=False)
    except hou.Error:
        pass


def _output_node(node: hou.Node) -> hou.Node:
    """The node whose result represents `node`: itself, or the displayed node of a container."""
    if hasattr(node, "geometry") or hasattr(node, "stage") or not hasattr(node, "displayNode"):
        return node
    return node.displayNode() or node


def _capped(items: list, limit: int = MAX_LISTED) -> list:
    return items if len(items) <= limit else [*items[:limit], f"+{len(items) - limit} more"]
