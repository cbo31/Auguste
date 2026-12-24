"""Agent loop, tool rules and stream parsing, without Houdini or network."""

from __future__ import annotations

import io
import json

import pytest

from auguste import agent as agent_module, llm, paths
from auguste.config import Settings
from auguste.tools import TOOLS, confirmation_reason


def reply(*blocks, stop="tool_use", tokens=(1000, 50)):
    return {"content": list(blocks), "stop_reason": stop,
            "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}}  # fmt: skip


def call(name, arguments, call_id="t1"):
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run one request against scripted model replies; return (agent, events, executed)."""
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)

    def start(replies, text="build it", confirm=lambda *a: True, **settings):
        script = list(replies)
        sent = []

        def fake_chat(system, messages, tools, config, on_text, should_stop):
            sent.append(json.loads(json.dumps(messages)))
            return script.pop(0)

        monkeypatch.setattr(llm, "chat", fake_chat)
        executed, events = [], []

        def execute(name, arguments):
            executed.append((name, arguments))
            return {"hip": "untitled.hip"} if name == "scene_summary" else {"ok": True, "created": ["/obj/a"]}

        agent = agent_module.Agent(Settings(api_key="k", **settings), execute, confirm, events.append)
        agent.run(text)
        return agent, events, executed, sent

    return start


def test_scene_summary_is_injected_and_tools_run(run):
    agent, events, executed, sent = run([
        reply(call("build_network", {"parent": "/obj", "nodes": []})),
        reply({"type": "text", "text": "Done."}, stop="end_turn"),
    ])  # fmt: skip
    assert sent[0][0]["content"] == '<scene>{"hip":"untitled.hip"}</scene>\n\nbuild it'
    assert executed == [("scene_summary", {}), ("build_network", {"parent": "/obj", "nodes": []})]
    result = sent[1][-1]["content"][0]
    assert result["tool_use_id"] == "t1" and result["is_error"] is False
    assert result["content"] == '{"ok":true,"created":["/obj/a"]}'
    assert [e["type"] for e in events] == ["usage", "tool_start", "tool_end", "usage", "done"]
    assert events[-2]["request"] == 2100 and agent.session_tokens == 2100


def test_declined_action_never_runs(run):
    _, events, executed, sent = run(
        [reply(call("run_python", {"code": "hou.exit()", "reason": "x"})), reply(stop="end_turn")],
        confirm=lambda name, arguments, reason: False,
    )
    assert [name for name, _ in executed] == ["scene_summary"]
    assert "declined" in sent[1][-1]["content"][0]["content"]
    assert events[2]["ok"] is False


def test_request_token_cap_stops_cleanly(run):
    _, events, _, _ = run([reply(call("verify", {"paths": ["/obj"]}), tokens=(900, 200))] * 3, max_request_tokens=1000)
    assert events[-1]["type"] == "done" and "Token limit" in events[-1]["reason"]
    assert sum(e["type"] == "usage" for e in events) == 1


def test_turn_limit_and_token_log(run, tmp_path):
    _, events, _, _ = run([reply(call("verify", {"paths": ["/obj"]}))] * 2, max_turns=2)
    assert "Turn limit" in events[-1]["reason"]
    lines = (tmp_path / "logs" / "tokens.jsonl").read_text().splitlines()
    assert len(lines) == 2 and json.loads(lines[0])["input_tokens"] == 1000


def test_model_error_keeps_history_valid(run, monkeypatch):
    agent, events, _, _ = run([reply({"type": "text", "text": "hi"}, stop="end_turn")])

    def failing(*args, **kwargs):
        raise llm.LLMError("API error 401: bad key")

    monkeypatch.setattr(llm, "chat", failing)
    agent.run("again")
    assert events[-1]["error"] is True and "401" in events[-1]["reason"]
    assert agent.messages[-1]["role"] == "assistant"


def test_long_results_are_capped_and_images_become_image_blocks():
    text = agent_module.capped({"ok": True, "data": "x" * 10000})
    assert len(text) < 6100 and "truncated" in text
    blocks = agent_module._result_content({"ok": True, "image": {"media_type": "image/jpeg", "data": "QUJD"}})
    assert blocks[0] == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}


def test_confirmation_rules():
    assert confirmation_reason("build_network", {"parent": "/obj", "nodes": [{"type": "box"}]}) is None
    assert confirmation_reason("run_python", {"code": "1"})
    assert confirmation_reason("run_job", {"kind": "save"})
    assert confirmation_reason("edit_network", {"ops": [{"op": "set", "node": "/obj/a", "parms": {"tx": 1}}]}) is None
    assert "/obj/a" in confirmation_reason("edit_network", {"ops": [{"op": "delete", "node": "/obj/a"}]})
    nested = {"parent": "/obj", "nodes": [{"type": "geo", "children": [{"type": "python", "code": "x"}]}]}
    assert confirmation_reason("build_network", nested)
    expression = {"ops": [{"op": "set", "node": "/obj/a", "parms": {"tx": {"expr": "1", "language": "python"}}}]}
    assert confirmation_reason("edit_network", expression)


def test_tool_schemas_stay_small():
    assert len(TOOLS) == 11
    assert len(json.dumps(TOOLS)) < 6500  # ~1.4k tokens re-sent every turn
    assert all(len(tool["description"]) < 160 for tool in TOOLS)


def test_stream_is_assembled_into_blocks():
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 12, "cache_read_input_tokens": 300}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Hel"}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "lo"}},
        {"type": "content_block_start", "index": 2,
         "content_block": {"type": "tool_use", "id": "t9", "name": "verify", "input": {}}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"paths":'}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '["/obj"]}'}},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 40}},
    ]  # fmt: skip
    stream = io.BytesIO("".join(f"event: x\ndata: {json.dumps(e)}\n\n" for e in events).encode())
    heard = []
    result = llm._read_stream(stream, heard.append, lambda: False)
    assert heard == ["Hel", "lo"]
    assert result["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert result["content"][1]["text"] == "Hello"
    assert result["content"][2]["input"] == {"paths": ["/obj"]}
    assert result["stop_reason"] == "tool_use"
    assert llm.tokens_used(result["usage"]) == (312, 40)


def test_request_body_and_missing_key():
    body = llm._body("sys", [{"role": "user", "content": "hi"}], TOOLS, Settings(api_key="k"))
    assert body["model"] == "claude-opus-5-5" and body["stream"] is True
    assert body["output_config"] == {"effort": "medium"} and body["fallbacks"] == "default"
    assert "thinking" not in body and "temperature" not in body
    assert "fallbacks" not in llm._body("s", [], [], Settings(api_key="k", model="claude-haiku-5-5"))
    with pytest.raises(llm.LLMError, match="No API key"):
        llm.chat("s", [], [], Settings(api_key=""), )
