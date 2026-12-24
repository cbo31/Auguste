"""Example ingestion tests. Run with hython: `hython tests/hython/test_ingest.py`.

The fixture scenes are built here, saved to a temporary examples folder, then ingested.
"""

import json
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "houdini" / "python"), str(ROOT / "src")]

import hou  # noqa: E402

from auguste import paths, rag  # noqa: E402
from auguste_houdini import ingest  # noqa: E402
from auguste_houdini.actions import run_action  # noqa: E402

PYRO = {"type": "geo", "name": "campfire", "children": [
    {"type": "sphere", "name": "emitter", "parms": {"scale": 0.5}},
    {"type": "pyrosource", "name": "source", "inputs": ["emitter"]},
    {"type": "volumerasterizeattributes", "name": "rasterize", "inputs": ["source"]},
    {"type": "pyrosolver", "name": "solver", "inputs": ["rasterize"]},
    {"type": "null", "name": "OUT_fire", "inputs": ["solver"]},
]}  # fmt: skip
TERRAIN = {"type": "geo", "name": "hills", "children": [
    {"type": "heightfield", "name": "base", "parms": {"gridspacing": 4, "size": [500, 500]}},
    {"type": "heightfield_noise", "name": "relief", "inputs": ["base"], "parms": {"amp": {"expr": "50 + $F"}}},
    {"type": "subnet", "name": "mask_setup", "inputs": ["relief"], "children": [
        {"type": "attribwrangle", "name": "tag", "inputs": ["input1"], "code": "f@keep = 1;"}]},
]}  # fmt: skip


def make_examples(folder: Path) -> None:
    for name, spec in (("fire_draft", PYRO), ("terrain_hills", TERRAIN)):
        hou.hipFile.clear(suppress_save_prompt=True)
        assert run_action("build_network", {"parent": "/obj", "nodes": [spec]})["ok"]
        run_action("annotate", {"parent": f"/obj/{spec['name']}", "notes": [{"text": f"Studio {name} setup", "near": spec["children"][0]["name"]}]})  # fmt: skip
        hou.hipFile.save(str(folder / f"{name}.hipnc"))


def test_ingest_exports_specs_that_rebuild(folder: Path):
    done = ingest.ingest_folder(folder)
    assert sorted(done["indexed"]) == ["fire_draft.hipnc", "terrain_hills.hipnc"] and not done["failed"], done
    assert ingest.ingest_folder(folder)["up_to_date"] == ["fire_draft.hipnc", "terrain_hills.hipnc"]
    entry = json.loads((folder / ".index" / "terrain_hills.hipnc.json").read_text())[0]
    assert entry["id"] == "terrain_hills.hipnc:/obj"
    assert entry["summary"] == "hills (geo): heightfield > heightfield_noise > subnet"
    assert entry["notes"] == ["Studio terrain_hills setup"]
    hills = entry["spec"]["nodes"][0]["children"]
    assert hills[0]["parms"] == {"gridspacing": 4.0, "sizex": 500.0, "sizey": 500.0}
    assert hills[1]["parms"]["amp"] == {"expr": "50 + $F"}
    assert hills[2]["children"][0]["inputs"] == ["input1"] and hills[2]["children"][0]["code"] == "f@keep = 1;"
    hou.hipFile.clear(suppress_save_prompt=True)
    rebuilt = run_action("build_network", entry["spec"])
    assert rebuilt["ok"] and rebuilt["healthy"], rebuilt
    assert hou.node("/obj/hills/relief").parm("amp").expression() == "50 + $F"


def test_a_pyro_request_gets_the_pyro_example_first(folder: Path):
    ingest.ingest_folder(folder)
    rows = rag.search("pyro fire on a sphere", rag.KINDS["examples"], 2)
    assert rows and rows[0]["id"] == "fire_draft.hipnc:/obj", rows
    text = rag.context("make a pyro fire from a sphere", 4000)
    assert text.startswith("<examples>\n## fire_draft.hipnc:/obj") and '"OUT_fire"' in text


def main() -> int:
    folder = Path(tempfile.mkdtemp(prefix="auguste-examples-"))
    paths.examples_dir = lambda: folder
    make_examples(folder)
    tests = [(name, test) for name, test in globals().items() if name.startswith("test_")]
    failed = 0
    for name, test in tests:
        try:
            test(folder)
            print(f"PASS {name}")
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(main())
