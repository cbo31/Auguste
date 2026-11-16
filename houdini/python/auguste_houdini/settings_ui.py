"""Settings dialog: provider, model, key and limits. Nothing here is edited in code."""

from __future__ import annotations

from auguste import config

from auguste_houdini.widgets import STYLE, QtWidgets, label

PROVIDERS = {"claude-code": "Claude subscription (Claude Code)", "anthropic": "Anthropic API key"}
MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1"]


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, settings: config.Settings, parent=None):
        super().__init__(parent)
        self.setObjectName("Auguste")
        self.setWindowTitle("Auguste settings")
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(420)
        self.settings = settings
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(10)

        self.provider = QtWidgets.QComboBox()
        for name, text in PROVIDERS.items():
            self.provider.addItem(text, name)
        self.provider.setCurrentIndex(list(PROVIDERS).index(settings.provider))
        self.provider.currentIndexChanged.connect(self._show_provider_fields)
        self.model = QtWidgets.QComboBox()
        self.model.setEditable(True)
        self.model.addItems(MODELS)
        self.model.setCurrentText(settings.model)
        self.key = QtWidgets.QLineEdit(settings.api_key)
        self.key.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("empty: use the ANTHROPIC_API_KEY environment variable")
        self.base_url = QtWidgets.QLineEdit(settings.base_url)
        self.effort = QtWidgets.QComboBox()
        self.effort.addItems(["low", "medium", "high"])
        self.effort.setCurrentText(settings.effort)
        self.max_turns = self._number(settings.max_turns, 1, 200, 1)
        self.max_tokens = self._number(settings.max_request_tokens, 10_000, 5_000_000, 10_000)
        self.vision = QtWidgets.QCheckBox("The model can read screenshots")
        self.vision.setChecked(settings.vision)

        form.addRow("Provider", self.provider)
        form.addRow("Model", self.model)
        form.addRow("API key", self.key)
        form.addRow("Endpoint", self.base_url)
        form.addRow("Effort", self.effort)
        form.addRow("Max turns per request", self.max_turns)
        form.addRow("Max tokens per request", self.max_tokens)
        form.addRow("", self.vision)
        self.note = label("", "Muted")
        form.addRow(self.note)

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
        self._show_provider_fields()

    def _show_provider_fields(self) -> None:
        api = self.provider.currentData() == "anthropic"
        for field in (self.key, self.base_url, self.effort):
            field.setEnabled(api)
        self.note.setText(
            "The key is stored in your user settings file, readable by you only."
            if api
            else "Uses your Claude plan through Claude Code: install it and run `claude auth login` once."
        )

    @staticmethod
    def _number(value: int, low: int, high: int, step: int) -> QtWidgets.QSpinBox:
        box = QtWidgets.QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setValue(value)
        return box

    def _save(self) -> None:
        self.settings.provider = self.provider.currentData()
        self.settings.model = self.model.currentText().strip()
        self.settings.api_key = self.key.text().strip()
        self.settings.base_url = self.base_url.text().strip()
        self.settings.effort = self.effort.currentText()
        self.settings.max_turns = self.max_turns.value()
        self.settings.max_request_tokens = self.max_tokens.value()
        self.settings.vision = self.vision.isChecked()
        config.save(self.settings)
        self.accept()
