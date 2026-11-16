"""Per-user folders. Works inside Houdini's Python, where platformdirs may be missing."""

from __future__ import annotations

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


def examples_dir() -> Path:
    """Where the user drops example hip files; their summaries go in `.index` inside it.

    $AUGUSTE_EXAMPLES points to another folder (demos, a shared studio folder).
    """
    return Path(os.environ.get("AUGUSTE_EXAMPLES") or data_dir() / "examples")


def settings_file() -> Path:
    return data_dir() / "settings.json"


def token_log() -> Path:
    return data_dir() / "logs" / "tokens.jsonl"
