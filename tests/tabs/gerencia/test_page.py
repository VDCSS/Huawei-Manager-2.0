"""Testes da aba Gerência — tabela de achados, filtros e abertura de arquivo."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QComboBox, QLabel, QTreeWidget

from huawei_manager.agents import AgentFinding, AgentResult
from huawei_manager.tabs._contract import TabContext
from huawei_manager.tabs.gerencia.page import GerenciaTab
from huawei_manager.tabs.gerencia.state import GerenciaState
from tests.fixtures.tab_ctx import make_ctx


def _make_ctx(**overrides: Any) -> TabContext:
    defaults: dict[str, object] = dict(
        role=lambda: "tecnico",
        dispatch=lambda fn: fn() if callable(fn) else None,
        watcher=MagicMock(is_active=False, is_scanning=False),
        watcher_results=lambda: (),
        set_watcher_results=MagicMock(),
        drv=lambda: MagicMock(),
    )
    defaults.update(overrides)
    return make_ctx(**defaults)


def _make_tab(qapp: object) -> tuple[GerenciaTab, GerenciaState]:
    """Aba com widgets Qt reais (offscreen) e estado pronto para render."""
    del qapp  # garante QApplication viva via fixture
    tab = GerenciaTab()
    tab._ctx = _make_ctx()
    st = tab.state
    st.summary = QLabel()
    tree = QTreeWidget()
    tree.setColumnCount(6)
    tree.setHeaderLabels(["Severidade", "Novo", "Agente", "Arquivo:Linha", "Mensagem", "Sugestão"])
    st.tree = tree
    st.output = MagicMock()
    return tab, st


def _result(
    name: str,
    findings: list[AgentFinding] | None = None,
    status: str = "ok",
    duration_ms: int = 0,
) -> AgentResult:
    return AgentResult(
        name=name,
        status=status,  # type: ignore[arg-type]
        summary=f"{name} summary",
        findings=findings or [],
        duration_ms=duration_ms,
    )


def _finding(
    path: str = "src/a.py",
    message: str = "msg",
    severity: str = "info",
    agent: str = "style",
    line: int | None = 1,
    suggestion: str = "corrija",
) -> AgentFinding:
    return AgentFinding(
        path=path, message=message, severity=severity,  # type: ignore[arg-type]
        agent=agent, line=line, suggestion=suggestion, rule_id="R1",
    )


class TestSummary:
    def test_counts_and_duration(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        results = [
            _result("security", [_finding(severity="error", agent="security")],
                    duration_ms=1000),
            _result("dead_code", [
                _finding(severity="warning", agent="dead_code"),
                _finding(severity="info", agent="dead_code"),
            ], duration_ms=500),
        ]
        tab._display_results(results)
        text = st.summary.text()  # type: ignore[union-attr]
        assert "1 erros" in text
        assert "1 avisos" in text
        assert "1 infos" in text
        assert "3 achados" in text
        assert "2 agentes" in text
        assert "1.5s" in text

    def test_reports_failures_and_timeouts(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([
            _result("docs", status="failed"),
            _result("deps", status="timeout"),
        ])
        text = st.summary.text()  # type: ignore[union-attr]
        assert "1 falhas" in text
        assert "1 timeouts" in text


class TestTreeRendering:
    def test_rows_sorted_by_severity_then_path(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([
            _result("style", [
                _finding(path="src/z.py", severity="info"),
                _finding(path="src/a.py", severity="error"),
                _finding(path="src/m.py", severity="warning"),
            ]),
        ])
        tree = st.tree
        assert tree is not None
        labels = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
        assert labels == ["ERRO", "AVISO", "INFO"]
        assert tree.topLevelItem(0).text(3) == "src/a.py:1"

    def test_message_and_suggestion_columns(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([_result("style", [
            _finding(message="não segue snake_case", suggestion="renomeie"),
        ])])
        tree = st.tree
        assert tree is not None
        item = tree.topLevelItem(0)
        assert item.text(0) == "INFO"
        assert item.text(1) == ""
        assert item.text(2) == "Estilo"  # label do registry
        assert item.text(4) == "não segue snake_case"
        assert item.text(5) == "renomeie"

    def test_severity_filter(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([_result("style", [
            _finding(severity="error"),
            _finding(severity="warning"),
            _finding(severity="info"),
        ])])
        tab._on_filter_toggled(True, "error")
        tree = st.tree
        assert tree is not None
        assert tree.topLevelItemCount() == 1
        assert tree.topLevelItem(0).text(0) == "ERRO"

    def test_agent_filter(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([_result("style", [
            _finding(agent="security"),
            _finding(agent="style"),
        ])])
        st.active_agent = "security"
        tab._render_tree()
        tree = st.tree
        assert tree is not None
        assert tree.topLevelItemCount() == 1
        assert tree.topLevelItem(0).text(2) == "Segurança"

    def test_new_filter_shows_only_new_findings(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        old_f = _finding(message="antigo")
        new_f = AgentFinding(
            path="src/b.py", message="novo", severity="warning",
            agent="security", line=2, rule_id="R2", is_new=True,
        )
        tab._display_results([_result("security", [old_f, new_f])])
        tab._on_filter_toggled(True, "new")
        tree = st.tree
        assert tree is not None
        assert tree.topLevelItemCount() == 1
        assert tree.topLevelItem(0).text(1) == "NOVO"
        assert tree.topLevelItem(0).text(4) == "novo"

    def test_agent_combo_change_filters_tree(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        combo = QComboBox()
        combo.addItem("Todos", "all")
        combo.addItem("Segurança", "security")
        st.agent_combo = combo
        tab._display_results([_result("style", [
            _finding(agent="security"),
            _finding(agent="style"),
        ])])
        tab._on_agent_changed(1)
        assert st.active_agent == "security"
        assert st.tree is not None
        assert st.tree.topLevelItemCount() == 1

    def test_unchecked_filter_is_ignored(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._on_filter_toggled(False, "error")
        assert st.active_filter == "all"

    def test_empty_result_renders_placeholder(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([])
        tree = st.tree
        assert tree is not None
        assert tree.topLevelItemCount() == 1
        assert "Nenhum achado" in tree.topLevelItem(0).text(4)


class TestOpenFile:
    def test_open_valid_project_path(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._display_results([_result("style", [
            _finding(path="src/huawei_manager/app.py", line=10),
        ])])
        tree = st.tree
        assert tree is not None
        with patch("huawei_manager.tabs.gerencia.page.QDesktopServices.openUrl") as open_url:
            tab._open_item(tree.topLevelItem(0), 0)
        open_url.assert_called_once()

    def test_open_blocks_path_outside_project(self, qapp: object) -> None:
        tab, _st = _make_tab(qapp)
        with patch("huawei_manager.tabs.gerencia.page.QDesktopServices.openUrl") as open_url:
            tab._open_path("../../etc/passwd", 1)
        open_url.assert_not_called()

    def test_open_missing_file_is_ignored(self, qapp: object) -> None:
        tab, _st = _make_tab(qapp)
        with patch("huawei_manager.tabs.gerencia.page.QDesktopServices.openUrl") as open_url:
            tab._open_path("src/nao_existe.py", 1)
        open_url.assert_not_called()

    def test_open_item_without_path_is_noop(self, qapp: object) -> None:
        tab, _st = _make_tab(qapp)
        with patch("huawei_manager.tabs.gerencia.page.QDesktopServices.openUrl") as open_url:
            tab._open_item(None, 0)
        open_url.assert_not_called()


class TestStateAndLifecycle:
    def test_update_results_delegates(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        results = [_result("docs", [_finding()])]
        tab.update_results(results)
        assert list(st.last_results) == results

    def test_profile_combo_updates_state(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        combo = QComboBox()
        combo.addItem("Rápido", "rapido")
        combo.addItem("Completo", "completo")
        combo.setCurrentIndex(1)
        st.profile_combo = combo
        tab._on_profile_changed(1)
        assert st.active_profile == "completo"

    def test_dispose_clears_widget_refs(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab.dispose()
        assert st.tree is None
        assert st.summary is None
        assert st.output is None
        assert st.profile_combo is None
        assert st.agent_combo is None

    def test_display_after_dispose_is_safe(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab.dispose()
        tab._display_results([_result("style", [_finding()])])
        assert len(st.last_results) == 1

    def test_display_without_ctx_is_safe(self) -> None:
        tab = GerenciaTab()
        tab._display_results([_result("style", [_finding()])])

    def test_toggle_watcher_starts_and_stops(self, qapp: object) -> None:
        watcher = MagicMock(is_active=False, is_scanning=False)
        tab, st = _make_tab(qapp)
        tab._ctx = _make_ctx(watcher=watcher)
        st.watcher_btn = MagicMock()
        tab._toggle_watcher()
        watcher.start.assert_called_once()
        st.watcher_btn.setText.assert_called_once_with("Auto: ON")  # type: ignore[union-attr]

        watcher.is_active = True
        tab._toggle_watcher()
        watcher.stop.assert_called_once()
        st.watcher_btn.setText.assert_called_with("Auto: OFF")  # type: ignore[union-attr]

    def test_rebuild_preserves_filter_agent_and_populates_rb_group(self, qapp: object) -> None:
        del qapp
        tab = GerenciaTab()
        tab.state.active_filter = "error"
        tab.state.active_agent = "security"
        tab.state.active_profile = "rapido"
        ctx = _make_ctx()
        page = tab.build(ctx)
        assert page is not None
        assert len(tab.state.rb_group) == 5
        assert tab.state.active_filter == "error"
        checked = [rb.text() for rb in tab.state.rb_group if rb.isChecked()]
        assert checked == ["Erros"]
        assert tab.state.agent_combo is not None
        assert tab.state.agent_combo.currentData() == "security"
        assert tab.state.profile_combo is not None
        assert tab.state.profile_combo.currentData() == "rapido"

    def test_update_results_syncs_watcher_resolved_count(self, qapp: object) -> None:
        watcher = MagicMock(is_active=True, is_scanning=False, last_resolved_count=3)
        tab, st = _make_tab(qapp)
        tab._ctx = _make_ctx(watcher=watcher)
        tab.update_results([_result("security", [_finding()])])
        assert st.resolved_count == 3
        assert "3 resolvidos" in st.summary.text()  # type: ignore[union-attr]

    def test_user_role_renders_restricted_view(self, qapp: object) -> None:
        del qapp
        tab = GerenciaTab()
        page = tab.build(_make_ctx(role=lambda: "user"))
        assert page is not None
        assert tab.state.tree is None

    def test_toggle_probe_mode_updates_button(self, qapp: object) -> None:
        tab, st = _make_tab(qapp)
        tab._ctx = _make_ctx(toggle_mock=lambda: False)
        st.mode_btn = MagicMock()
        tab._toggle_probe_mode()
        st.mode_btn.setText.assert_called_once_with("Real")
        st.mode_btn.configure.assert_called_once()

    def test_export_writes_json_and_handles_empty(self, qapp: object, tmp_path: Any) -> None:
        tab, st = _make_tab(qapp)
        tab._export_json()
        assert st.output is not None
        st.output.setPlainText.assert_called()

        tab._display_results([_result("security", [_finding()])])
        target = tmp_path / "out.json"
        with patch(
            "huawei_manager.tabs.gerencia.page.QFileDialog.getSaveFileName",
            return_value=(str(target), "JSON (*.json)"),
        ):
            tab._export_json()
        assert target.is_file()
