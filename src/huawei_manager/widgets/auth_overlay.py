from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QMouseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as _C
from huawei_manager.widgets.icons import icon

_ENTRY_STYLE = f"""QLineEdit {{
    background: {_C.BG_INPUT};
    color: {_C.FG_MAIN};
    border: 1px solid {_C.BORDER_NRM};
    border-radius: 6px;
    padding: 7px 10px;
    font: 12px {_C.FONT_UI_FAMILY};
    selection-background-color: {_C.NEON_CYAN};
    selection-color: {_C.BG_BASE};
}}
QLineEdit:focus {{
    border: 1px solid {_C.NEON_CYAN};
    background: {_C.BG_SURFACE_2};
}}"""

_LABEL_STYLE = f"color: {_C.FG_DIM}; background: transparent; border: none; font: 11px {_C.FONT_UI_FAMILY};"


class AuthOverlay(QWidget):
    def __init__(
        self,
        parent: QWidget,
        on_result: Callable[[str, str, int, float], None],
        admin_locked_until: float = 0,
        admin_max_attempts: int = 3,
        admin_lockout_secs: int = 30,
        attempts_so_far: int = 0,
    ) -> None:
        super().__init__(parent)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.on_result = on_result
        self._max_attempts = admin_max_attempts
        self._lockout_secs = admin_lockout_secs
        self._locked_until = admin_locked_until
        self._attempts = attempts_so_far
        self._lockout_handled = False

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet("AuthOverlay { background: rgba(0, 0, 0, 160); }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()

        h_layout = QHBoxLayout()
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.addStretch()

        self._card = QFrame(self)
        self._card.setMinimumWidth(280)
        self._card.setMaximumWidth(360)
        self._card.setStyleSheet(
            f"QFrame {{ background: {_C.BG_CARD}; border: 1px solid {_C.BORDER_STRONG};"
            f" border-radius: 14px; }}")

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(26, 22, 26, 26)
        card_layout.setSpacing(4)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addStretch()
        self._close_btn = QPushButton(self._card)
        self._close_btn.setObjectName("authCloseBtn")
        self._close_btn.setFixedSize(28, 28)
        self._close_btn.setIcon(icon("i-x", _C.FG_DIM, 16))
        self._close_btn.setIconSize(QSize(16, 16))
        self._close_btn.setToolTip("Fechar")
        self._close_btn.setAccessibleName("Fechar")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_C.FG_DIM};"
            f" border: 1px solid transparent; border-radius: 6px; }}"
            f"QPushButton:hover {{ color: {_C.NEON_RED}; background: {_C.BG_HOVER}; }}"
            f"QPushButton:focus {{ outline: 2px solid {_C.NEON_RED}; }}")
        self._close_btn.clicked.connect(self.close_)
        header.addWidget(self._close_btn)
        card_layout.addLayout(header)
        # Aliases
        self.close_btn = self._close_btn
        self.close_button = self._close_btn
        self._close_button = self._close_btn

        eyebrow = QLabel("ACESSO RESTRITO", self._card)
        eyebrow.setStyleSheet(
            f"color: {_C.NEON_AMBER}; background: transparent; border: none;"
            f" font: 10px '{_C.FONT_MONO_FAMILY}';")
        eyebrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(eyebrow)

        title = QLabel("Autenticar", self._card)
        title.setStyleSheet(
            f"color: {_C.FG_MAIN}; font: 650 20px '{_C.FONT_UI_TITLE_FAMILY}';"
            f" background: transparent; border: none;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title)
        card_layout.addSpacing(14)

        user_lbl = QLabel("Usu\u00e1rio", self._card)
        user_lbl.setStyleSheet(_LABEL_STYLE)
        card_layout.addWidget(user_lbl)
        self._user_entry = QLineEdit(self._card)
        self._user_entry.setMinimumHeight(32)
        self._user_entry.setStyleSheet(_ENTRY_STYLE)
        card_layout.addWidget(self._user_entry)
        card_layout.addSpacing(8)

        pw_lbl = QLabel("Senha", self._card)
        pw_lbl.setStyleSheet(_LABEL_STYLE)
        card_layout.addWidget(pw_lbl)
        self._pw_entry = QLineEdit(self._card)
        self._pw_entry.setMinimumHeight(32)
        self._pw_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self._pw_entry.setStyleSheet(_ENTRY_STYLE)
        card_layout.addWidget(self._pw_entry)

        self._error_lbl = QLabel("", self._card)
        self._error_lbl.setWordWrap(True)
        self._error_lbl.setStyleSheet(
            f"color: {_C.NEON_RED}; background: transparent; border: none;"
            f" font: 11px {_C.FONT_UI_FAMILY};")
        self._error_lbl.hide()
        card_layout.addWidget(self._error_lbl)

        card_layout.addSpacing(14)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(10)

        self._cancel_btn = QPushButton("Cancelar", self._card)
        self._cancel_btn.setMinimumHeight(36)
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {_C.FG_DIM}; "
            f"border: 1px solid {_C.BORDER_NRM}; border-radius: 6px; "
            f"padding: 8px 24px; font: 500 13px {_C.FONT_UI_FAMILY}; }}"
            f"QPushButton:hover {{ color: {_C.FG_MAIN}; "
            f"border-color: {_C.BORDER_STRONG}; background: {_C.BG_HOVER}; }}")
        self._cancel_btn.clicked.connect(self.close_)
        btn_row.addWidget(self._cancel_btn, stretch=1)

        self._auth_btn = QPushButton("Autenticar", self._card)
        self._auth_btn.setMinimumHeight(36)
        self._auth_btn.setStyleSheet(
            f"QPushButton {{ background: {_C.NEON_CYAN}; color: {_C.BG_BASE}; "
            f"border: 1px solid {_C.NEON_CYAN}; border-radius: 6px; "
            f"padding: 8px 24px; font: 600 13px {_C.FONT_UI_FAMILY}; }}"
            f"QPushButton:hover {{ background: {_C.NEON_CYAN_STRONG}; "
            f"border-color: {_C.NEON_CYAN_STRONG}; }}")
        self._auth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._auth_btn.clicked.connect(self._verify)
        btn_row.addWidget(self._auth_btn, stretch=1)

        card_layout.addLayout(btn_row)

        h_layout.addWidget(self._card)
        h_layout.addStretch()
        layout.addLayout(h_layout)
        layout.addStretch()

        self._pw_entry.returnPressed.connect(self._verify)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        try:
            if not self._card.geometry().contains(event.pos()):
                self.close_()
                event.accept()
                return
        except Exception:
            pass
        super().mousePressEvent(event)

    def show(self) -> None:
        parent = self.parent()
        if isinstance(parent, QWidget):
            self.setGeometry(parent.rect())
        super().show()
        self.raise_()
        self._user_entry.setFocus()

    def resizeEvent(self, event: QResizeEvent) -> None:
        parent = self.parent()
        if isinstance(parent, QWidget):
            self.setGeometry(parent.rect())
        super().resizeEvent(event)

    def close_(self) -> None:
        locked = self._locked_until if time.time() < self._locked_until else 0
        if not self._lockout_handled:
            self.on_result("user", "", self._attempts, locked)
        self.hide()
        self.deleteLater()

    def _verify(self) -> None:
        if time.time() < self._locked_until:
            self._show_lockout()
            return

        from huawei_manager.db import get_connection
        from huawei_manager.user_repository import UserRepository

        user = self._user_entry.text().strip()
        pw = self._pw_entry.text()

        try:
            conn = get_connection()
            user_repo = UserRepository(conn)
            creds = user_repo.seed_default_users()
            if creds:
                # Primeiro boot: credenciais geradas aleatoriamente — exibir
                # em dialog (nunca em log) para o operador anotar.
                from PySide6.QtWidgets import QMessageBox
                lines = "\n".join(f"  {u}: {p}" for u, p in creds)
                QMessageBox.information(
                    None, "Credenciais de primeiro acesso",
                    "Usuários padrão criados com senhas aleatórias:\n\n"
                    f"{lines}\n\n"
                    "Altere as senhas no primeiro login.",
                )
            authenticated_user = user_repo.verify_password(user, pw)

            if authenticated_user is not None:
                level = authenticated_user.role
                self._error_lbl.hide()
                self.on_result(level, authenticated_user.username, 0, 0)
                self.hide()
                self.deleteLater()
                return

            self._attempts += 1
            remaining = self._max_attempts - self._attempts
            if remaining <= 0:
                self._locked_until = time.time() + self._lockout_secs
                self.on_result("user", "", 0, self._locked_until)
                self._lockout_handled = True
                self._show_lockout()
            else:
                self.on_result("user", "", self._attempts, 0)
                self._error_lbl.setText(
                    "Usuário ou senha incorretos. "
                    f"{remaining} tentativa(s) restante(s).")
                self._error_lbl.show()
                self._pw_entry.clear()
                self._pw_entry.setFocus()
        except Exception:
            # Fail-closed: treat any error as authentication failure
            self._attempts += 1
            remaining = self._max_attempts - self._attempts
            if remaining <= 0:
                self._locked_until = time.time() + self._lockout_secs
                self.on_result("user", "", 0, self._locked_until)
                self._lockout_handled = True
                self._show_lockout()
            else:
                self.on_result("user", "", self._attempts, 0)
                self._error_lbl.setText(
                    "Erro de autenticação. "
                    f"{remaining} tentativa(s) restante(s).")
                self._error_lbl.show()
                self._pw_entry.clear()
                self._pw_entry.setFocus()

    def _show_lockout(self) -> None:
        remaining = int(self._locked_until - time.time())
        self._user_entry.setEnabled(False)
        self._pw_entry.setEnabled(False)
        self._auth_btn.setEnabled(False)
        self._error_lbl.setText(f"Acesso bloqueado por {remaining}s")
        self._error_lbl.show()
        if remaining > 0:
            QTimer.singleShot(self._lockout_secs * 1000, self._reenable_after_lockout)

    def _reenable_after_lockout(self) -> None:
        """Reabilita inputs apos lockout, seguro para widget deletado."""
        try:
            if time.time() >= self._locked_until:
                self._user_entry.setEnabled(True)
                self._pw_entry.setEnabled(True)
                self._auth_btn.setEnabled(True)
                self._error_lbl.setText("")
                self._error_lbl.hide()
        except RuntimeError:
            pass  # Widget foi deletado (dialog fechado durante lockout)
