"""Dispatch table of the tools that act on the Houdini scene."""

from __future__ import annotations

from auguste_houdini import build, extras, reads
from auguste_houdini.bridge import on_main_thread

ACTIONS = {
    "scene_summary": reads.scene_summary,
    "inspect_nodes": reads.inspect_nodes,
    "verify": reads.verify,
    "build_network": build.build_network,
    "edit_network": build.edit_network,
    "capture": extras.capture,
    "annotate": extras.annotate,
    "run_job": extras.run_job,
    "run_python": extras.run_python,
    "undo": extras.undo,
}


def run_action(name: str, arguments: dict) -> dict:
    """Run one scene tool on the main thread. Bad arguments come back as an error result."""
    try:
        return on_main_thread(ACTIONS[name], **arguments)
    except TypeError as error:  # wrong or missing argument names from the model
        return {"ok": False, "error": f"bad arguments for {name}: {error}"}
    except Exception as error:  # noqa: BLE001 - the model must see the failure, not a crash
        return {"ok": False, "error": f"{type(error).__name__}: {error}"[:500]}
