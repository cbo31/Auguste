"""Auguste chat panel. The agent runs on a worker thread; scene actions hop to the main thread."""

from __future__ import annotations

import threading

from auguste import config
from auguste.agent import Agent
from auguste.claude_code import ClaudeCodeAgent, find_claude

from auguste_houdini.actions import run_action
from auguste_houdini.background import BackgroundCommand, build_docs_command, docs_missing
from auguste_houdini.settings_ui import SettingsDialog
from auguste_houdini.widgets import (
    SUGGESTIONS, STYLE, ApprovalCard, AssistantMessage, C, Composer, Notice, Qt, QtCore,
    QtWidgets, Thinking, ToolRow, UserMessage, dot, label,
)  # fmt: skip

_panel = None


class AgentWorker(QtCore.QThread):
    """Runs one request. Events and approval questions reach the UI through signals."""

    event = QtCore.Signal(object)
    ask = QtCore.Signal(object)

    def __init__(self, agent: Agent, text: str, parent=None):
        super().__init__(parent)
        self.agent, self.text = agent, text
        self._answered = threading.Event()
        self._approved = False

    def run(self) -> None:
        self.agent.on_event = self.event.emit
        self.agent.confirm = self.confirm
        try:
            self.agent.run(self.text)
        except Exception as error:  # noqa: BLE001 - never let a thread die silently
            self.event.emit({"type": "done", "reason": f"Unexpected error: {error}", "error": True})

    def confirm(self, name: str, arguments: dict, reason: str) -> bool:
        """Called on the worker thread: show a card and wait for the user's click."""
        self._answered.clear()
        self.ask.emit({"name": name, "arguments": arguments, "reason": reason})
        self._answered.wait()
        return self._approved

    def answer(self, approved: bool) -> None:
        self._approved = approved
        self._answered.set()


class AugustePanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Auguste")
        self.setWindowTitle("Auguste")
        self.setStyleSheet(STYLE)
        self.resize(520, 720)
        self.settings = config.load()
        self._docs_build = None
        self.worker: AgentWorker | None = None
        self.rows: dict[str, ToolRow] = {}
        self.answer: AssistantMessage | None = None

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        feed = QtWidgets.QWidget()
        feed.setObjectName("Feed")
        self.feed = QtWidgets.QVBoxLayout(feed)
        self.feed.setContentsMargins(18, 16, 18, 16)
        self.feed.setSpacing(12)
        self.feed.addStretch()
        self.scroll.setWidget(feed)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(lambda _low, high: bar.setValue(high))
        root.addWidget(self.scroll, 1)

        self.thinking = Thinking()
        self.thinking.hide()
        self.welcome = self._build_welcome()
        self._add(self.welcome)
        bottom = QtWidgets.QVBoxLayout()
        bottom.setContentsMargins(14, 6, 14, 12)
        self.composer = Composer()
        self.composer.submitted.connect(self.send)
        self.composer.stop_requested.connect(self.stop)
        bottom.addWidget(self.composer)
        root.addLayout(bottom)
        self.new_session()

    def _build_header(self) -> QtWidgets.QFrame:
        header = QtWidgets.QFrame()
        header.setObjectName("Header")
        layout = QtWidgets.QHBoxLayout(header)
        layout.setContentsMargins(16, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(label("Auguste", "Title", selectable=False))
        self.status_dot = dot(C["muted"])
        layout.addWidget(self.status_dot)
        self.status = label("", "Muted", selectable=False)
        layout.addWidget(self.status, 1)
        self.tokens = label("0 tokens", "Muted", selectable=False)
        self.tokens.setToolTip("Input + output tokens used in this session")
        layout.addWidget(self.tokens)
        for text, tip, action in (("＋", "New session", self.new_session), ("⚙", "Settings", self.open_settings)):
            button = QtWidgets.QToolButton()
            button.setObjectName("Icon")
            button.setText(text)
            button.setToolTip(tip)
            button.clicked.connect(action)
            layout.addWidget(button)
        return header

    def _build_welcome(self) -> QtWidgets.QWidget:
        box = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(box)
        layout.setContentsMargins(0, 40, 0, 0)
        layout.setSpacing(10)
        hello = label("What should we build?", selectable=False)
        hello.setStyleSheet("font-size: 20px; font-weight: 600;")
        hello.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = label("Auguste reads and edits the live scene. Risky actions wait for your approval.", "Muted", selectable=False)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hello)
        layout.addWidget(sub)
        for text in SUGGESTIONS:
            chip = QtWidgets.QPushButton(text)
            chip.setObjectName("Chip")
            chip.clicked.connect(lambda _=False, t=text: self.send(t))
            layout.addWidget(chip, 0, Qt.AlignmentFlag.AlignHCenter)
        return box

    def new_session(self) -> None:
        """Forget the conversation and start with an empty context."""
        self.stop()
        for index in reversed(range(self.feed.count() - 1)):
            widget = self.feed.itemAt(index).widget()
            if widget is not None and widget not in (self.thinking, self.welcome):
                widget.deleteLater()
        self.rows.clear()
        self.welcome.show()
        backend = ClaudeCodeAgent if self.settings.provider == "claude-code" else Agent
        self.agent = backend(self.settings, run_action, lambda *_: False, lambda event: None)
        self.tokens.setText("0 tokens")
        self._show_status()

    def _show_status(self) -> None:
        if self.settings.provider == "claude-code":
            ready, missing = find_claude() is not None, "Claude Code not found: see Settings"
        else:
            ready, missing = bool(self.settings.key()), "No API key: open Settings"
            if self.settings.provider == "openai":  # local servers need no key, but a model must be chosen
                ready, missing = bool(self.settings.model), "No model chosen: open Settings"
        if ready and self._docs_build is not False and docs_missing():  # first start with this Houdini version: about 15 seconds, once
            if self._docs_build is None:
                self._docs_build = BackgroundCommand(self, build_docs_command(), self._docs_built)
            ready, missing = False, "Preparing the Houdini docs (first start)..."
        self.status.setText(self.settings.model if ready else missing)
        self.status_dot.setStyleSheet(f"background: {C['safe'] if ready else C['accent']}; border-radius: 4px;")

    def _docs_built(self, code: int, output: str) -> None:
        self._docs_build = False  # one attempt per session, whatever the result
        if code != 0 or docs_missing():  # Auguste still works, without node cards
            self._add(Notice(f"The Houdini docs could not be built: {' '.join(output.split())[-300:]}", C["accent"]))
        self._show_status()

    def open_settings(self) -> None:
        if SettingsDialog(self.settings, self).exec():
            self.new_session()  # the backend may have changed

    def send(self, text: str) -> None:
        if self.composer.busy:
            return
        self.welcome.hide()
        self._add(UserMessage(text))
        self.answer = None
        self._set_busy(True)
        self.worker = AgentWorker(self.agent, text, self)
        self.worker.event.connect(self._on_event)
        self.worker.ask.connect(self._on_ask)
        self.worker.start()

    def stop(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.agent.stop()
            self.worker.answer(False)  # release a pending approval question

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """Stop a running request before the window goes away."""
        self.stop()
        if self.worker is not None:
            self.worker.wait(10_000)
        super().closeEvent(event)

    def _on_event(self, event: dict) -> None:
        kind = event["type"]
        if kind == "text":
            if self.answer is None:
                self.answer = self._add(AssistantMessage())
            self.answer.append(event["text"])
        elif kind == "tool_start":
            self.answer = None
            self.rows[event["id"]] = self._add(ToolRow(event))
        elif kind == "tool_end":
            self.rows[event["id"]].finish(event["summary"], event["ok"])
        elif kind == "usage":
            self.tokens.setText(f"{event['session']:,} tokens")
            self.tokens.setToolTip(f"Session total. This request: {event['request']:,} "
                                   f"(last turn: {event['input']:,} in, {event['output']:,} out)")  # fmt: skip
        elif kind == "done":
            if event.get("reason"):
                self._add(Notice(event["reason"], C["error"] if event.get("error") else C["muted"]))
            self._set_busy(False)

    def _on_ask(self, question: dict) -> None:
        card = self._add(ApprovalCard(question))
        card.answered.connect(self.worker.answer)
        self.thinking.stop()
        QtWidgets.QApplication.alert(self)
        card.answered.connect(lambda _approved: self.thinking.start() if self.composer.busy else None)

    def _add(self, widget):
        """Insert above the "working" indicator, which stays last."""
        index = self.feed.count() - 1 - (self.feed.indexOf(self.thinking) >= 0)
        self.feed.insertWidget(index, widget)
        return widget

    def _set_busy(self, busy: bool) -> None:
        self.composer.set_busy(busy)
        if busy and self.feed.indexOf(self.thinking) < 0:
            self.feed.insertWidget(self.feed.count() - 1, self.thinking)
        self.thinking.start() if busy else self.thinking.stop()


def show() -> AugustePanel:
    """Entry point of the shelf tool: open the panel as a floating window."""
    global _panel  # noqa: PLW0603 - keeps the window alive
    if _panel is not None and _panel.isVisible():
        _panel.raise_()
        _panel.activateWindow()
        return _panel
    import hou  # noqa: PLC0415

    _panel = AugustePanel(hou.qt.mainWindow() if hou.isUIAvailable() else None)
    _panel.setWindowFlag(Qt.WindowType.Window, True)
    _panel.show()
    return _panel


def create_panel() -> AugustePanel:
    """Entry point of the Python Panel interface (auguste.pypanel)."""
    return AugustePanel()
