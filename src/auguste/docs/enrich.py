"""Dump the real parameter names, types, defaults and menus of every node type to JSON.

Runs under hython only (needs `hou`): `hython enrich.py <out.json>`.
`python -m auguste.docs build --enrich` launches it for you. Help pages often omit
internal parameter names; this is the reliable source for them.

Output: {"<context>/<type name>": {"label", "min_inputs", "max_inputs", "outputs",
"hidden", "parms": [[name, label, type, default, menu tokens], ...]}}
"""

import json
import sys

import hou

CONTEXT_NAMES = {"object": "obj", "driver": "out"}
SKIPPED_PARMS = {"Folder", "FolderSet", "Separator", "Label"}
MAX_MENU = 12


def parm_entries(templates):
    """Flatten a parm template tree into [name, label, type, default, menu] entries."""
    for template in templates:
        kind = template.type().name()
        if kind == "Folder":
            yield from parm_entries(template.parmTemplates())
        if kind in SKIPPED_PARMS or template.isHidden():
            continue
        default = getattr(template, "defaultValue", lambda: None)()
        if isinstance(default, tuple):
            default = default[0] if len(default) == 1 else list(default)
        menu = list(getattr(template, "menuItems", lambda: ())())[:MAX_MENU]
        if kind == "Menu" and isinstance(default, int) and default < len(menu):
            default = menu[default]
        yield [template.name(), template.label(), kind.lower(), default, menu]


def node_type_info(node_type):
    return {
        "label": node_type.description(),
        "min_inputs": node_type.minNumInputs(),
        "max_inputs": node_type.maxNumInputs(),
        "outputs": node_type.maxNumOutputs(),
        "hidden": node_type.hidden() or node_type.deprecated(),
        "parms": list(parm_entries(node_type.parmTemplateGroup().parmTemplates())),
    }


def main(out_path):
    result = {"houdini_version": hou.applicationVersionString()}
    for category_name, category in hou.nodeTypeCategories().items():
        context = CONTEXT_NAMES.get(category_name.lower(), category_name.lower())
        for name, node_type in category.nodeTypes().items():
            try:
                result[f"{context}/{name}"] = node_type_info(node_type)
            except Exception as error:  # one broken HDA must not stop the dump
                print(f"skipped {context}/{name}: {error}", file=sys.stderr)
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, separators=(",", ":"))
    print(f"{len(result) - 1} node types written to {out_path}")


if __name__ == "__main__":
    main(sys.argv[1])
