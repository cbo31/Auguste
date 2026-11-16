"""Whole chain with a scripted model: agent loop -> real scene actions -> panel widgets.

Run with hython: `QT_QPA_PLATFORM=offscreen hython tests/hython/test_end_to_end.py`.
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "houdini" / "python"), str(ROOT / "src")]

import hou  # noqa: E402

from auguste import llm, paths  # noqa: E402
from auguste.agent import Agent  # noqa: E402
from auguste.config import Settings  # noqa: E402
from auguste_houdini.actions import run_action  # noqa: E402

paths.data_dir = lambda: Path(tempfile.mkdtemp())  # keep test logs out of the user folder

TERRAIN = {"parent": "/obj", "nodes": [{"type": "geo", "name": "terrain", "children": [
    {"type": "heightfield", "name": "base", "parms": {"size": [200, 200], "gridspacing": 1}},
    {"type": "heightfield_noise", "name": "noise", "inputs": ["base"], "parms": {"amp": 30}},
]}]}  # fmt: skip


def scripted(replies):
    """Replace the model by a list of canned replies."""
    script = list(replies)

    def chat(*args, on_text=lambda chunk: None, **kwargs):
        reply = script.pop(0)
        for block in reply["content"]:
            if block["type"] == "text":
                on_text(block["text"])
        return reply

    llm.chat = chat


def tool(name, arguments, call_id="t1"):
    usage = {"input_tokens": 3000, "output_tokens": 300}
    block = {"type": "tool_use", "id": call_id, "name": name, "input": arguments}
    return {"content": [block], "stop_reason": "tool_use", "usage": usage}


def say(text):
    usage = {"input_tokens": 3500, "output_tokens": 40}
    return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "usage": usage}


def test_agent_builds_a_terrain():
    hou.hipFile.clear(suppress_save_prompt=True)
    scripted([tool("build_network", TERRAIN), say("Terrain built.")])
    events = []
    agent = Agent(Settings(api_key="k"), run_action, lambda *a: True, events.append)
    agent.run("create a geo called terrain with a noisy heightfield")
    noise = hou.node("/obj/terrain/noise")
    assert noise is not None and noise.isDisplayFlagSet()
    assert noise.geometry().prims()[0].type() == hou.primType.Volume
    end = next(event for event in events if event["type"] == "tool_end")
    assert end["ok"], end
    sent_result = agent.messages[2]["content"][0]["content"]
    assert '"healthy":true' in sent_result and len(sent_result) < 800, sent_result


def test_panel_shows_the_run():
    from auguste_houdini import panel  # noqa: PLC0415
    from auguste_houdini.widgets import QtCore, QtWidgets  # noqa: PLC0415

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    hou.hipFile.clear(suppress_save_prompt=True)
    scripted([tool("run_python", {"code": "result = 1 + 1", "reason": "check"}), tool("build_network", TERRAIN, "t2"),
              say("Terrain built.")])  # fmt: skip
    window = panel.AugustePanel()
    window.settings.provider, window.settings.api_key = "anthropic", "k"  # the scripted in-process loop
    window.new_session()
    window.send("build a terrain")
    deadline = QtCore.QDeadlineTimer(20000)
    approved = False
    while window.composer.busy and not deadline.hasExpired():
        app.processEvents()
        cards = window.findChildren(panel.ApprovalCard)
        if cards and not approved:
            approved = True
            cards[0]._answer(True)
    assert approved, "the approval card for run_python never showed"
    assert not window.composer.busy
    assert hou.node("/obj/terrain/noise") is not None
    assert len(window.rows) == 2 and window.answer.text == "Terrain built."
    assert window.tokens.text() == "10,140 tokens", window.tokens.text()


if __name__ == "__main__":
    failed = 0
    for name, test in [(n, t) for n, t in list(globals().items()) if n.startswith("test_")]:
        try:
            test()
            print(f"PASS {name}")
        except Exception:  # noqa: BLE001
            import traceback

            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    sys.exit(failed)
