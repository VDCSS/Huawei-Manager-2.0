"""Modal "Bloquear Internet" — perfil padrão de bloqueio por device.

Sem perfil → formulário de criação. Com perfil → 3 ações, com o
primeiro botão **dinâmico**: ``Aplicar regra`` quando a regra ainda
não está na interface, ``Desaplicar regra`` quando está.

Não fala com o device: coleta/valida e devolve um
:class:`BlockInternetDecision`; a execução fica nos handlers da aba.
"""
from __future__ import annotations

from collections.abc import Sequence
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
    QPlainTextEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as C
from huawei_manager.exceptions import SdnValidationError
from huawei_manager.services.acl_presets import (
    ACL_BLOCK_RANGE,
    AclBlockProfile,
    validate_profile,
)
from huawei_manager.services.block_cli import (
    PolicyStep,
    delete_chain_lines,
    policy_steps,
    preview_lines,
    suggested_chain,
    update_chain_lines,
)
from huawei_manager.services.traffic_policy import (
    TrafficPolicyChain,
)
from huawei_manager.widgets.block_shared import (
    _button,
    _clear_invalid,
    _mark_invalid,
    _param_grid,
    _PolicyConfigPanel,
    _PolicyStepsPanel,
    _read_only_block,
    _style_combo,
    _style_input,
    _style_label,
)


@dataclass(frozen=True)
class BlockInternetDecision:
    """Resultado confirmado do :class:`BlockInternetDialog`.

    Attributes:
        action: ``apply`` | ``unapply`` | ``delete``.
        profile: perfil validado (parâmetros da ACL padrão).
        save: persistir na startup-config (D3 — só se ``True``).
        chain: cadeia configurada (nomes editados pelo operador).
        config_action: ``""`` (fluxo normal), ``save`` (só salvar a
            configuração da cadeia), ``update`` (trocar no device) ou
            ``delete`` (remover cadeia, preservando a ACL).
    """

    action: str
    profile: AclBlockProfile
    save: bool
    chain: TrafficPolicyChain | None = None
    config_action: str = ""


class BlockInternetDialog(QDialog):
    """Modal "Bloquear Internet" — criação/gerência do perfil por device.

    Args:
        parent: widget pai.
        profile: perfil existente do device (``None`` = 1ª vez).
        applied: estado do binding **detectado** no device (ou cache).
        applied_source: ``"device"`` (consulta real) ou ``"cache"``
            (MOCK/offline) — exibido ao operador para não vender certeza.
        can_save: o papel atual permite salvar na startup-config (admin).
    """

    #: Páginas do QStackedWidget.
    _PAGE_FORM = 0
    _PAGE_MANAGE = 1
    _PAGE_CONFIG = 2
    _PAGE_STEPS = 3
    _PAGE_REVIEW = 4

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        profile: AclBlockProfile | None = None,
        applied: bool = False,
        applied_source: str = "cache",
        can_save: bool = True,
        chain: TrafficPolicyChain | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self._applied = applied
        self._applied_source = applied_source
        self._can_save = can_save
        self._decision: BlockInternetDecision | None = None
        self._action: str = "apply"
        self._chain = chain
        self._decision_chain: TrafficPolicyChain | None = chain
        self._config_action: str = ""
        self._config_panel: _PolicyConfigPanel | None = None
        self._config_back_page = (
            self._PAGE_MANAGE if profile is not None else self._PAGE_FORM
        )
        self._steps_back_page = self._config_back_page
        self._review_back_page = self._config_back_page
        self._entries: dict[str, QLineEdit] = {}
        self._direction_cb: QComboBox | None = None
        self._save_chk: QCheckBox | None = None
        self._cli_box: QPlainTextEdit | None = None
        self._summary_box: QFrame | None = None
        self._steps_panel: _PolicyStepsPanel | None = None
        #: Chave do device na criação (perfil ainda não existe).
        self._device_key_override: str = ""
        #: Perfil validado em espera (preenchido antes da revisão).
        self._pending_profile: AclBlockProfile | None = None
        #: Widgets da página de revisão (criados em ``_build_review_page``).
        self._review_title: QLabel = QLabel()
        self._review_grid: QFrame = QFrame()

        self._build_ui()
        self.setModal(True)

    # ── UI ──────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        creating = self._profile is None
        self.setWindowTitle(
            "Bloquear Internet — nova regra"
            if creating
            else "Bloquear Internet — regra existente"
        )
        self.setMinimumSize(560, 520)
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint
        )
        self.setStyleSheet(f"background: {C.BG_CARD};")

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 12)

        self._stack = QStackedWidget(self)
        root.addWidget(self._stack)

        self._stack.addWidget(self._build_form_page())
        self._stack.addWidget(self._build_manage_page())
        self._stack.addWidget(self._build_config_page())
        self._stack.addWidget(self._build_steps_page())
        self._stack.addWidget(self._build_review_page())

        self._stack.setCurrentIndex(
            self._PAGE_MANAGE if self._profile is not None else self._PAGE_FORM
        )

    def _build_form_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        intro = QLabel(
            "Informe os parâmetros da ACL padrão de bloqueio deste device. "
            "Ela será criada uma única vez e reutilizada nas próximas vezes."
        )
        intro.setStyleSheet(f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY};")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        fields: list[tuple[str, str, str]] = [
            ("acl_name", "Nome da ACL:", "bloqueio-padrão"),
            ("acl_number", "Número da ACL:", str(ACL_BLOCK_RANGE[0])),
            ("destination_ip", "IP de destino:", "203.0.113.10"),
            ("destination_mask", "Máscara destino:", "0.0.0.0"),  # nosec B104 — placeholder de UI, não bind
            ("interface", "Interface:", "GigabitEthernet0/0/0"),
        ]
        for key, label, default in fields:
            row = QWidget(page)
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.addWidget(_style_label(label))
            entry = _style_input(default)
            entry.setText(default)
            entry.textChanged.connect(lambda _t, e=entry: _clear_invalid(e))
            self._entries[key] = entry
            row_l.addWidget(entry, stretch=1)
            lay.addWidget(row)

        # Direção
        dir_row = QWidget(page)
        dir_l = QHBoxLayout(dir_row)
        dir_l.setContentsMargins(0, 0, 0, 0)
        dir_l.addWidget(_style_label("Direção:"))
        self._direction_cb = _style_combo()
        self._direction_cb.addItems(["outbound", "inbound"])
        dir_l.addWidget(self._direction_cb, stretch=1)
        lay.addWidget(dir_row)

        hint = QLabel(
            "IP de destino = host alvo do bloqueio (máscara 0.0.0.0 = "
            "host único). Direção outbound bloqueia a saída para a WAN."
        )
        hint.setStyleSheet(f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY};")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        lay.addStretch()

        bar = QWidget(page)
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)
        review_btn = _button("Revisar…", C.NEON_CYAN)
        review_btn.clicked.connect(self._on_review_from_form)
        bar_l.addWidget(review_btn)
        bar_l.addSpacing(8)
        cancel_btn = _button("Cancelar", C.NEON_PURP)
        cancel_btn.clicked.connect(self.reject)
        bar_l.addWidget(cancel_btn)
        bar_l.addStretch()
        lay.addWidget(bar)
        return page

    def _build_manage_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        title = QLabel("Regra de bloqueio já criada para este device")
        title.setStyleSheet(
            f"color: {C.NEON_AMBER}; font: 12px {C.FONT_UI_FAMILY}; bold;"
        )
        lay.addWidget(title)

        self._summary_box = _param_grid(self._summary_rows())
        lay.addWidget(self._summary_box)

        state = self._state_text()
        state_lbl = QLabel(state)
        color = C.NEON_CYAN if self._applied else C.FG_DIM
        state_lbl.setStyleSheet(
            f"color: {color}; font: 11px {C.FONT_UI_FAMILY};"
        )
        state_lbl.setWordWrap(True)
        lay.addWidget(state_lbl)

        if self._applied_source != "device":
            warn = QLabel(
                "aviso Estado estimado (modo MOCK/offline) — não foi possível "
                "consultar o device agora."
            )
            warn.setStyleSheet(
                f"color: {C.NEON_AMBER}; font: 10px {C.FONT_UI_FAMILY};"
            )
            warn.setWordWrap(True)
            lay.addWidget(warn)

        lay.addStretch()

        # ── 3 ações ────────────────────────────────────────────────
        bar = QWidget(page)
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)

        # Dinâmico: aplicar ⇄ desaplicar conforme o binding na interface.
        if self._applied:
            toggle = _button("Desaplicar regra", C.NEON_AMBER)
            self._action = "unapply"
        else:
            toggle = _button("Aplicar regra", C.NEON_CYAN)
            self._action = "apply"
        toggle.clicked.connect(
            lambda: self._goto_steps(self._action)
        )
        bar_l.addWidget(toggle)

        edit_btn = _button("Editar e salvar/enviar", C.NEON_CYAN)
        edit_btn.clicked.connect(
            lambda: self._stack.setCurrentIndex(self._PAGE_FORM)
        )
        bar_l.addWidget(edit_btn)

        chain_edit = _button("Editar cadeia", C.NEON_AMBER)
        chain_edit.clicked.connect(
            lambda: self._goto_config("save", back_page=self._PAGE_MANAGE)
        )
        bar_l.addWidget(chain_edit)
        chain_update = _button("Atualizar cadeia", C.NEON_AMBER)
        chain_update.clicked.connect(
            lambda: self._goto_config("update", back_page=self._PAGE_MANAGE)
        )
        bar_l.addWidget(chain_update)
        chain_delete = _button("Excluir cadeia", C.NEON_RED)
        chain_delete.clicked.connect(self._delete_chain_from_manage)
        bar_l.addWidget(chain_delete)

        del_btn = _button("Apagar regra", C.NEON_RED)
        del_btn.clicked.connect(lambda: self._goto_steps("delete"))
        bar_l.addWidget(del_btn)

        bar_l.addStretch()
        lay.addWidget(bar)

        cancel_btn = _button("Cancelar", C.NEON_PURP)
        cancel_btn.clicked.connect(self.reject)
        lay.addWidget(cancel_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        return page

    def _build_config_page(self) -> QWidget:
        """Nomes/editáveis da cadeia + preview, antes da revisão (D4)."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._config_panel = _PolicyConfigPanel(page, on_error=self._show_error)
        lay.addWidget(self._config_panel, stretch=1)

        bar = QWidget(page)
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)
        back = _button("← Voltar", C.NEON_PURP)
        back.clicked.connect(self._go_back_from_config)
        bar_l.addWidget(back)
        bar_l.addSpacing(8)
        review_btn = _button("Avançar p/ revisão →", C.NEON_CYAN)
        review_btn.clicked.connect(self._advance_from_config)
        bar_l.addWidget(review_btn)
        bar_l.addSpacing(8)
        cancel = _button("Cancelar", C.NEON_PURP)
        cancel.clicked.connect(self.reject)
        bar_l.addWidget(cancel)
        bar_l.addStretch()
        lay.addWidget(bar)
        return page

    def _build_steps_page(self) -> QWidget:
        """Etapa visual da cadeia traffic policy (antes da revisão)."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._steps_panel = _PolicyStepsPanel(page)
        lay.addWidget(self._steps_panel, stretch=1)

        bar = QWidget(page)
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)
        back = _button("← Voltar", C.NEON_PURP)
        back.clicked.connect(self._go_back_from_steps)
        bar_l.addWidget(back)
        bar_l.addSpacing(8)
        next_btn = _button("Avançar p/ revisão →", C.NEON_CYAN)
        next_btn.clicked.connect(self._goto_review_from_steps)
        bar_l.addWidget(next_btn)
        bar_l.addSpacing(8)
        cancel = _button("Cancelar", C.NEON_PURP)
        cancel.clicked.connect(self.reject)
        bar_l.addWidget(cancel)
        bar_l.addStretch()
        lay.addWidget(bar)
        return page

    def _build_review_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._review_title = QLabel("Revisão")
        self._review_title.setStyleSheet(
            f"color: {C.NEON_AMBER}; font: 12px {C.FONT_UI_FAMILY}; bold;"
        )
        lay.addWidget(self._review_title)

        header = QLabel("Parâmetros selecionados")
        header.setStyleSheet(
            f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY}; bold;"
        )
        lay.addWidget(header)
        self._review_grid = _param_grid([])
        lay.addWidget(self._review_grid)

        cli_header = QLabel("BLOCO QUE SERÁ ENVIADO AO DEVICE")
        cli_header.setStyleSheet(
            f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY}; bold;"
        )
        lay.addWidget(cli_header)
        self._cli_box = _read_only_block("", height=170)
        lay.addWidget(self._cli_box)

        self._save_chk = QCheckBox(
            "Salvar na startup-config (persistir após reboot)", page
        )
        self._save_chk.setChecked(False)
        self._save_chk.setEnabled(self._can_save)
        self._save_chk.setStyleSheet(
            f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY};"
        )
        if not self._can_save:
            self._save_chk.setToolTip(
                "Exige papel admin para persistir no device."
            )
        lay.addWidget(self._save_chk)

        bar = QWidget(page)
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)
        back_btn = _button("← Voltar", C.NEON_PURP)
        back_btn.clicked.connect(self._go_back_from_review)
        bar_l.addWidget(back_btn)
        bar_l.addSpacing(8)
        send_btn = _button("Salvar/Enviar", C.NEON_CYAN)
        send_btn.clicked.connect(self._on_confirm)
        bar_l.addWidget(send_btn)
        bar_l.addStretch()
        lay.addWidget(bar)
        return page

    # ── Dados / ações ───────────────────────────────────────────────
    def _summary_rows(self) -> list[tuple[str, str]]:
        p = self._profile
        if p is None:
            return []
        return [
            ("Nome da ACL", p.acl_name),
            ("Número da ACL", str(p.acl_number)),
            ("IP de destino", p.destination_ip),
            ("Máscara destino", p.destination_mask),
            ("Interface", p.interface),
            ("Direção", p.direction),
        ]

    def _state_text(self) -> str:
        if self._applied:
            return (
                "Estado: APLICADA na interface — o botão oferece "
                "'Desaplicar regra' (a ACL permanece no device)."
            )
        return (
            "Estado: criada, mas AINDA NÃO aplicada na interface — o botão "
            "oferece 'Aplicar regra'."
        )

    def _validate_form(self) -> AclBlockProfile | None:
        """Valida campo a campo, pintando de vermelho o que falhar."""
        bad = False
        for key, entry in self._entries.items():
            if key == "acl_number":
                try:
                    num = int(entry.text().strip() or "0")
                    low, high = ACL_BLOCK_RANGE
                    if not low <= num <= high:
                        raise ValueError
                except ValueError:
                    _mark_invalid(entry)
                    bad = True
                    continue
            if not entry.text().strip():
                _mark_invalid(entry)
                bad = True
        if bad:
            return None

        device_key = (
            self._profile.device_key
            if self._profile is not None
            else self._device_key_override or ""
        )
        if not device_key:
            return None
        direction = (
            self._direction_cb.currentText()
            if self._direction_cb is not None
            else "outbound"
        )
        raw = AclBlockProfile(
            device_key=device_key,
            acl_name=self._entries["acl_name"].text().strip(),
            acl_number=int(self._entries["acl_number"].text().strip()),
            destination_ip=self._entries["destination_ip"].text().strip(),
            destination_mask=self._entries["destination_mask"].text().strip(),
            interface=self._entries["interface"].text().strip(),
            direction=direction,
            created_from_snapshot=(
                self._profile.created_from_snapshot
                if self._profile is not None
                else False
            ),
            applied=self._applied,
        )
        try:
            return validate_profile(raw)
        except SdnValidationError as exc:
            msg = str(exc)
            # Pinta o campo culpado quando dá para identificar.
            for entry in self._entries.values():
                if entry.text().strip() and entry.text().strip() in msg:
                    _mark_invalid(entry)
                    break
            self._show_error(msg)
            return None

    def _show_error(self, message: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.warning(self, "Bloquear Internet", message)

    def _on_review_from_form(self) -> None:
        profile = self._validate_form()
        if profile is None:
            return
        self._pending_profile = profile
        self._goto_config("", back_page=self._PAGE_FORM)

    def _goto_config(
        self,
        config_action: str,
        *,
        back_page: int,
        chain: TrafficPolicyChain | None = None,
    ) -> None:
        """Abre a configuração da cadeia com os valores atuais/sugeridos."""
        profile = self._pending_profile or self._profile
        if profile is None:
            return
        self._pending_profile = profile
        self._config_action = config_action
        self._config_back_page = back_page
        if self._config_panel is not None:
            self._config_panel.configure(
                chain if chain is not None else self._chain,
                profile.acl_number,
                profile.interface,
                profile.direction,
                prefix="BLOQ",
            )
        self._stack.setCurrentIndex(self._PAGE_CONFIG)

    def _go_back_from_config(self) -> None:
        self._stack.setCurrentIndex(self._config_back_page)

    def _advance_from_config(self) -> None:
        """Valida a cadeia e segue direto para a revisão (D4)."""
        if self._config_panel is None or not self._config_panel.validate():
            return
        chain = self._config_panel.values()
        self._decision_chain = chain
        if (self._pending_profile or self._profile) is None:
            return
        self._goto_review(
            self._action,
            chain=chain,
            back_page=self._PAGE_CONFIG,
        )

    def _delete_chain_from_manage(self) -> None:
        """Exclui só a cadeia salva — a ACL permanece no device."""
        profile = self._profile
        if profile is None:
            return
        old = self._chain or suggested_chain("BLOQ", profile.acl_number)
        lines = delete_chain_lines(
            old,
            interface=profile.interface,
            direction=profile.direction,
            preexisting=profile.created_from_snapshot,
        )
        self._action = "unapply"
        self._decision_chain = old
        self._goto_steps(
            self._action,
            chain=old,
            config_action="delete",
            lines_override=lines,
            back_page=self._PAGE_MANAGE,
        )

    def _goto_steps(
        self,
        action: str,
        *,
        chain: TrafficPolicyChain | None = None,
        config_action: str = "",
        lines_override: Sequence[str] | None = None,
        back_page: int | None = None,
    ) -> None:
        """Mostra o passo a passo da cadeia para a ação escolhida."""
        profile = self._pending_profile or self._profile
        if profile is None:
            return
        effective = (
            chain
            or self._decision_chain
            or self._chain
            or suggested_chain("BLOQ", profile.acl_number)
        )
        try:
            if lines_override is not None:
                steps: Sequence[PolicyStep] = (
                    PolicyStep(
                        1,
                        "Cadeia traffic policy",
                        "Comandos exatos para a operação escolhida.",
                        tuple(lines_override),
                    ),
                )
            else:
                steps = policy_steps(profile, action, chain=effective)
        except SdnValidationError as exc:
            self._show_error(str(exc))
            return
        self._action = action
        self._config_action = config_action
        self._decision_chain = effective
        self._pending_profile = profile
        if back_page is not None:
            self._steps_back_page = back_page
        if self._steps_panel is not None:
            self._steps_panel.set_steps(steps)
        self._stack.setCurrentIndex(self._PAGE_STEPS)

    def _goto_review_from_steps(self) -> None:
        self._goto_review(
            self._action,
            chain=self._decision_chain,
            back_page=self._PAGE_STEPS,
        )

    def _go_back_from_steps(self) -> None:
        self._stack.setCurrentIndex(self._steps_back_page)

    def _goto_review(
        self,
        action: str,
        *,
        chain: TrafficPolicyChain | None = None,
        back_page: int | None = None,
    ) -> None:
        profile = self._pending_profile or self._profile
        if profile is None:
            return
        effective = (
            chain
            or self._decision_chain
            or self._chain
            or suggested_chain("BLOQ", profile.acl_number)
        )
        self._action = action
        self._decision_chain = effective
        self._pending_profile = profile
        if back_page is not None:
            self._review_back_page = back_page

        labels = {
            "apply": "Aplicar regra (criar/alterar ACL e fixar na interface)",
            "unapply": "Desaplicar regra (remover só o binding — ACL fica)",
            "delete": "Apagar regra (remover binding e, se nossa, a ACL)",
            "update": "Atualizar cadeia traffic policy",
        }
        title = labels[action]
        if self._config_action == "save":
            title = "Salvar configuração da cadeia traffic policy"
        elif self._config_action == "delete":
            title = "Excluir cadeia traffic policy (a ACL permanece)"
        self._review_title.setText(f"Revisão — {title}")

        # Reconstroi a grade de parâmetros.
        old = self._review_grid
        rows = self._summary_rows_for(profile, action)
        rows.extend(
            [
                ("Classifier", effective.classifier),
                ("Behavior", effective.behavior),
                ("Policy", effective.policy),
                ("Ação do behavior", effective.action),
            ]
        )
        new_grid = _param_grid(rows)
        self._layout_replace(old, new_grid)
        self._review_grid = new_grid

        try:
            if self._config_action == "update":
                base = self._chain or suggested_chain(
                    "BLOQ", profile.acl_number
                )
                lines = update_chain_lines(
                    base,
                    effective,
                    acl_number=profile.acl_number,
                    interface=profile.interface,
                    direction=profile.direction,
                    preexisting=profile.created_from_snapshot,
                )
            elif self._config_action == "delete":
                base = self._chain or suggested_chain(
                    "BLOQ", profile.acl_number
                )
                lines = delete_chain_lines(
                    base,
                    interface=profile.interface,
                    direction=profile.direction,
                    preexisting=profile.created_from_snapshot,
                )
            else:
                lines = preview_lines(
                    profile, action, chain=effective
                )
        except SdnValidationError as exc:
            self._show_error(str(exc))
            return
        if self._cli_box is not None:
            self._cli_box.setPlainText("\n".join(lines))

        if self._save_chk is not None:
            self._save_chk.setChecked(False)

        self._stack.setCurrentIndex(self._PAGE_REVIEW)

    def _summary_rows_for(
        self, profile: AclBlockProfile, action: str
    ) -> list[tuple[str, str]]:
        rows = [
            ("Ação", action),
            ("Nome da ACL", profile.acl_name),
            ("Número da ACL", str(profile.acl_number)),
            ("IP de destino", profile.destination_ip),
            ("Máscara destino", profile.destination_mask),
            ("Interface", profile.interface),
            ("Direção", profile.direction),
            (
                "ACL pré-existente no device",
                "sim (será preservada)"
                if profile.created_from_snapshot
                else "não (será removida no apagar)",
            ),
        ]
        return rows

    def _layout_replace(self, old: QWidget, new: QWidget) -> None:
        """Troca um widget por outro mantendo a posição no layout."""
        parent_widget = old.parentWidget()
        if parent_widget is None:
            return
        parent_layout = parent_widget.layout()
        if not isinstance(parent_layout, QVBoxLayout):
            return
        index = parent_layout.indexOf(old)
        if index < 0:
            return
        parent_layout.removeWidget(old)
        old.deleteLater()
        parent_layout.insertWidget(index, new)

    def _go_back_from_review(self) -> None:
        self._stack.setCurrentIndex(self._review_back_page)

    def _on_confirm(self) -> None:
        """Só é alcançável a partir da página de revisão (D4)."""
        if self._stack.currentIndex() != self._PAGE_REVIEW:
            return
        profile = self._pending_profile or self._profile
        if profile is None:
            return
        save = bool(self._save_chk.isChecked()) if self._save_chk else False
        self._decision = BlockInternetDecision(
            action=self._action,
            profile=profile,
            save=save,
            chain=self._decision_chain,
            config_action=self._config_action,
        )
        self.accept()

    def set_device_key(self, key: str) -> None:
        """Define a chave do device na criação (antes de exec())."""
        self._device_key_override = key

    def get_decision(self) -> BlockInternetDecision:
        """Decisão confirmada.

        Raises:
            RuntimeError: chamado antes de ``exec()`` ou com diálogo
                rejeitado.
        """
        if self.result() != QDialog.DialogCode.Accepted:
            raise RuntimeError(
                "get_decision() chamado antes de exec() ou diálogo rejeitado."
            )
        if self._decision is None:
            raise RuntimeError("decisão ausente após aceitação.")
        return self._decision

