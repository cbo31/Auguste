"""OpenAI-compatible chat completions: OpenAI, Gemini's compatible endpoint, and local
servers (Ollama, LM Studio, vLLM, llama.cpp).

The loop works with Anthropic-style content blocks; this module converts them to the
OpenAI format and the streamed answer back. A model without tool calling
(`settings.tool_calling` off) gets no tool schemas: it answers with one JSON
build_network spec, which is turned into a build_network call here.
"""

from __future__ import annotations

import json
import re
import urllib.request
import uuid
from collections.abc import Callable

from auguste.config import Settings

JSON_MODE = """

You cannot call tools. To build, reply with exactly one ```json block holding the \
build_network arguments {"parent": ..., "nodes": [...]}, as in the spec example, and no other \
text. You then get the result: if it lists errors, send the corrected block once; if it is ok, \
answer in one or two sentences without JSON."""
STOP_REASONS = {"length": "max_tokens", "content_filter": "refusal"}


def build_request(system: str, messages: list[dict], tools: list[dict], settings: Settings) -> urllib.request.Request:
    native = settings.tool_calling
    body: dict = {
        "model": settings.model,
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [{"role": "system", "content": system if native else system + JSON_MODE},
                     *convert_messages(messages, native)],
    }  # fmt: skip
    if native and tools:
        body["tools"] = [{"type": "function", "function": {"name": tool["name"], "description": tool["description"],
                                                           "parameters": tool["input_schema"]}} for tool in tools]  # fmt: skip
    headers = {"content-type": "application/json"}
    if settings.key():  # local servers need none
        headers["authorization"] = f"Bearer {settings.key()}"
    url = settings.base_url.rstrip("/") + "/chat/completions"
    return urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)


def convert_messages(messages: list[dict], native: bool) -> list[dict]:
    """The loop's history as OpenAI messages. Without tool calling, calls and results become plain text."""
    converted: list[dict] = []
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            converted.append({"role": message["role"], "content": content})
        elif message["role"] == "assistant":
            converted.append(_assistant(content, native))
        else:
            converted += _results(content, native)
    return converted


def _assistant(blocks: list[dict], native: bool) -> dict:
    text = "".join(block.get("text", "") for block in blocks if block["type"] == "text")
    calls = [block for block in blocks if block["type"] == "tool_use"]
    if not native:
        shown = "".join(f"\n```json\n{json.dumps(call['input'])}\n```" for call in calls)
        return {"role": "assistant", "content": (text + shown).strip()}
    message: dict = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = [{"id": call["id"], "type": "function",
                                  "function": {"name": call["name"], "arguments": json.dumps(call["input"])}}
                                 for call in calls]  # fmt: skip
    return message


def _results(blocks: list[dict], native: bool) -> list[dict]:
    converted = []
    for block in blocks:
        if block["type"] == "text":
            converted.append({"role": "user", "content": block["text"]})
        elif block["type"] == "tool_result":
            is_text = isinstance(block["content"], str)
            text = block["content"] if is_text else "screenshot taken (images are not sent to this provider)"
            converted.append({"role": "tool", "tool_call_id": block["tool_use_id"], "content": text} if native
                             else {"role": "user", "content": f"Result: {text}"})  # fmt: skip
    return converted


def read_stream(response, on_text: Callable, should_stop: Callable, native: bool = True) -> dict:
    """Assemble the streamed chunks into the blocks, stop reason and usage the loop expects."""
    from auguste.llm import LLMError, Stopped  # noqa: PLC0415  (llm imports this module)

    text, calls, usage, finish = "", {}, {}, None
    for raw in response:
        if should_stop():
            raise Stopped
        line = raw.decode("utf-8").strip()
        if not line.startswith("data:") or line[5:].strip() == "[DONE]":
            continue
        event = json.loads(line[5:])
        if event.get("error"):
            raise LLMError(str(event["error"].get("message") or event["error"]))
        usage = event.get("usage") or usage
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                text += delta["content"]
                if native:
                    on_text(delta["content"])
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(part.get("index", 0), {"id": "", "name": "", "arguments": ""})
                function = part.get("function") or {}
                call["id"] = part.get("id") or call["id"]
                call["name"] = function.get("name") or call["name"]
                call["arguments"] += function.get("arguments") or ""
            finish = choice.get("finish_reason") or finish
    blocks = [_call_block(call) for _, call in sorted(calls.items())]
    if not native:
        text, spec = spec_from_text(text)
        on_text(text)
        if spec is not None:
            blocks = [{"type": "tool_use", "id": _new_id(), "name": "build_network", "input": spec}]
    if text:
        blocks.insert(0, {"type": "text", "text": text})
    stop_reason = "tool_use" if len(blocks) > bool(text) else STOP_REASONS.get(finish, "end_turn")
    tokens = {"input_tokens": usage.get("prompt_tokens") or 0, "output_tokens": usage.get("completion_tokens") or 0}
    return {"content": blocks, "stop_reason": stop_reason, "usage": tokens}


def _call_block(call: dict) -> dict:
    try:
        arguments = json.loads(call["arguments"]) if call["arguments"].strip() else {}
    except ValueError as error:  # small models sometimes write broken JSON: the tool answers with the error
        arguments = {"invalid_json": str(error)}
    return {"type": "tool_use", "id": call["id"] or _new_id(), "name": call["name"], "input": arguments}


def spec_from_text(text: str) -> tuple[str, dict | None]:
    """(answer without its JSON block, build_network arguments), or (text, None) when there is no spec."""
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S) or re.search(r"(\{.*\"nodes\".*\})", text, re.S)
    if match is None:
        return text, None
    rest = (text[: match.start()] + text[match.end() :]).strip()
    try:
        spec = json.loads(match.group(1))
    except ValueError as error:
        return rest, {"invalid_json": str(error)}
    if isinstance(spec.get("arguments"), dict):  # {"name": "build_network", "arguments": {...}}
        spec = spec["arguments"]
    return rest, spec


def _new_id() -> str:
    return f"call_{uuid.uuid4().hex[:10]}"
