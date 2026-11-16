"""OpenAI-compatible adapter and provider profiles, against a fake local server."""

from __future__ import annotations

import io
import json
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from auguste import agent as agent_module, config, llm, llm_openai, paths
from auguste.config import Settings
from auguste.tools import TOOLS

SPEC = {"parent": "/obj", "nodes": [{"type": "geo", "name": "a"}]}


def chunk(delta=None, finish=None, usage=None):
    body = {"choices": [{"delta": delta or {}, "finish_reason": finish}]} if delta is not None or finish else {"choices": []}
    return {**body, **({"usage": usage} if usage else {})}


def tool_call(arguments: str, name="build_network", call_id="c1"):
    half = len(arguments) // 2  # arguments arrive in pieces, as real servers send them
    return [chunk({"tool_calls": [{"index": 0, "id": call_id, "function": {"name": name, "arguments": arguments[:half]}}]}),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": arguments[half:]}}]}),
            chunk(finish="tool_calls"), chunk(usage={"prompt_tokens": 900, "completion_tokens": 40})]  # fmt: skip


def text(words: str):
    return [chunk({"content": words[:3]}), chunk({"content": words[3:]}), chunk(finish="stop"),
            chunk(usage={"prompt_tokens": 1000, "completion_tokens": 12})]  # fmt: skip


@pytest.fixture
def server():
    """A local OpenAI-compatible server that plays scripted streams and records the requests."""
    state = {"script": [], "requests": [], "headers": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["requests"].append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            state["headers"].append(dict(self.headers))
            lines = [f"data: {json.dumps(part)}\n\n" for part in state["script"].pop(0)] + ["data: [DONE]\n\n"]
            self._answer("".join(lines), "text/event-stream")

        def do_GET(self):
            self._answer(json.dumps({"data": [{"id": "qwen-local"}, {"id": "glm-local"}]}), "application/json")

        def _answer(self, body: str, kind: str):
            self.send_response(200)
            self.send_header("content-type", kind)
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/v1"
    yield state
    httpd.shutdown()


@pytest.fixture
def run(server, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)

    def start(script, results=None, **settings):
        server["script"] = list(script)
        answers = list(results or [{"ok": True, "created": ["/obj/a"]}])
        executed, events = [], []

        def execute(name, arguments):
            if name == "scene_summary":
                return {"hip": "untitled.hip"}
            executed.append((name, arguments))
            return answers.pop(0) if answers else {"ok": True}

        options = {"provider": "openai", "base_url": server["url"], "model": "qwen-local", "rag_tokens": 0, **settings}
        agent = agent_module.Agent(Settings(**options), execute, lambda *a: True, events.append)
        agent.run("make a geo")
        return agent, events, executed

    return start


def test_a_request_runs_through_native_tool_calls(run, server):
    agent, events, executed = run([tool_call(json.dumps(SPEC)), text("Done: one geo.")])
    assert executed == [("build_network", SPEC)]
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Done: one geo."
    assert agent.session_tokens == 900 + 40 + 1000 + 12
    first, second = server["requests"]
    assert first["messages"][0]["role"] == "system" and len(first["tools"]) == len(TOOLS)
    assert first["tools"][0]["function"]["parameters"]["type"] == "object"
    assert "authorization" not in {name.lower() for name in server["headers"][0]}  # local server: no key
    assert second["messages"][-2]["tool_calls"][0]["function"]["name"] == "build_network"
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": '{"ok":true,"created":["/obj/a"]}'}


def test_a_model_without_tool_calling_builds_from_a_json_spec(run, server):
    answer = f"Here is the network.\n```json\n{json.dumps(SPEC)}\n```"
    agent, events, executed = run([text(answer), text("Built one geo.")], tool_calling=False)
    assert executed == [("build_network", SPEC)]
    first, second = server["requests"]
    assert "tools" not in first and "You cannot call tools" in first["messages"][0]["content"]
    assert second["messages"][-1]["content"].startswith("Result: ") and second["messages"][-1]["role"] == "user"
    shown = "".join(e["text"] for e in events if e["type"] == "text")
    assert "```" not in shown and "Built one geo." in shown  # the user reads sentences, not the spec


def test_json_mode_allows_one_correction_only(run, server):
    bad = text(f"```json\n{json.dumps(SPEC)}\n```")
    failed = {"ok": False, "errors": ["unknown node type"], "built": "nothing"}
    agent, events, executed = run([bad, bad, bad, bad], results=[failed, failed, failed], tool_calling=False)
    assert len(executed) == 2 and len(server["requests"]) == 3  # the spec and one correction are built, no more
    assert events[-1]["reason"] == "The model did not produce a valid spec after one correction."


def test_broken_json_is_reported_to_the_model_not_raised():
    stream = io.BytesIO(b"".join(f"data: {json.dumps(part)}\n\n".encode() for part in tool_call('{"parent": ')))
    result = llm_openai.read_stream(stream, lambda t: None, lambda: False)
    assert "invalid_json" in result["content"][0]["input"] and result["stop_reason"] == "tool_use"
    assert llm_openai.spec_from_text("no spec here") == ("no spec here", None)
    assert llm_openai.spec_from_text('{"name": "build_network", "arguments": {"parent": "/obj", "nodes": []}}')[1] == {"parent": "/obj", "nodes": []}


def test_list_models_and_unreachable_server(server):
    settings = Settings(provider="openai", base_url=server["url"], api_key="secret")
    assert llm.list_models(settings) == ["qwen-local", "glm-local"]
    with pytest.raises(llm.LLMError, match="Is the local model server running"):
        llm.list_models(Settings(provider="openai", base_url="http://127.0.0.1:9/v1"))


def test_profiles_keep_their_own_values(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    settings = Settings()
    settings.use_profile("Ollama (local)")
    assert (settings.provider, settings.base_url, settings.max_context_tokens) == ("openai", "http://localhost:11434/v1", 32_000)
    settings.model, settings.tool_calling = "qwen-local", False
    settings.use_profile("Anthropic API")
    settings.api_key = "sk-test"
    config.save(settings)
    loaded = config.load()
    assert loaded.profile == "Anthropic API" and loaded.key() == "sk-test"
    loaded.use_profile("Ollama (local)")
    assert (loaded.model, loaded.tool_calling, loaded.api_key) == ("qwen-local", False, "")
    loaded.use_profile("Claude subscription")
    assert loaded.provider == "claude-code" and loaded.model == "claude-opus-5-5"


def test_keys_go_to_the_keyring_when_there_is_one(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    vault = {}
    fake = types.SimpleNamespace(set_password=lambda app, name, key: vault.__setitem__((app, name), key),
                                 get_password=lambda app, name: vault.get((app, name)))  # fmt: skip
    monkeypatch.setitem(sys.modules, "keyring", fake)
    settings = Settings()
    settings.use_profile("OpenAI")
    settings.api_key = "sk-secret"
    config.save(settings)
    assert "sk-secret" not in paths.settings_file().read_text() and vault == {("auguste", "OpenAI"): "sk-secret"}
    assert config.load().key() == "sk-secret"


def test_examples_folder_is_inside_auguste_unless_chosen(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    monkeypatch.delenv("AUGUSTE_EXAMPLES", raising=False)
    assert paths.examples_dir() == paths.install_root() / "examples"
    assert (paths.install_root() / "src" / "auguste" / "paths.py").is_file()
    config.save(Settings(examples_dir=str(tmp_path / "studio")))
    assert paths.examples_dir() == tmp_path / "studio"
    monkeypatch.setenv("AUGUSTE_EXAMPLES", str(tmp_path / "env"))
    assert paths.examples_dir() == tmp_path / "env"
