"""BlockSiteDialog — Diálogo de bloqueio de site em 4 etapas.

Bloquear site em 4 etapas (estratégia → destinos → aplicação → revisão).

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
from huawei_manager.services.acl_form import ACL_FORM_SPEC, require_field
from huawei_manager.services.acl_presets import validate_profile
from huawei_manager.services.block_cli import (
    parse_destination,
    policy_steps,
    preview_site_lines,
    resolve_destinations,
    site_policy_steps,
    suggested_chain,
    update_chain_lines,
)
from huawei_manager.services.traffic_policy import TrafficPolicyChain, render_chain


# ── Helper de estilo (padrão block_dialog.py) ────────────────────────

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


# ── Etapa do diálogo ──────────────────────────────────────────────────

_steps_def: list[tuple[str, str, str]] = [
    ("estratégia", "Qual a estratégia de bloqueio?", ""),
    ("destinos", "Quais destinos bloquear?", ""),
    ("aplicação", "Como aplicar o bloqueio?", ""),
    ("revisão", "Revisar configuração antes de confirmar", ""),
]


class BlockSiteDecision:
    """Resultado confirmado do BlockSiteDialog."""

    strategy: str = ""
    destinations: str = ""
    application: str = ""
    reviewed: bool = False


class BlockSiteDialog(QDialog):
    """Diálogo de bloqueio de site em 4 etapas.

    Etapas:
    1. Estratégia — escolher o tipo de bloqueio
    2. Destinos — informar os destinos (IPs, redes, URLs)
    3. Aplicação — escolher como aplicar (config mode / cli mode)
    4. Revisão — revisar antes de confirmar

    Retorna um :class:`BlockSiteDecision` confirmado.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bloqueio de Site")
        self.setMinimumWidth(600)
        self._step: int = 0
        self._values: dict[str, str] = {"strategy": "", "destinations": "", "application": ""}
        self._decision: BlockSiteDecision | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        """Build the multi-step dialog UI."""
        self._layout = QVBoxLayout(self)
        self._show_step(self._step)

    def _show_step(self, step: int) -> None:
        """Show the UI for the given step (0-based)."""
        # Limpar layout anterior (exceto o layout principal)
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)

        self._step = step
        self._values = {"strategy": "", "destinations": "", "application": ""}

        if step == 0:
            self._show_strategy()
        elif step == 1:
            self._show_destinations()
        elif step == 2:
            self._show_application()
        elif step == 3:
            self._show_review()

        # Botões de navegação
        nav = QFrame()
        nav_layout = QHBoxLayout(nav)
        self._prev_btn = _button("Anterior", C.NEON_AMBER) if step > 0 else None
        self._next_btn = _button("Próximo", C.NEON_CYAN) if step < 3 else None
        self._confirm_btn = _button("Confirmar", C.NEON_CYAN) if step == 3 else None
        self._cancel_btn = _button("Cancelar", C.NEON_RED)

        if self._prev_btn:
            nav_layout.addWidget(self._prev_btn)
        nav_layout.addWidget(self._next_btn or self._confirm_btn or self._cancel_btn)
        nav_layout.addWidget(self._cancel_btn or QWidget())

        self._layout.addWidget(nav)

    def _show_strategy(self) -> None:
        """Step 1: Estratégia."""
        layout = QVBoxLayout()
        layout.addWidget(QLabel("Estratégia de bloqueio:"))
        self._strategy_combo = QComboBox()
        from huawei_manager.services.traffic_policy import BEHAVIOR_ACTIONS  # noqa: F811
        for action in BEHAVIOR_ACTIONS:
            self._strategy_combo.addAction(action)
        layout.addWidget(self._strategy_combo)

        # Instruções
        instr = QLabel(
            "Selecione a estratégia de bloqueio. As opções definem como o tráfego será tratado."
        )
        instr.setStyleSheet("color: #666; font-size: 10px;")
        layout.addWidget(instr)

        # Próximo
        self._next_btn = _button("Próximo", C.NEON_CYAN)

    def _show_destinations(self) -> None:
        """Step 2: Destinos."""
        layout = QVBoxLayout()
        layout.addWidget(QLabel("Destinos a bloquear:"))
        self._destinations_edit = QLineEdit()
        self._destinations_edit.setPlaceholderText("IPs, redes ou URLs (um por linha)")
        layout.addWidget(self._destinations_edit)

        instr = QLabel(
            "Separe destinos com quebra de linha ou vírgula. Exemplo: 192.168.1.0/24, 10.0.0.1"
        )
        instr.setStyleSheet("color: #666; font-size: 10px;")
        layout.addWidget(instr)

        self._next_btn = _button("Próximo", C.NEON_CYAN)

    def _show_application(self) -> None:
        """Step 3: Aplicação."""
        layout = QVBoxLayout()
        layout.addWidget(QLabel("Como aplicar o bloqueio:"))

        self._apply_strategy = QComboBox()
        from huawei_manager.services.traffic_policy import BEHAVIOR_ACTIONS  # noqa: F811
        for action in BEHAVIOR_ACTIONS:
            self._apply_strategy.addAction(action)
        layout.addWidget(self._apply_strategy)

        instr = QLabel(
            "Defina como o bloqueio será aplicado no roteador (via CLI ou config mode)."
        )
        instr.setStyleSheet("color: #666; font-size: 10px;")
        layout.addWidget(instr)

        self._next_btn = _button("Próximo", C.NEON_CYAN)

    def _show_review(self) -> None:
        """Step 4: Revisão."""
        layout = QVBoxLayout()

        # Montar resumo dos valores
        summary = QLabel(
            f"Estratégia: {self._values.get('strategy', '—')}\n"
            f"Destinos: {self._values.get('destinations', '—')}\n"
            f"Aplicação: {self._values.get('application', '—')}"
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)

        # Botões
        btn_layout = QHBoxLayout()
        self._confirm_btn = _button("Confirmar", C.NEON_CYAN)
        self._cancel_btn = _button("Cancelar", C.NEON_RED)
        btn_layout.addWidget(self._confirm_btn)
        btn_layout.addWidget(self._cancel_btn)

        self._layout.addLayout(btn_layout)

    # ── Navegação ────────────────────────────────────────────────────

    def _on_next(self) -> None:
        """Avançar para a próxima etapa."""
        if self._step < 3:
            self._values[
                ["strategy", "destinations", "application"][self._step]
            ] = self._get_current_value()
            self._step += 1
            self._show_step(self._step)

    def _on_prev(self) -> None:
        """Voltar uma etapa."""
        if self._step > 0:
            self._step -= 1
            self._show_step(self._step)

    def _get_current_value(self) -> str:
        """Get the current step's input value."""
        if self._step == 0:
            return (
                self._strategy_combo.currentText()
                if hasattr(self, "_strategy_combo")
                else ""
            )
        elif self._step == 1:
            return self._destinations_edit.text() or ""
        elif self._step == 2:
            return (
                self._apply_strategy.currentText()
                if hasattr(self, "_apply_strategy")
                else ""
            )
        return ""

    def _on_confirm(self) -> None:
        """Confirmar e fechar o diálogo."""
        # Coletar valores finais
        self._values["strategy"] = (
            self._strategy_combo.currentText()
            if hasattr(self, "_strategy_combo")
            else self._values.get("strategy", "")
        )
        self._values["destinations"] = self._destinations_edit.text() or self._values.get("destinations", "")
        self._values["application"] = (
            self._apply_strategy.currentText()
            if hasattr(self, "_apply_strategy")
            else self._values.get("application", "")
        )

        # Montar decisão
        self._decision = BlockSiteDecision(
            strategy=self._values.get("strategy", ""),
            destinations=self._values.get("destinations", ""),
            application=self._values.get("application", ""),
            reviewed=True,
        )
        self.accept()

    def _on_cancel(self) -> None:
        """Cancelar o diálogo."""
        self._decision = None
        self.reject()

    def get_decision(self) -> BlockSiteDecision | None:
        """Return the confirmed decision, or None if dialog was rejected."""
        return self._decision