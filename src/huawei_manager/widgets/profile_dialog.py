"""Modal de perfil do usuário autenticado.

Visão padrão: nome e senha (mascarada) somente-leitura do próprio usuário.
O link "Editar perfil" — **exclusivo admin** — revela a lista clicável de
contas e libera a alteração de nome/senha, com audit ``user_update``.

A senha nunca é exibida: o banco guarda hash Argon2 irreversível. O campo
read-only mostra uma máscara fixa; o botão "olhinho" só aparece no modo de
edição, onde alterna a visibilidade da nova senha digitada.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as C
from huawei_manager.db import get_connection
from huawei_manager.user_repository import User, UserRepository
from huawei_manager.widgets.icons import icon

if TYPE_CHECKING:
    from huawei_manager.audit_log import AuditLogger

log = logging.getLogger("huawei.profile")

__all__ = ["ProfileDialog"]

_MASK = "\u2022" * 8

_ENTRY_STYLE = f"""QLineEdit {{
    background: {C.BG_INPUT};
    color: {C.FG_MAIN};
    border: 1px solid {C.BORDER_NRM};
    border-radius: 6px;
    padding: 7px 10px;
    font: 12px {C.FONT_UI_FAMILY};
    selection-background-color: {C.NEON_CYAN};
    selection-color: {C.BG_BASE};
}}
QLineEdit:focus {{
    border: 1px solid {C.NEON_CYAN};
    background: {C.BG_SURFACE_2};
}}
QLineEdit:read-only {{
    color: {C.FG_DIM};
    background: {C.BG_SURFACE_3};
}}"""

_LABEL_STYLE = (
    f"color: {C.FG_DIM}; background: transparent; border: none;"
    f" font: 11px {C.FONT_UI_FAMILY};"
)


class ProfileDialog(QDialog):
    """Perfil do usuário logado + edição (somente admin)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        username: str = "",
        role: str = "user",
        audit: AuditLogger | None = None,
        actor: str | None = None,
        repository: UserRepository | None = None,
    ) -> None:
        super().__init__(parent)
        self._own_username = username
        self._role = role
        self._can_edit = role == "admin"
        self._actor = actor or username or "admin"
        self._audit = audit
        self._repo: UserRepository | None = repository
        self._users: list[User] = []
        self._selected: User | None = None
        self._password_visible = False

        self.setWindowTitle("Gerenciar Usuários")
        self.setObjectName("profileDialog")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            f"QDialog#profileDialog {{ background: {C.BG_CARD}; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 26)
        layout.setSpacing(6)

        eyebrow = QLabel("PERFIL", self)
        eyebrow.setStyleSheet(
            f"color: {C.NEON_CYAN}; background: transparent; border: none;"
            f" font: 10px '{C.FONT_MONO_FAMILY}';"
        )
        layout.addWidget(eyebrow)

        self._title = QLabel("Meu perfil", self)
        self._title.setStyleSheet(
            f"color: {C.FG_MAIN}; font: 650 20px '{C.FONT_UI_TITLE_FAMILY}';"
            f" background: transparent; border: none;"
        )
        layout.addWidget(self._title)
        layout.addSpacing(8)

        self._view_box = self._build_view()
        layout.addWidget(self._view_box)

        self._edit_box = self._build_edit()
        self._edit_box.hide()
        layout.addWidget(self._edit_box)

        self._error_lbl = QLabel("", self)
        self._error_lbl.setWordWrap(True)
        self._error_lbl.setStyleSheet(
            f"color: {C.NEON_RED}; background: transparent; border: none;"
            f" font: 11px {C.FONT_UI_FAMILY};"
        )
        self._error_lbl.hide()
        layout.addWidget(self._error_lbl)

        self._success_lbl = QLabel("", self)
        self._success_lbl.setWordWrap(True)
        self._success_lbl.setStyleSheet(
            f"color: {C.NEON_GREEN}; background: transparent; border: none;"
            f" font: 11px {C.FONT_UI_FAMILY};"
        )
        self._success_lbl.hide()
        layout.addWidget(self._success_lbl)
        layout.addSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(10)

        self._close_btn = QPushButton("Fechar", self)
        self._close_btn.setMinimumHeight(36)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setStyleSheet(self._ghost_btn_style())
        self._close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._close_btn, stretch=1)

        self._back_btn = QPushButton("Voltar ao perfil", self)
        self._back_btn.setMinimumHeight(36)
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_btn.setStyleSheet(self._ghost_btn_style())
        self._back_btn.clicked.connect(self._exit_edit_mode)
        self._back_btn.hide()
        btn_row.addWidget(self._back_btn, stretch=1)

        self._save_btn = QPushButton("Salvar", self)
        self._save_btn.setMinimumHeight(36)
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.setIcon(icon("i-check", C.BG_BASE, 14))
        self._save_btn.setStyleSheet(
            f"QPushButton {{ background: {C.NEON_CYAN}; color: {C.BG_BASE};"
            f" border: 1px solid {C.NEON_CYAN}; border-radius: 6px;"
            f" padding: 8px 24px; font: 600 13px {C.FONT_UI_FAMILY}; }}"
            f"QPushButton:hover {{ background: {C.NEON_CYAN_STRONG};"
            f" border-color: {C.NEON_CYAN_STRONG}; }}"
            f"QPushButton:disabled {{ background: {C.BG_SURFACE_3};"
            f" color: {C.FG_FAINT}; border-color: {C.BORDER_NRM}; }}"
        )
        self._save_btn.clicked.connect(self._save)
        self._save_btn.hide()
        btn_row.addWidget(self._save_btn, stretch=1)

        layout.addLayout(btn_row)

        self._load_users()
        if self._can_edit:
            self._edit_link.show()
        self._refresh_view()

    # ── Construção da UI ─────────────────────────────────────────────

    def _ghost_btn_style(self) -> str:
        return (
            f"QPushButton {{ background: transparent; color: {C.FG_DIM};"
            f" border: 1px solid {C.BORDER_NRM}; border-radius: 6px;"
            f" padding: 8px 24px; font: 500 13px {C.FONT_UI_FAMILY}; }}"
            f"QPushButton:hover {{ color: {C.FG_MAIN};"
            f" border-color: {C.BORDER_STRONG}; background: {C.BG_HOVER}; }}"
        )

    def _label(self, text: str, parent: QWidget) -> QLabel:
        lbl = QLabel(text, parent)
        lbl.setStyleSheet(_LABEL_STYLE)
        return lbl

    def _eye_button(self, parent: QWidget) -> QToolButton:
        btn = QToolButton(parent)
        btn.setObjectName("passwordEyeBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIcon(icon("i-eye", C.FG_DIM, 15))
        btn.setToolTip("Mostrar/ocultar senha")
        btn.setStyleSheet(
            "QToolButton { background: transparent; border: none;"
            " padding: 2px; }"
        )
        btn.clicked.connect(self._toggle_password_visibility)
        btn.hide()
        return btn

    def _build_view(self) -> QWidget:
        box = QWidget(self)
        box.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        layout.addWidget(self._label("Nome de usuário", box))
        self._view_name = QLineEdit(box)
        self._view_name.setReadOnly(True)
        self._view_name.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._view_name.setMinimumHeight(32)
        self._view_name.setStyleSheet(_ENTRY_STYLE)
        layout.addWidget(self._view_name)
        layout.addSpacing(6)

        layout.addWidget(self._label("Senha", box))
        pw_row = QHBoxLayout()
        pw_row.setContentsMargins(0, 0, 0, 0)
        pw_row.setSpacing(6)
        self._view_password = QLineEdit(_MASK, box)
        self._view_password.setReadOnly(True)
        self._view_password.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._view_password.setMinimumHeight(32)
        self._view_password.setStyleSheet(_ENTRY_STYLE)
        pw_row.addWidget(self._view_password, stretch=1)
        layout.addLayout(pw_row)
        layout.addSpacing(12)

        self._edit_link = QLabel(
            f'<a href="edit" style="color:{C.NEON_CYAN};'
            f' text-decoration:none;">Editar perfil</a>',
            box,
        )
        self._edit_link.setTextFormat(Qt.TextFormat.RichText)
        self._edit_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._edit_link.setStyleSheet(
            f"background: transparent; border: none;"
            f" font: 12px {C.FONT_UI_FAMILY};"
        )
        self._edit_link.linkActivated.connect(self._enter_edit_mode)
        self._edit_link.hide()
        layout.addWidget(self._edit_link)
        return box

    def _build_edit(self) -> QWidget:
        box = QWidget(self)
        box.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        layout.addWidget(self._label("Contas", box))
        self._user_list = QListWidget(box)
        self._user_list.setMinimumHeight(110)
        self._user_list.setStyleSheet(
            f"QListWidget {{ background: {C.BG_INPUT}; color: {C.FG_MAIN};"
            f" border: 1px solid {C.BORDER_NRM}; border-radius: 6px;"
            f" font: 12px {C.FONT_UI_FAMILY}; padding: 2px; }}"
            f"QListWidget::item {{ padding: 5px 8px; border-radius: 4px; }}"
            f"QListWidget::item:selected {{ background: {C.BG_HOVER};"
            f" color: {C.NEON_CYAN}; }}"
        )
        self._user_list.currentItemChanged.connect(self._on_user_selected)
        layout.addWidget(self._user_list)
        layout.addSpacing(6)

        layout.addWidget(self._label("Nome de usuário", box))
        self._edit_name = QLineEdit(box)
        self._edit_name.setMinimumHeight(32)
        self._edit_name.setStyleSheet(_ENTRY_STYLE)
        layout.addWidget(self._edit_name)
        layout.addSpacing(6)

        layout.addWidget(self._label("Nova senha (opcional)", box))
        pw_row = QHBoxLayout()
        pw_row.setContentsMargins(0, 0, 0, 0)
        pw_row.setSpacing(6)
        self._new_password = QLineEdit(box)
        self._new_password.setMinimumHeight(32)
        self._new_password.setEchoMode(QLineEdit.EchoMode.Password)
        self._new_password.setStyleSheet(_ENTRY_STYLE)
        pw_row.addWidget(self._new_password, stretch=1)
        self._edit_eye = self._eye_button(box)
        pw_row.addWidget(self._edit_eye)
        layout.addLayout(pw_row)
        layout.addSpacing(6)

        layout.addWidget(self._label("Confirmar nova senha", box))
        self._confirm_password = QLineEdit(box)
        self._confirm_password.setMinimumHeight(32)
        self._confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
        self._confirm_password.setStyleSheet(_ENTRY_STYLE)
        self._confirm_password.returnPressed.connect(self._save)
        layout.addWidget(self._confirm_password)
        return box

    # ── Dados ────────────────────────────────────────────────────────

    def _repository(self) -> UserRepository:
        if self._repo is None:
            self._repo = UserRepository(get_connection())
        return self._repo

    def _load_users(self) -> None:
        try:
            self._users = self._repository().list_users()
        except Exception as exc:  # noqa: BLE001 — UI degrada, não derruba o app
            log.exception("Falha ao listar usuários")
            self._users = []
            self._show_error(f"Falha ao carregar usuários: {exc}")

        self._user_list.blockSignals(True)
        self._user_list.clear()
        for user in self._users:
            item = QListWidgetItem(f"{user.username}  ·  {user.role}")
            item.setData(Qt.ItemDataRole.UserRole, user.id)
            self._user_list.addItem(item)
        self._user_list.blockSignals(False)

        if not self._users and self._can_edit:
            self._show_error("Nenhum usuário cadastrado.")
            self._save_btn.setEnabled(False)

    def _find_user(self, user_id: int | None) -> User | None:
        if user_id is None:
            return None
        for user in self._users:
            if user.id == user_id:
                return user
        return None

    def _own_user(self) -> User | None:
        for user in self._users:
            if user.username == self._own_username:
                return user
        return None

    # ── Visão ───────────────────────────────────────────────────────

    def _refresh_view(self) -> None:
        user = self._own_user()
        name = user.username if user is not None else self._own_username
        self._view_name.setText(name or "Operador")

    def _enter_edit_mode(self, *_args: object) -> None:
        if not self._can_edit:
            return
        self._title.setText("Editar perfil")
        self._view_box.hide()
        self._edit_box.show()
        self._close_btn.hide()
        self._back_btn.show()
        self._save_btn.show()
        self._edit_eye.show()
        self._success_lbl.hide()
        self._error_lbl.hide()
        self._load_users()
        own = self._own_user()
        target_id = own.id if own is not None else (
            self._users[0].id if self._users else None
        )
        self._select_user_id(target_id)

    def _exit_edit_mode(self) -> None:
        self._title.setText("Meu perfil")
        self._edit_box.hide()
        self._view_box.show()
        self._back_btn.hide()
        self._save_btn.hide()
        self._close_btn.show()
        self._error_lbl.hide()
        self._success_lbl.hide()
        self._refresh_view()

    def _select_user_id(self, user_id: int | None) -> None:
        for row in range(self._user_list.count()):
            item = self._user_list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == user_id:
                self._user_list.setCurrentItem(item)
                self._on_user_selected(item, None)
                return
        if self._user_list.count() > 0:
            self._user_list.setCurrentRow(0)

    def _on_user_selected(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        if current is None:
            return
        self._selected = self._find_user(current.data(Qt.ItemDataRole.UserRole))
        if self._selected is None:
            return
        self._edit_name.setText(self._selected.username)
        self._new_password.clear()
        self._confirm_password.clear()
        self._error_lbl.hide()
        self._success_lbl.hide()

    # ── Feedback ─────────────────────────────────────────────────────

    def _show_error(self, message: str) -> None:
        self._success_lbl.hide()
        self._error_lbl.setText(message)
        self._error_lbl.show()

    def _show_success(self, message: str) -> None:
        self._error_lbl.hide()
        self._success_lbl.setText(message)
        self._success_lbl.show()

    def _toggle_password_visibility(self) -> None:
        self._password_visible = not self._password_visible
        mode = (
            QLineEdit.EchoMode.Normal if self._password_visible
            else QLineEdit.EchoMode.Password
        )
        self._new_password.setEchoMode(mode)
        self._confirm_password.setEchoMode(mode)
        self._edit_eye.setIcon(
            icon("i-eye", C.NEON_CYAN if self._password_visible else C.FG_DIM, 15)
        )

    # ── Ação ─────────────────────────────────────────────────────────

    def _save(self) -> None:
        user = self._selected
        if user is None:
            self._show_error("Selecione um usuário.")
            return
        own = self._own_user()
        was_own = own is not None and own.id == user.id

        username = self._edit_name.text().strip()
        password = self._new_password.text()
        confirm = self._confirm_password.text()

        if not username:
            self._show_error("O nome de usuário não pode ficar vazio.")
            return
        if password or confirm:
            if not password or password != confirm:
                self._show_error("As senhas não conferem.")
                return

        updates: dict[str, str] = {}
        if username != user.username:
            updates["username"] = username
        if password:
            updates["password"] = password
        if not updates:
            self._show_error("Nada a alterar.")
            return

        try:
            updated = self._repository().update_user(user.id, **updates)
        except ValueError as exc:
            self._show_error(str(exc))
            return
        except sqlite3.IntegrityError:
            self._show_error("Nome de usuário já existe.")
            return
        except Exception as exc:  # noqa: BLE001 — erro vira texto na UI
            log.exception("update_user falhou (id=%s)", user.id)
            self._show_error(f"Falha ao salvar: {exc}")
            return

        if updated is None:
            self._show_error("Usuário não encontrado.")
            return

        if was_own:
            self._own_username = updated.username
        self._audit_update(updated, sorted(updates))
        self._load_users()
        self._select_user_id(updated.id)
        self._show_success("Usuário atualizado.")

    def _audit_update(self, user: User, fields: list[str]) -> None:
        """Registra a alteração sem nunca incluir a senha (só o nome do campo)."""
        audit = self._audit
        if audit is None:
            return
        try:
            audit.log_operation(
                "user_update",
                user=self._actor,
                host="local",
                category="auth",
                target_user=user.username,
                fields=fields,
            )
        except Exception:  # noqa: BLE001 — audit nunca derruba a ação
            log.exception("audit user_update falhou")
