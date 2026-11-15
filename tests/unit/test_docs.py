"""Docs build on fixture pages: installed help (wiki text) -> Markdown pages and node cards."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from auguste.docs import __main__ as cli
from auguste.docs.build import build
from auguste.docs.wiki import inline

FIXTURES = Path(__file__).parents[1] / "fixtures" / "help"
VERSION = "22.0.459"
ENRICHMENT = {
    "lop/karmarendersettings": {
        "label": "Karma Render Settings",
        "min_inputs": 0,
        "max_inputs": 1,
        "outputs": 1,
        "hidden": False,
        "parms": [
            ["picture", "Output Picture", "string", "$HIP/render/$HIPNAME.$F4.exr", []],
            ["engine", "Engine Settings", "menu", "cpu", ["cpu", "xpu"]],
            ["force_headlight", "Simplified Shading", "toggle", False, []],
        ],
    }
}


@pytest.fixture(scope="module")
def hfs(tmp_path_factory) -> Path:
    """A fake Houdini install: zipped help archives plus the loose examples folder."""
    root = tmp_path_factory.mktemp("hfs")
    help_dir = root / "houdini" / "help"
    help_dir.mkdir(parents=True)
    for folder in FIXTURES.iterdir():
        if folder.name == "examples":
            shutil.copytree(folder, help_dir / folder.name)
        else:
            shutil.make_archive(str(help_dir / folder.name), "zip", folder)
    return root


@pytest.fixture(scope="module")
def docs(hfs, tmp_path_factory) -> Path:
    out_dir = tmp_path_factory.mktemp("out") / VERSION
    build(hfs / "houdini" / "help", out_dir, VERSION, ENRICHMENT)
    return out_dir


def page(docs: Path, page_id: str) -> str:
    return (docs / "pages" / f"{page_id}.md").read_text("utf-8")


def test_build_writes_real_pages_only(docs):
    pages = sorted(p.relative_to(docs / "pages").as_posix() for p in (docs / "pages").rglob("*.md"))
    assert pages == [
        "hom/hou/Node.md",
        "nodes/dop/smokesolver_sparse.md",
        "nodes/lop/karmarendersettings.md",
        "nodes/lop/rendersettings.md",
        "nodes/sop/pyrosolver.md",
        "nodes/sop/scatter.md",  # not scatter-.md: superseded node version
        "shelf/scatter.md",
        "vex/functions/xyzdist.md",  # not _common.md: include fragment
    ]
    index = json.loads((docs / "index.json").read_text("utf-8"))
    assert index["stats"]["pages"] == 8
    assert index["stats"]["cards"] == 5
    assert index["stats"]["tokens"] > 0
    assert {"id", "title", "type", "context", "summary", "tokens"} <= set(index["pages"][0])


def test_build_is_idempotent(hfs, docs):
    before = {p.relative_to(docs): p.read_bytes() for p in docs.rglob("*") if p.is_file()}
    build(hfs / "houdini" / "help", docs, VERSION, ENRICHMENT)
    after = {p.relative_to(docs): p.read_bytes() for p in docs.rglob("*") if p.is_file()}
    assert before == after
    assert not docs.with_name(docs.name + ".tmp").exists()


def test_scatter_page(docs):
    text = page(docs, "nodes/sop/scatter")
    assert text.startswith(
        "---\n"
        "id: nodes/sop/scatter\n"
        "title: Scatter SOP\n"
        "type: node\n"
        "context: sop\n"
        'node_type: "scatter::2.0"\n'
        'houdini_version: "22.0.459"\n'
        "---\n\n"
        "# Scatter SOP\n\n"
        "Scatters new points randomly across a surface or through a volume.\n"
    )
    # wrapped lines are joined, links keep the node type, bullets become Markdown
    assert "roughly uniform pattern and optionally attempts" in text
    assert "- Template points for copying (`sop/copy`)." in text
    # the block included from /shelf/scatter is inlined, without icons or images
    assert "## Using Scatter" in text
    assert "1. Click the Scatter (`sop/scatter`) tool on the **Model** tab." in text
    # parameters: label, internal name, description, menu options nested
    assert "## Parameters" in text
    assert "- **Group** (`group`): Group of primitives on which to generate points." in text
    assert "- **Generate** (`generateby`): The overall approach to use when generating points." in text
    assert "  - **By Density**: Points will be distributed independently" in text
    assert "  **Note:** Texture map scale distortion" in text
    assert "## Related\n\n- `sop/copy`\n- `sop/attribinterpolate`" in text
    assert "- **GrassGrow** (`examples/nodes/sop/scatter/GrassGrow.otl`): This simple example" in text
    for markup in ("[Icon", "[Image", "#id:", ":vimeo:", "406959356", "<!--", "__", ":include", "|Node:"):
        assert markup not in text


def test_pyrosolver_page(docs):
    text = page(docs, "nodes/sop/pyrosolver")
    assert "title: Pyro Solver SOP\n" in text
    assert "**Note:** The interface has been redesigned in Houdini 19.0." in text
    assert "## Inputs\n\n- **Volumes for Sourcing** (`input0`): Provides the sources" in text
    assert "Pyro Source SOP (`sop/pyrosource`)" in text
    assert "### Setup\n\n##### General\n" in text
    # parameter included from another node page, its video dropped
    assert "- **Time Scale** (`timescale`): A scaling factor for time inside this solver." in text
    assert "webm" not in text
    assert "  - **Sparse**: Calculations are performed only in the areas of interest." in text


def test_karma_page_uses_enrichment_for_missing_names(docs):
    text = page(docs, "nodes/lop/karmarendersettings")
    assert "- **Camera** (`camera`): Path to a USD camera" in text  # relative include
    assert "- **Simplified Shading** (`force_headlight`): Disable all shading" in text
    assert "### Rendering\n\n#### Sampling\n\n##### Secondary\n" in text
    assert "**Tip:** See the Sampling page of the Karma User Guide." in text
    assert "- **Min Secondary Samples** (`varianceaa_minsamples`): Minimum number of rays" in text


def test_vex_page(docs):
    text = page(docs, "vex/functions/xyzdist")
    assert "type: vex\ncontext: vex\n" in text
    assert "`float xyzdist(<geometry>, vector origin)`\n\nFinds the distance from <origin> to" in text
    assert "**Note:** Distances to packed primitives with non-uniform scales may not" in text
    assert "- `<geometry>`: When running in the context of a node" in text  # from _common
    assert "You can use `primuv()` to sample" in text
    assert "**Returns:** The distance from the origin point" in text


def test_hom_page(docs):
    text = page(docs, "hom/hou/Node")
    assert "type: homclass\ncontext: hom\n" in text
    assert "The old `hou.Node` class is now `hou.OpNode`." in text
    assert "## Methods\n\n### Hierarchy\n" in text
    assert "- `node(self, node_path)` -> `hou.Node` or `None`: Return the node at the given path" in text
    assert "See also `hou.Node.children`." in text
    assert "  ```python\n  def pc(node):\n      for child in node.children():\n" in text
    assert "print(child.name()[1:3])" in text  # code is left untouched
    assert "cppname" not in text


def test_node_cards(docs):
    scatter = (docs / "cards" / "sop" / "scatter.md").read_text("utf-8")
    assert scatter.splitlines() == [
        "# sop/scatter::2.0 - Scatter SOP",
        "Scatters new points randomly across a surface or through a volume.",
        "parms:",
        "- group (Group): Group of primitives on which to generate points.",
        "- generateby (Generate, menu: By Density|Count per Primitive): The overall approach to use when generating points.",
        "- densityscale (Density Scale): Value or multiplier indicating the density of points to generate.",
    ]
    pyro = (docs / "cards" / "sop" / "pyrosolver.md").read_text("utf-8")
    assert "in 0: Volumes for Sourcing\nin 1: Volumes or Geometry for Collision\n" in pyro
    assert "- timescale (Time Scale): A scaling factor for time inside this solver." in pyro
    # with hython enrichment: input counts, real types, defaults and menu tokens
    karma = (docs / "cards" / "lop" / "karmarendersettings.md").read_text("utf-8")
    assert "inputs: 0-1, outputs: 1\n" in karma
    assert "- engine (Engine Settings, default cpu, menu: cpu|xpu): Select the rendering engine." in karma
    assert "- force_headlight (Simplified Shading, toggle, default False): Disable all shading" in karma


def test_inline_leaves_code_alone():
    assert inline("`opparm [-v [-p | -i]] <<parameters>>`") == "`opparm [-v [-p | -i]] <parameters>`"
    assert inline("use `a[1:3]` or s[1:3]") == "use `a[1:3]` or s[1:3]"
    assert inline("press ((Ctrl + C)) in the [Icon:PANE/x] [scene view|/ref/views/3dview]") == (
        "press Ctrl + C in the scene view"
    )


def test_cli_builds_from_a_macos_style_install(hfs, tmp_path, monkeypatch, capsys):
    app = tmp_path / "Houdini21.0.512"
    resources = app / "Frameworks" / "Houdini.framework" / "Versions" / "Current" / "Resources"
    shutil.copytree(hfs, resources)
    out_dir = tmp_path / "docs"
    monkeypatch.setattr(sys, "argv", ["auguste.docs", "build", "--hfs", str(app), "--out", str(out_dir)])
    cli.main()
    assert 'houdini_version: "21.0.512"' in page(out_dir, "nodes/sop/scatter")
    assert "pages: 8" in capsys.readouterr().out
