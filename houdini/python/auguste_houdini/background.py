"""Run a command line without blocking Houdini: reindexing, building the docs, signing in."""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import hou
from auguste import paths

from auguste_houdini.widgets import QtCore

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class BackgroundCommand(QtCore.QObject):
    """Starts `command`; calls `on_done(return code, output)` on the UI thread when it ends.

    `on_progress(output so far)` is called while it runs. Output goes through a file, not
    a pipe, so a talkative command can never block.
    """

    def __init__(self, parent, command: list[str], on_done: Callable, on_progress: Callable | None = None):
        super().__init__(parent)
        self.on_done, self.on_progress = on_done, on_progress
        self._log = tempfile.NamedTemporaryFile("w+", encoding="utf-8", errors="replace", suffix=".log")  # noqa: SIM115
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT,
                                        env=auguste_environment(), creationflags=NO_WINDOW)  # fmt: skip
        self._timer = QtCore.QTimer(self, interval=400, timeout=self._check)
        self._timer.start()

    def output(self) -> str:
        self._log.seek(0)
        return self._log.read()

    def _check(self) -> None:
        if self.process.poll() is None:
            if self.on_progress:
                self.on_progress(self.output())
            return
        self._timer.stop()
        self.on_done(self.process.returncode, self.output())
        self._log.close()


def auguste_environment() -> dict:
    """The environment of a child process: Auguste's own code on its Python path."""
    source = str(paths.install_root() / "src")
    return {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [source, os.environ.get("PYTHONPATH")]))}


def hython() -> str:
    return str(Path(hou.getenv("HFS")) / "bin" / ("hython.exe" if os.name == "nt" else "hython"))


def build_docs_command() -> list[str]:
    """Convert this Houdini's help to the docs corpus Auguste reads (about 15 seconds)."""
    return [hython(), "-m", "auguste.docs", "build", "--hfs", hou.getenv("HFS"), "--enrich"]


def docs_missing() -> bool:
    """True when no corpus was built for the Houdini version that is running."""
    return not (paths.docs_root() / hou.applicationVersionString() / "index.json").is_file()
