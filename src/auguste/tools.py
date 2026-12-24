"""The tools the model sees: short names, one-line descriptions, small schemas.

Every schema here is re-sent on each turn, so each word costs tokens on every call.
Scene tools run in Houdini (`auguste_houdini.actions`); `node_card` and `rag_search`
are answered from the local docs corpus (`auguste.knowledge`).
"""

from __future__ import annotations

S, A, O, B, N = "string", "array", "object", "boolean", "number"


def _tool(name: str, description: str, properties: dict, required: tuple = ()) -> dict:
    schema = {"type": O, "properties": properties, "required": list(required)}
    return {"name": name, "description": description, "input_schema": schema}


_PATHS = {"type": A, "items": {"type": S}, "description": "node paths; * matches children"}
_NODE_SPEC = {
    "type": O,
    "properties": {
        "name": {"type": S},
        "type": {"type": S},
        "parms": {"type": O, "description": "name -> value, [x,y,z], {expr}, or {keys:[[frame,value],...]}"},
        "inputs": {"type": A, "description": "source names or paths in input order; null skips; {from,output} for other outputs; input1..input4 = inputs of the parent subnet"},
        "flags": {"type": A, "items": {"enum": ["display", "render", "bypass", "template"]}},
        "code": {"type": S, "description": "VEX / Python / APEX Script snippet of the node"},
        "children": {"type": A, "description": "node specs inside this node (geo, subnet, dopnet, lopnet...)"},
        "interface": {"type": A, "description": "subnet only, when controls are wanted: exposed parms {name,label,type:float|int|toggle|string,default,range,drives:[child/parm]}"},
    },
    "required": ["type"],
}  # fmt: skip
_EDIT_OP = {
    "type": O,
    "properties": {
        "op": {"enum": ["set", "connect", "disconnect", "rename", "flags", "delete", "press"]},
        "node": {"type": S},
        "parms": {"type": O, "description": "for set; same values as build_network"},
        "to": {"type": S, "description": "for connect: source node"},
        "input": {"type": N},
        "value": {"description": "new name, flag list, or button parm name"},
    },
    "required": ["op", "node"],
}

TOOLS = [
    _tool("inspect_nodes", "Compact state of nodes: type, inputs, changed parms, errors. include adds detail.",
          {"paths": _PATHS, "include": {"type": A, "items": {"enum": ["geometry", "children", "cook_time", "all_parms", "keyframes", "code"]}}},
          ("paths",)),
    _tool("node_card", "Cards of node types: inputs, key parms with internal names, defaults, menu tokens. Read before using an unfamiliar type.",
          {"types": {"type": A, "items": {"type": S, "description": "context/type, e.g. sop/scatter"}}, "parm_filter": {"type": S, "description": "keep matching parms, with their descriptions"}},
          ("types",)),
    _tool("build_network", "Create nodes from one spec as one undo step. Builds nothing if the spec has errors. Returns errors and output geometry counts.",
          {"parent": {"type": S}, "nodes": {"type": A, "items": _NODE_SPEC}, "dry_run": {"type": B}},
          ("parent", "nodes")),
    _tool("edit_network", "Batch edits on existing nodes as one undo step. Returns errors and output counts.",
          {"ops": {"type": A, "items": _EDIT_OP}}, ("ops",)),
    _tool("verify", "Cook nodes or whole networks, optionally at a frame; report errors, warnings, geometry counts.",
          {"paths": _PATHS, "frame": {"type": N}}, ("paths",)),
    _tool("capture", "Screenshot of the viewport or the network editor. Costly: use at most once per request.",
          {"target": {"enum": ["viewport", "network"]}, "path": {"type": S}, "frame": {"type": N}}, ("target",)),
    _tool("annotate", "Tidy a network: boxes, sticky notes, node colors, comments, optional auto-layout.",
          {"parent": {"type": S}, "boxes": {"type": A, "description": "{label,nodes,color:[r,g,b]}"},
           "notes": {"type": A, "description": "{text,near}"}, "colors": {"type": O, "description": "node -> [r,g,b]"},
           "comments": {"type": O, "description": "node -> text"}, "layout": {"type": B}}, ("parent",)),
    _tool("rag_search", "Search the user's example scenes and the Houdini docs. Pass id to read one result.",
          {"query": {"type": S}, "source": {"enum": ["examples", "docs", "both"]}, "id": {"type": S}}),
    _tool("run_job", "Long job, after user approval: cache a sim, render, cook TOPs, save the hip.",
          {"kind": {"enum": ["cache", "render", "cook_tops", "save"]}, "node": {"type": S}, "frames": {"type": A, "items": {"type": N}}},
          ("kind",)),
    _tool("run_python", "Last resort, after user approval: run Python with hou. Set `result` to return a value.",
          {"code": {"type": S}, "reason": {"type": S}}, ("code", "reason")),
    _tool("undo", "Undo Auguste's last steps (one per tool call).", {"steps": {"type": N}}),
]  # fmt: skip
# scene_summary is not offered as a tool: the loop injects it before every request.

LOCAL_TOOLS = {"node_card", "rag_search"}  # answered without touching Houdini
CODE_NODE_TYPES = ("python", "pythonscript", "pythonsnippet")


def confirmation_reason(name: str, arguments: dict) -> str | None:
    """Why this call needs the user's approval, or None when it can run directly."""
    if name == "run_python":
        return "runs Python code in Houdini"
    if name == "run_job":
        return f"starts a long or disk-writing job: {arguments.get('kind')}"
    if name == "edit_network":
        deleted = [op.get("node") for op in arguments.get("ops") or [] if op.get("op") == "delete"]
        if deleted:
            return "deletes nodes: " + ", ".join(str(path) for path in deleted)
    if name in ("build_network", "edit_network") and _has_python(arguments):
        return "creates a node or expression that runs Python code"
    return None


def _has_python(value) -> bool:
    """True when a spec holds a Python node type or a Python expression, at any depth."""
    if isinstance(value, dict):
        if value.get("language") == "python" or str(value.get("type", "")).split("::")[0] in CODE_NODE_TYPES:
            return True
        return any(_has_python(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_python(item) for item in value)
    return False
