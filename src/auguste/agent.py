"""The agent loop: context first, then model turns and tool calls, within hard limits.

Runs on a background thread. The loop, not the model, injects the scene summary before
each request: that saves one model turn, and every turn re-sends the whole history.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from auguste import knowledge, llm, paths
from auguste.config import Settings
from auguste.tools import LOCAL_TOOLS, TOOLS, confirmation_reason

MAX_RESULT_CHARS = 6000  # a tool result never puts more than ~1.5k tokens in the context

SYSTEM_PROMPT = """\
You are Auguste, an assistant working inside the user's live Houdini session. You build, \
edit, debug and tidy node networks with the tools provided. Answer in the user's language.

How to work
- Each request starts with a <scene> summary. Use inspect_nodes for more detail; do not guess paths.
- Before using a node type you are not certain about, call node_card once with all the \
types you need. Use the internal parm names and menu tokens from the cards, never labels.
- Build with ONE build_network call: a whole network as a single spec, nested with \
`children` (a geo, subnet, lopnet or dopnet and its content together). Do not build node by node.
- A spec with errors builds nothing: fix every reported error and send the whole spec again.
- build_network and edit_network already return errors and output geometry counts. Call \
verify only to cook at another frame or to check nodes you did not just change.
- Set values directly on the nodes. Do not expose parms and do not add control nulls. Only when \
the user asks for controls, or when a long chain of nodes forms one reusable unit (a brick wall \
generator: size, brick size, counts), wrap that chain in a `subnet` inside the geo and put \
`interface` on the subnet. Never put `interface` on a geo or any other object node.
- Build what was asked, nothing more.
- Prefer nodes over code. Use a wrangle (`code`) when no node combination does it. \
run_python is the last resort and always needs the user's approval.
- Never delete or overwrite the user's nodes unless asked. Deletes, saves, renders and caches ask for approval.
- capture is expensive: only when the user asks to see the result or the look matters.
- If a tool fails twice the same way, read the docs with rag_search instead of trying a third variation.

Spec example
{"parent": "/obj", "nodes": [{"type": "geo", "name": "rocks", "children": [
  {"type": "grid", "name": "ground", "parms": {"size": [10, 10]}},
  {"type": "scatter", "name": "points", "inputs": ["ground"], "parms": {"npts": 200}},
  {"type": "attribwrangle", "name": "scale", "inputs": ["points"], "code": "@pscale = fit01(rand(@ptnum), 0.1, 0.4);"},
  {"type": "sphere", "name": "rock"},
  {"type": "copytopoints", "name": "copy", "inputs": ["rock", "scale"]}]}]}

When done, say in two or three sentences what you built. Do not restate the spec."""


class Agent:
    """One chat session. `execute(name, args)` runs a scene tool; `confirm(name, args, reason)` asks the user."""

    def __init__(self, settings: Settings, execute: Callable, confirm: Callable, on_event: Callable):
        self.settings = settings
        self.execute = execute
        self.confirm = confirm
        self.on_event = on_event
        self.messages: list[dict] = []
        self.session_tokens = 0
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True

    def run(self, text: str) -> None:
        """Handle one user request. Blocking: call it from a worker thread."""
        self.stopped = False
        self.messages.append({"role": "user", "content": f"{scene_block(self.execute)}\n\n{text}"})
        request_tokens = 0
        try:
            for turn in range(1, self.settings.max_turns + 1):
                reply = llm.chat(SYSTEM_PROMPT, self.messages, self._tools(), self.settings,
                                 on_text=lambda chunk: self._emit("text", text=chunk),
                                 should_stop=lambda: self.stopped)  # fmt: skip
                self.messages.append({"role": "assistant", "content": reply["content"]})
                tokens_in, tokens_out = llm.tokens_used(reply["usage"])
                request_tokens += tokens_in + tokens_out
                self.session_tokens += tokens_in + tokens_out
                log_tokens(self.settings.model, turn, reply["usage"])
                self._emit("usage", turn=turn, input=tokens_in, output=tokens_out,
                           request=request_tokens, session=self.session_tokens)  # fmt: skip
                if reply["stop_reason"] != "tool_use":
                    return self._emit("done", reason=_end_message(reply["stop_reason"]))
                self.messages.append({"role": "user", "content": self._run_tools(reply["content"])})
                if self.stopped:
                    return self._emit("done", reason="Stopped.")
                if request_tokens > self.settings.max_request_tokens:
                    return self._emit("done", reason=f"Token limit for one request reached ({request_tokens:,}). "
                                                     "Raise it in Settings or split the task.")  # fmt: skip
                if tokens_in > self.settings.max_context_tokens:
                    return self._emit("done", reason="This session's context is full. Start a new session.")
            self._emit("done", reason=f"Turn limit reached ({self.settings.max_turns}). Raise it in Settings.")
        except llm.Stopped:
            self._drop_unanswered()
            self._emit("done", reason="Stopped.")
        except llm.LLMError as error:
            self._drop_unanswered()
            self._emit("done", reason=str(error), error=True)

    def _tools(self) -> list[dict]:
        if self.settings.vision:
            return TOOLS
        return [tool for tool in TOOLS if tool["name"] != "capture"]

    def _run_tools(self, content: list[dict]) -> list[dict]:
        """Run every tool call of one model turn; return the tool_result blocks."""
        results = []
        for block in content:
            if block.get("type") != "tool_use":
                continue
            result = run_tool(self, block["name"], block.get("input") or {}, block["id"])
            failed = isinstance(result, dict) and result.get("ok") is False
            results.append({"type": "tool_result", "tool_use_id": block["id"],
                            "content": _result_content(result), "is_error": failed})  # fmt: skip
        return results

    def _drop_unanswered(self) -> None:
        """After a failed call, remove the trailing user message so the history stays valid."""
        if self.messages and self.messages[-1]["role"] == "user":
            self.messages.pop()

    def _emit(self, kind: str, **data) -> None:
        self.on_event({"type": kind, **data})


def run_tool(agent, name: str, arguments: dict, call_id: str):
    """Run one tool for an agent: approval if needed, then the tool; emits the panel events."""
    agent.on_event({"type": "tool_start", "id": call_id, "name": name, "arguments": arguments})
    result = _checked_call(agent, name, arguments)
    failed = isinstance(result, dict) and result.get("ok") is False
    agent.on_event({"type": "tool_end", "id": call_id, "name": name, "ok": not failed, "summary": _summary(result)})
    return capped(result)


def _checked_call(agent, name: str, arguments: dict):
    if agent.stopped:
        return {"ok": False, "error": "stopped by the user"}
    reason = confirmation_reason(name, arguments)
    if reason and not agent.confirm(name, arguments, reason):
        return {"ok": False, "error": "The user declined this action. Do not retry it; ask what they prefer."}
    if name in LOCAL_TOOLS:
        try:
            return getattr(knowledge, name)(**arguments)
        except TypeError as error:
            return {"ok": False, "error": f"bad arguments for {name}: {error}"}
    return agent.execute(name, arguments)


def capped(result):
    """A tool result never puts more than MAX_RESULT_CHARS in the context. Screenshots pass through."""
    if isinstance(result, dict) and "image" in result:
        return result
    text = _compact(result)
    if len(text) <= MAX_RESULT_CHARS:
        return result
    return text[:MAX_RESULT_CHARS] + f" [truncated: {len(text)} characters]"


def scene_block(execute) -> str:
    """The scene summary the loop puts in front of every request."""
    return f"<scene>{_compact(execute('scene_summary', {}))}</scene>"


def _compact(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"), default=str)


def _result_content(result) -> list[dict] | str:
    """Tool result as the model reads it: compact JSON, capped; screenshots as image blocks."""
    if isinstance(result, dict) and "image" in result:
        image = {"type": "image", "source": {"type": "base64", **result["image"]}}
        return [image, {"type": "text", "text": "screenshot"}]
    return _compact(result)


def _summary(result) -> str:
    """One line for the action list of the panel."""
    if isinstance(result, str):
        return result.splitlines()[0][:120] if result else ""
    if "image" in result:
        return "screenshot taken"
    if result.get("ok") is False:
        return str(result.get("error") or "; ".join(result.get("errors") or []))[:200]
    return _compact({k: v for k, v in result.items() if k not in ("ok", "output", "problems")})[:160]


def _end_message(stop_reason: str | None) -> str:
    if stop_reason == "max_tokens":
        return "The answer was cut: output limit reached."
    if stop_reason == "refusal":
        return "The model declined this request."
    return ""


def log_tokens(model: str, turn: int, usage: dict) -> None:
    """Append one line per model call to the local token log."""
    path = paths.token_log()
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "turn": turn,
             **{key: usage.get(key) or 0 for key in keys}}  # fmt: skip
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
