"""Subscription backend: MCP endpoint and translation of Claude Code's stream. No CLI needed."""

from __future__ import annotations

import json
import urllib.request

import pytest

from auguste import claude_code, paths
from auguste.config import Settings
from auguste.mcp_endpoint import ToolEndpoint
from auguste.tools import TOOLS


def post(url: str, message: dict):
    request = urllib.request.Request(url, json.dumps(message).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read() or b"null")


def test_endpoint_speaks_enough_mcp_for_claude_code():
    calls = []
    endpoint = ToolEndpoint(TOOLS, lambda name, arguments: calls.append((name, arguments)) or {"ok": True, "n": 1})
    try:
        _, hello = post(endpoint.url, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                       "params": {"protocolVersion": "2025-06-18"}})  # fmt: skip
        assert hello["result"]["capabilities"] == {"tools": {}}
        status, _ = post(endpoint.url, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert status == 202
        _, listed = post(endpoint.url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [tool["name"] for tool in listed["result"]["tools"]]
        assert "build_network" in names and "inputSchema" in listed["result"]["tools"][0]
        _, called = post(endpoint.url, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                        "params": {"name": "verify", "arguments": {"paths": ["/obj"]}}})  # fmt: skip
        assert called["result"] == {"content": [{"type": "text", "text": '{"ok":true,"n":1}'}], "isError": False}
        assert calls == [("verify", {"paths": ["/obj"]})]
        with pytest.raises(urllib.error.HTTPError):  # wrong token
            post(endpoint.url[:-5] + "wrong", {"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    finally:
        endpoint.close()


def test_endpoint_returns_screenshots_as_images_and_flags_errors():
    endpoint = ToolEndpoint(TOOLS, lambda name, arguments: {"ok": True, "image": {"media_type": "image/jpeg", "data": "QUJD"}})
    try:
        image = endpoint.answer({"id": 1, "method": "tools/call", "params": {"name": "capture"}})["result"]
        assert image["content"] == [{"type": "image", "data": "QUJD", "mimeType": "image/jpeg"}]
        endpoint.call = lambda name, arguments: {"ok": False, "error": "nope"}
        assert endpoint.answer({"id": 2, "method": "tools/call", "params": {"name": "x"}})["result"]["isError"] is True
    finally:
        endpoint.close()


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    events = []
    made = claude_code.ClaudeCodeAgent(Settings(max_request_tokens=5000), lambda n, a: {"ok": True}, lambda *a: False, events.append)
    made.events = events
    return made


def stream(event: dict) -> dict:
    return {"type": "stream_event", "event": event, "session_id": "s1"}


def test_stream_becomes_text_and_token_events(agent):
    state = {"request": 0, "turn": 0, "done": False}
    lines = [
        stream({"type": "message_start", "message": {"usage": {"input_tokens": 4, "cache_read_input_tokens": 3900}}}),
        stream({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Done"}}),
        stream({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 96}}),
        {"type": "assistant", "message": {"id": "m1", "usage": {"output_tokens": 3}}},
        {"type": "result", "subtype": "success", "is_error": False},
    ]
    for line in lines:
        agent._handle(line, state)
    assert agent.session_id == "s1"
    assert agent.events == [
        {"type": "text", "text": "Done"},
        {"type": "usage", "turn": 1, "input": 3904, "output": 96, "request": 4000, "session": 4000},
        {"type": "done", "reason": "", "error": False},
    ]


def test_failures_and_limits_are_reported(agent):
    state = {"request": 0, "turn": 0, "done": False}
    agent._handle({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in"}, state)
    assert agent.events[-1] == {"type": "done", "reason": "Claude Code: Not logged in", "error": True}
    state = {"request": 0, "turn": 0, "done": False}
    agent._handle(stream({"type": "message_start", "message": {"usage": {"input_tokens": 6000}}}), state)
    agent._handle(stream({"type": "message_delta", "usage": {"output_tokens": 10}}), state)
    assert "Token limit" in agent.events[-1]["reason"] and state["done"]


def test_tools_called_by_claude_code_go_through_approval(agent):
    result = agent._call_tool("run_python", {"code": "1", "reason": "x"})
    assert result["ok"] is False and "declined" in result["error"]
    assert [event["type"] for event in agent.events] == ["tool_start", "tool_end"]


def test_command_restricts_claude_code_to_auguste_tools(agent):
    agent._endpoint = type("E", (), {"url": "http://127.0.0.1:1/mcp/t"})()
    agent.session_id = "s1"
    command = agent._command("claude", "hello")
    assert command[command.index("--tools") + 1] == ""
    assert command[command.index("--allowedTools") + 1] == "mcp__auguste"
    assert "--strict-mcp-config" in command and command[-2:] == ["--resume", "s1"]
    assert '"type": "http"' in command[command.index("--mcp-config") + 1]


@pytest.mark.skipif(not hasattr(__import__("os"), "fork"), reason="the fake CLI is a shell script")
def test_account_and_auth_commands_use_the_cli(tmp_path, monkeypatch):
    state = tmp_path / "signed_in"
    cli = tmp_path / "claude"
    cli.write_text(f"""#!/bin/sh
if [ "$2" = "status" ]; then
  if [ -f {state} ]; then echo '{{"loggedIn": true, "email": "a@b.c", "subscriptionType": "pro"}}'; else echo '{{"loggedIn": false}}'; fi
elif [ "$2" = "login" ]; then touch {state}
elif [ "$2" = "logout" ]; then rm -f {state}
fi
""")
    cli.chmod(0o755)
    monkeypatch.setenv("AUGUSTE_CLAUDE", str(cli))
    assert claude_code.signed_in() is False
    assert claude_code.auth_command("login") == [str(cli), "auth", "login", "--claudeai"]
    __import__("subprocess").run(claude_code.auth_command("login"), check=True)
    assert claude_code.account() == {"loggedIn": True, "email": "a@b.c", "subscriptionType": "pro"}
    __import__("subprocess").run(claude_code.auth_command("logout"), check=True)
    assert claude_code.signed_in() is False
