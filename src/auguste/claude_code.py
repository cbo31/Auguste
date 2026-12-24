"""Backend that runs on the user's Claude subscription, through the Claude Code CLI.

A subscription login cannot be used to call the model API from our own code; it works
through Anthropic's own client. So Claude Code runs the model loop headless
(`claude -p`), and calls Auguste's tools through the local MCP endpoint served from
Houdini. Same interface and events as `agent.Agent`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from auguste.agent import SYSTEM_PROMPT, log_tokens, request_block, run_tool
from auguste.config import Settings
from auguste.llm import tokens_used
from auguste.mcp_endpoint import ToolEndpoint
from auguste.tools import TOOLS

# Apps started from the Dock or Finder (Houdini) do not get the shell PATH.
CLAUDE_LOCATIONS = ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_claude() -> str | None:
    """Path of the Claude Code CLI: $AUGUSTE_CLAUDE, the PATH, or a usual install location."""
    candidates = [os.environ.get("AUGUSTE_CLAUDE"), shutil.which("claude")]
    candidates += [str(Path(location).expanduser()) for location in CLAUDE_LOCATIONS]
    return next((path for path in candidates if path and os.access(path, os.X_OK)), None)


def account() -> dict:
    """What `claude auth status` reports: loggedIn, email, subscriptionType. Empty when Claude Code is missing."""
    claude = find_claude()
    if claude is None:
        return {}
    try:
        out = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=20,
                             creationflags=NO_WINDOW)  # fmt: skip
        return json.loads(out.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def signed_in() -> bool:
    """True when Claude Code is installed and logged in."""
    return bool(account().get("loggedIn"))


def auth_command(action: str) -> list[str]:
    """`login` (opens the browser on the Claude subscription page) or `logout`. Both act on
    Claude Code for the whole computer, not only on Auguste."""
    return [find_claude() or "claude", "auth", action, *(["--claudeai"] if action == "login" else [])]


class ClaudeCodeAgent:
    """One chat session on the subscription. Claude Code keeps the history (`--resume`)."""

    def __init__(self, settings: Settings, execute: Callable, confirm: Callable, on_event: Callable):
        self.settings = settings
        self.execute = execute
        self.confirm = confirm
        self.on_event = on_event
        self.session_tokens = 0
        self.stopped = False
        self.session_id: str | None = None
        self._process: subprocess.Popen | None = None
        self._endpoint: ToolEndpoint | None = None
        self._calls = 0
        # A neutral folder keeps project CLAUDE.md files out; --resume needs the same one.
        self._workdir = Path(tempfile.gettempdir()) / "auguste-claude"

    def stop(self) -> None:
        self.stopped = True
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()

    def run(self, text: str) -> None:
        """Handle one user request. Blocking: call it from a worker thread."""
        self.stopped = False
        claude = find_claude()
        if claude is None:
            return self._emit("done", error=True, reason="Claude Code is not installed. Install it, run "
                              "`claude auth login`, or switch to an API key in Settings.")  # fmt: skip
        tools = [t for t in TOOLS if self.settings.vision or t["name"] != "capture"]
        if self._endpoint is None:
            self._endpoint = ToolEndpoint(tools, self._call_tool)
        self._workdir.mkdir(parents=True, exist_ok=True)
        environment = {**os.environ, "MCP_TOOL_TIMEOUT": str(24 * 3600 * 1000)}  # approvals and sims can wait
        environment.pop("ANTHROPIC_API_KEY", None)  # bill the subscription, never a stray key
        prompt = request_block(self.execute, text, self.settings)
        self._process = subprocess.Popen(
            self._command(claude, prompt), cwd=self._workdir, env=environment, text=True, encoding="utf-8",
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW,
        )  # fmt: skip
        state = {"request": 0, "turn": 0, "done": False}
        for line in self._process.stdout:
            try:
                self._handle(json.loads(line), state)
            except ValueError:
                continue
        errors = self._process.stderr.read().strip()
        self._process.wait()
        if self.stopped:
            self._emit("done", reason="Stopped.")
        elif not state["done"]:
            self._emit("done", error=True, reason=errors[-400:] or f"claude exited with code {self._process.returncode}")

    def _command(self, claude: str, prompt: str) -> list[str]:
        servers = {"auguste": {"type": "http", "url": self._endpoint.url}}
        command = [
            claude, "-p", prompt,
            "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--mcp-config", json.dumps({"mcpServers": servers}), "--strict-mcp-config",
            "--tools", "",  # no Bash, Edit...: only Auguste's tools
            "--allowedTools", "mcp__auguste",  # Auguste asks for approval itself, per action
            "--setting-sources", "",  # ignore the user's own Claude Code rules and hooks
            "--system-prompt", SYSTEM_PROMPT,
            "--max-turns", str(self.settings.max_turns),
        ]  # fmt: skip
        if self.settings.model:
            command += ["--model", self.settings.model]
        if self.session_id:
            command += ["--resume", self.session_id]
        return command

    def _call_tool(self, name: str, arguments: dict):
        """Called by the MCP endpoint, on its own thread, for each tool Claude Code uses."""
        self._calls += 1
        return run_tool(self, name, arguments, f"call{self._calls}")

    def _handle(self, message: dict, state: dict) -> None:
        """Translate one line of Claude Code's stream into panel events."""
        kind = message.get("type")
        self.session_id = message.get("session_id") or self.session_id
        if kind == "stream_event":
            self._stream_event(message.get("event") or {}, state)
        elif kind == "result":
            if state["done"]:
                return
            state["done"] = True
            failed = bool(message.get("is_error")) or message.get("subtype") != "success"
            reason = ""
            if message.get("subtype") == "error_max_turns":
                reason = f"Turn limit reached ({self.settings.max_turns}). Raise it in Settings."
            elif failed:  # e.g. not logged in, or the plan's usage limit is reached
                reason = f"Claude Code: {message.get('result') or message.get('subtype')}"
            self._emit("done", reason=reason, error=failed and not reason.startswith("Turn"))

    def _stream_event(self, event: dict, state: dict) -> None:
        """Text as it streams, and the token usage of each model call."""
        kind = event.get("type")
        if kind == "content_block_delta" and event["delta"].get("type") == "text_delta":
            self._emit("text", text=event["delta"]["text"])
        elif kind == "message_start":
            state["usage"] = dict(event["message"].get("usage") or {})
        elif kind == "message_delta":
            usage = {**state.get("usage", {}), **(event.get("usage") or {})}
            tokens_in, tokens_out = tokens_used(usage)
            state["turn"] += 1
            state["request"] += tokens_in + tokens_out
            self.session_tokens += tokens_in + tokens_out
            log_tokens(self.settings.model or "claude-code", state["turn"], usage)
            self._emit("usage", turn=state["turn"], input=tokens_in, output=tokens_out,
                       request=state["request"], session=self.session_tokens)  # fmt: skip
            if state["request"] > self.settings.max_request_tokens:
                self._over_limit(state)

    def _over_limit(self, state: dict) -> None:
        self.stop()
        self.stopped = False  # report the limit, not a user stop
        state["done"] = True
        self._emit("done", reason=f"Token limit for one request reached ({state['request']:,}). "
                                  "Raise it in Settings or split the task.")  # fmt: skip

    def _emit(self, kind: str, **data) -> None:
        self.on_event({"type": kind, **data})
