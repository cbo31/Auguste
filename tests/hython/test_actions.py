"""Scene action tests. Run with hython: `hython tests/hython/test_actions.py`.

Plain asserts, no pytest: hython has no pytest. Each test starts from an empty scene.
"""

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "houdini" / "python"))

import hou  # noqa: E402

from auguste_houdini.actions import run_action  # noqa: E402

TRAIN = {
    "type": "geo",
    "name": "train",
    "children": [
        {"type": "line", "name": "track", "parms": {"dir": [1, 0, 0], "dist": 20, "points": 5}},
        {"type": "box", "name": "wagon", "parms": {"size": [3, 1.5, 1.2]}},
        {"type": "copytopoints", "name": "wagons", "inputs": ["wagon", "track"]},
    ],
}  # fmt: skip
WAGON_COUNT = [
    {"name": "wagon_count", "label": "Wagon Count", "type": "int", "default": 5, "range": [1, 30],
     "drives": ["track/points"]},
]  # fmt: skip
TRAIN_IN_SUBNET = {
    "type": "geo",
    "name": "train",
    "children": [{"type": "subnet", "name": "wagons_setup", "children": TRAIN["children"], "interface": WAGON_COUNT}],
}


def test_build_network_creates_wires_and_reports():
    result = run_action("build_network", {"parent": "/obj", "nodes": [TRAIN]})
    assert result["ok"], result
    assert result["created"] == ["/obj/train"]
    assert hou.node("/obj/train/wagons").inputs()[1].name() == "track"
    assert hou.node("/obj/train/wagons").isDisplayFlagSet()
    assert result["healthy"] is True
    assert result["output"]["/obj/train"]["prims"] == 30  # 5 wagons x 6 faces


def test_interface_parm_drives_the_network():
    assert run_action("build_network", {"parent": "/obj", "nodes": [TRAIN_IN_SUBNET]})["ok"]
    train = hou.node("/obj/train")
    setup = train.node("wagons_setup")
    assert train.parm("wagon_count") is None
    assert setup.parm("wagon_count").eval() == 5
    setup.parm("wagon_count").set(8)
    assert train.displayNode().geometry().intrinsicValue("primitivecount") == 48


def test_subnet_children_read_the_subnet_inputs():
    spec = {"type": "geo", "name": "field", "children": [
        {"type": "grid", "name": "shape"},
        {"type": "subnet", "name": "scatter_setup", "inputs": ["shape"],
         "children": [{"type": "scatter", "name": "points", "inputs": ["input1"]}],
         "interface": [{"name": "count", "type": "int", "default": 10, "drives": ["points/npts"]}]},
    ]}  # fmt: skip
    result = run_action("build_network", {"parent": "/obj", "nodes": [spec]})
    assert result["ok"] and result["healthy"], result
    assert len(hou.node("/obj/field").displayNode().geometry().points()) == 10
    bad = {"type": "geo", "name": "bad", "children": [{"type": "scatter", "name": "points", "inputs": ["input1"]}]}
    assert "source 'input1' not found" in run_action("build_network", {"parent": "/obj", "nodes": [bad]})["errors"][0]


def test_interface_is_rejected_outside_a_subnet():
    spec = dict(TRAIN, interface=WAGON_COUNT)
    result = run_action("build_network", {"parent": "/obj", "nodes": [spec]})
    assert result["ok"] is False and result["built"] == "nothing"
    assert hou.node("/obj/train") is None
    assert "only allowed on a subnet" in result["errors"][0]
    obj_subnet = {"type": "subnet", "name": "rig", "children": [{"type": "geo", "name": "g"}],
                  "interface": [{"name": "height", "type": "float", "drives": ["g/ty"]}]}  # fmt: skip
    assert run_action("build_network", {"parent": "/obj", "nodes": [obj_subnet]})["ok"] is False


def test_invalid_spec_builds_nothing_and_suggests_fixes():
    spec = {"type": "geo", "name": "bad", "children": [
        {"type": "boxx", "name": "a"},
        {"type": "scatter", "name": "b", "inputs": ["a"], "parms": {"nptss": 10, "generateby": "nope"}},
    ]}  # fmt: skip
    result = run_action("build_network", {"parent": "/obj", "nodes": [spec]})
    assert result["ok"] is False and result["built"] == "nothing"
    assert hou.node("/obj/bad") is None
    text = " ".join(result["errors"])
    assert "unknown node type 'boxx'" in text and "box" in text
    assert "no parm 'nptss'" in text and "npts" in text
    assert "generateby" in text and "bydensity" in text


def test_dry_run_leaves_the_scene_untouched():
    result = run_action("build_network", {"parent": "/obj", "nodes": [TRAIN], "dry_run": True})
    assert result == {"ok": True, "dry_run": True, "would_create": 4}
    assert hou.node("/obj").children() == ()


def test_expressions_and_keyframes():
    spec = {"type": "geo", "name": "anim", "children": [
        {"type": "box", "name": "b", "parms": {"scale": {"expr": "$F / 10"}, "t": [{"keys": [[1, 0], [24, 5]]}, 0, 0]}},
    ]}  # fmt: skip
    assert run_action("build_network", {"parent": "/obj", "nodes": [spec]})["ok"]
    box = hou.node("/obj/anim/b")
    assert box.parm("scale").expression() == "$F / 10"
    assert len(box.parm("tx").keyframes()) == 2
    info = run_action("inspect_nodes", {"paths": ["/obj/anim/b"], "include": ["keyframes"]})["/obj/anim/b"]
    assert info["parms"]["tx"] == {"keys": [[1.0, 0.0], [24.0, 5.0]]}


def test_wrangle_code_and_verify_reports_errors():
    spec = {"type": "geo", "name": "w", "children": [
        {"type": "grid", "name": "g"},
        {"type": "attribwrangle", "name": "broken", "inputs": ["g"], "code": "@P.y = nosuchfunction(@P);"},
    ]}  # fmt: skip
    result = run_action("build_network", {"parent": "/obj", "nodes": [spec]})
    assert result["ok"] and result["healthy"] is False
    assert "/obj/w/broken" in result["problems"]
    fixed = run_action("edit_network", {"ops": [
        {"op": "set", "node": "/obj/w/broken", "parms": {"snippet": "@P.y = sin(@P.x);"}},
        {"op": "rename", "node": "/obj/w/broken", "value": "wave"},
    ]})  # fmt: skip
    assert fixed["ok"] and fixed["applied"] == 2 and fixed["healthy"] is True
    assert run_action("verify", {"paths": ["/obj/w"]})["healthy"] is True


def test_edit_network_reports_bad_ops_without_stopping():
    run_action("build_network", {"parent": "/obj", "nodes": [TRAIN]})
    result = run_action("edit_network", {"ops": [
        {"op": "set", "node": "/obj/train/nothere", "parms": {"a": 1}},
        {"op": "set", "node": "/obj/train/wagon", "parms": {"scale": 2}},
        {"op": "delete", "node": "/obj/train/track"},
    ]})  # fmt: skip
    assert result["applied"] == 2 and result["of"] == 3 and not result["ok"]
    assert hou.node("/obj/train/track") is None
    assert hou.node("/obj/train/wagon").parm("scale").eval() == 2


def test_scene_summary_and_inspect_are_compact():
    run_action("build_network", {"parent": "/obj", "nodes": [TRAIN]})
    summary = run_action("scene_summary", {})
    assert summary["networks"]["/obj"] == ["train (geo, 3 nodes)"]
    info = run_action("inspect_nodes", {"paths": ["/obj/train/*"], "include": ["geometry"]})
    assert info["/obj/train/wagon"]["parms"] == {"sizex": 3.0, "sizey": 1.5, "sizez": 1.2}
    assert info["/obj/train/wagons"]["inputs"] == ["wagon", "track"]
    assert info["/obj/train/wagons"]["geometry"]["points"] == 40
    children = run_action("inspect_nodes", {"paths": ["/obj/train"], "include": ["children"]})["/obj/train"]
    assert "wagons (copytopoints::2.0) <- wagon, track" in children["children"]
    assert len(json.dumps(info)) < 2500


def test_annotate_and_run_python_and_bad_arguments():
    run_action("build_network", {"parent": "/obj", "nodes": [TRAIN]})
    result = run_action("annotate", {"parent": "/obj/train", "boxes": [{"label": "Wagons", "nodes": ["wagon", "wagons"]}],
                                     "notes": [{"text": "Track curve", "near": "track"}],
                                     "colors": {"track": [0.2, 0.6, 0.9]}, "comments": {"wagons": "one copy per point"}})  # fmt: skip
    assert result == {"ok": True, "boxes": 1, "notes": 1, "colors": 1}
    assert len(hou.node("/obj/train").networkBoxes()) == 1
    answer = run_action("run_python", {"code": "print('hi')\nresult = len(hou.node('/obj').children())", "reason": "t"})
    assert answer == {"ok": True, "output": "hi\n", "result": "1"}
    assert run_action("run_python", {"code": "1/0", "reason": "t"})["error"].startswith("ZeroDivisionError")
    assert "bad arguments" in run_action("verify", {"nodes": ["/obj"]})["error"]
    assert run_action("capture", {"target": "viewport"})["ok"] is False  # no UI under hython


def test_undo_removes_a_whole_build():
    if not hou.undos.areEnabled():
        return  # undo history is off in this session
    run_action("build_network", {"parent": "/obj", "nodes": [TRAIN]})
    assert run_action("undo", {"steps": 1}) == {"ok": True, "undone": 1}
    assert hou.node("/obj/train") is None


def main() -> int:
    tests = [(name, test) for name, test in globals().items() if name.startswith("test_")]
    failed = 0
    for name, test in tests:
        hou.hipFile.clear(suppress_save_prompt=True)
        try:
            test()
            print(f"PASS {name}")
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(main())
