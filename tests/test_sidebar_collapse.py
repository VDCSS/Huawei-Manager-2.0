"""Sidebar recolhível (268↔72 px) com assets SVG nas opções do menu."""
from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QToolButton

import huawei_manager._config as cfg
from huawei_manager.app import _preferences


def _make_window():
    if cfg._secrets is None or cfg.audit is None:
        cfg._INITIALIZED = False
        cfg.init()
    from huawei_manager._app import apply_theme, get_app
    from huawei_manager.app import HuaweiRouterApp

    qapp = get_app()
    apply_theme("dark")
    return qapp, HuaweiRouterApp()


def _settle_animation(qapp, window) -> None:
    """Espera a animação de 200 ms terminar mesmo sob carga do pytest."""
    for _ in range(40):
        anim = getattr(window, "_sidebar_anim", None)
        if anim is None or anim.state() != QAbstractAnimation.State.Running:
            break
        QTest.qWait(50)
    qapp.processEvents()


class TestSidebarCollapse:
    def test_toggle_shrinks_to_72_and_persists(self):
        qapp, window = _make_window()
        try:
            assert window.sidebar.width() == 268
            toggle = window.findChild(QToolButton, "sidebarToggle")
            assert toggle is not None
            assert toggle.toolTip() == "Recolher sidebar (Ctrl+B)"

            toggle.click()
            _settle_animation(qapp, window)

            assert window._sidebar_collapsed is True
            assert window.sidebar.width() == 72
            assert toggle.toolTip() == "Expandir sidebar (Ctrl+B)"
            assert not toggle.icon().isNull()
            assert _preferences().value("sidebar_collapsed") == "true"

            toggle.click()
            _settle_animation(qapp, window)
            assert window._sidebar_collapsed is False
            assert window.sidebar.width() == 268
        finally:
            window.close()
            qapp.processEvents()

    def test_collapsed_nav_uses_svg_assets_only(self):
        qapp, window = _make_window()
        try:
            assert len(window._nav_buttons) >= 10
            for btn in window._nav_buttons.values():
                assert btn._icon_id
                assert btn._icon_pixmap() is not None
                assert btn._compact is False

            window._toggle_sidebar()
            _settle_animation(qapp, window)

            for btn in window._nav_buttons.values():
                assert btn._compact is True
                assert btn._icon_pixmap() is not None
            logo = window.findChild(QLabel, "sidebarLogo")
            if logo is not None:
                assert not logo.isVisible()
        finally:
            window.close()
            qapp.processEvents()

    def test_theme_rebuild_preserves_collapsed_state(self):
        qapp, window = _make_window()
        try:
            window._toggle_sidebar()
            _settle_animation(qapp, window)
            window._rebuild_ui()

            assert window._sidebar_collapsed is True
            assert window.sidebar.width() == 72
            assert all(btn._compact for btn in window._nav_buttons.values())
        finally:
            window.close()
            qapp.processEvents()
