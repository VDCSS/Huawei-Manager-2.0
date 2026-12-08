"""Aba Gerência — módulo TabModule (Fase 1).

A View constrói widgets e reage a filtros; a execução fica em
:class:`MaintenanceHandlers` (injetado); o estado vive em
:class:`GerenciaState`. Tudo que a aba consome vem do
:class:`~huawei_manager.tabs._contract.TabContext` — nunca do App.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QSize, Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import huawei_manager.constants as C
from huawei_manager.tabs import _ui
from huawei_manager.tabs.gerencia.handlers import MaintenanceHandlers
from huawei_manager.tabs.gerencia.state import GerenciaState
from huawei_manager.widgets.icons import icon
from huawei_manager.widgets.neon_button import action_button
from huawei_manager.widgets.neon_entry import output_text

if TYPE_CHECKING:
    from collections.abc import Sequence

    from huawei_manager.agents import AgentFinding, AgentResult
    from huawei_manager.tabs._contract import TabContext

log = logging.getLogger("huawei.gerencia")

__all__ = ["GerenciaTab"]

_SEVERITY_RANK = {"error": 3, "warning": 2, "info": 1}
_SEVERITY_LABEL = {"error": "ERRO", "warning": "AVISO", "info": "INFO"}
_SEVERITY_COLOR = {"error": C.NEON_AMBER, "warning": C.NEON_MAG, "info": C.NEON_CYAN}

_PATH_ROLE = int(Qt.ItemDataRole.UserRole)
_LINE_ROLE = _PATH_ROLE + 1


def _agent_label(agent_id: str) -> str:
    """Label do registry para o id; fallback para o próprio id."""
    from huawei_manager.agents.registry import AGENTS

    for spec in AGENTS:
        if spec.id == agent_id:
            return spec.label
    return agent_id or "—"


class GerenciaTab:
    """Ciclo de vida da aba: ``build(ctx)`` → QWidget; ``dispose()`` limpa widgets."""

    def __init__(self) -> None:
        self.state = GerenciaState()
        self._ctx: TabContext | None = None
        self._handlers: MaintenanceHandlers | None = None

    # ── TabModule ────────────────────────────────────────────────────

    def build(self, ctx: TabContext) -> QWidget:
        self._ctx = ctx
        st = self.state
        self._handlers = MaintenanceHandlers(ctx, st, display=self._display_results)

        if ctx.role() == "user":
            p = _ui.page_frame("gerencia")
            _ui.page_title(p, "Acesso Restrito", C.NEON_AMBER)

            lbl = QLabel("Esta página é exclusiva para usuários Técnico ou Admin.", p)
            lbl.setStyleSheet(_ui.css_label(C.FG_DIM, "", 13))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay = _ui.page_layout(p)
            lay.addSpacing(40)
            lay.addWidget(lbl)
            lay.addSpacing(10)

            btn = action_button(p, "Autenticar como Técnico / Admin",
                                ctx.show_auth_dialog, C.NEON_PURP,
                                variant="outline")
            btn.setIcon(icon("i-key", C.NEON_PURP, 16))
            btn.setIconSize(QSize(16, 16))
            lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)
            return p

        p = _ui.page_frame("gerencia")
        lay = _ui.page_layout(p)
        _ui.page_title(p, "Gerência e Diagnóstico", C.NEON_MAG,
                       "Testes + Agentes + Setup")

        top = QWidget(p)
        top_layout = QGridLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(top)
        lay.addSpacing(12)

        self._build_toolbar(top, top_layout, ctx)

        # ── Resumo ──
        summary_frame = QFrame(p)
        summary_frame.setObjectName("gerenciaSummary")
        summary_frame.setStyleSheet(
            f"QFrame#gerenciaSummary {{ background: {C.BG_CODE};"
            f" border: 1px solid {C.BORDER_SOFT}; border-radius: 10px; }}")
        summary_layout = QHBoxLayout(summary_frame)
        summary_layout.setContentsMargins(14, 10, 14, 10)
        lay.addWidget(summary_frame)

        summary = QLabel("Nenhuma varredura executada ainda.", summary_frame)
        summary.setStyleSheet(_ui.css_label(C.FG_CODE, "", 11))
        st.summary = summary
        summary_layout.addWidget(summary)
        summary_layout.addStretch()

        # ── Filtros ──
        filter_frame = QFrame(p)
        filter_frame.setObjectName("gerenciaFilter")
        filter_frame.setStyleSheet(
            f"QFrame#gerenciaFilter {{ background: {C.BG_SURFACE_2};"
            f" border: 1px solid {C.BORDER_SOFT}; border-radius: 10px; }}")
        filter_layout = QHBoxLayout(filter_frame)
        filter_layout.setContentsMargins(20, 8, 20, 8)
        lay.addWidget(filter_frame)
        lay.addSpacing(8)

        self._build_filters(filter_frame, filter_layout)

        # ── Árvore de achados ──
        tree_frame = QFrame(p)
        tree_frame.setObjectName("gerenciaTree")
        tree_frame.setStyleSheet(
            f"QFrame#gerenciaTree {{ background: {C.BG_CARD};"
            f" border: 1px solid {C.BORDER_SOFT}; border-radius: 10px; }}")
        tree_layout = QVBoxLayout(tree_frame)
        tree_layout.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(tree_frame, stretch=1)
        lay.addSpacing(8)

        tree = QTreeWidget(tree_frame)
        tree.setColumnCount(6)
        tree.setHeaderLabels(["Severidade", "Novo", "Agente", "Arquivo:Linha", "Mensagem", "Sugestão"])
        tree.setRootIsDecorated(False)
        tree.setAlternatingRowColors(True)
        tree.setSelectionBehavior(QTreeWidget.SelectionBehavior.SelectRows)
        tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = tree.header()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        tree.setStyleSheet(f"""
            QTreeWidget {{
                background: transparent; color: {C.FG_CODE};
                border: none; font: 11px {C.FONT_MONO_FAMILY};
                selection-background-color: {C.BG_SURFACE_2};
                selection-color: {C.FG_MAIN};
            }}
            QHeaderView::section {{
                background: transparent; color: {C.FG_DIM};
                border: none; border-bottom: 1px solid {C.BORDER_SOFT};
                padding: 5px 6px; font: 600 10px {C.FONT_UI_FAMILY};
            }}
            QTreeWidget::item {{ padding: 3px 2px; }}
        """)
        tree.itemDoubleClicked.connect(self._open_item)
        tree.customContextMenuRequested.connect(self._copy_menu)
        st.tree = tree
        tree_layout.addWidget(tree)

        # ── Saída de processos (DEV/Setup/erros) ──
        out = output_text(tree_frame)
        out.setMaximumHeight(90)
        st.output = out
        tree_layout.addWidget(out)

        # ── Barra inferior ──
        bottom = QWidget(p)
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(bottom)

        btn_limpar = action_button(bottom, "Limpar",
                                   lambda: self._h().cancel_and_clear(), C.NEON_PURP,
                                   variant="ghost")
        btn_limpar.setIcon(icon("i-x", C.NEON_PURP, 16))
        btn_limpar.setIconSize(QSize(16, 16))
        bottom_layout.addWidget(btn_limpar)
        bottom_layout.addSpacing(8)

        btn_json = action_button(bottom, "Exportar JSON",
                                 self._export_json, C.NEON_CYAN, variant="ghost")
        btn_json.setIcon(icon("i-file-text", C.NEON_CYAN, 16))
        btn_json.setIconSize(QSize(16, 16))
        bottom_layout.addWidget(btn_json)
        bottom_layout.addSpacing(4)

        btn_md = action_button(bottom, "Exportar MD",
                               self._export_markdown, C.NEON_CYAN, variant="ghost")
        btn_md.setIcon(icon("i-file-text", C.NEON_CYAN, 16))
        btn_md.setIconSize(QSize(16, 16))
        bottom_layout.addWidget(btn_md)
        bottom_layout.addStretch()

        watcher_snapshot = ctx.watcher_results()
        if watcher_snapshot:
            self._sync_watcher_resolved(ctx)
            self._display_results(watcher_snapshot)
        else:
            _ui.loading(out, "Pronto. Clique em 'Agora' para varrer o projeto.",
                        ctx.dispatch)
            if ctx.watcher.is_active:
                _ui.loading(out, "Watcher ativo — resultados em até 60s...",
                            ctx.dispatch)
        return p

    def _build_toolbar(self, top: QWidget, top_layout: QGridLayout, ctx: TabContext) -> None:
        st = self.state

        grp_dev = QGroupBox("  DEV  ", top)
        grp_dev.setStyleSheet(self._group_style(C.NEON_CYAN))
        grp_dev_layout = QHBoxLayout(grp_dev)
        grp_dev_layout.setContentsMargins(10, 10, 10, 10)
        top_layout.addWidget(grp_dev, 0, 0)

        for text, target, color, icon_id in (
            ("Lint", "lint", C.NEON_CYAN, "i-settings"),
            ("Testes", "test", C.NEON_MAG, "i-activity"),
            ("Types", "typecheck", C.NEON_PURP, "i-search"),
            ("Todos", "all", C.NEON_AMBER, "i-play"),
        ):
            btn = action_button(grp_dev, text,
                                lambda t=target: self._h().run_dev_cmd(t), color)
            btn.setIcon(icon(icon_id, color, 16))
            btn.setIconSize(QSize(16, 16))
            grp_dev_layout.addWidget(btn)
            grp_dev_layout.addSpacing(4)

        grp_agents = QGroupBox("  AGENTES  ", top)
        grp_agents.setStyleSheet(self._group_style(C.NEON_PURP))
        grp_agents_layout = QHBoxLayout(grp_agents)
        grp_agents_layout.setContentsMargins(10, 10, 10, 10)
        top_layout.addWidget(grp_agents, 0, 1)

        btn_agents = action_button(grp_agents, "Agora",
                                   lambda: self._h().run_agents(), C.NEON_PURP)
        btn_agents.setIcon(icon("i-search", C.NEON_PURP, 16))
        btn_agents.setIconSize(QSize(16, 16))
        grp_agents_layout.addWidget(btn_agents)
        grp_agents_layout.addSpacing(4)
        watcher_btn = action_button(
            grp_agents,
            f"Auto: {'ON' if ctx.watcher.is_active else 'OFF'}",
            self._toggle_watcher, C.NEON_CYAN)
        watcher_btn.setIcon(icon("i-refresh", C.NEON_CYAN, 16))
        watcher_btn.setIconSize(QSize(16, 16))
        st.watcher_btn = watcher_btn
        grp_agents_layout.addWidget(watcher_btn)

        grp_mode = QGroupBox("  MODO  ", top)
        grp_mode.setStyleSheet(self._group_style(C.NEON_AMBER))
        grp_mode_layout = QHBoxLayout(grp_mode)
        grp_mode_layout.setContentsMargins(10, 10, 10, 10)
        top_layout.addWidget(grp_mode, 1, 0)

        mock = ctx.is_mock()
        mode_text = "Real" if not mock else "Mock"
        mode_color = C.NEON_CYAN if not mock else C.NEON_AMBER
        mode_btn = action_button(grp_mode, mode_text,
                                 self._toggle_probe_mode, mode_color)
        mode_btn.setIcon(icon("i-radio", mode_color, 16))
        mode_btn.setIconSize(QSize(16, 16))
        st.mode_btn = mode_btn
        grp_mode_layout.addWidget(mode_btn)

        grp_setup = QGroupBox("  SETUP  ", top)
        grp_setup.setStyleSheet(self._group_style(C.NEON_AMBER))
        grp_setup_layout = QHBoxLayout(grp_setup)
        grp_setup_layout.setContentsMargins(10, 10, 10, 10)
        top_layout.addWidget(grp_setup, 1, 1)

        for text, mode, color, icon_id in (
            ("Check", "check", C.NEON_AMBER, "i-file-text"),
            ("Install", "install", C.NEON_CYAN, "i-settings"),
            ("Reset", "reset", C.NEON_MAG, "i-refresh"),
        ):
            btn = action_button(grp_setup, text,
                                lambda m=mode: self._h().run_setup(m), color)
            btn.setIcon(icon(icon_id, color, 16))
            btn.setIconSize(QSize(16, 16))
            grp_setup_layout.addWidget(btn)
            grp_setup_layout.addSpacing(4)

    def _build_filters(self, parent: QWidget, layout: QHBoxLayout) -> None:
        st = self.state

        profile_lbl = QLabel("Perfil", parent)
        profile_lbl.setStyleSheet(_ui.css_label(C.FG_FAINT, "", 11, True))
        layout.addWidget(profile_lbl)
        layout.addSpacing(4)

        profile = QComboBox(parent)
        profile.addItem("Rápido", "rapido")
        profile.addItem("Completo", "completo")
        profile.setCurrentIndex(1 if st.active_profile == "completo" else 0)
        profile.setStyleSheet(self._combo_style())
        profile.currentIndexChanged.connect(self._on_profile_changed)
        st.profile_combo = profile
        layout.addWidget(profile)
        layout.addSpacing(12)

        filt_lbl = QLabel("Severidade", parent)
        filt_lbl.setStyleSheet(_ui.css_label(C.FG_FAINT, "", 11, True))
        layout.addWidget(filt_lbl)
        layout.addSpacing(4)

        if st.active_filter not in {"all", "new", "error", "warning", "info"}:
            st.active_filter = "all"
        st.rb_group = []
        for fval, flbl, fcol in (
            ("all", "Todas", C.FG_MAIN),
            ("new", "Novos", C.NEON_GREEN),
            ("error", "Erros", C.NEON_AMBER),
            ("warning", "Avisos", C.NEON_MAG),
            ("info", "Info", C.NEON_CYAN),
        ):
            rb = QRadioButton(flbl, parent)
            rb.setStyleSheet(f"""
                QRadioButton {{
                    color: {fcol}; background: transparent;
                    font: {C.FONT_CAPTION}px {C.FONT_UI_FAMILY}; spacing: 5px;
                }}
                QRadioButton::indicator {{ width: 12px; height: 12px; }}
            """)
            if fval == st.active_filter:
                rb.setChecked(True)
            rb.toggled.connect(lambda checked, v=fval: self._on_filter_toggled(checked, v))
            st.rb_group.append(rb)
            layout.addWidget(rb)
            layout.addSpacing(6)
        layout.addSpacing(6)

        agent_lbl = QLabel("Agente", parent)
        agent_lbl.setStyleSheet(_ui.css_label(C.FG_FAINT, "", 11, True))
        layout.addWidget(agent_lbl)
        layout.addSpacing(4)

        agent = QComboBox(parent)
        agent.addItem("Todos", "all")
        from huawei_manager.agents.registry import AGENTS

        for spec in AGENTS:
            agent.addItem(spec.label, spec.id)
        agent.setStyleSheet(self._combo_style())
        agent_idx = agent.findData(st.active_agent)
        if agent_idx >= 0:
            agent.setCurrentIndex(agent_idx)
        else:
            st.active_agent = "all"
        agent.currentIndexChanged.connect(self._on_agent_changed)
        st.agent_combo = agent
        layout.addWidget(agent)
        layout.addStretch()

    @staticmethod
    def _group_style(color: str) -> str:
        return f"""
            QGroupBox {{
                background: {C.BG_CARD}; color: {color};
                font: 600 11px {C.FONT_UI_FAMILY}; border: 1px solid {C.BORDER_SOFT};
                border-radius: 10px; margin-top: 14px; padding: 20px 14px 14px 14px;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin; subcontrol-position: top left;
                left: 12px; padding: 0 6px;
            }}
        """

    @staticmethod
    def _combo_style() -> str:
        return (
            f"QComboBox {{ background: {C.BG_SURFACE_2}; color: {C.FG_MAIN};"
            f" border: 1px solid {C.BORDER_SOFT}; border-radius: 6px;"
            f" padding: 2px 6px; font: 11px {C.FONT_UI_FAMILY}; }}"
            f"QComboBox QAbstractItemView {{ background: {C.BG_SURFACE_2};"
            f" color: {C.FG_MAIN}; selection-background-color: {C.BG_CARD}; }}"
        )

    def dispose(self) -> None:
        """Rebuild: zera refs de widgets (processos em curso toleram None)."""
        st = self.state
        st.output = None
        st.summary = None
        st.tree = None
        st.rb_group = []
        st.mode_btn = None
        st.watcher_btn = None
        st.profile_combo = None
        st.agent_combo = None
        # active_filter/agent/profile/last_results/cancel_event sobrevivem
        # entre rebuilds (paridade com o rebuild legado).

    # ── API para o App (atualização in-place) ────────────────────────

    def _sync_watcher_resolved(self, ctx: TabContext) -> None:
        resolved = getattr(ctx.watcher, "last_resolved_count", None)
        if isinstance(resolved, int) and not isinstance(resolved, bool):
            self.state.resolved_count = resolved

    def update_results(self, results: Sequence[AgentResult]) -> None:
        """Atualiza a tabela sem reconstruir a página."""
        if self._ctx is not None:
            self._sync_watcher_resolved(self._ctx)
        self._display_results(results)

    # ── Interações da View ───────────────────────────────────────────

    def _h(self) -> MaintenanceHandlers:
        handlers = self._handlers
        if handlers is None:
            raise RuntimeError("GerenciaTab não foi construído (build ausente)")
        return handlers

    def _on_filter_toggled(self, checked: bool, value: str) -> None:
        if checked:
            self.state.active_filter = value
            self._render_tree()

    def _on_agent_changed(self, index: int) -> None:
        combo = self.state.agent_combo
        if combo is None:
            return
        self.state.active_agent = str(combo.itemData(index) or "all")
        self._render_tree()

    def _on_profile_changed(self, index: int) -> None:
        combo = self.state.profile_combo
        if combo is None:
            return
        self.state.active_profile = str(combo.itemData(index) or "completo")

    def _toggle_watcher(self) -> None:
        ctx = self._ctx
        if ctx is None:
            return
        if ctx.watcher.is_active:
            ctx.watcher.stop()
            if self.state.watcher_btn is not None:
                self.state.watcher_btn.setText("Auto: OFF")
            _ui.write(self.state.output, "Watcher desligado.", ctx.dispatch)
        else:
            ctx.watcher.start()
            if self.state.watcher_btn is not None:
                self.state.watcher_btn.setText("Auto: ON")
            _ui.write(self.state.output,
                      "Watcher ligado — varredura a cada 60s.", ctx.dispatch)

    def _toggle_probe_mode(self) -> None:
        ctx = self._ctx
        btn = self.state.mode_btn
        if ctx is None or btn is None:
            return
        mock = ctx.toggle_mock()
        mode = "Mock" if mock else "Real"
        color = C.NEON_AMBER if mock else C.NEON_CYAN
        btn.setText(mode)
        btn.configure(color=color)
        _ui.write(self.state.output, f"Modo de probe alterado: {mode}", ctx.dispatch)
        log.info("Probe mode changed to %s", mode)

    # ── Renderização ─────────────────────────────────────────────────

    def _display_results(self, results: Sequence[AgentResult]) -> None:
        ctx = self._ctx
        if ctx is None:
            return
        st = self.state
        st.last_results = results
        st.last_run = datetime.now().strftime("%H:%M:%S")

        counts = {"error": 0, "warning": 0, "info": 0}
        failures = sum(1 for r in results if r.status == "failed")
        timeouts = sum(1 for r in results if r.status == "timeout")
        duration_ms = sum(r.duration_ms for r in results)
        new_count = 0
        for r in results:
            for finding in r.findings:
                counts[finding.severity] += 1
                if finding.is_new:
                    new_count += 1
        st.new_count = new_count

        total = sum(counts.values())
        parts = [
            f"{counts['error']} erros",
            f"{counts['warning']} avisos",
            f"{counts['info']} infos",
            f"{total} achados",
            f"{new_count} novos",
            f"{st.resolved_count} resolvidos",
            f"{len(results)} agentes",
            f"{duration_ms / 1000:.1f}s",
        ]
        if failures:
            parts.append(f"{failures} falhas")
        if timeouts:
            parts.append(f"{timeouts} timeouts")
        summary = st.summary
        if summary is not None:
            summary.setText(" · ".join(parts) + f"  (última: {st.last_run})")

        self._render_tree()

    def _render_tree(self) -> None:
        tree = self.state.tree
        if tree is None:
            return
        st = self.state
        tree.clear()

        rows: list[tuple[int, str, int, AgentResult, AgentFinding]] = []
        for result in st.last_results:
            for finding in result.findings:
                if st.active_filter == "new":
                    if not finding.is_new:
                        continue
                elif st.active_filter != "all" and finding.severity != st.active_filter:
                    continue
                agent_id = finding.agent or result.name
                if st.active_agent != "all" and agent_id != st.active_agent:
                    continue
                rows.append((
                    _SEVERITY_RANK.get(finding.severity, 0),
                    finding.path,
                    finding.line or 0,
                    result,
                    finding,
                ))
        rows.sort(key=lambda row: (-row[0], row[1], row[2]))

        for _rank, path, line, result, finding in rows:
            item = QTreeWidgetItem([
                _SEVERITY_LABEL.get(finding.severity, "INFO"),
                "NOVO" if finding.is_new else "",
                _agent_label(finding.agent or result.name),
                f"{path}:{line}" if line else path,
                finding.message,
                finding.suggestion,
            ])
            item.setForeground(0, QBrush(QColor(_SEVERITY_COLOR.get(
                finding.severity, C.FG_DIM))))
            if finding.is_new:
                item.setForeground(1, QBrush(QColor(C.NEON_GREEN)))
            item.setData(0, _PATH_ROLE, finding.path)
            item.setData(0, _LINE_ROLE, finding.line or 0)
            item.setToolTip(4, finding.message)
            if finding.suggestion:
                item.setToolTip(5, finding.suggestion)
            tree.addTopLevelItem(item)

        if not rows:
            item = QTreeWidgetItem(["—", "", "—", "—", "Nenhum achado para o filtro atual.", ""])
            item.setForeground(0, QBrush(QColor(C.FG_DIM)))
            tree.addTopLevelItem(item)

    def _open_item(self, item: QTreeWidgetItem | None, _column: int) -> None:
        if item is None:
            return
        path = str(item.data(0, _PATH_ROLE) or "")
        line = int(item.data(0, _LINE_ROLE) or 0)
        if not path:
            return
        self._open_path(path, line)

    def _open_path(self, path: str, line: int = 0) -> None:
        from huawei_manager._config import PROJECT_ROOT

        root = PROJECT_ROOT.resolve()
        target = (root / path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            log.warning("Caminho fora do projeto ignorado: %s", path)
            return
        if not target.exists():
            log.warning("Arquivo não encontrado: %s", path)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _copy_menu(self, pos: QPoint) -> None:
        tree = self.state.tree
        if tree is None:
            return
        item = tree.itemAt(pos)
        if item is None:
            return
        path = str(item.data(0, _PATH_ROLE) or "")
        if not path:
            return
        line = int(item.data(0, _LINE_ROLE) or 0)
        menu = QMenu(tree)
        copy_action = menu.addAction("Copiar caminho:linha")
        chosen = menu.exec(tree.viewport().mapToGlobal(pos))
        if chosen is copy_action:
            QApplication.clipboard().setText(f"{path}:{line}" if line else path)

    def _export_json(self) -> None:
        self._export("json")

    def _export_markdown(self) -> None:
        self._export("md")

    def _export(self, fmt: str) -> None:
        ctx = self._ctx
        if ctx is None:
            return
        results = list(self.state.last_results)
        if not results:
            _ui.write(self.state.output, "Nada para exportar: execute uma varredura primeiro.", ctx.dispatch)
            return
        suffix = "json" if fmt == "json" else "md"
        caption = "Exportar JSON" if fmt == "json" else "Exportar Markdown"
        filt = "JSON (*.json)" if fmt == "json" else "Markdown (*.md)"
        default = f"relatorio-agentes.{suffix}"
        path_str, _ = QFileDialog.getSaveFileName(None, caption, default, filt)
        if not path_str:
            return
        from huawei_manager.agents.baseline import export_json, export_markdown

        out = Path(path_str)
        try:
            if fmt == "json":
                export_json(results, out, profile=self.state.active_profile,
                            new_count=self.state.new_count, resolved_count=self.state.resolved_count)
            else:
                export_markdown(results, out, profile=self.state.active_profile,
                                new_count=self.state.new_count, resolved_count=self.state.resolved_count)
        except OSError as exc:
            _ui.write(self.state.output, f"Erro ao exportar: {exc}", ctx.dispatch)
            return
        _ui.write(self.state.output, f"Relatório exportado: {out}", ctx.dispatch)
