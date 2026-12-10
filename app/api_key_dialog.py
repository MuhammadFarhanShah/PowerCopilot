"""Modal dialog for editing the cloud provider API keys.

Introduced with persistent keys: the AI dock no longer hosts inline key fields
(Option A), so the single place to enter or change a key is
Options -> Edit API Keys...  Keeping one owner for this (AGENTS.md rule 1) is
what stops the header bar and the dialog from drifting apart.

Storage is the app's existing QSettings("GridOrch", "CircuitViewer") - on Windows
that is HKCU\\Software\\GridOrch\\CircuitViewer, i.e. per-user, not a file in the
repo.  The keys are never written into the source tree, never logged, never
printed, and never included in an exception message.

Scope note: QSettings stores values as plain text.  That is the same trade-off
VS Code makes for tokens/settings and is acceptable for a desktop dev tool on a
single-user machine, but it is NOT suitable for a shared or multi-user machine -
see the security note in the dialog itself.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)


class ApiKeyDialog(QDialog):
    """Enter or clear the Gemini, Groq and Mistral API keys.

    The three keys are separate fields, never a shared value: they are different
    credentials for different services and must never be confused.
    """

    def __init__(self, parent=None, gemini_key: str = "", groq_key: str = "", mistral_key: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Edit API Keys")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)

        intro = QLabel(
            "Keys are saved to this computer's application settings so you only "
            "enter them once. They are used only to call the provider you select "
            "in the AI Assistant dock."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self._gemini_edit = QLineEdit(gemini_key or "")
        self._gemini_edit.setEchoMode(QLineEdit.Password)
        self._gemini_edit.setPlaceholderText("Paste your Gemini API key")
        form.addRow("Gemini:", self._gemini_edit)

        self._groq_edit = QLineEdit(groq_key or "")
        self._groq_edit.setEchoMode(QLineEdit.Password)
        self._groq_edit.setPlaceholderText("Paste your Groq API key")
        form.addRow("Groq:", self._groq_edit)

        self._mistral_edit = QLineEdit(mistral_key or "")
        self._mistral_edit.setEchoMode(QLineEdit.Password)
        self._mistral_edit.setPlaceholderText("Paste your Mistral API key")
        form.addRow("Mistral:", self._mistral_edit)
        layout.addLayout(form)

        # Lets the user confirm they pasted the right thing without ever leaving
        # the key in plain sight by default.
        self._show_toggle = QCheckBox("Show keys")
        self._show_toggle.toggled.connect(self._on_show_toggled)
        layout.addWidget(self._show_toggle)

        security = QLabel(
            "Security: keys are stored unencrypted in your Windows user settings. "
            "Do not use this on a shared or multi-user machine."
        )
        security.setWordWrap(True)
        security.setStyleSheet("color: #a06a00; font-size: 11px;")
        layout.addWidget(security)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel | QDialogButtonBox.Reset
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        # Reset empties both fields, which is the only way to forget a key once
        # it is persisted. Deliberately not wired to a live save.
        buttons.button(QDialogButtonBox.Reset).clicked.connect(self._clear_both)
        layout.addWidget(buttons)

    def _on_show_toggled(self, checked: bool):
        mode = QLineEdit.Normal if checked else QLineEdit.Password
        self._gemini_edit.setEchoMode(mode)
        self._groq_edit.setEchoMode(mode)
        self._mistral_edit.setEchoMode(mode)

    def _clear_both(self):
        self._gemini_edit.clear()
        self._groq_edit.clear()
        self._mistral_edit.clear()

    def keys(self) -> tuple[str, str, str]:
        """The (gemini, groq, mistral) triple currently in the fields, stripped."""
        return (
            self._gemini_edit.text().strip(),
            self._groq_edit.text().strip(),
            self._mistral_edit.text().strip(),
        )

    @staticmethod
    def edit_keys(
        parent, gemini_key: str = "", groq_key: str = "", mistral_key: str = ""
    ) -> tuple[bool, str, str, str]:
        """Run the dialog modally.

        Returns (accepted, gemini_key, groq_key, mistral_key). Callers persist
        the returned keys only when accepted is True, so Cancel really discards.
        """
        dialog = ApiKeyDialog(parent, gemini_key, groq_key, mistral_key)
        accepted = dialog.exec() == QDialog.Accepted
        gemini, groq, mistral = dialog.keys()
        return accepted, gemini, groq, mistral
