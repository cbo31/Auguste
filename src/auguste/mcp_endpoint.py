"""A minimal MCP server over local HTTP, so Claude Code can call Auguste's tools.

Claude Code (the user's subscription) runs the model loop in its own process. It reaches
the tools through this endpoint, served from a thread inside Houdini: no extra process,
no dependency. Only what Claude Code needs is implemented: initialize, tools/list, tools/call.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROTOCOL_VERSION = "2025-06-18"


class ToolEndpoint:
    """Serves `tools` on 127.0.0.1; `call(name, arguments)` runs one and returns its result."""

    def __init__(self, tools: list[dict], call: Callable[[str, dict], object]):
        self.tools = tools
        self.call = call
        self.token = secrets.token_urlsafe(24)  # only our own Claude Code process knows the URL
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/mcp/{self.token}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server naming
                if self.path != f"/mcp/{endpoint.token}":
                    return self.send_error(404)
                message = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
                if "id" not in message:  # a notification: nothing to answer
                    self.send_response(202)
                    return self.end_headers()
                body = json.dumps(endpoint.answer(message)).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802 - no server-initiated stream
                self.send_error(405)

            def log_message(self, *args) -> None:  # keep Houdini's console quiet
                pass

        return Handler

    def answer(self, message: dict) -> dict:
        """JSON-RPC response to one request."""
        method, params = message.get("method"), message.get("params") or {}
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if method == "initialize":
            reply["result"] = {
                "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "auguste", "version": "0.2"},
            }
        elif method == "tools/list":
            listed = [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]}
                      for t in self.tools]  # fmt: skip
            reply["result"] = {"tools": listed}
        elif method == "tools/call":
            reply["result"] = self._call(params.get("name", ""), params.get("arguments") or {})
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": f"method not found: {method}"}
        return reply

    def _call(self, name: str, arguments: dict) -> dict:
        result = self.call(name, arguments)
        failed = isinstance(result, dict) and result.get("ok") is False
        if isinstance(result, dict) and "image" in result:
            image = result["image"]
            content = [{"type": "image", "data": image["data"], "mimeType": image["media_type"]}]
        else:
            text = result if isinstance(result, str) else json.dumps(result, separators=(",", ":"), default=str)
            content = [{"type": "text", "text": text}]
        return {"content": content, "isError": failed}
