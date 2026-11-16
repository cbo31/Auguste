"""User settings: provider, model, key, limits. Edited from the Houdini UI, stored per user."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields

from auguste import paths


@dataclass
class Settings:
    provider: str = "claude-code"  # claude-code: Claude subscription | anthropic: API key
    model: str = "claude-opus-5-5"
    base_url: str = "https://api.anthropic.com"
    api_key: str = ""  # anthropic provider only; empty: read ANTHROPIC_API_KEY from the environment
    effort: str = "medium"  # low | medium | high: how hard the model thinks
    max_turns: int = 25  # model calls per request
    max_request_tokens: int = 300_000  # input + output per request, then a clean stop
    max_context_tokens: int = 150_000  # size of one prompt; beyond it, start a new session
    vision: bool = True  # the model can read screenshots

    def key(self) -> str:
        return self.api_key or os.environ.get("ANTHROPIC_API_KEY", "")


def load() -> Settings:
    """Settings from the user file; unknown or missing fields fall back to defaults."""
    path = paths.settings_file()
    stored = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    known = {field.name for field in fields(Settings)}
    return Settings(**{name: value for name, value in stored.items() if name in known})


def save(settings: Settings) -> None:
    """Write the settings file, readable by the user only (it may hold the API key)."""
    path = paths.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2), "utf-8")
    path.chmod(0o600)
