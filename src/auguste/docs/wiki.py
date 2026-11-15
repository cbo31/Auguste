"""Parse SideFX help wiki text into a block tree and render it as clean Markdown.

The help format is indentation based: a line owns the more-indented lines below it.
`parse` builds that tree and `render` turns it into Markdown.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field

PROP = re.compile(r"^#(\w+):\s*(.*)$")
TITLE = re.compile(r"^=\s+(.*?)\s+=$")
HEADING = re.compile(r"^(={2,4}|~{2,4})\s*(.+?)\s*\1(?:\s*\(([\w-]+)\))?$")
SECTION = re.compile(r"^@(\w+)\s*(.*)$")
INCLUDE = re.compile(r"^:include:?\s+(\S+?):?$")
DIRECTIVE = re.compile(r"^:(\w+):\s*(.*)$")
METHOD = re.compile(r"^::(.+?):?$")
BULLET = re.compile(r"^([*#-]+)\s+(.*)$")
ADMONITION = re.compile(r"^(NOTE|TIP|WARNING|IMPORTANT|CAUTION):\s*(.*)$", re.I)
SUMMARY = re.compile(r'^[ \t]*"""(.+?)"""', re.M | re.S)
COMMENT = re.compile(r"<!--.*?-->", re.S)
LINK = re.compile(
    r"\[([^\[\]|]*)\|([^\[\]\s]+)\]"  # [label|target]
    r"|\[([A-Z][A-Za-z]*|https?):([^\[\]|\s]*)\]"  # [Scheme:value]
    r"|\[(/[^\[\]|\s]*)\]"  # [/page/path]
)
CODE_LABEL_LINK = re.compile(r"\[(`[^`]*`)\|[^\[\]\s]+\]")
HTML_TAG = re.compile(
    r"</?(?:span|div|br|p|b|i|a|h\d|table|tr|td|th|ul|ol|li|img|sup|sub|kbd|em|strong|font|center|small|u|hr)\b[^>]*>",
    re.I,
)

# Directives that only carry media or generated navigation: dropped with their content.
DROPPED = {
    "fig", "video", "vimeo", "vimeo_ref", "compare_images", "billboard", "imagegrid",
    "chart", "caption", "load_example", "list_examples", "suite_list", "block_call",
}  # fmt: skip
ARGS = {"arg", "varg", "vexarg"}
MEDIA_LINKS = {"icon", "smallicon", "largeicon", "image", "include"}
CALL_LINKS = {"vex", "exp"}
DROPPED_SECTIONS = {"subtopics"}


@dataclass
class Block:
    """One line of wiki text and the more-indented lines that belong to it."""

    text: str = ""
    children: list[Block] = field(default_factory=list)
    blank_before: bool = False
    code: str | None = None  # raw content of a {{{ }}} block
    lang: str = ""

    def prop(self, name: str) -> str | None:
        """Value of a `#name: value` line directly under this block."""
        for child in self.children:
            match = PROP.match(child.text)
            if match and match[1] == name:
                return match[2].strip()
        return None

    def body(self) -> list[Block]:
        """Children that are content, not `#key: value` properties."""
        return [c for c in self.children if c.code is not None or not PROP.match(c.text)]


def parse(text: str) -> tuple[Block, str]:
    """Return the block tree of a wiki page and its one-line summary."""
    text = COMMENT.sub("", text.replace("\t", "    "))
    summary = ""
    match = SUMMARY.search(text)
    if match and match.start() < 2000:
        summary = " ".join(match[1].split())
        text = text[: match.start()] + text[match.end() :]

    root = Block()
    stack: list[tuple[int, Block]] = [(-1, root)]
    blank = False
    lines = iter(text.splitlines())
    for line in lines:
        stripped = line.strip()
        if not stripped:
            blank = True
            continue
        indent = len(line) - len(line.lstrip())
        block = Block(stripped, blank_before=blank)
        blank = False
        if stripped.startswith("{{{"):
            block.code, block.lang = _read_code(stripped[3:], lines)
        while stack[-1][0] >= indent:
            stack.pop()
        stack[-1][1].children.append(block)
        if block.code is None:
            stack.append((indent, block))
    return root, summary


def _read_code(first: str, lines) -> tuple[str, str]:
    """Consume a `{{{ ... }}}` block; return its dedented code and language."""
    raw = [first]
    while "}}}" not in raw[-1]:
        line = next(lines, None)
        if line is None:
            break
        raw.append(line)
    raw[-1] = raw[-1].split("}}}")[0]
    code = textwrap.dedent("\n".join(raw[1:])) if not raw[0].strip() else "\n".join(raw)
    lang = ""
    code_lines = code.strip("\n").splitlines()
    if code_lines and code_lines[0].strip().startswith("#!"):
        lang = code_lines.pop(0).strip()[2:]
    return "\n".join(code_lines).rstrip(), lang


def find_anchor(root: Block, anchor: str) -> list[Block]:
    """Blocks identified by `#id: anchor` or a `== Heading == (anchor)`, in a list."""
    siblings = root.children
    for index, block in enumerate(siblings):
        if block.code is not None:
            continue
        heading = HEADING.match(block.text)
        if heading and heading[3] == anchor:
            if block.children:
                return [block]
            end = index + 1  # flat heading: its content is the following siblings
            while end < len(siblings) and not HEADING.match(siblings[end].text):
                end += 1
            return siblings[index:end]
        if block.prop("id") == anchor:
            return [block]
        found = find_anchor(block, anchor)
        if found:
            return found
    return []


def inline(text: str) -> str:
    """Convert inline wiki markup (links, bold, arguments) to Markdown."""
    parts = re.split(r"(`[^`]*`)", CODE_LABEL_LINK.sub(r"\1", text))
    for i, part in enumerate(parts):
        part = re.sub(r"<<(.+?)>>", r"<\1>", part)
        if not part.startswith("`"):
            part = LINK.sub(_link, part)
            part = re.sub(r"__(.+?)__", r"**\1**", part)
            part = re.sub(r"\(\((.+?)\)\)", r"\1", part)
            part = HTML_TAG.sub("", part)
        parts[i] = part
    return re.sub(r"  +", " ", "".join(parts)).strip()


def _link(match: re.Match) -> str:
    label, target, scheme, value, path = match.groups()
    if path:
        return path
    if scheme is None:
        scheme, _, value = target.partition(":")
        if "/" in scheme or not value:  # plain page path or URL: keep the label only
            return label
    scheme = scheme.lower()
    if scheme in MEDIA_LINKS:
        return ""
    value = value.split("#")[0] if scheme == "node" else value.replace("#", ".")
    if scheme in ("http", "https"):
        return label or f"{scheme}:{value}"
    if scheme == "node":
        return f"{label} (`{value}`)" if label else f"`{value}`"
    if label:
        return label
    return f"`{value}()`" if scheme in CALL_LINKS else f"`{value}`"


def render(blocks: list[Block], in_section: bool = False) -> list[str]:
    """Render sibling blocks as Markdown lines."""
    chunks: list[tuple[str, list[str]]] = []  # (kind, lines); kind: item | para | other
    for block in blocks:
        kind, lines = _render_block(block, in_section)
        if not lines:
            continue
        if kind == "para" and chunks and chunks[-1][0] == "para" and not block.blank_before:
            chunks[-1][1][-1] += " " + lines[0]  # wrapped paragraph: join the lines
            continue
        chunks.append((kind, lines))
        in_section = in_section or bool(SECTION.match(block.text))
    out: list[str] = []
    for index, (kind, lines) in enumerate(chunks):
        if index and not (kind == "item" and chunks[index - 1][0] == "item"):
            out.append("")
        out.extend(lines)
    return out


def _render_block(block: Block, in_section: bool) -> tuple[str, list[str]]:
    text = block.text
    if block.code is not None:
        return "other", [f"```{block.lang}", *block.code.splitlines(), "```"]
    if PROP.match(text) or TITLE.match(text) or INCLUDE.match(text):
        return "other", []
    body = block.body()
    if match := SECTION.match(text):
        if match[1] in DROPPED_SECTIONS:
            return "other", []
        title = match[2] or match[1].replace("_", " ").capitalize()
        return "other", _under(f"## {inline(title)}", render(body, True))
    if match := HEADING.match(text):
        level = (4 if match[1][0] == "~" else len(match[1])) + in_section
        return "other", _under(f"{'#' * min(level, 6)} {inline(match[2])}", render(body, in_section))
    if match := METHOD.match(text):
        return "item", _item(f"- {inline(match[1])}", body, in_section)
    if match := DIRECTIVE.match(text):
        return _render_directive(match[1].lower(), match[2].rstrip(":"), body, in_section)
    if match := ADMONITION.match(text):
        lines = _lead(f"**{match[1].capitalize()}:**", match[2], body, in_section)
        return ("other" if body else "para"), lines  # "para": wrapped text lines may follow
    if text.endswith(">>") or re.fullmatch(r"-{3,}|={3,}", text):  # html-ish wrappers, rules
        return "other", render(body, in_section)
    if match := BULLET.match(text):
        marker = "1." if match[1].startswith("#") else "-"
        return "item", _item(f"{marker} {inline(match[2])}", body, in_section, join=" ")
    if text.endswith(":") and block.children and len(text) <= 100:
        name = block.prop("id")
        head = f"- **{inline(text[:-1])}**" + (f" (`{name}`)" if name else "")
        return "item", _item(head, body, in_section)
    plain = inline(text)
    lines = [plain] if plain else []
    if body:
        lines += [""] * bool(lines) + render(body, in_section)
    return ("para" if not body else "other"), lines


def _render_directive(name: str, rest: str, body: list[Block], in_section: bool):
    if name in DROPPED:
        return "other", []
    if name == "usage":
        return "other", [inline(rest), *[""] * bool(body), *render(body, in_section)]
    if name in ARGS:
        return "item", _item(f"- `{rest.strip('`')}`", body, in_section)
    if name == "returns":
        return "other", _lead("**Returns:**", rest, body, in_section)
    if name in ("note", "tip", "warning"):
        return "other", _lead(f"**{name.capitalize()}:**", rest, body, in_section)
    lines = render(body, in_section)
    return "other", _under(f"**{inline(rest)}**", lines) if rest.strip() else lines


def _under(head: str, lines: list[str]) -> list[str]:
    return [head, "", *lines] if lines else [head]


def _lead(label: str, rest: str, body: list[Block], in_section: bool) -> list[str]:
    """`**Label:** text` followed by the rest of the block."""
    lines = render(body, in_section)
    first = inline(rest)
    if not first and lines and _is_plain(lines[0]):
        first = lines.pop(0)
    while lines and not lines[0]:
        lines.pop(0)
    return [f"{label} {first}".rstrip(), *[""] * bool(lines), *lines]


def _item(head: str, body: list[Block], in_section: bool, join: str = ": ") -> list[str]:
    """A list item: head line, first paragraph joined to it, the rest indented."""
    lines = render(body, in_section)
    if lines and _is_plain(lines[0]) and not (join == " " and body[0].blank_before):
        head += join + lines.pop(0)
    while lines and not lines[0]:
        lines.pop(0)
    indent = " " * (head.index(" ") + 1)
    return [head, *[(indent + line if line else "") for line in lines]]


def _is_plain(line: str) -> bool:
    return bool(line) and not line.startswith(("- ", "1. ", "#", "```", "**"))
