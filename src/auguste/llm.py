"""One LLM call, streamed. Anthropic Messages API over plain urllib.

No SDK on purpose: this runs inside Houdini's Python, where installing packages is a
burden for the user. Other providers (OpenAI-compatible, local servers) come in step 4
behind the same `chat` function.
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from auguste.config import Settings

API_VERSION = "2026-10-21"
MAX_OUTPUT_TOKENS = 32_000
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
RETRIES = 2
# Models that can hand a declined request to another model on the server side.
FALLBACK_MODELS = ("claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """A failed model call, with a message fit for the chat panel."""


class Stopped(Exception):
    """The user pressed Stop while the model was answering."""


def chat(
    system: str,
    messages: list[dict],
    tools: list[dict],
    settings: Settings,
    on_text: Callable[[str], None] = lambda text: None,
    should_stop: Callable[[], bool] = lambda: False,
) -> dict:
    """Send the conversation; return {"content": blocks, "stop_reason", "usage"}.

    `on_text` receives the answer as it streams. Content blocks are returned exactly
    as the API sent them, so they can be appended to `messages` unchanged.
    """
    if not settings.key():
        raise LLMError("No API key. Open Settings and paste your Anthropic API key.")
    request = urllib.request.Request(
        settings.base_url.rstrip("/") + "/v1/messages",
        data=json.dumps(_body(system, messages, tools, settings)).encode("utf-8"),
        headers=_headers(settings),
    )
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=600, context=_ssl_context()) as response:
                return _read_stream(response, on_text, should_stop)
        except urllib.error.HTTPError as error:
            if error.code in RETRY_STATUS and attempt < RETRIES:
                time.sleep(float(error.headers.get("retry-after") or 2 ** (attempt + 1)))
                continue
            raise LLMError(_http_message(error)) from error
        except urllib.error.URLError as error:
            if attempt < RETRIES:
                time.sleep(2 ** (attempt + 1))
                continue
            raise LLMError(f"Cannot reach {settings.base_url}: {error.reason}") from error
    raise LLMError("The model did not answer.")


def _headers(settings: Settings) -> dict:
    headers = {
        "content-type": "application/json",
        "x-api-key": settings.key(),
        "anthropic-version": API_VERSION,
    }
    if settings.model in FALLBACK_MODELS:
        headers["anthropic-beta"] = FALLBACK_BETA
    return headers


def _body(system: str, messages: list[dict], tools: list[dict], settings: Settings) -> dict:
    body = {
        "model": settings.model,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "stream": True,
        "system": [{"type": "text", "text": system}],
        "tools": tools,
        "messages": messages,
        "output_config": {"effort": settings.effort},
        # Cache the growing prefix: later turns re-read it at a fraction of the price.
        "cache_control": {"type": "ephemeral"},
    }
    if settings.model in FALLBACK_MODELS:
        body["fallbacks"] = "default"
    return body


def _ssl_context() -> ssl.SSLContext:
    """System certificates, or certifi's when the embedded Python has none."""
    context = ssl.create_default_context()
    if not context.get_ca_certs():
        try:
            import certifi  # noqa: PLC0415

            context.load_verify_locations(certifi.where())
        except ImportError:
            pass
    return context


def _read_stream(response, on_text: Callable, should_stop: Callable) -> dict:
    """Assemble the server-sent events into content blocks, stop reason and usage."""
    blocks: dict[int, dict] = {}
    tool_json: dict[int, str] = {}
    usage: dict = {}
    stop_reason = None
    for raw in response:
        if should_stop():
            raise Stopped
        line = raw.decode("utf-8").strip()
        if not line.startswith("data:"):
            continue
        event = json.loads(line[5:])
        kind = event.get("type")
        if kind == "message_start":
            usage.update(event["message"].get("usage") or {})
        elif kind == "content_block_start":
            blocks[event["index"]] = event["content_block"]
        elif kind == "content_block_delta":
            _apply_delta(blocks[event["index"]], event["delta"], tool_json, event["index"], on_text)
        elif kind == "message_delta":
            stop_reason = event["delta"].get("stop_reason") or stop_reason
            usage.update(event.get("usage") or {})
        elif kind == "error":
            raise LLMError(event["error"].get("message", "The model stream failed."))
    for index, text in tool_json.items():
        blocks[index]["input"] = json.loads(text) if text.strip() else {}
    return {"content": [blocks[i] for i in sorted(blocks)], "stop_reason": stop_reason, "usage": usage}


def _apply_delta(block: dict, delta: dict, tool_json: dict, index: int, on_text: Callable) -> None:
    kind = delta.get("type")
    if kind == "text_delta":
        block["text"] = block.get("text", "") + delta["text"]
        on_text(delta["text"])
    elif kind == "input_json_delta":
        tool_json[index] = tool_json.get(index, "") + delta["partial_json"]
    elif kind == "thinking_delta":
        block["thinking"] = block.get("thinking", "") + delta["thinking"]
    elif kind == "signature_delta":
        block["signature"] = delta["signature"]


def _http_message(error: urllib.error.HTTPError) -> str:
    try:
        detail = json.loads(error.read().decode("utf-8"))["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = error.reason
    hints = {401: "Check the API key in Settings.", 429: "Rate limit reached: wait a moment.",
             529: "The API is overloaded: try again shortly."}  # fmt: skip
    return f"API error {error.code}: {detail} {hints.get(error.code, '')}".strip()


def tokens_used(usage: dict) -> tuple[int, int]:
    """(input, output) tokens of one call. Input counts cached tokens too: no deduction."""
    read_in = sum(usage.get(key) or 0 for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return read_in, usage.get("output_tokens") or 0
