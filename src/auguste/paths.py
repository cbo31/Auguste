"""Per-user folders. Works inside Houdini's Python, where platformdirs may be missing."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP = "auguste"


def data_dir() -> Path:
    """Docs corpus, RAG index, logs. Same location platformdirs.user_data_dir gives."""
    try:
        import platformdirs  # noqa: PLC0415

        return Path(platformdirs.user_data_dir(APP, appauthor=False))
    except ImportError:
        pass
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP


def docs_root() -> Path:
    """Folder holding one docs corpus per Houdini version (built by `auguste.docs`)."""
    return data_dir() / "docs"


def install_root() -> Path:
    """Auguste's own folder: the repo, or the `Auguste` folder dropped in Houdini's packages."""
    return Path(__file__).resolve().parents[2]


def examples_dir() -> Path:
    """Where the user's example hip files are; their summaries go in `.index` inside it.

    $AUGUSTE_EXAMPLES, else the folder chosen in Settings, else `examples` in Auguste's folder.
    """
    chosen = os.environ.get("AUGUSTE_EXAMPLES") or _stored("examples_dir")
    return Path(chosen).expanduser() if chosen else install_root() / "examples"


def _stored(name: str):
    """One value of the settings file, read without importing `config` (which imports this module)."""
    try:
        return json.loads(settings_file().read_text("utf-8")).get(name)
    except (OSError, ValueError):
        return None


def settings_file() -> Path:
    return data_dir() / "settings.json"


def token_log() -> Path:
    return data_dir() / "logs" / "tokens.jsonl"
