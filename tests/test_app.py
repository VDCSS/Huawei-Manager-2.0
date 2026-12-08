"""Testes de caracterização — AppCore / HuaweiRouterApp (app.py).

Testa composição (herança), navegação e tema sem instanciar QMainWindow.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch


def _make_app() -> MagicMock:
    """Cria mock de AppCore com atributos essenciais preenchidos."""
    from huawei_manager.app import AppCore
    from huawei_manager.tabs import build_registry
    app = MagicMock(spec=AppCore)
    app._theme = "dark"
    app._theme_toggling = False
    app._current_page = "home"
    app._active_btn = None
    app.pages = {}
    app._page_builders = {"home": MagicMock(), "cmd": MagicMock()}
    app._page_container = MagicMock()
    app._nav_buttons = {"home": MagicMock()}
    app.theme_btn = MagicMock()
    # _rebuild_page consulta o registry (Fase 0) — spec do MagicMock não o expõe.
    app._tabs = build_registry()
    return app


class TestAppCoreComposition:
    def test_huawei_router_app_inherits_app_core(self):
        from huawei_manager.app import AppCore, HuaweiRouterApp
        assert issubclass(HuaweiRouterApp, AppCore)

    def test_app_core_inherits_qmain_window(self):
        from PySide6.QtWidgets import QMainWindow

        from huawei_manager.app import AppCore
        assert issubclass(AppCore, QMainWindow)

    def test_app_core_inherits_threading_mixin(self):
        from huawei_manager.app import AppCore
        from huawei_manager.app_threading import ThreadingMixin
        assert issubclass(AppCore, ThreadingMixin)

    def test_huawei_router_app_inherits_event_handlers(self):
        from huawei_manager.app import HuaweiRouterApp
        from huawei_manager.handlers import EventHandlers
        assert issubclass(HuaweiRouterApp, EventHandlers)


class TestShowPage:
    def test_sets_current_page(self):
        app = _make_app()
        from huawei_manager.app import AppCore
        AppCore._show_page(app, "cmd")
        assert app._current_page == "cmd"

    def test_builds_if_not_cached(self):
        app = _make_app()
        from huawei_manager.app import AppCore
        AppCore._show_page(app, "cmd")
        app._page_builders["cmd"].assert_called_once()

    def test_skips_build_if_cached(self):
        app = _make_app()
        app.pages["cmd"] = MagicMock()
        from huawei_manager.app import AppCore
        AppCore._show_page(app, "cmd")
        app._page_builders["cmd"].assert_not_called()

    def test_activate_nav_button(self):
        app = _make_app()
        from huawei_manager.app import AppCore
        AppCore._show_page(app, "home")
        app._nav_buttons["home"]._activate.assert_called_once()


class TestRebuildPage:
    def test_removes_old_and_shows_new(self):
        app = _make_app()
        old_page = MagicMock()
        app.pages["home"] = old_page
        app._current_page = "home"
        from huawei_manager.app import AppCore
        AppCore._rebuild_page(app, "home")
        app._page_container.removeWidget.assert_called_once_with(old_page)
        old_page.deleteLater.assert_called_once()

    def test_noop_if_key_not_in_pages(self):
        app = _make_app()
        from huawei_manager.app import AppCore
        with patch.object(AppCore, "_show_page") as mock_show:
            AppCore._rebuild_page(app, "nonexistent")
            mock_show.assert_not_called()


class TestTheme:
    def test_toggle_changes_theme(self):
        app = _make_app()
        app._rebuild_ui = MagicMock()
        from huawei_manager.app import AppCore
        with patch("huawei_manager.app.set_theme"), \
             patch("huawei_manager.app.apply_theme"):
            AppCore._toggle_theme(app)
        assert app._theme == "light"

    def test_toggle_blocks_if_toggling(self):
        app = _make_app()
        app._theme_toggling = True
        from huawei_manager.app import AppCore
        AppCore._toggle_theme(app)
        assert app._theme == "dark"

    def test_unlock_clears_flag(self):
        app = _make_app()
        app._theme_toggling = True
        from huawei_manager.app import AppCore
        AppCore._unlock_theme(app)
        assert app._theme_toggling is False
        app.theme_btn.setEnabled.assert_called_once_with(True)


class TestBootRegression:
    """Regressão: o app real precisa construir sem exceção (offscreen).

    Bug de 20/10/2026: ``start_alert_listeners(self._event_queue)`` ficou
    em ``_init_common_attrs()``, executado no ``__init__`` ANTES da linha
    que cria o ``EventQueue`` — ``AttributeError`` e a aplicação não abria.
    Reproduz aqui o mesmo caminho do ``main()`` sem ``app.exec()``.
    """

    def test_full_boot_wires_listeners_after_event_queue(self):
        import huawei_manager._config as cfg

        # Outros testes podem deixar o estado de _config resetado
        # (tests/test_config.py zera _INITIALIZED/_secrets/audit).
        if cfg._secrets is None or cfg.audit is None:
            cfg._INITIALIZED = False
            cfg.init()

        from huawei_manager._app import apply_theme, get_app
        qapp = get_app()
        apply_theme("dark")

        from huawei_manager.app import HuaweiRouterApp
        window = HuaweiRouterApp()
        try:
            assert window._event_queue is not None
            # Opt-in por ambiente: fora de teste não há listener ativo,
            # mas o atributo precisa existir (o _on_close depende dele).
            assert window._alert_listeners == []
        finally:
            window.close()
            qapp.processEvents()

    def test_resize_preserves_connected_button_text(self):
        """Responsividade do topbar não pode trocar DESCONECTAR por CONECTAR."""
        import huawei_manager._config as cfg

        if cfg._secrets is None or cfg.audit is None:
            cfg._INITIALIZED = False
            cfg.init()

        from huawei_manager._app import get_app
        qapp = get_app()

        from huawei_manager.app import HuaweiRouterApp
        window = HuaweiRouterApp()
        try:
            window.conn_btn.setText("  DESCONECTAR  ")
            with patch.object(window._sb, "is_alive", return_value=True):
                window.resize(900, 700)
                qapp.processEvents()
                assert window.conn_btn.text() == "  DESCONECTAR  "

            window.conn_btn.setText("  CONECTAR  ")
            with patch.object(window._sb, "is_alive", return_value=False):
                window.resize(900, 720)
                qapp.processEvents()
                assert window.conn_btn.text() == "  CONECTAR  "
        finally:
            window.close()
            qapp.processEvents()


class TestRbacVisibility:
    """Sidebar e navegação derivam de TabDef.min_role (fonte única)."""

    def test_user_hides_tecnico_and_admin_tabs(self):
        from huawei_manager.app import AppCore
        app = _make_app()
        app._access_level = "user"
        buttons = {td.key: MagicMock() for td in app._tabs}
        app._nav_buttons = buttons
        AppCore._apply_nav_visibility(app)
        buttons["manutencao"].setVisible.assert_called_once_with(False)
        buttons["basic-config"].setVisible.assert_called_once_with(False)
        buttons["home"].setVisible.assert_called_once_with(True)

    def test_tecnico_shows_gerencia_but_not_basic_config(self):
        from huawei_manager.app import AppCore
        app = _make_app()
        app._access_level = "tecnico"
        app._nav_buttons = {td.key: MagicMock() for td in app._tabs}
        AppCore._apply_nav_visibility(app)
        app._nav_buttons["manutencao"].setVisible.assert_called_once_with(True)
        app._nav_buttons["basic-config"].setVisible.assert_called_once_with(False)

    def test_show_page_blocks_restricted_tab(self):
        from huawei_manager.app import AppCore
        app = _make_app()
        app._access_level = "user"
        AppCore._show_page(app, "manutencao")
        assert app._current_page == "home"
        app._page_builders["cmd"].assert_not_called()


class TestActivityTracking:
    """Rastreio de atividade alimenta o SessionTracker (timeout de 5 min)."""

    def _tracking_app(self, level: str):
        from huawei_manager.app import AppCore
        app = _make_app()
        app._access_level = level
        app._session_tracker = MagicMock()
        app._last_activity_touch = 0.0
        return app, AppCore

    def test_elevated_activity_touches_tracker(self):
        app, AppCore = self._tracking_app("admin")
        AppCore._note_user_activity(app)
        app._session_tracker.touch.assert_called_once()

    def test_throttle_prevents_burst_touches(self):
        app, AppCore = self._tracking_app("tecnico")
        AppCore._note_user_activity(app)
        AppCore._note_user_activity(app)  # mesmo instante → dentro do throttle
        app._session_tracker.touch.assert_called_once()

    def test_user_level_never_touches(self):
        app, AppCore = self._tracking_app("user")
        AppCore._note_user_activity(app)
        app._session_tracker.touch.assert_not_called()

    def test_activity_filter_installed_only_when_enabled(self):
        """Filtro de atividade entra/sai da QApplication conforme a sessão.

        PySide6 não expõe QObject.eventFilters(); valida o comportamento
        enviando um KeyPress e observando se _note_user_activity rodou.
        """
        import huawei_manager._config as cfg

        if cfg._secrets is None or cfg.audit is None:
            cfg._INITIALIZED = False
            cfg.init()
        from huawei_manager._app import get_app

        qapp = get_app()
        from PySide6.QtCore import QCoreApplication, QEvent, Qt
        from PySide6.QtGui import QKeyEvent

        from huawei_manager.app import HuaweiRouterApp

        def _keypress() -> QKeyEvent:
            # QKeyEvent real (não QEvent puro): QWidget::event faz cast.
            return QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_A,
                Qt.KeyboardModifier.NoModifier,
            )

        window = HuaweiRouterApp()
        saved_level = window._access_level
        try:
            window._access_level = "admin"
            qapp.removeEventFilter(window)  # limpa estado residual

            # Filtro LIGADO → evento de atividade alimenta o tracker
            window._set_activity_tracking(True)
            window._last_activity_touch = 0.0
            QCoreApplication.sendEvent(window, _keypress())
            assert window._last_activity_touch > 0.0, (
                "filtro ligado deveria registrar atividade")

            # Filtro DESLIGADO → mesmo evento é ignorado
            window._set_activity_tracking(False)
            window._last_activity_touch = 0.0
            QCoreApplication.sendEvent(window, _keypress())
            assert window._last_activity_touch == 0.0, (
                "filtro desligado não deveria registrar atividade")
        finally:
            window._set_activity_tracking(False)
            window._access_level = saved_level
            window.close()
            qapp.processEvents()
