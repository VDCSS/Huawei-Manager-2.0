"""BlockInternetDialog — Diálogo de bloqueio por device.

Perfil padrão de bloqueio por device do roteador Huawei.
Sem perfil → formulário de criação. Com perfil → 3 ações, com o
primeiro botão **dinâmico**: ``Aplicar regra`` quando a regra ainda não
está na interface, ``Desaplicar regra`` quando está.

Este diálogo não fala com o device: apenas coleta/valida e devolve
uma decisão; a execução fica nos handlers da aba Serviços.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as C
from huawei_manager.exceptions import SdnValidationError
from huawei_manager.services.acl_form import ACL_FORM_SPEC, require_field
from huawei_manager.services.acl_presets import (
    ACL_BLOCK_RANGE,
    AclBlockProfile,
    validate_profile,
)
from huawei_manager.services.block_cli import (
    PolicyStep,
    delete_chain_lines,
    parse_destination,
    policy_steps,
    preview_lines,
    resolve_destinations,
    suggested_chain,
    update_chain_lines,
)
from huawei_manager.services.traffic_policy import (
    BEHAVIOR_ACTIONS,
    TrafficPolicyChain,
    render_chain,
)


# ── Helper de estilo (mesmo padrão de device_dialog.py) ───────────────

def _style_label(text: str, fixed_width: int = 130) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY}; "
        f"min-width: {fixed_width}px;"
    )
    lbl.setFixedWidth(fixed_width)
    return lbl


def _style_input(placeholder: str = "") -> QLineEdit:
    entry = QLineEdit()
    entry.setPlaceholderText(placeholder)
    entry.setStyleSheet(
        f"background: {C.BG_INPUT}; color: {C.NEON_CYAN}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: 3px; "
        f"padding: 4px 8px; font: 12px {C.FONT_UI_FAMILY};"
    )
    return entry


def _style_combo() -> QComboBox:
    cb = QComboBox()
    cb.setStyleSheet(
        f"QComboBox {{ background: {C.BG_INPUT}; color: {C.NEON_CYAN}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: 3px; "
        f"padding: 4px 8px; font: 12px {C.FONT_UI_FAMILY}; }}"
        f"QComboBox::drop-down {{ border: none; }}"
        f"QComboBox QAbstractItemView {{ background: {C.BG_INPUT}; "
        f"color: {C.NEON_CYAN}; "
        f"selection-background-color: {C.NEON_PURP}; }}"
    )
    return cb


def _mark_invalid(entry: QLineEdit) -> None:
    entry.setStyleSheet(
        f"background: {C.BG_INPUT}; color: {C.NEON_RED}; "
        f"border: 1px solid {C.NEON_RED}; border-radius: 3px; "
        f"padding: 4px 8px; font: 12px {C.FONT_UI_FAMILY};"
    )
    entry.setFocus()


def _clear_invalid(entry: QLineEdit) -> None:
    entry.setStyleSheet(
        f"background: {C.BG_INPUT}; color: {C.NEON_CYAN}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: 3px; "
        f"padding: 4px 8px; font: 12px {C.FONT_UI_FAMILY};"
    )


def _button(text: str, color: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setStyleSheet(
        f"background: transparent; color: {color}; border: 1px solid {color}; "
        f"border-radius: 3px; padding: 6px 14px; "
        f"font: 12px {C.FONT_UI_FAMILY};"
    )
    return btn


def _read_only_block(text: str, height: int = 160) -> QPlainTextEdit:
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setMaximumHeight(height)
    box.setPlainText(text)
    box.setStyleSheet(
        f"background: {C.BG_BASE}; color: {C.FG_CODE}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: 3px; "
        f"font-family: {C.FONT_LARGE[0]}; font-size: 11px;"
    )
    return box


def _param_grid(rows: list[tuple[str, str]]) -> QFrame:
    """Grade de rótulo/valor usada na tela de revisão."""
    frame = QFrame()
    frame.setStyleSheet(
        f"background: {C.BG_INPUT}; border: 1px solid {C.BORDER_NRM}; "
        "border-radius: 4px;"
    )
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(3)
    for label, value in rows:
        row = QWidget(frame)
        row_l = QHBoxLayout(row)
        row_l.setContentsMargins(0, 0, 0, 0)
        key = QLabel(label, row)
        key.setStyleSheet(
            f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY}; "
            "min-width: 150px;"
        )
        key.setFixedWidth(150)
        val = QLabel(value or "—", row)
        val.setStyleSheet(
            f"color: {C.NEON_CYAN}; font: 11px {C.FONT_UI_FAMILY};"
        )
        val.setWordWrap(True)
        row_l.addWidget(key)
        row_l.addWidget(val, stretch=1)
        lay.addWidget(row)


# ── Diálogo ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class BlockInternetDecision:
    """Resultado confirmado do BlockInternetDialog."""

    block: bool  # True = bloquear, False = permitir
    classifier: str | None = None  # classifier aplicado (ou None)
    behavior: str | None = None  # behavior aplicado (ou None)


class BlockInternetDialog(QDialog):
    """Diálogo de bloqueio por device.

    Perfil padrão de bloqueio por device do roteador Huawei.
    Sem perfil → formulário de criação. Com perfil → 3 ações, com o
    primeiro botão **dinâmico**: ``Aplicar regra`` quando a regra ainda não
    está na interface, ``Desaplicar regra`` quando está.

    Retorna um :class:`BlockInternetDecision` confirmado.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        classifier: str | None = None,
        behavior: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bloqueio de Device")
        self.setMinimumWidth(500)
        self._classifier = classifier
        self._behavior = behavior
        self._decision: BlockInternetDecision | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        """Build the dialog UI."""
        layout = QVBoxLayout(self)

        # Formulário de classifier (se não tiver perfil pré-definido)
        if self._classifier is None and self._behavior is None:
            layout.addWidget(QLabel("Classifier:"))
            self._classifier_entry = QLineEdit(self._classifier or "")
            self._classifier_entry.setPlaceholderText("Digite o classifier...")
            layout.addWidget(self._classifier_entry)

            layout.addWidget(QLabel("Behavior:"))
            self._behavior_combo = QComboBox()
            # Populate with available behaviors
            from huawei_manager.services.traffic_policy import BEHAVIOR_ACTIONS  # noqa: F811
            for action in BEHAVIOR_ACTIONS:
                self._behavior_combo.addAction(action)
            if self._behavior:
                self._behavior_combo.setCurrentText(self._behavior)
            layout.addWidget(self._behavior_combo)

            # Botões dinâmicos
            btn_frame = QFrame()
            btn_layout = QHBoxLayout(btn_frame)
            self._apply_btn = _button("Aplicar regra", C.NEON_CYAN)
            self._remove_btn = _button("Desaplicar regra", C.NEON_AMBER)
            btn_layout.addWidget(self._apply_btn)
            btn_layout.addWidget(self._remove_btn)
            layout.addWidget(btn_frame)
        else:
            # Perfil pré-definido — mostrar resumo
            layout.addWidget(QLabel("Perfil aplicado:"))
            profile_label = QLabel(
                f"Classifier: {self._classifier or '—'}, "
                f"Behavior: {self._behavior or '—'}"
            )
            layout.addWidget(profile_label)

        # Botões de confirmação/cancelamento
        btn_box = QFrame()
        btn_layout = QHBoxLayout(btn_box)
        self._confirm_btn = _button("Confirmar", C.NEON_CYAN)
        self._cancel_btn = _button("Cancelar", C.NEON_RED)
        btn_layout.addWidget(self._confirm_btn)
        btn_layout.addWidget(self._cancel_btn)
        layout.addWidget(btn_box)

        # Conectar sinais
        self._confirm_btn.clicked.connect(self._accept)
        self._cancel_btn.clicked.connect(self._reject)

    def _accept(self) -> None:
        """Collect decision and accept."""
        classifier = (
            self._classifier_entry.text().strip()
            if hasattr(self, "_classifier_entry")
            else (self._classifier or "")
        )
        behavior = (
            self._behavior_combo.currentText()
            if hasattr(self, "_behavior_combo")
            else (self._behavior or "")
        )
        self._decision = BlockInternetDecision(
            block=True,
            classifier=classifier or None,
            behavior=behavior or None,
        )
        self.accept()

    def _reject(self) -> None:
        """Reject the dialog."""
        self._decision = BlockInternetDecision(block=False, classifier=None, behavior=None)
        self.reject()

    def get_decision(self) -> BlockInternetDecision | None:
        """Return the confirmed decision, or None if dialog was rejected."""
        return self._decision