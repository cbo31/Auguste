"""Run Houdini actions on the main thread. `hou` is not safe to call from a worker thread."""

from __future__ import annotations

import threading

import hou


def on_main_thread(function, *args, **kwargs):
    """Call `function` on Houdini's main thread and return its result."""
    if threading.current_thread() is threading.main_thread() or not hou.isUIAvailable():
        return function(*args, **kwargs)
    import hdefereval  # noqa: PLC0415 - exists only in a graphical Houdini

    return hdefereval.executeInMainThreadWithResult(function, *args, **kwargs)
