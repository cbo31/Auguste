"""RAG search and request context, on a small fake corpus and two fake example summaries."""

import json

import pytest

from auguste import paths, rag

PAGES = [
    {"id": "nodes/sop/heightfield", "title": "HeightField SOP", "type": "node", "context": "sop",
     "summary": "Generates an initial heightfield volume for use with terrain tools."},
    {"id": "nodes/sop/heightfield_noise", "title": "HeightField Noise SOP", "type": "node", "context": "sop",
     "summary": "Adds vertical noise to a height field."},
    {"id": "nodes/sop/scatter-2.0", "title": "Scatter SOP", "type": "node", "context": "sop",
     "summary": "Scatters new points randomly across a surface."},
    {"id": "nodes/vop/noise", "title": "Noise VOP", "type": "node", "context": "vop", "summary": "Noise."},
    {"id": "pyro/intro", "title": "Pyro workflow", "type": "page", "context": "other", "summary": "Smoke and fire."},
]  # fmt: skip
PYRO = {"id": "fire.hipnc:/obj", "file": "fire.hipnc", "summary": "campfire (geo): sphere > pyrosource > pyrosolver",
        "notes": ["Small camp fire, low resolution draft"], "node_types": ["geo", "pyrosolver", "pyrosource", "sphere"],
        "spec": {"parent": "/obj", "nodes": [{"type": "geo", "name": "campfire"}]}}  # fmt: skip
TERRAIN = {"id": "hills.hipnc:/obj", "file": "hills.hipnc", "summary": "hills (geo): heightfield",
           "notes": ["Terrain base"], "node_types": ["geo", "heightfield"],
           "spec": {"parent": "/obj", "nodes": [{"type": "geo", "name": "hills", "children": [
               {"type": "heightfield", "name": "base", "parms": {"gridspacing": 4}}]}]}}  # fmt: skip


@pytest.fixture(autouse=True)
def corpus(tmp_path, monkeypatch):
    docs = tmp_path / "docs" / "22.0.1"
    for page in PAGES:
        if page["type"] == "node":
            card = docs / "cards" / (page["id"].removeprefix("nodes/") + ".md")
            card.parent.mkdir(parents=True, exist_ok=True)
            card.write_text(f"# {page['id']}\n- size (Size, float, default 1.0): The size.\n", "utf-8")
    (docs / "pages" / "pyro").mkdir(parents=True)
    (docs / "pages" / "pyro" / "intro.md").write_text("---\nid: pyro/intro\n---\nPyro page body.", "utf-8")
    (docs / "index.json").write_text(json.dumps({"pages": PAGES}), "utf-8")
    index = tmp_path / "examples" / ".index"
    index.mkdir(parents=True)
    (index / "fire.hipnc.json").write_text(json.dumps([PYRO]), "utf-8")
    (index / "hills.hipnc.json").write_text(json.dumps([TERRAIN]), "utf-8")
    monkeypatch.setattr(paths, "docs_root", lambda: tmp_path / "docs")
    monkeypatch.setattr(paths, "examples_dir", lambda: tmp_path / "examples")


def test_a_pyro_search_returns_the_pyro_example():
    rows = rag.search("pyro fire on a sphere", rag.KINDS["examples"], 2)
    assert [row["id"] for row in rows] == ["fire.hipnc:/obj"]


def test_context_puts_examples_before_cards():
    text = rag.context("a terrain with a noisy heightfield", 4000)
    assert text.index("<examples>") < text.index("<cards>")
    assert '"gridspacing":4' in text and "fire.hipnc" not in text
    assert "# nodes/sop/heightfield_noise" in text
    assert "# nodes/sop/heightfield\n" not in text  # the example already shows that type in use
    assert "vop/noise" not in text  # only the contexts networks are built in
    assert "The size." not in text  # cards come without the parm descriptions


def test_context_respects_the_token_cap():
    assert rag.context("a terrain with a noisy heightfield", 0) == ""
    small = rag.context("a terrain with a noisy heightfield", 45)
    assert len(small) <= 45 * rag.CHARS_PER_TOKEN + 40 and "rag_search(id='hills.hipnc:/obj')" in small


def test_a_request_that_names_nothing_gets_no_context():
    assert rag.context("make it taller", 4000) == ""
    assert rag.named_nodes("build a procedural train on a track") == []


def test_rag_search_tool_lists_and_reads():
    assert rag.rag_search(query="heightfield noise", source="docs").startswith("nodes/sop/heightfield_noise")
    assert "fire.hipnc:/obj" in rag.rag_search(query="camp fire", source="examples")
    assert '"campfire"' in rag.rag_search(id="fire.hipnc:/obj")
    assert rag.rag_search(id="pyro/intro") == "Pyro page body."
    assert rag.rag_search(query="zzz") == "Nothing matches 'zzz'."


def test_the_index_follows_changes_to_the_examples(tmp_path):
    assert rag.search("camp fire", rag.KINDS["examples"], 2)
    (tmp_path / "examples" / ".index" / "fire.hipnc.json").unlink()
    assert rag.search("camp fire", rag.KINDS["examples"], 2) == []
