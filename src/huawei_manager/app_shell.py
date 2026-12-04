"""app_shell.py — shell visual mínima (compat F5a).

Stub importável; a UI real é construída por `app.AppCore`. Mantido para
compatibilidade de import exigida por tests/test_app_refactor.py.
"""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMainWindow, QVBoxLayout, QWidget

from huawei_manager.constants import NEON_AMBER, NEON_CYAN


class AppShell(QMainWindow):
    """Janela shell mínima (stub compat)."""

    def __init__(self, tab_ctx: object = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _ = tab_ctx
        self.setWindowTitle("Huawei Manager 2.0")
        self.setMinimumSize(960, 640)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        self._sidebar = QFrame()
        self._sidebar.setFixedWidth(268)
        self._sidebar.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            f"stop:0 {NEON_CYAN}, stop:1 {NEON_AMBER});"
        )
        sb = QVBoxLayout(self._sidebar)
        sb.addWidget(QLabel("Huawei Manager", self._sidebar))
        layout.addWidget(self._sidebar)
        layout.addWidget(QWidget(), 1)

    def show_aba(self, aba_key: str) -> None:
        _ = aba_key

    def set_status_bar(self, msg: str) -> None:
        _ = msg
