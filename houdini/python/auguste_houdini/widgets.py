"""Look and chat widgets of the Auguste panel (PySide6, PySide2 fallback)."""

from __future__ import annotations

import json

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # Houdini 20.x
    from PySide2 import QtCore, QtGui, QtWidgets

Qt = QtCore.Qt
C = {
    "bg": "#1b1b1d", "surface": "#242427", "surface2": "#2c2c30", "border": "#36363b",
    "text": "#e6e6e6", "muted": "#8d8d94", "accent": "#e8875b", "accent_hover": "#f09a72",
    "safe": "#5cb87a", "mutating": "#5a9cf0", "dangerous": "#e8875b", "error": "#ef6461",
}
SUGGESTIONS = ["Summarize my scene", "Create a geo called terrain with a noisy heightfield", "Find nodes with errors"]

STYLE = f"""
QWidget#Auguste {{ background: {C['bg']}; }}
QWidget {{ color: {C['text']}; font-size: 13px; }}
QLabel {{ background: transparent; }}
QScrollArea, QWidget#Feed {{ background: {C['bg']}; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {C['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QFrame#Header {{ background: {C['bg']}; border-bottom: 1px solid {C['border']}; }}
QLabel#Title {{ font-size: 14px; font-weight: 600; }}
QLabel#Muted {{ color: {C['muted']}; font-size: 12px; }}
QToolButton#Icon {{ background: transparent; border: none; border-radius: 6px; padding: 4px 8px; color: {C['muted']}; font-size: 15px; }}
QToolButton#Icon:hover {{ background: {C['surface2']}; color: {C['text']}; }}
QToolButton#Icon::menu-indicator {{ image: none; }}
QMenu {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {C['surface2']}; }}
QFrame#UserMsg {{ background: {C['surface2']}; border: 1px solid {C['border']}; border-radius: 10px; }}
QFrame#Card {{ background: {C['surface']}; border: 1px solid {C['accent']}; border-radius: 10px; }}
QFrame#ToolDetail {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px; }}
QLabel#Code {{ color: #c8c8cc; }}
QPushButton#Chip {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 14px; padding: 6px 14px; color: {C['text']}; }}
QPushButton#Chip:hover {{ border-color: {C['accent']}; }}
QPushButton#Primary {{ background: {C['accent']}; border: none; border-radius: 7px; padding: 6px 16px; color: #1b1b1d; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {C['accent_hover']}; }}
QPushButton#Secondary {{ background: transparent; border: 1px solid {C['border']}; border-radius: 7px; padding: 6px 16px; }}
QPushButton#Secondary:hover {{ background: {C['surface2']}; }}
QFrame#Composer {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 12px; }}
QFrame#Composer[focused="true"] {{ border-color: {C['accent']}; }}
QPlainTextEdit#Input {{ background: transparent; border: none; padding: 2px; selection-background-color: {C['accent']}; }}
QToolButton#Send {{ background: {C['accent']}; border: none; border-radius: 15px; color: #1b1b1d; font-size: 15px; font-weight: 700; }}
QToolButton#Send:hover {{ background: {C['accent_hover']}; }}
QToolButton#Send:disabled {{ background: {C['surface2']}; color: {C['muted']}; }}
QLineEdit, QComboBox, QSpinBox {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 6px; padding: 5px 8px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {C['accent']}; }}
QToolButton#Send[stop="true"] {{ background: {C['surface2']}; color: {C['text']}; border: 1px solid {C['border']}; }}
"""


def mono():
    font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
    font.setPointSize(max(font.pointSize() - 2, 9))
    return font


def label(text="", name=None, markdown=False, selectable=True):
    label = QtWidgets.QLabel()
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.MarkdownText if markdown else Qt.TextFormat.PlainText)
    label.setText(text)
    if name:
        label.setObjectName(name)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        label.setOpenExternalLinks(True)
    return label


def dot(color, size=8):
    dot = QtWidgets.QLabel()
    dot.setFixedSize(size, size)
    dot.setStyleSheet(f"background: {color}; border-radius: {size // 2}px;")
    return dot


def pretty(arguments):
    """key: value lines; multi-line strings (code) are shown as written."""
    lines = []
    for key, value in arguments.items():
        if isinstance(value, str) and "\n" in value:
            lines.append(f"{key}:")
            lines.extend("    " + line for line in value.splitlines())
        else:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    return "\n".join(lines) or "(no arguments)"


# -- feed items ----------------------------------------------------------


class UserMessage(QtWidgets.QFrame):
    def __init__(self, text):
        super().__init__()
        self.setObjectName("UserMsg")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.addWidget(label(text))


class AssistantMessage(QtWidgets.QWidget):
    """One answer of the model; `append` adds text as it streams in."""

    def __init__(self, text=""):
        super().__init__()
        self.text = text
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(10)
        bullet = dot(C["text"], 7)
        column = QtWidgets.QVBoxLayout()
        column.setContentsMargins(0, 6, 0, 0)
        column.addWidget(bullet)
        column.addStretch()
        layout.addLayout(column)
        self.body = label(text, markdown=True)
        layout.addWidget(self.body, 1)

    def append(self, chunk):
        self.text += chunk
        self.body.setText(self.text)


class Notice(QtWidgets.QWidget):
    def __init__(self, text, color):
        super().__init__()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        notice = label(text)
        notice.setStyleSheet(f"color: {color}; font-size: 12px;")
        layout.addWidget(notice, 1)


class ToolRow(QtWidgets.QWidget):
    """One tool call: a compact line, click to expand arguments and result."""

    def __init__(self, event):
        super().__init__()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(4)

        self.head = QtWidgets.QPushButton()
        self.head.setFlat(True)
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.setStyleSheet("QPushButton { background: transparent; border: none; text-align: left; padding: 0; }")
        row = QtWidgets.QHBoxLayout(self.head)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.dot = dot(C["mutating"])
        row.addWidget(self.dot)
        name = label(event["name"], selectable=False)
        name.setFont(mono())
        row.addWidget(name)
        self.summary = label(self._summary(event.get("arguments") or {}), "Muted", selectable=False)
        row.addWidget(self.summary, 1)
        self.state = label("running…", "Muted", selectable=False)
        row.addWidget(self.state)
        self.head.setMinimumHeight(22)
        self.head.clicked.connect(self.toggle)
        layout.addWidget(self.head)

        self.detail = QtWidgets.QFrame()
        self.detail.setObjectName("ToolDetail")
        detail = QtWidgets.QVBoxLayout(self.detail)
        detail.setContentsMargins(10, 8, 10, 8)
        self.args = label(pretty(event.get("arguments") or {}), "Code")
        self.args.setFont(mono())
        self.result = label("", "Code")
        self.result.setFont(mono())
        self.result.hide()
        detail.addWidget(self.args)
        detail.addWidget(self.result)
        self.detail.hide()
        layout.addWidget(self.detail)

    @staticmethod
    def _summary(arguments):
        for key in ("parent", "paths", "types", "query", "target", "kind", "reason"):
            if key in arguments:
                value = arguments[key]
                return value if isinstance(value, str) else ", ".join(str(item) for item in value)
        return ""

    def toggle(self):
        self.detail.setVisible(not self.detail.isVisible())

    def set_state(self, text, color):
        self.state.setText(text)
        self.state.setStyleSheet(f"color: {color}; font-size: 12px;")

    def finish(self, summary, ok):
        self.set_state("done" if ok else "failed", C["muted"] if ok else C["error"])
        self.dot.setStyleSheet(f"background: {C['safe'] if ok else C['error']}; border-radius: 4px;")
        self.result.setText("→ " + summary)
        self.result.show()


class ApprovalCard(QtWidgets.QFrame):
    """Asks the user before a risky action runs. Emits `answered(approved)` once."""

    answered = QtCore.Signal(bool)

    def __init__(self, event):
        super().__init__()
        self.setObjectName("Card")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        title = label(f"Allow Auguste to run **{event['name']}**?", markdown=True, selectable=False)
        badge = label("needs approval", selectable=False)
        badge.setStyleSheet(f"color: {C['accent']}; font-size: 11px; border: 1px solid {C['accent']}; border-radius: 8px; padding: 1px 7px;")
        top = QtWidgets.QHBoxLayout()
        top.addWidget(title, 1)
        top.addWidget(badge)
        layout.addLayout(top)
        layout.addWidget(label("This action " + event.get("reason", "") + ".", "Muted"))

        code = label(pretty(event.get("arguments") or {}), "Code")
        code.setFont(mono())
        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(code)
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(180)
        scroll.setStyleSheet(f"QScrollArea {{ background: {C['bg']}; border-radius: 6px; }} QLabel {{ background: {C['bg']}; padding: 8px; }}")
        layout.addWidget(scroll)

        self.buttons = QtWidgets.QHBoxLayout()
        self.buttons.addStretch()
        deny = QtWidgets.QPushButton("Deny")
        deny.setObjectName("Secondary")
        allow = QtWidgets.QPushButton("Allow")
        allow.setObjectName("Primary")
        for button, approved in ((deny, False), (allow, True)):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, a=approved: self._answer(a))
            self.buttons.addWidget(button)
        self.button_widgets = (deny, allow)
        layout.addLayout(self.buttons)

    def _answer(self, approved):
        for button in self.button_widgets:
            button.hide()
        self.close_as("Allowed" if approved else "Denied", C["safe"] if approved else C["muted"])
        self.answered.emit(approved)

    def close_as(self, text, color):
        for button in self.button_widgets:
            button.hide()
        note = label(text, selectable=False)
        note.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.buttons.insertWidget(0, note)
        self.setStyleSheet(f"QFrame#Card {{ border-color: {C['border']}; }}")


class Thinking(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        self.label = label("", "Muted", selectable=False)
        layout.addWidget(self.label)
        layout.addStretch()
        self._frames = ["·  ", "·· ", "···", " ··", "  ·", "   "]
        self._i = 0
        self._timer = QtCore.QTimer(self, interval=180, timeout=self._tick)

    def start(self):
        self._timer.start()
        self._tick()
        self.show()

    def stop(self):
        self._timer.stop()
        self.hide()

    def _tick(self):
        self._i = (self._i + 1) % len(self._frames)
        self.label.setText(f"Auguste is working {self._frames[self._i]}")


class Composer(QtWidgets.QFrame):
    submitted = QtCore.Signal(str)
    stop_requested = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Composer")
        self.busy = False
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(8)
        self.input = QtWidgets.QPlainTextEdit()
        self.input.setObjectName("Input")
        self.input.setPlaceholderText("Ask Auguste to build, edit or debug your scene…")
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input.installEventFilter(self)
        self.input.textChanged.connect(self._fit)
        layout.addWidget(self.input, 1)
        self.send = QtWidgets.QToolButton()
        self.send.setObjectName("Send")
        self.send.setFixedSize(30, 30)
        self.send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send.clicked.connect(self._clicked)
        layout.addWidget(self.send, 0, Qt.AlignmentFlag.AlignBottom)
        self.set_busy(False)
        self._fit()

    def _fit(self):
        lines = max(1, min(8, int(self.input.document().size().height())))
        height = self.input.fontMetrics().lineSpacing() * lines + 10
        self.input.setFixedHeight(height)
        if not self.busy:
            self.send.setEnabled(bool(self.input.toPlainText().strip()))

    def eventFilter(self, obj, event):
        if obj is self.input:
            if event.type() == QtCore.QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    self._clicked()
                    return True
            elif event.type() in (QtCore.QEvent.Type.FocusIn, QtCore.QEvent.Type.FocusOut):
                self.setProperty("focused", event.type() == QtCore.QEvent.Type.FocusIn)
                self.style().unpolish(self)
                self.style().polish(self)
        return super().eventFilter(obj, event)

    def _clicked(self):
        if self.busy:
            self.stop_requested.emit()
            return
        text = self.input.toPlainText().strip()
        if text:
            self.input.clear()
            self.submitted.emit(text)

    def set_busy(self, busy):
        self.busy = busy
        self.send.setText("■" if busy else "↑")
        self.send.setToolTip("Stop" if busy else "Send (Enter)")
        self.send.setProperty("stop", busy)
        self.send.style().unpolish(self.send)
        self.send.style().polish(self.send)
        self.send.setEnabled(busy or bool(self.input.toPlainText().strip()))
