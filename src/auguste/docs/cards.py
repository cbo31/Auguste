"""Ultra-compact node cards: the few lines an agent needs to use a node type.

`collect_items` extracts the labelled items (parameters, inputs, outputs) of a parsed
help page; `node_card` formats them, merged with the optional hython enrichment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from auguste.docs.wiki import ADMONITION, BULLET, PROP, SECTION, Block, inline

KEY_PARMS = 12  # parameters described on a card
MORE_PARMS = 30  # further parameters listed by name only
DESCRIPTION_CHARS = 90


@dataclass
class Item:
    """A labelled item of a section: a parameter, an input, an output."""

    label: str
    name: str | None
    description: str
    options: list[str]
    block: Block


def collect_items(root: Block, section: str) -> list[Item]:
    """Labelled items (parameters, inputs...) found under `@section`, in page order."""
    items: list[Item] = []
    current = ""
    for block in root.children:
        match = SECTION.match(block.text) if block.code is None else None
        if match:
            current = match[1]
            if current == section:
                for child in block.children:
                    _collect(child, items, top=True)
        elif current == section:
            _collect(block, items, top=True)
    return items


def _collect(block: Block, items: list[Item], top: bool) -> None:
    if block.code is not None or PROP.match(block.text):
        return
    text = block.text
    name = block.prop("id")
    if _is_label(text, 100) and block.children and (name or top):
        body = block.body()
        options = [
            inline(c.text[:-1])
            for c in body
            if c.code is None and _is_label(c.text, 60) and c.children and not c.prop("id")
        ]
        items.append(Item(inline(text[:-1]), name, _first_text(body), options, block))
        top = False
    for child in block.children:
        _collect(child, items, top)


def _is_label(text: str, max_chars: int) -> bool:
    """True for `Label:` lines; false for directives, bullets and notes ending with ':'."""
    if not text.endswith(":") or len(text) > max_chars:
        return False
    return not (text.startswith(":") or BULLET.match(text) or ADMONITION.match(text))


def _first_text(body: list[Block]) -> str:
    """First paragraph of a block body, as inline Markdown."""
    words: list[str] = []
    for block in body:
        plain = block.code is None and not block.children
        if not plain or re.match(r"^[:@=~*#-]", block.text) or (words and block.blank_before):
            break
        words.append(block.text)
    return inline(" ".join(words))


def name_items(items: list[Item], info: dict | None) -> None:
    """Give unnamed parameters their internal name by matching labels with hython data."""
    if not info:
        return
    by_label = {_key(parm[1]): parm[0] for parm in reversed(info["parms"])}
    for item in items:
        if item.name is None and _key(item.label) in by_label:
            item.name = by_label[_key(item.label)]
            item.block.children.insert(0, Block(f"#id: {item.name}"))


def _key(label: str) -> str:
    return re.sub(r"[^a-z0-9]", "", label.lower())


def node_card(
    meta: dict,
    summary: str,
    parms: list[Item],
    inputs: list[Item],
    outputs: list[Item],
    info: dict | None,
) -> str:
    """Format the card of one node type. `info` is its hython enrichment entry, if any."""
    lines = [f"# {meta['context']}/{meta['node_type']} - {meta['title']}"]
    if summary:
        lines.append(summary)
    if info:
        lines.append(f"inputs: {info['min_inputs']}-{info['max_inputs']}, outputs: {info['outputs']}")
    for kind, items in (("in", inputs), ("out", outputs)):
        for index, item in enumerate(items):
            lines.append(f"{kind} {index}: {item.label}")

    real = {parm[0]: parm for parm in info["parms"]} if info else {}
    named = [item for item in parms if item.name]
    if named:
        lines.append("parms:")
        lines += [_parm_line(item, real.get(item.name)) for item in named[:KEY_PARMS]]
        rest = [item.name for item in named[KEY_PARMS:]]
    else:  # undocumented parameters: fall back on what hython reported
        if real:
            lines.append("parms:")
        lines += [_real_line(parm) for parm in list(real.values())[:KEY_PARMS]]
        rest = list(real)[KEY_PARMS:]
    if rest:
        extra = f" (+{len(rest) - MORE_PARMS})" if len(rest) > MORE_PARMS else ""
        lines.append("more: " + " ".join(rest[:MORE_PARMS]) + extra)
    return "\n".join(lines) + "\n"


def _parm_line(item: Item, real: list | None) -> str:
    details = [item.label]
    if real:
        details += _real_details(real)
    elif item.options:
        details.append("menu: " + "|".join(item.options[:8]))
    return f"- {item.name} ({', '.join(details)}): {_shorten(item.description)}".rstrip(": ")


def _real_line(parm: list) -> str:
    return f"- {parm[0]} ({', '.join([parm[1], *_real_details(parm)])})"


def _real_details(parm: list) -> list[str]:
    """Type, default and menu tokens of a hython entry [name, label, type, default, menu]."""
    _, _, kind, default, menu = parm
    details = [] if menu else [kind]
    if default not in (None, ""):
        details.append(f"default {default}")
    if menu:
        details.append("menu: " + "|".join(str(token) for token in menu[:8]))
    return details


def _shorten(text: str) -> str:
    """First sentence of a description, capped."""
    sentence = re.split(r"(?<=[.!?])\s", text.replace("**", ""), maxsplit=1)[0]
    if len(sentence) > DESCRIPTION_CHARS:
        sentence = sentence[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + "..."
    return sentence
