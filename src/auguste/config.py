"""User settings: provider profiles, model, key, limits. Edited from the Houdini UI, stored per user."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

from auguste import paths

# What a profile holds; the other settings are shared by all profiles.
PROFILE_FIELDS = ("provider", "model", "base_url", "api_key", "tool_calling", "max_context_tokens")
# Starting values of the profiles offered in Settings. provider: claude-code | anthropic | openai
# (openai = any OpenAI-compatible server). An empty model is picked from the server's list.
PRESETS = {
    "Claude subscription": {"provider": "claude-code", "model": "claude-opus-5-5", "base_url": ""},
    "Anthropic API": {"provider": "anthropic", "model": "claude-opus-5-5", "base_url": "https://api.anthropic.com"},
    "OpenAI": {"provider": "openai", "model": "", "base_url": "https://api.openai.com/v1"},
    "Gemini": {"provider": "openai", "model": "", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai"},
    "Ollama (local)": {"provider": "openai", "model": "", "base_url": "http://localhost:11434/v1", "max_context_tokens": 32_000},
    "LM Studio (local)": {"provider": "openai", "model": "", "base_url": "http://localhost:1234/v1", "max_context_tokens": 32_000},
    "Custom (OpenAI-compatible)": {"provider": "openai", "model": "", "base_url": "http://localhost:8000/v1"},
}  # fmt: skip
KEY_VARIABLES = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
IN_KEYRING = "keyring"  # stored in place of a key that lives in the system keyring


@dataclass
class Settings:
    profile: str = "Claude subscription"
    provider: str = "claude-code"
    model: str = "claude-opus-5-5"
    base_url: str = "https://api.anthropic.com"
    api_key: str = ""  # empty: read the provider's environment variable
    tool_calling: bool = True  # off: the model answers with a JSON spec instead of calling tools
    effort: str = "medium"  # low | medium | high: how hard the model thinks (Anthropic API)
    max_turns: int = 25  # model calls per request
    max_request_tokens: int = 300_000  # input + output per request, then a clean stop
    max_context_tokens: int = 150_000  # size of one prompt; beyond it, start a new session
    examples_dir: str = ""  # example hip files; empty: the `examples` folder inside Auguste's own folder
    rag_tokens: int = 4000  # examples and node cards put in front of a request; 0 turns it off
    vision: bool = True  # the model can read screenshots
    profiles: dict = field(default_factory=dict)  # name -> saved PROFILE_FIELDS of the other profiles

    def key(self) -> str:
        if self.api_key == IN_KEYRING:
            return _keyring().get_password(paths.APP, self.profile) or ""
        return self.api_key or os.environ.get(KEY_VARIABLES.get(self.provider, ""), "")

    def use_profile(self, name: str) -> None:
        """Switch to a profile: its saved values, or the preset's on first use."""
        self.profiles[self.profile] = {name: getattr(self, name) for name in PROFILE_FIELDS}
        defaults = {"api_key": "", "tool_calling": True, "max_context_tokens": 150_000, **PRESETS.get(name, {})}
        for key, value in {**defaults, **self.profiles.get(name, {})}.items():
            setattr(self, key, value)
        self.profile = name


def load() -> Settings:
    """Settings from the user file; unknown or missing fields fall back to defaults."""
    path = paths.settings_file()
    stored = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    if "profile" not in stored and stored.get("provider") == "anthropic":  # file written before profiles existed
        stored["profile"] = "Anthropic API"
    known = {field.name for field in fields(Settings)}
    return Settings(**{name: value for name, value in stored.items() if name in known})


def save(settings: Settings) -> None:
    """Write the settings file, readable by the user only. Keys go to the system keyring when there is one."""
    settings.profiles[settings.profile] = {name: getattr(settings, name) for name in PROFILE_FIELDS}
    if keyring_available():
        for name, profile in settings.profiles.items():
            if profile.get("api_key") not in ("", IN_KEYRING):
                _keyring().set_password(paths.APP, name, profile["api_key"])
                profile["api_key"] = IN_KEYRING
        settings.api_key = settings.profiles[settings.profile]["api_key"]
    path = paths.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2), "utf-8")
    path.chmod(0o600)


def keyring_available() -> bool:
    try:
        return _keyring() is not None
    except ImportError:
        return False


def _keyring():
    import keyring  # noqa: PLC0415  (optional: rarely present in Houdini's Python)

    return keyring
