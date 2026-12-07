"""Base compartilhada dos modais de bloqueio da aba Servição.

Contém os helpers de estilo e os painéis reutilizados por
:class:`BlockInternetDialog` e :class:`BlockSiteDialog` (módulos
``block_internet_dialog`` / ``block_site_dialog``).

Nenhum dos painéis fala com o device: eles apenas renderizam/validam.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as C
from huawei_manager.exceptions import SdnValidationError
from huawei_manager.services.acl_form import ACL_FORM_SPEC, require_field
from huawei_manager.services.acl_presets import ACL_BLOCK_RANGE
from huawei_manager.services.block_cli import PolicyStep, suggested_chain
from huawei_manager.services.traffic_policy import (
    BEHAVIOR_ACTIONS,
    TrafficPolicyChain,
    render_chain,
)

# ── Helpers de estilo (padronizados com tokens de formulário) ────────────


def _style_label(text: str, fixed_width: int = 130) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color: {C.FG_DIM}; font: {C.FORM_LABEL_SIZE}px {C.FONT_UI_FAMILY}; "
        f"min-width: {fixed_width}px;"
    )
    lbl.setFixedWidth(fixed_width)
    return lbl


def _style_input(placeholder: str = "") -> QLineEdit:
    entry = QLineEdit()
    entry.setPlaceholderText(placeholder)
    entry.setMinimumHeight(C.FORM_INPUT_HEIGHT)
    entry.setStyleSheet(
        f"QLineEdit {{"
        f"background: {C.BG_INPUT}; color: {C.FG_MAIN}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: {C.FORM_BORDER_RADIUS}px; "
        f"padding: {C.FORM_INPUT_PADDING}; font: {C.FORM_INPUT_SIZE}px {C.FONT_UI_FAMILY};"
        f"}}"
        f"QLineEdit:focus {{ border: 1px solid {C.FORM_FOCUS_BORDER}; "
        f"background-color: {C.FORM_FOCUS_BG}; }}"
    )
    return entry


def _style_combo() -> QComboBox:
    cb = QComboBox()
    cb.setMinimumHeight(C.FORM_INPUT_HEIGHT)
    cb.setStyleSheet(
        f"QComboBox {{ background: {C.BG_INPUT}; color: {C.FG_MAIN}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: {C.FORM_BORDER_RADIUS}px; "
        f"padding: {C.FORM_INPUT_PADDING}; font: {C.FORM_INPUT_SIZE}px {C.FONT_UI_FAMILY}; }}"
        f"QComboBox:focus {{ border: 1px solid {C.FORM_FOCUS_BORDER}; }}"
        f"QComboBox::drop-down {{ border: none; border-left: 1px solid {C.BORDER_SOFT}; width: 22px; }}"
        f"QComboBox QAbstractItemView {{ background: {C.BG_CARD}; color: {C.FG_MAIN}; "
        f"border: 1px solid {C.BORDER_STRONG}; border-radius: {C.FORM_BORDER_RADIUS}px; "
        f"selection-background-color: {C.rgba(C.NEON_CYAN, 0.16)}; selection-color: {C.NEON_CYAN}; }}"
    )
    return cb


def _mark_invalid(entry: QLineEdit) -> None:
    entry.setStyleSheet(
        f"QLineEdit {{"
        f"background: {C.BG_INPUT}; color: {C.FORM_ERROR_COLOR}; "
        f"border: 1px solid {C.FORM_ERROR_BORDER}; border-radius: {C.FORM_BORDER_RADIUS}px; "
        f"padding: {C.FORM_INPUT_PADDING}; font: {C.FORM_INPUT_SIZE}px {C.FONT_UI_FAMILY};"
        f"}}"
    )
    entry.setFocus()


def _clear_invalid(entry: QLineEdit) -> None:
    entry.setStyleSheet(
        f"QLineEdit {{"
        f"background: {C.BG_INPUT}; color: {C.FG_MAIN}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: {C.FORM_BORDER_RADIUS}px; "
        f"padding: {C.FORM_INPUT_PADDING}; font: {C.FORM_INPUT_SIZE}px {C.FONT_UI_FAMILY};"
        f"}}"
        f"QLineEdit:focus {{ border: 1px solid {C.FORM_FOCUS_BORDER}; "
        f"background-color: {C.FORM_FOCUS_BG}; }}"
    )


def _button(text: str, color: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setStyleSheet(
        f"QPushButton {{ background: transparent; color: {color}; border: 1px solid {color}; "
        f"border-radius: {C.FORM_BORDER_RADIUS}px; padding: 6px 14px; "
        f"font: {C.FORM_BTN_FONT_SIZE}px {C.FONT_UI_FAMILY}; }}"
        f"QPushButton:hover {{ border-color: {C.BORDER_STRONG}; }}"
    )
    return btn


def _read_only_block(text: str, height: int = 160) -> QPlainTextEdit:
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setMaximumHeight(height)
    box.setPlainText(text)
    box.setStyleSheet(
        f"QPlainTextEdit {{ background: {C.BG_CODE}; color: {C.FG_CODE}; "
        f"border: 1px solid {C.BORDER_NRM}; border-radius: {C.FORM_BORDER_RADIUS}px; "
        f"font-family: {C.FONT_LARGE[0]}; font-size: {C.FORM_PREVIEW_FONT}px; }}"
    )
    return box


def _param_grid(rows: list[tuple[str, str]]) -> QFrame:
    """Grade de rótulo/valor usada na tela de revisão."""
    frame = QFrame()
    frame.setStyleSheet(
        f"background: {C.BG_INPUT}; border: 1px solid {C.BORDER_NRM}; "
        f"border-radius: {C.FORM_BORDER_RADIUS}px;"
    )
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(4)
    for label, value in rows:
        row = QWidget(frame)
        row_l = QHBoxLayout(row)
        row_l.setContentsMargins(0, 0, 0, 0)
        key = QLabel(label, row)
        key.setStyleSheet(
            f"color: {C.FG_DIM}; font: {C.FORM_LABEL_SIZE}px {C.FONT_UI_FAMILY}; "
            "min-width: 150px;"
        )
        key.setFixedWidth(150)
        val = QLabel(value or "—", row)
        val.setStyleSheet(
            f"color: {C.NEON_CYAN}; font: {C.FORM_INPUT_SIZE}px {C.FONT_UI_FAMILY};"
        )
        val.setWordWrap(True)
        row_l.addWidget(key)
        row_l.addWidget(val, stretch=1)
        lay.addWidget(row)
    return frame


class _PolicyStepsPanel(QWidget):
    """Passo a passo da cadeia traffic policy, reusado nos dois modais.

    Cada passo mostra número, título, dica e as linhas exatas que serão
    enviadas ao device (o conteúdo vem de ``block_cli.policy_steps`` /
    ``site_policy_steps`` — nenhuma sintaxe VRP é montada aqui).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("policy_steps_panel")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self._title = QLabel("Cadeia traffic policy")
        self._title.setStyleSheet(
            f"color: {C.NEON_AMBER}; font: 12px {C.FONT_UI_FAMILY}; bold;"
        )
        root.addWidget(self._title)

        hint = QLabel(
            "Estes passos serão enviados ao device nesta ordem. "
            "A revisão final continua obrigatória."
        )
        hint.setStyleSheet(f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY};")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._host = QWidget()
        self._host_l = QVBoxLayout(self._host)
        self._host_l.setContentsMargins(0, 0, 0, 0)
        self._host_l.setSpacing(5)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._host)
        scroll.setStyleSheet("background: transparent; border: none;")
        root.addWidget(scroll, stretch=1)

    def set_steps(self, steps: Sequence[PolicyStep]) -> None:
        """Reconstrói a lista de passos (chamado ao entrar na etapa)."""
        self._title.setText(
            f"Cadeia traffic policy — {len(steps)} passo(s)"
        )
        while self._host_l.count():
            item = self._host_l.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        for step in steps:
            frame = QFrame(self._host)
            frame.setObjectName(f"policy_step_{step.number}")
            frame.setStyleSheet(
                f"background: {C.BG_INPUT}; "
                f"border: 1px solid {C.BORDER_NRM}; border-radius: 4px;"
            )
            lay = QVBoxLayout(frame)
            lay.setContentsMargins(8, 6, 8, 6)
            lay.setSpacing(3)

            header = QWidget(frame)
            header_l = QHBoxLayout(header)
            header_l.setContentsMargins(0, 0, 0, 0)
            badge = QLabel(str(step.number), header)
            badge.setStyleSheet(
                f"color: {C.BG_CARD}; background: {C.NEON_CYAN}; "
                f"border-radius: 9px; font: bold 11px {C.FONT_UI_FAMILY}; "
                "min-width: 18px; max-width: 18px; qproperty-alignment: AlignCenter;"
            )
            header_l.addWidget(badge)
            title = QLabel(step.title, header)
            title.setObjectName("policy_step_title")
            title.setStyleSheet(
                f"color: {C.NEON_CYAN}; "
                f"font: bold 11px {C.FONT_UI_FAMILY};"
            )
            title.setWordWrap(True)
            header_l.addWidget(title, stretch=1)
            lay.addWidget(header)

            hint = QLabel(step.hint, frame)
            hint.setObjectName("policy_step_hint")
            hint.setStyleSheet(
                f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY};"
            )
            hint.setWordWrap(True)
            lay.addWidget(hint)

            box = _read_only_block("\n".join(step.lines), height=82)
            box.setObjectName("policy_step_cli")
            lay.addWidget(box)
            self._host_l.addWidget(frame)


class _PolicyConfigPanel(QWidget):
    """Configuração editável da cadeia ``traffic policy``.

    Os nomes de classifier/behavior/policy e a ação do behavior são
    editáveis e têm preview CLI ao vivo. ACL e interface/direção vêm do
    formulário anterior e aparecem como campos comuns somente-leitura —
    **sem** qualquer rótulo de herança na interface (o operador vê só o
    valor já preenchido).
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("policy_config_panel")
        self._on_error = on_error
        self._acl_number = ACL_BLOCK_RANGE[0]
        self._suggested = suggested_chain("BLOQ", self._acl_number)
        self._entries: dict[str, QLineEdit] = {}
        self._restore_buttons: dict[str, QPushButton] = {}
        self._acl_box: QLineEdit | None = None
        self._iface_box: QLineEdit | None = None
        self._dir_box: QLineEdit | None = None
        self._action_cb: QComboBox | None = None
        self._preview: QPlainTextEdit | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        title = QLabel("Configurar cadeia traffic policy")
        title.setStyleSheet(
            f"color: {C.NEON_AMBER}; font: 12px {C.FONT_UI_FAMILY}; bold;"
        )
        root.addWidget(title)
        hint = QLabel(
            "Os nomes abaixo são seus: edite-os e veja o CLI ao vivo. "
            "A ACL e a interface já vêm do formulário anterior."
        )
        hint.setStyleSheet(f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY};")
        hint.setWordWrap(True)
        root.addWidget(hint)

        for key, label in (
            ("classifier", "Classifier:"),
            ("behavior", "Behavior:"),
            ("policy", "Policy:"),
        ):
            row = QWidget(self)
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.addWidget(_style_label(label))
            entry = _style_input()
            entry.setObjectName(f"chain_{key}")
            entry.textChanged.connect(lambda _t, e=entry: _clear_invalid(e))
            entry.textChanged.connect(lambda _t: self._refresh_preview())
            self._entries[key] = entry
            row_l.addWidget(entry, stretch=1)
            restore = _button("↺ sugerido", C.FG_DIM)
            restore.setToolTip(f"Restaurar o nome sugerido de {key}.")
            restore.clicked.connect(
                lambda _checked=False, k=key: self._restore_field(k)
            )
            self._restore_buttons[key] = restore
            row_l.addWidget(restore)
            root.addWidget(row)

        action_row = QWidget(self)
        action_l = QHBoxLayout(action_row)
        action_l.setContentsMargins(0, 0, 0, 0)
        action_l.addWidget(_style_label("Ação do behavior:"))
        self._action_cb = _style_combo()
        self._action_cb.setObjectName("chain_action")
        self._action_cb.addItems(list(BEHAVIOR_ACTIONS))
        self._action_cb.currentTextChanged.connect(
            lambda _t: self._refresh_preview()
        )
        action_l.addWidget(self._action_cb, stretch=1)
        root.addWidget(action_row)

        # Campos derivados: somente-leitura, sem rótulo "herdado".
        for label, name, attr in (
            ("Número da ACL:", "chain_acl", "_acl_box"),
            ("Interface:", "chain_interface", "_iface_box"),
            ("Direção:", "chain_direction", "_dir_box"),
        ):
            row = QWidget(self)
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.addWidget(_style_label(label))
            box = _style_input()
            box.setObjectName(name)
            box.setReadOnly(True)
            row_l.addWidget(box, stretch=1)
            setattr(self, attr, box)
            root.addWidget(row)

        preview_header = QLabel("BLOCO DA CADEIA (atualizado enquanto você edita)")
        preview_header.setStyleSheet(
            f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY}; bold;"
        )
        root.addWidget(preview_header)
        self._preview = _read_only_block("", height=140)
        self._preview.setObjectName("chain_preview")
        root.addWidget(self._preview)

        bar = QWidget(self)
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)
        restore_all = _button("↺ Restaurar sugeridos", C.NEON_PURP)
        restore_all.clicked.connect(
            lambda _checked=False: self._restore_all()
        )
        bar_l.addWidget(restore_all)
        bar_l.addStretch()
        root.addWidget(bar)

    # ── API ──────────────────────────────────────────────────────────
    def configure(
        self,
        chain: TrafficPolicyChain | None,
        acl_number: int,
        interface: str,
        direction: str,
        *,
        prefix: str = "BLOQ",
    ) -> None:
        """Preenche o painel ao entrar na etapa (valores atuais/sugeridos)."""
        self._suggested = suggested_chain(prefix, acl_number)
        effective = chain if chain is not None else self._suggested
        self._acl_number = acl_number
        self._entries["classifier"].setText(effective.classifier)
        self._entries["behavior"].setText(effective.behavior)
        self._entries["policy"].setText(effective.policy)
        if self._action_cb is not None:
            self._action_cb.setCurrentText(effective.action)
        if self._acl_box is not None:
            self._acl_box.setText(str(acl_number))
        if self._iface_box is not None:
            self._iface_box.setText(interface)
        if self._dir_box is not None:
            self._dir_box.setText(direction)
        for entry in self._entries.values():
            _clear_invalid(entry)
        self._refresh_preview()

    def values(self) -> TrafficPolicyChain:
        """Cadeia com os nomes digitados (ainda não validados)."""
        return TrafficPolicyChain(
            classifier=self._entries["classifier"].text().strip(),
            behavior=self._entries["behavior"].text().strip(),
            policy=self._entries["policy"].text().strip(),
            action=(
                self._action_cb.currentText()
                if self._action_cb is not None
                else "permit"
            ),
        )

    def validate(self) -> bool:
        """Valida os nomes com a regra canônica do formulário de ACL."""
        ok = True
        for key, spec_key in (
            ("classifier", "classifier_name"),
            ("behavior", "behavior_name"),
            ("policy", "policy_name"),
        ):
            entry = self._entries[key]
            try:
                require_field(ACL_FORM_SPEC, spec_key).validate(entry.text())
                _clear_invalid(entry)
            except SdnValidationError as exc:
                _mark_invalid(entry)
                ok = False
                if self._on_error is not None:
                    self._on_error(str(exc))
        return ok

    def _restore_field(self, key: str) -> None:
        suggested = {
            "classifier": self._suggested.classifier,
            "behavior": self._suggested.behavior,
            "policy": self._suggested.policy,
        }[key]
        self._entries[key].setText(suggested)

    def _restore_all(self) -> None:
        for key in ("classifier", "behavior", "policy"):
            self._restore_field(key)
        if self._action_cb is not None:
            self._action_cb.setCurrentText(self._suggested.action)

    def _refresh_preview(self) -> None:
        if self._preview is None:
            return
        lines, _anchors = render_chain(self.values(), str(self._acl_number))
        self._preview.setPlainText("\n".join(lines))
