"""Testes para atalhos de navegação por abas — Ctrl+0 abre Serviços (B5)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QObject
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QApplication

from huawei_manager.app_shortcuts import ShortcutsMixin

PAGE_KEYS = [
    "home", "topology", "config", "route", "arp",
    "info", "cmd", "backup", "manutencao", "services",
]


@pytest.fixture(autouse=True)
def _app():
    app = QApplication.instance() or QApplication([])
    yield app


class _QObjectHost(ShortcutsMixin, QObject):
    """Host QObject local — ShortcutsMixin puro não é mais um QObject."""


def _mixin() -> _QObjectHost:
    mixin = _QObjectHost()
    mixin._PAGE_KEYS = PAGE_KEYS
    mixin._show_page = MagicMock()
    mixin._toggle_command_palette = MagicMock()
    mixin.zoom_control = MagicMock()
    mixin._setup_bindings()
    return mixin


def _shortcut_for(mixin: _QObjectHost, seq: str) -> QShortcut:
    for sc in mixin.findChildren(QShortcut):
        if sc.key().toString() == seq:
            return sc
    raise AssertionError(f"shortcut {seq} not found")


class TestPageShortcuts:
    def test_ctrl0_maps_to_services(self):
        mixin = _mixin()
        sc = _shortcut_for(mixin, "Ctrl+0")
        sc.activated.emit()
        mixin._show_page.assert_called_once_with("services")

    def test_ctrl9_maps_to_manutencao(self):
        mixin = _mixin()
        sc = _shortcut_for(mixin, "Ctrl+9")
        sc.activated.emit()
        mixin._show_page.assert_called_once_with("manutencao")

    def test_ctrl1_maps_to_home(self):
        mixin = _mixin()
        sc = _shortcut_for(mixin, "Ctrl+1")
        sc.activated.emit()
        mixin._show_page.assert_called_once_with("home")

    def test_all_ten_page_shortcuts_exist(self):
        mixin = _mixin()
        seqs = {sc.key().toString() for sc in mixin.findChildren(QShortcut)}
        for i in range(1, 10):
            assert f"Ctrl+{i}" in seqs
        assert "Ctrl+0" in seqs


class TestRegistryShortcutCoherence:
    """O atalho exibido na palette (TabDef.shortcut) é o realmente registrado.

    Regressão: services/manutencao estavam invertidos no registry
    (palette mostrava Ctrl+9 p/ Serviços enquanto o app registrava Ctrl+0)
    e basic-config anunciava Ctrl+Shift+3 sem QShortcut correspondente.
    """

    def _boot_window(self):
        import huawei_manager._config as cfg

        if cfg._secrets is None or cfg.audit is None:
            cfg._INITIALIZED = False
            cfg.init()
        from huawei_manager._app import get_app

        qapp = get_app()
        from huawei_manager.app import HuaweiRouterApp

        return qapp, HuaweiRouterApp()

    def test_every_tabdef_shortcut_is_registered(self):
        from huawei_manager.tabs import build_registry

        qapp, window = self._boot_window()
        try:
            seqs = {sc.key().toString() for sc in window.findChildren(QShortcut)}
            for td in build_registry():
                assert td.shortcut in seqs, (
                    f"{td.key}: palette anuncia {td.shortcut}, "
                    f"mas o app não registra esse atalho")
        finally:
            window.close()
            qapp.processEvents()

    def test_page_keys_shortcuts_match_declared(self):
        """Ctrl+1..Ctrl+9/Ctrl+0 mapeiam para as páginas do _PAGE_KEYS."""
        qapp, window = self._boot_window()
        try:
            page_shortcuts = {
                sc.key().toString(): sc
                for sc in window.findChildren(QShortcut)
                if sc.key().toString().startswith("Ctrl+")
            }
            expected = dict(zip(
                ("Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5",
                 "Ctrl+6", "Ctrl+7", "Ctrl+8", "Ctrl+9", "Ctrl+0"),
                window._PAGE_KEYS,
            ))
            for seq in expected:
                assert seq in page_shortcuts, f"{seq} não registrado"
            # Dispara cada atalho e confere a página alvo
            from unittest.mock import patch

            with patch.object(window, "_show_page") as show:
                for seq in expected:
                    page_shortcuts[seq].activated.emit()
                assert [c.args[0] for c in show.call_args_list] == list(
                    expected.values())
        finally:
            window.close()
            qapp.processEvents()


class TestZoomShortcuts:
    def test_ctrl_plus_and_equal_increase_zoom(self):
        mixin = _mixin()
        for seq in ("Ctrl+=", "Ctrl++"):
            mixin.zoom_control.step.reset_mock()
            _shortcut_for(mixin, seq).activated.emit()
            mixin.zoom_control.step.assert_called_once_with(10)

    def test_ctrl_minus_decreases_zoom(self):
        mixin = _mixin()
        _shortcut_for(mixin, "Ctrl+-").activated.emit()
        mixin.zoom_control.step.assert_called_once_with(-10)

    def test_ctrl_shift_zero_resets_zoom(self):
        """Ctrl+0 continua abrindo Serviços; reset usa Ctrl+Shift+0."""
        mixin = _mixin()
        _shortcut_for(mixin, "Ctrl+Shift+0").activated.emit()
        mixin.zoom_control.reset.assert_called_once_with()

    def test_ctrl_d_removes_nothing(self):
        """Regressão: atalho de conexão continua registrado."""
        mixin = _mixin()
        mixin._toggle_connect = MagicMock()
        mixin._setup_bindings()
        _shortcut_for(mixin, "Ctrl+D").activated.emit()
        mixin._toggle_connect.assert_called()
