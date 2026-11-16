"""Settings dialog: provider profile, model, key, limits and example scenes. Nothing here is edited in code."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from auguste import claude_code, config, llm, paths

from auguste_houdini import ingest
from auguste_houdini.background import BackgroundCommand, hython
from auguste_houdini.widgets import STYLE, Qt, QtCore, QtGui, QtWidgets, label

CLAUDE_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1"]
NOTES = {
    "claude-code": "Uses your Claude plan through Claude Code: install it and run `claude auth login` once.",
    "anthropic": "Anthropic API, billed per token on your API account.",
    "openai": "Any OpenAI-compatible server. Local servers need no key. Test connection lists the models.",
}


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, settings: config.Settings, parent=None):
        super().__init__(parent)
        self.setObjectName("Auguste")
        self.setWindowTitle("Auguste settings")
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(460)
        self._saved, self._signed_in = settings, False
        self.settings = settings = copy.deepcopy(settings)  # Cancel leaves the caller's settings untouched
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(10)

        self.profile = QtWidgets.QComboBox()
        self.profile.addItems(list(config.PRESETS))
        self.profile.setCurrentText(settings.profile)
        self.profile.currentTextChanged.connect(self._switch_profile)
        self.model = QtWidgets.QComboBox()
        self.model.setEditable(True)
        self.key = QtWidgets.QLineEdit()
        self.key.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.base_url = QtWidgets.QLineEdit()
        self.tool_calling = QtWidgets.QCheckBox("The model can call tools")
        self.tool_calling.setToolTip("Off for small local models: Auguste asks for one JSON spec and builds it.")
        self.max_context = self._number(settings.max_context_tokens, 2_000, 2_000_000, 1_000)
        self.effort = QtWidgets.QComboBox()
        self.effort.addItems(["low", "medium", "high"])
        self.effort.setCurrentText(settings.effort)
        self.max_turns = self._number(settings.max_turns, 1, 200, 1)
        self.max_tokens = self._number(settings.max_request_tokens, 10_000, 5_000_000, 10_000)
        self.rag_tokens = self._number(settings.rag_tokens, 0, 50_000, 500)
        self.rag_tokens.setToolTip("Examples and node cards read before each request. 0 turns it off.")
        self.vision = QtWidgets.QCheckBox("The model can read screenshots")
        self.vision.setChecked(settings.vision)
        test = QtWidgets.QPushButton("Test connection")
        test.setObjectName("Secondary")
        test.clicked.connect(self._test_connection)

        self.account = label("", "Muted")
        self.sign = QtWidgets.QPushButton("Sign in")
        self.sign.setObjectName("Secondary")
        self.sign.clicked.connect(self._sign_in_or_out)
        account_row = QtWidgets.QHBoxLayout()
        account_row.addWidget(self.account, 1)
        account_row.addWidget(self.sign)
        self.examples_dir = QtWidgets.QLineEdit(settings.examples_dir)
        self.examples_dir.setPlaceholderText(str(paths.install_root() / "examples"))

        form.addRow("Provider", self.profile)
        form.addRow("Claude account", account_row)
        form.addRow("Model", self.model)
        form.addRow("API key", self.key)
        form.addRow("Endpoint", self.base_url)
        form.addRow("", self.tool_calling)
        form.addRow("Max context tokens", self.max_context)
        form.addRow("", test)
        self.note = label("", "Muted")
        form.addRow(self.note)
        form.addRow("Effort", self.effort)
        form.addRow("Max turns per request", self.max_turns)
        form.addRow("Max tokens per request", self.max_tokens)
        form.addRow("Max tokens of examples and docs", self.rag_tokens)
        form.addRow("Example scenes folder", self.examples_dir)
        form.addRow("", self._example_buttons())
        self.examples_note = label("", "Muted")
        form.addRow("", self.examples_note)
        form.addRow("", self.vision)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        save = QtWidgets.QPushButton("Save")
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        form.addRow(buttons)
        self._show_profile()

    def _switch_profile(self, name: str) -> None:
        self._read_fields()
        self.settings.use_profile(name)
        self._show_profile()

    def _show_profile(self) -> None:
        """Fill the provider fields from the settings, and enable the ones this provider uses."""
        settings = self.settings
        self.model.clear()
        self.model.addItems(CLAUDE_MODELS if settings.provider != "openai" else [])
        self.model.setCurrentText(settings.model)
        in_keyring = settings.api_key == config.IN_KEYRING
        self.key.setText("" if in_keyring else settings.api_key)
        variable = config.KEY_VARIABLES.get(settings.provider, "")
        self.key.setPlaceholderText("stored in the system keyring" if in_keyring else f"empty: use ${variable}")
        self.base_url.setText(settings.base_url)
        self.tool_calling.setChecked(settings.tool_calling)
        self.max_context.setValue(settings.max_context_tokens)
        api = settings.provider != "claude-code"
        for widget in (self.key, self.base_url, self.max_context):
            widget.setEnabled(api)
        self.tool_calling.setEnabled(settings.provider == "openai")
        self.effort.setEnabled(settings.provider == "anthropic")
        where = "" if not api else (" The key goes to the system keyring." if config.keyring_available() else
                                    " The key is stored in your settings file, readable by you only.")  # fmt: skip
        self.note.setText(NOTES[settings.provider] + where)
        self.sign.setEnabled(not api)
        self._show_account()

    def _show_account(self) -> None:
        """Who is signed in to Claude Code, for the subscription profile."""
        if self.settings.provider != "claude-code":
            return self.account.setText("not used by this provider")
        account = claude_code.account()
        self._signed_in = bool(account.get("loggedIn"))
        if claude_code.find_claude() is None:
            self.account.setText("Claude Code is not installed")
        elif self._signed_in:
            self.account.setText(f"{account.get('email', 'signed in')} ({account.get('subscriptionType', 'plan unknown')})")
        else:
            self.account.setText("not signed in")
        self.sign.setText("Sign out" if self._signed_in else "Sign in")

    def _sign_in_or_out(self) -> None:
        """Run `claude auth login` or `logout`: this is Claude Code's own account, for the whole computer."""
        if self._signed_in:
            question = "Sign out of Claude Code on this computer? Other tools that use Claude Code are signed out too."
            buttons = QtWidgets.QMessageBox.StandardButton
            if QtWidgets.QMessageBox.question(self, "Auguste", question) != buttons.Yes:
                return
        action = "logout" if self._signed_in else "login"
        self.sign.setEnabled(False)
        self.account.setText("signing out..." if self._signed_in else "waiting for the sign-in page in your browser...")
        self._auth = BackgroundCommand(self, claude_code.auth_command(action), self._auth_done, self._auth_progress)

    def _auth_progress(self, output: str) -> None:
        link = re.search(r"https://\S+", output)
        if link:  # the browser did not open by itself: the user can copy the address
            self.account.setText(f"Open this page to sign in: {link.group(0)}")

    def _auth_done(self, code: int, output: str) -> None:
        self.sign.setEnabled(True)
        self._show_account()
        if code != 0:
            self.note.setText(f"Claude Code: {' '.join(output.split())[-300:] or 'the command failed'}")

    def _read_fields(self) -> None:
        settings = self.settings
        settings.model = self.model.currentText().strip()
        typed = self.key.text().strip()
        settings.api_key = typed or (config.IN_KEYRING if settings.api_key == config.IN_KEYRING else "")
        settings.base_url = self.base_url.text().strip()
        settings.tool_calling = self.tool_calling.isChecked()
        settings.max_context_tokens = self.max_context.value()

    def _test_connection(self) -> None:
        """Ask the provider for its model list: proves endpoint and key, costs no tokens."""
        self._read_fields()
        if self.settings.provider == "claude-code":
            self._show_account()
            return self.note.setText("Claude Code is signed in." if self._signed_in else "Claude Code is missing or not signed in.")
        QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            models = llm.list_models(self.settings)
        except llm.LLMError as error:
            return self.note.setText(str(error))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        chosen = self.model.currentText().strip()
        self.model.clear()
        self.model.addItems(models)
        self.model.setCurrentText(chosen or (models[0] if models else ""))
        known = not chosen or chosen in models
        self.note.setText(f"Connected: {len(models)} models." + ("" if known else f" '{chosen}' is not in the list."))

    def _example_buttons(self) -> QtWidgets.QWidget:
        row = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        for text, action in (("Choose...", self._choose_examples), ("Open folder", self._open_examples),
                             ("Reindex", self._reindex)):  # fmt: skip
            button = QtWidgets.QPushButton(text)
            button.setObjectName("Secondary")
            button.clicked.connect(action)
            layout.addWidget(button)
        layout.addStretch()
        return row

    def _examples_folder(self) -> Path:
        """The folder typed in the dialog, or the default one inside Auguste's own folder."""
        typed = self.examples_dir.text().strip()
        folder = Path(typed).expanduser() if typed else paths.install_root() / "examples"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _choose_examples(self) -> None:
        chosen = QtWidgets.QFileDialog.getExistingDirectory(self, "Example scenes folder", str(self._examples_folder()))
        if chosen:
            self.examples_dir.setText(chosen)

    def _open_examples(self) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self._examples_folder())))

    def _reindex(self) -> None:
        """Summarise the example hips in a separate hython, so the open scene is not touched."""
        command = [hython(), ingest.__file__, str(self._examples_folder())]
        self.examples_note.setText("Indexing the example scenes...")
        self._ingest = BackgroundCommand(self, command, self._reindex_done)

    def _reindex_done(self, code: int, output: str) -> None:
        try:
            done = json.loads(output.strip().splitlines()[-1])
            text = f"{len(done['indexed'])} indexed, {len(done['up_to_date'])} up to date"
            text += f", {len(done['failed'])} failed: {', '.join(done['failed'])}" if done["failed"] else ""
        except (ValueError, IndexError, KeyError, TypeError):
            text = "Indexing failed: hython did not answer."
        self.examples_note.setText(text)

    @staticmethod
    def _number(value: int, low: int, high: int, step: int) -> QtWidgets.QSpinBox:
        box = QtWidgets.QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setValue(value)
        return box

    def _save(self) -> None:
        self._read_fields()
        self.settings.effort = self.effort.currentText()
        self.settings.max_turns = self.max_turns.value()
        self.settings.max_request_tokens = self.max_tokens.value()
        self.settings.rag_tokens = self.rag_tokens.value()
        self.settings.examples_dir = self.examples_dir.text().strip()
        self.settings.vision = self.vision.isChecked()
        config.save(self.settings)
        vars(self._saved).update(vars(self.settings))
        self.accept()
