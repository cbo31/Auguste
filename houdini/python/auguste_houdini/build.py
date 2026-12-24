"""build_network and edit_network: create and modify node networks from compact specs.

Validation is done by building: every node, parm and connection of the spec is applied
and all errors are collected. If there is any error (or on a dry run) the created nodes
are destroyed again, so an invalid spec never leaves a half-built network behind.
The spec idea comes from fxhoudinimcp's build_network (MIT); the code is Auguste's own.
"""

from __future__ import annotations

import difflib

import hou

from auguste_houdini.reads import network_check

FLAG_SETTERS = {
    "display": "setDisplayFlag",
    "render": "setRenderFlag",
    "bypass": "bypass",
    "template": "setTemplateFlag",
}
CODE_PARMS = ("snippet", "python", "code", "script")
INTERFACE_TYPES = {
    "float": hou.FloatParmTemplate,
    "int": hou.IntParmTemplate,
    "string": hou.StringParmTemplate,
}


def build_network(parent: str, nodes: list[dict], dry_run: bool = False) -> dict:
    """Create the nodes of a spec under `parent`, as one undo step."""
    parent_node = hou.node(parent)
    if parent_node is None:
        return {"ok": False, "errors": [f"parent {parent} does not exist"]}
    errors: list[str] = []
    created: list[hou.Node] = []
    with hou.undos.group("Auguste: build network"):
        _build_level(parent_node, nodes, created, errors)
        if errors or dry_run:
            for node in reversed(created):
                _destroy(node)
            if dry_run and not errors:
                return {"ok": True, "dry_run": True, "would_create": len(created)}
            return {"ok": False, "errors": errors, "built": "nothing"}
    top_level = [node for node in created if node.parent() == parent_node]
    result = {"ok": True, "created": [node.path() for node in top_level]}
    result.update(network_check(top_level))
    return result


def _build_level(parent: hou.Node, specs: list[dict], created: list, errors: list) -> None:
    """Create sibling nodes, then wire them, set parms and flags, then recurse."""
    existing = set(parent.children())
    by_name: dict[str, hou.Node] = {}
    made: list[tuple[dict, hou.Node]] = []
    for spec in specs:
        node = _create(parent, spec, errors)
        if node is None:
            continue
        created.append(node)
        made.append((spec, node))
        by_name[spec.get("name") or node.name()] = node
    for spec, node in made:
        _connect_inputs(node, spec.get("inputs") or [], by_name, errors)
        set_parms(node, spec.get("parms") or {}, errors)
        if "code" in spec:
            _set_code(node, spec["code"], errors)
        _build_level(node, spec.get("children") or [], created, errors)
        _add_interface(node, spec.get("interface") or [], errors)
    _apply_flags(made, errors)
    new_nodes = [node for _, node in made]
    if new_nodes:
        parent.layoutChildren(items=new_nodes)
        _move_clear_of(new_nodes, existing)


def _create(parent: hou.Node, spec: dict, errors: list) -> hou.Node | None:
    type_name = spec.get("type")
    if not type_name:
        errors.append(f"node spec without a type: {spec.get('name', '?')}")
        return None
    try:
        return parent.createNode(type_name, spec.get("name"))
    except hou.Error:
        category = parent.childTypeCategory()
        known = list(category.nodeTypes()) if category else []
        hint = _did_you_mean(type_name, known)
        errors.append(f"unknown node type '{type_name}' in {parent.path()}{hint}")
        return None


def _connect_inputs(node: hou.Node, inputs: list, by_name: dict, errors: list) -> None:
    for index, entry in enumerate(inputs):
        if entry is None:
            continue
        source_name, output = (entry["from"], entry.get("output", 0)) if isinstance(entry, dict) else (entry, 0)
        source = by_name.get(source_name) or node.parent().node(source_name) or hou.node(source_name)
        source = source or _subnet_input(node.parent(), source_name)
        if source is None:
            errors.append(f"{node.name()}: input {index} source '{source_name}' not found")
            continue
        try:
            node.setInput(index, source, int(output))
        except (hou.Error, TypeError) as error:
            errors.append(f"{node.name()}: cannot connect input {index} to {source_name}: {_message(error)}")


def _subnet_input(parent: hou.Node, name: str):
    """`input1`..`input4` name the incoming connections of the subnet that holds the node."""
    number = name[5:] if name.startswith("input") else ""
    inputs = parent.indirectInputs() if parent.type().name() == "subnet" else ()
    return inputs[int(number) - 1] if number.isdigit() and 0 < int(number) <= len(inputs) else None


def set_parms(node: hou.Node, parms: dict, errors: list) -> None:
    """Set values, `{expr}` expressions or `{keys}` keyframes; collect readable errors."""
    for name, value in parms.items():
        target = node.parmTuple(name) if isinstance(value, list) else node.parm(name)
        if target is None and not isinstance(value, list):
            whole = node.parmTuple(name)
            if whole is not None and len(whole) > 1:
                errors.append(f"{node.name()}: parm '{name}' has {len(whole)} components, give a list")
                continue
        if target is None:
            names = [parm.name() for parm in node.parms()] + [t.name() for t in node.parmTuples()]
            errors.append(f"{node.name()}: no parm '{name}'{_did_you_mean(name, names)}")
            continue
        try:
            if isinstance(value, list):
                for parm, component in zip(target, value):
                    _set_one(parm, component)
            else:
                _set_one(target, value)
        except (hou.Error, TypeError, ValueError) as error:
            errors.append(f"{node.name()}: cannot set '{name}' to {value!r}: {_message(error)}{_menu_hint(target)}")


def _set_one(parm: hou.Parm, value) -> None:
    if value is None:
        parm.revertToDefaults()
    elif isinstance(value, dict) and "expr" in value:
        language = hou.exprLanguage.Python if value.get("language") == "python" else hou.exprLanguage.Hscript
        parm.setExpression(str(value["expr"]), language)
    elif isinstance(value, dict) and "keys" in value:
        parm.deleteAllKeyframes()
        for frame, key_value in value["keys"]:
            key = hou.Keyframe()
            key.setFrame(frame)
            key.setValue(key_value)
            parm.setKeyframe(key)
    elif isinstance(value, dict):
        raise ValueError("a dict value must have 'expr' or 'keys'")
    else:
        parm.deleteAllKeyframes()
        parm.set(value)


def _set_code(node: hou.Node, code: str, errors: list) -> None:
    parm = next((node.parm(name) for name in CODE_PARMS if node.parm(name)), None)
    if parm is None:
        errors.append(f"{node.name()}: type {node.type().name()} has no code parm")
    else:
        parm.set(code)


def _add_interface(owner: hou.Node, interface: list[dict], errors: list) -> None:
    """Expose parms on `owner` and make the listed child parms follow them."""
    if not interface:
        return
    if owner.type().name() != "subnet" or owner.type().category() == hou.objNodeTypeCategory():
        errors.append(
            f"{owner.name()}: interface is only allowed on a subnet inside a network, not on a "
            f"{owner.type().name()}. Set the values on the nodes, or wrap the chain in a subnet and put the interface there"
        )
        return
    group = owner.parmTemplateGroup()
    for entry in interface:
        template = _interface_template(entry)
        if template is None:
            errors.append(f"{owner.name()}: interface '{entry.get('name')}' has unknown type '{entry.get('type')}'")
            continue
        group.append(template)
    owner.setParmTemplateGroup(group)
    for entry in interface:
        for target in entry.get("drives") or []:
            node_path, _, parm_name = target.rpartition("/")
            driven = owner.node(node_path)
            parm = driven.parm(parm_name) if driven else None
            if parm is None:
                errors.append(f"{owner.name()}: interface '{entry['name']}' drives unknown parm '{target}'")
                continue
            parm.setExpression(f'ch("{driven.relativePathTo(owner)}/{entry["name"]}")')


def _interface_template(entry: dict):
    name, label = entry.get("name"), entry.get("label") or entry.get("name")
    kind, default = entry.get("type", "float"), entry.get("default")
    if kind == "toggle":
        return hou.ToggleParmTemplate(name, label, default_value=bool(default))
    if kind not in INTERFACE_TYPES:
        return None
    options = {}
    if default is not None:
        options["default_value"] = (default,)
    if kind != "string" and entry.get("range"):
        options["min"], options["max"] = entry["range"]
    return INTERFACE_TYPES[kind](name, label, 1, **options)


def _apply_flags(made: list[tuple[dict, hou.Node]], errors: list) -> None:
    """Set the flags a spec asks for; by default the last node gets display and render."""
    asked_display = any("display" in (spec.get("flags") or []) for spec, _ in made)
    for index, (spec, node) in enumerate(made):
        flags = list(spec.get("flags") or [])
        if not asked_display and index == len(made) - 1:
            flags += ["display", "render"]
        for flag in flags:
            setter = getattr(node, FLAG_SETTERS.get(flag, ""), None)
            if flag not in FLAG_SETTERS:
                errors.append(f"{node.name()}: unknown flag '{flag}'")
            elif setter is not None:  # e.g. object nodes have no render flag: skip quietly
                setter(True)


def _move_clear_of(new_nodes: list[hou.Node], existing: set) -> None:
    """Shift freshly laid out nodes below the nodes that were already there."""
    if not existing:
        return
    lowest = min(node.position()[1] for node in existing)
    highest_new = max(node.position()[1] for node in new_nodes)
    left = min(node.position()[0] for node in existing)
    left_new = min(node.position()[0] for node in new_nodes)
    for node in new_nodes:
        node.move(hou.Vector2(left - left_new, lowest - highest_new - 2.0))


def edit_network(ops: list[dict]) -> dict:
    """Apply batch edits to existing nodes as one undo step. Errors do not stop the batch."""
    errors: list[str] = []
    done = 0
    touched: list[hou.Node] = []
    with hou.undos.group("Auguste: edit network"):
        for op in ops:
            node = hou.node(op.get("node", ""))
            if node is None:
                errors.append(f"{op.get('op')}: node {op.get('node')} does not exist")
                continue
            before = len(errors)
            _apply_op(node, op, errors)
            done += len(errors) == before
            if op.get("op") != "delete":
                touched.append(node)
    result = {"ok": not errors, "applied": done, "of": len(ops)}
    if errors:
        result["errors"] = errors
    result.update(network_check(touched))
    return result


def _apply_op(node: hou.Node, op: dict, errors: list) -> None:
    kind = op.get("op")
    try:
        if kind == "set":
            set_parms(node, op.get("parms") or {}, errors)
        elif kind == "connect":
            _connect_inputs_at(node, op, errors)
        elif kind == "disconnect":
            node.setInput(int(op.get("input", 0)), None)
        elif kind == "rename":
            node.setName(op["value"], unique_name=True)
        elif kind == "flags":
            _apply_flags([({"flags": op.get("value") or []}, node)], errors)
        elif kind == "delete":
            node.destroy()
        elif kind == "press":
            node.parm(op["value"]).pressButton()
        else:
            errors.append(f"unknown op '{kind}'")
    except (hou.Error, KeyError, AttributeError, TypeError) as error:
        errors.append(f"{kind} on {op.get('node')}: {_message(error)}")


def _connect_inputs_at(node: hou.Node, op: dict, errors: list) -> None:
    inputs = [None] * int(op.get("input", 0)) + [op.get("to")]
    _connect_inputs(node, inputs, {}, errors)


def _destroy(node: hou.Node) -> None:
    try:
        node.destroy()
    except hou.Error:  # already gone with its parent
        pass


def _did_you_mean(name: str, candidates: list[str]) -> str:
    close = difflib.get_close_matches(name, candidates, n=3, cutoff=0.5)
    return f". Did you mean: {', '.join(close)}?" if close else ""


def _menu_hint(target) -> str:
    """Menu tokens of a parm, to help fix a wrong menu value."""
    parm = target if isinstance(target, hou.Parm) else None
    try:
        items = parm.menuItems() if parm else ()
    except hou.Error:
        items = ()
    return f". Menu tokens: {'|'.join(items[:12])}" if items else ""


def _message(error: Exception) -> str:
    text = error.instanceMessage() if isinstance(error, hou.Error) else str(error)
    return " ".join(str(text).split())[:160]
