"""Modal "Bloquear site" — assistente de 4 etapas.

Estratégia → destinos → aplicação → **revisão obrigatória** (D4).
A decisão só é produzida na revisão: não existe atalho para
``accept()`` sem passar por ela.

Não fala com o device: coleta/valida e devolve um
:class:`BlockSiteDecision`; a execução fica nos handlers da aba.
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
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as C
from huawei_manager.exceptions import SdnValidationError
from huawei_manager.services.acl_presets import (
    ACL_BLOCK_RANGE,
)
from huawei_manager.services.block_cli import (
    PolicyStep,
    delete_chain_lines,
    parse_destination,
    preview_site_lines,
    resolve_destinations,
    site_policy_steps,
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
class BlockSiteDecision:
    """Resultado confirmado do :class:`BlockSiteDialog`.

    Attributes:
        strategy: ``deny-list`` ou ``all-except``.
        acl_number: número da ACL (3000–3999).
        interface / direction: binding do traffic-filter.
        destinations: destinos como digitados pelo operador.
        resolved: pares ``(ip, wildcard)`` já resolvidos (DNS dos
            domínios aplicado) — o handler não precisa de rede.
        save: persistir na startup-config (D3 — só se ``True``).
        chain: cadeia configurada (nomes editados pelo operador).
        config_action: ``""``, ``save``, ``update`` ou ``delete`` — ver
            :class:`BlockInternetDecision`.
    """

    strategy: str
    acl_number: int
    interface: str
    direction: str
    destinations: tuple[str, ...]
    resolved: tuple[tuple[str, str], ...]
    save: bool
    chain: TrafficPolicyChain | None = None
    config_action: str = ""


class BlockSiteDialog(QDialog):
    """Modal "Bloquear site" — assistente de 4 etapas.

    Estratégia → destinos → aplicação → **revisão obrigatória** (D4).
    A decisão só é produzida na revisão: não existe atalho para
    ``accept()`` sem passar por ela.

    Args:
        parent: widget pai.
        can_save: o papel atual permite salvar na startup-config (admin).
        resolver: resolve um domínio em IPv4 — injetável em testes; por
            padrão usa o DNS do sistema (fail-closed se não resolver).
    """

    _PAGE_STRATEGY = 0
    _PAGE_DESTINATIONS = 1
    _PAGE_APPLICATION = 2
    _PAGE_CONFIG = 3
    _PAGE_STEPS = 4
    _PAGE_REVIEW = 5

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        can_save: bool = True,
        resolver: Callable[[str], Sequence[str]] | None = None,
        chain: TrafficPolicyChain | None = None,
    ) -> None:
        super().__init__(parent)
        self._can_save = can_save
        self._resolver = resolver
        self._chain = chain
        self._decision_chain: TrafficPolicyChain | None = chain
        self._config_action: str = ""
        self._config_panel: _PolicyConfigPanel | None = None
        self._config_back_page = self._PAGE_APPLICATION
        self._steps_back_page = self._PAGE_CONFIG
        self._review_back_page = self._PAGE_STEPS
        self._strategy = "deny-list"
        self._destinations: list[str] = []
        self._resolved: tuple[tuple[str, str], ...] = ()
        self._decision: BlockSiteDecision | None = None
        self._entries: dict[str, QLineEdit] = {}
        self._direction_cb: QComboBox | None = None
        self._save_chk: QCheckBox | None = None
        self._cli_box: QPlainTextEdit | None = None
        self._strategy_btns: dict[str, QPushButton] = {}
        self._dest_list: QListWidget | None = None
        self._dest_entry: QLineEdit | None = None
        self._steps_panel: _PolicyStepsPanel | None = None
        #: Dados já validados/resolvidos pela etapa anterior (evita 2º DNS).
        self._pending_review: (
            tuple[int, str, str, tuple[tuple[str, str], ...], list[str]] | None
        ) = None
        self._review_title: QLabel = QLabel()
        self._review_grid: QFrame = QFrame()

        self._build_ui()
        self.setModal(True)

    # ── UI ──────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self.setWindowTitle("Bloquear site")
        self.setMinimumSize(580, 540)
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint
        )
        self.setStyleSheet(f"background: {C.BG_CARD};")

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 12)

        self._stack = QStackedWidget(self)
        root.addWidget(self._stack)

        self._stack.addWidget(self._build_strategy_page())
        self._stack.addWidget(self._build_destinations_page())
        self._stack.addWidget(self._build_application_page())
        self._stack.addWidget(self._build_config_page())
        self._stack.addWidget(self._build_steps_page())
        self._stack.addWidget(self._build_review_page())
        self._stack.setCurrentIndex(self._PAGE_STRATEGY)

    def _build_strategy_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        intro = QLabel("Escolha a estratégia de bloqueio:")
        intro.setStyleSheet(
            f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY};"
        )
        lay.addWidget(intro)

        descriptions = {
            "deny-list": (
                "deny-list — bloquear apenas os destinos listados."
            ),
            "all-except": (
                "all-except — bloquear tudo, exceto os destinos listados."
            ),
        }
        for key in ("deny-list", "all-except"):
            btn = _button(key, C.NEON_CYAN)
            btn.setCheckable(True)
            btn.clicked.connect(
                lambda _checked=False, k=key: self._select_strategy(k)
            )
            self._strategy_btns[key] = btn
            lay.addWidget(btn)
            desc = QLabel(descriptions[key])
            desc.setStyleSheet(
                f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY};"
            )
            desc.setWordWrap(True)
            lay.addWidget(desc)
        self._refresh_strategy_style()

        lay.addStretch()
        lay.addWidget(
            self._nav_bar(
                back=None,
                next_label="Avançar →",
                next_slot=self._goto_destinations,
            )
        )
        return page

    def _build_destinations_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        intro = QLabel(
            "Adicione os destinos a bloquear: IPv4 (203.0.113.10), "
            "IPv4/máscara (10.1.2.0/24) ou domínio (example.com)."
        )
        intro.setStyleSheet(
            f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY};"
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        row = QWidget(page)
        row_l = QHBoxLayout(row)
        row_l.setContentsMargins(0, 0, 0, 0)
        self._dest_entry = QLineEdit()
        self._dest_entry.setPlaceholderText(
            "Digite o destino (IPv4[/máscara] ou domínio)"
        )
        self._dest_entry.setStyleSheet(
            f"background: {C.BG_INPUT}; color: {C.NEON_CYAN}; "
            f"border: 1px solid {C.BORDER_NRM}; border-radius: 3px; "
            f"padding: 4px 8px; font: 12px {C.FONT_UI_FAMILY};"
        )
        self._dest_entry.textChanged.connect(
            lambda _t: _clear_invalid(self._dest_entry)
            if self._dest_entry is not None
            else None
        )
        self._dest_entry.returnPressed.connect(self._add_destination)
        row_l.addWidget(self._dest_entry, stretch=1)
        add_btn = _button("Adicionar", C.NEON_CYAN)
        add_btn.clicked.connect(self._add_destination)
        row_l.addWidget(add_btn)
        lay.addWidget(row)

        self._dest_list = QListWidget()
        self._dest_list.setMinimumHeight(160)
        self._dest_list.setStyleSheet(
            f"background: {C.BG_INPUT}; color: {C.NEON_CYAN}; "
            f"border: 1px solid {C.BORDER_NRM}; border-radius: 3px; "
            f"font: 12px {C.FONT_UI_FAMILY};"
        )
        lay.addWidget(self._dest_list, stretch=1)

        remove_btn = _button("Remover selecionado", C.NEON_RED)
        remove_btn.clicked.connect(self._remove_destination)
        lay.addWidget(remove_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        lay.addStretch()
        lay.addWidget(
            self._nav_bar(
                back="← Voltar",
                back_slot=self._goto_strategy,
                next_label="Avançar →",
                next_slot=self._goto_application,
            )
        )
        return page

    def _build_application_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        intro = QLabel(
            "Onde a regra será aplicada (traffic-filter na interface):"
        )
        intro.setStyleSheet(
            f"color: {C.FG_DIM}; font: 11px {C.FONT_UI_FAMILY};"
        )
        lay.addWidget(intro)

        fields: list[tuple[str, str, str]] = [
            ("acl_number", "Número da ACL:", "3100"),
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

        dir_row = QWidget(page)
        dir_l = QHBoxLayout(dir_row)
        dir_l.setContentsMargins(0, 0, 0, 0)
        dir_l.addWidget(_style_label("Direção:"))
        self._direction_cb = _style_combo()
        self._direction_cb.addItems(["outbound", "inbound"])
        dir_l.addWidget(self._direction_cb, stretch=1)
        lay.addWidget(dir_row)

        hint = QLabel(
            "Direção outbound bloqueia a saída para a WAN; inbound, a "
            "chegada. ACL avançada usa número 3000–3999."
        )
        hint.setStyleSheet(
            f"color: {C.FG_DIM}; font: 10px {C.FONT_UI_FAMILY};"
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        if self._chain is not None:
            chain_bar = QWidget(page)
            chain_l = QHBoxLayout(chain_bar)
            chain_l.setContentsMargins(0, 0, 0, 0)
            chain_edit = _button("Editar cadeia", C.NEON_AMBER)
            chain_edit.clicked.connect(
                lambda: self._goto_config("save", chain=self._chain)
            )
            chain_l.addWidget(chain_edit)
            chain_update = _button("Atualizar cadeia", C.NEON_AMBER)
            chain_update.clicked.connect(
                lambda: self._goto_config("update", chain=self._chain)
            )
            chain_l.addWidget(chain_update)
            chain_delete = _button("Excluir cadeia", C.NEON_RED)
            chain_delete.clicked.connect(self._delete_chain_from_application)
            chain_l.addWidget(chain_delete)
            chain_l.addStretch()
            lay.addWidget(chain_bar)

        lay.addStretch()
        lay.addWidget(
            self._nav_bar(
                back="← Voltar",
                back_slot=self._goto_destinations,
                next_label="Avançar →",
                next_slot=self._goto_config_normal,
            )
        )
        return page

    def _build_config_page(self) -> QWidget:
        """Configuração editável da cadeia (comum às duas estratégias)."""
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
        lay.addWidget(
            self._nav_bar(
                back="← Voltar",
                back_slot=self._go_back_from_steps,
                next_label="Avançar p/ revisão →",
                next_slot=self._goto_review_from_steps,
            )
        )
        return page

    def _build_review_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._review_title.setText("Revisão — Bloquear site")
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
        bar_l.addSpacing(8)
        cancel_btn = _button("Cancelar", C.NEON_PURP)
        cancel_btn.clicked.connect(self.reject)
        bar_l.addWidget(cancel_btn)
        bar_l.addStretch()
        lay.addWidget(bar)
        return page

    def _nav_bar(
        self,
        *,
        back: str | None,
        next_label: str,
        next_slot: Callable[[], None],
        back_slot: Callable[[], None] | None = None,
    ) -> QWidget:
        """Barra padrão Voltar/Avançar/Cancelar das etapas intermediárias."""
        bar = QWidget()
        bar_l = QHBoxLayout(bar)
        bar_l.setContentsMargins(0, 0, 0, 0)
        if back is not None:
            back_btn = _button(back, C.NEON_PURP)
            back_btn.clicked.connect(
                back_slot if back_slot is not None else self.reject
            )
            bar_l.addWidget(back_btn)
            bar_l.addSpacing(8)
        next_btn = _button(next_label, C.NEON_CYAN)
        next_btn.clicked.connect(next_slot)
        bar_l.addWidget(next_btn)
        bar_l.addSpacing(8)
        cancel_btn = _button("Cancelar", C.NEON_PURP)
        cancel_btn.clicked.connect(self.reject)
        bar_l.addWidget(cancel_btn)
        bar_l.addStretch()
        return bar

    # ── Estratégia ──────────────────────────────────────────────────
    def _select_strategy(self, key: str) -> None:
        self._strategy = key
        self._refresh_strategy_style()

    def _refresh_strategy_style(self) -> None:
        for key, btn in self._strategy_btns.items():
            selected = key == self._strategy
            color = C.NEON_CYAN if selected else C.FG_DIM
            bg = C.BG_INPUT if selected else "transparent"
            border = 2 if selected else 1
            btn.setStyleSheet(
                f"background: {bg}; color: {color}; "
                f"border: {border}px solid {color}; border-radius: 3px; "
                f"padding: 8px 14px; text-align: left; "
                f"font: bold 12px {C.FONT_UI_FAMILY};"
            )
            btn.setChecked(selected)

    # ── Destinos ────────────────────────────────────────────────────
    def _add_destination(self) -> None:
        if self._dest_entry is None or self._dest_list is None:
            return
        raw = self._dest_entry.text().strip()
        try:
            parse_destination(raw)
        except SdnValidationError as exc:
            if self._dest_entry is not None:
                _mark_invalid(self._dest_entry)
            self._show_error(str(exc))
            return
        if raw in self._destinations:
            self._show_error(f"Destino duplicado: '{raw}'")
            return
        self._destinations.append(raw)
        self._dest_list.addItem(raw)
        self._dest_entry.clear()
        if self._dest_entry is not None:
            _clear_invalid(self._dest_entry)

    def _remove_destination(self) -> None:
        if self._dest_list is None:
            return
        row = self._dest_list.currentRow()
        if row < 0:
            return
        self._dest_list.takeItem(row)
        del self._destinations[row]

    # ── Navegação ───────────────────────────────────────────────────
    def _goto_strategy(self) -> None:
        self._stack.setCurrentIndex(self._PAGE_STRATEGY)

    def _goto_destinations(self) -> None:
        self._stack.setCurrentIndex(self._PAGE_DESTINATIONS)

    def _goto_application(self) -> None:
        if not self._destinations:
            self._show_error("Adicione ao menos um destino.")
            return
        self._pending_review = None
        self._stack.setCurrentIndex(self._PAGE_APPLICATION)

    def _goto_config_normal(self) -> None:
        """Fluxo sem cadeia salva: configura a cadeia antes dos passos."""
        if not self._validate_application():
            return
        self._pending_review = None
        self._config_action = ""
        self._goto_config("", chain=self._chain)

    def _goto_config(
        self,
        config_action: str,
        *,
        chain: TrafficPolicyChain | None = None,
    ) -> None:
        """Abre a configuração da cadeia com os valores atuais/sugeridos."""
        if not self._validate_application():
            return
        acl_raw = self._entries.get("acl_number")
        iface_raw = self._entries.get("interface")
        if acl_raw is None or iface_raw is None:
            return
        acl_number = int(acl_raw.text().strip())
        interface = iface_raw.text().strip()
        direction = (
            self._direction_cb.currentText()
            if self._direction_cb is not None
            else "outbound"
        )
        self._pending_review = None
        self._config_action = config_action
        self._config_back_page = self._PAGE_APPLICATION
        if self._config_panel is not None:
            self._config_panel.configure(
                chain if chain is not None else self._chain,
                acl_number,
                interface,
                direction,
                prefix="SITE",
            )
        self._stack.setCurrentIndex(self._PAGE_CONFIG)

    def _go_back_from_config(self) -> None:
        self._stack.setCurrentIndex(self._config_back_page)

    def _advance_from_config(self) -> None:
        """Valida a cadeia e segue direto para a revisão (D4)."""
        if self._config_panel is None or not self._config_panel.validate():
            return
        self._decision_chain = self._config_panel.values()
        self._pending_review = None
        self._review_back_page = self._PAGE_CONFIG
        self._goto_review()

    def _delete_chain_from_application(self) -> None:
        """Exclui a cadeia salva, mantendo a ACL e os destinos."""
        if self._chain is None or not self._validate_application():
            return
        self._config_action = "delete"
        self._decision_chain = self._chain
        self._pending_review = None
        self._steps_back_page = self._PAGE_APPLICATION
        self._goto_steps()

    def _chain_for(self, acl_number: int) -> TrafficPolicyChain:
        return (
            self._decision_chain
            or self._chain
            or suggested_chain("SITE", acl_number)
        )

    def _site_lines(
        self,
        acl_number: int,
        interface: str,
        direction: str,
        resolved: Sequence[tuple[str, str]],
        chain: TrafficPolicyChain,
    ) -> list[str]:
        """Linhas da revisão (cadeia customizada ou operação de ciclo de vida)."""
        if self._config_action == "update" and self._chain is not None:
            return update_chain_lines(
                self._chain,
                chain,
                acl_number=acl_number,
                interface=interface,
                direction=direction,
            )
        if self._config_action == "delete" and self._chain is not None:
            return delete_chain_lines(
                self._chain, interface=interface, direction=direction
            )
        return list(
            preview_site_lines(
                strategy=self._strategy,
                acl_number=acl_number,
                interface=interface,
                direction=direction,
                resolved=resolved,
                chain=chain,
            )
        )

    def _validate_application(self) -> bool:
        entry = self._entries.get("acl_number")
        if entry is not None:
            try:
                num = int(entry.text().strip() or "0")
                low, high = ACL_BLOCK_RANGE
                if not low <= num <= high:
                    raise ValueError
            except ValueError:
                _mark_invalid(entry)
                self._show_error(
                    f"Número da ACL deve estar entre "
                    f"{ACL_BLOCK_RANGE[0]} e {ACL_BLOCK_RANGE[1]}."
                )
                return False
        iface = self._entries.get("interface")
        if iface is not None and not iface.text().strip():
            _mark_invalid(iface)
            self._show_error("Informe a interface.")
            return False
        return True

    def _prepare_review(self) -> bool:
        """Valida, resolve DNS e monta a revisão; guarda os dados no cache.

        Não troca de página — chamado tanto pela etapa de passos quanto
        pela revisão (quando ainda não há cache).
        """
        if not self._validate_application():
            return False
        if not self._destinations:
            self._show_error("Adicione ao menos um destino.")
            return False
        acl_number = int(self._entries["acl_number"].text().strip())
        interface = self._entries["interface"].text().strip()
        direction = (
            self._direction_cb.currentText()
            if self._direction_cb is not None
            else "outbound"
        )
        try:
            resolved = resolve_destinations(
                self._destinations, self._resolver
            )
            chain = self._chain_for(acl_number)
            lines = self._site_lines(
                acl_number, interface, direction, resolved, chain
            )
        except SdnValidationError as exc:
            self._show_error(str(exc))
            return False

        self._resolved = resolved
        self._decision_chain = chain
        self._pending_review = (acl_number, interface, direction, resolved, lines)
        self._review_title.setText(
            f"Revisão — Bloquear site ({self._strategy})"
        )
        rows: list[tuple[str, str]] = [
            ("Estratégia", self._strategy),
            ("Destinos", ", ".join(self._destinations)),
            ("Destinos resolvidos", str(len(resolved))),
            ("Número da ACL", str(acl_number)),
            ("Interface", interface),
            ("Direção", direction),
            ("Classifier", chain.classifier),
            ("Behavior", chain.behavior),
            ("Policy", chain.policy),
            ("Ação do behavior", chain.action),
        ]
        new_grid = _param_grid(rows)
        self._layout_replace(self._review_grid, new_grid)
        self._review_grid = new_grid

        if self._cli_box is not None:
            self._cli_box.setPlainText("\n".join(lines))
        if self._save_chk is not None:
            self._save_chk.setChecked(False)
        return True

    def _goto_steps(self) -> None:
        """Mostra os passos da cadeia antes da revisão obrigatória."""
        if not self._prepare_review():
            return
        pending = self._pending_review
        if pending is None:
            return
        acl_number, interface, direction, resolved, lines = pending
        try:
            if self._config_action in ("update", "delete"):
                steps: Sequence[PolicyStep] = (
                    PolicyStep(
                        1,
                        "Cadeia traffic policy",
                        "Comandos exatos para a operação escolhida.",
                        tuple(lines),
                    ),
                )
            else:
                steps = site_policy_steps(
                    strategy=self._strategy,
                    acl_number=acl_number,
                    interface=interface,
                    direction=direction,
                    resolved=resolved,
                    chain=self._chain_for(acl_number),
                )
        except SdnValidationError as exc:
            self._show_error(str(exc))
            return
        if self._steps_panel is not None:
            self._steps_panel.set_steps(steps)
        self._stack.setCurrentIndex(self._PAGE_STEPS)

    def _go_back_from_steps(self) -> None:
        self._stack.setCurrentIndex(self._steps_back_page)

    def _goto_review_from_steps(self) -> None:
        self._review_back_page = self._PAGE_STEPS
        self._goto_review()

    def _go_back_from_review(self) -> None:
        self._stack.setCurrentIndex(self._review_back_page)

    def _goto_review(self) -> None:
        if self._pending_review is None and not self._prepare_review():
            return
        self._stack.setCurrentIndex(self._PAGE_REVIEW)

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

    # ── Confirmação ─────────────────────────────────────────────────
    def _show_error(self, message: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.warning(self, "Bloquear site", message)

    def _on_confirm(self) -> None:
        """Só é alcançável a partir da página de revisão (D4)."""
        if self._stack.currentIndex() != self._PAGE_REVIEW:
            return
        entry = self._entries.get("acl_number")
        iface = self._entries.get("interface")
        if entry is None or iface is None:
            return
        try:
            acl_number = int(entry.text().strip())
        except ValueError:
            return
        save = bool(self._save_chk.isChecked()) if self._save_chk else False
        self._decision = BlockSiteDecision(
            strategy=self._strategy,
            acl_number=acl_number,
            interface=iface.text().strip(),
            direction=(
                self._direction_cb.currentText()
                if self._direction_cb is not None
                else "outbound"
            ),
            destinations=tuple(self._destinations),
            resolved=self._resolved,
            save=save,
            chain=self._decision_chain,
            config_action=self._config_action,
        )
        self.accept()

    def get_decision(self) -> BlockSiteDecision:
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

