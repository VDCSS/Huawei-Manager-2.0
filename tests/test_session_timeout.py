"""Testes de caracterização — timeout de sessão notifica + cor de desconexão (B13+B14).

Verifica que _check_session_timeout sinaliza "Sessão expirada" em amber e
que a desconexão (header + dashboard) usa NEON_RED, nunca NEON_PURP.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import huawei_manager.constants as C
from huawei_manager.app_state import AppStateMixin
from huawei_manager.handlers.auth import Role
from huawei_manager.handlers.ssh import SshMixin


def _make_app_mixin(**attrs) -> AppStateMixin:
    mixin = AppStateMixin()
    defaults = dict(
        _access_level="admin",
        _session_tracker=MagicMock(),
        _sb=MagicMock(),
        _mock_mode=False,
        _watcher=MagicMock(),
        _username="admin",
        _close_profile_dialog=MagicMock(),
        _rebuild_page=MagicMock(),
        _drop_inaccessible_pages=MagicMock(),
        _rebuild_for_access_change=MagicMock(),
        _set_status=MagicMock(),
        status_dot=MagicMock(),
        status_lbl=MagicMock(),
    )
    for k, v in defaults.items():
        setattr(mixin, k, v)
    for k, v in attrs.items():
        setattr(mixin, k, v)
    return mixin


def _make_ssh_mixin(**attrs) -> SshMixin:
    mixin = SshMixin()
    defaults = dict(
        _sb=MagicMock(),
        _set_status=MagicMock(),
        _set_conn_btn=MagicMock(),
        _get_selected_device=MagicMock(return_value=None),
        _event_queue=MagicMock(),
        _target_device=None,
    )
    for k, v in defaults.items():
        setattr(mixin, k, v)
    for k, v in attrs.items():
        setattr(mixin, k, v)
    return mixin


class TestSessionTimeoutNotifies:
    def test_timeout_sets_amber_status(self):
        mixin = _make_app_mixin(_access_level="admin")
        mixin._session_tracker.current_role = Role.USER
        mixin._sb.is_alive.return_value = False

        mixin._check_session_timeout()

        assert mixin._access_level == "user"
        mixin._set_status.assert_called_once_with(
            "Sess\u00e3o expirada \u2014 acesso user", C.NEON_AMBER)

    def test_timeout_resets_ui_state(self):
        mixin = _make_app_mixin(_access_level="tecnico")
        mixin._session_tracker.current_role = Role.USER

        mixin._check_session_timeout()

        mixin._sb.set_access_role.assert_called_once_with("user")
        mixin._watcher.stop.assert_called_once()
        mixin._close_profile_dialog.assert_called_once()
        assert mixin._username == ""
        mixin._drop_inaccessible_pages.assert_called_once()
        mixin._rebuild_for_access_change.assert_called_once()
        assert mixin._mock_mode is False

    def test_timeout_does_not_disconnect_device(self):
        """Requisito: inatividade derruba só o acesso, nunca o device."""
        mixin = _make_app_mixin(_access_level="admin")
        mixin._session_tracker.current_role = Role.USER

        mixin._check_session_timeout()

        mixin._sb.disconnect.assert_not_called()

    def test_timeout_keeps_connection_status_when_alive(self):
        """Device conectado preserva o indicador — nada de 'Sessão expirada'."""
        mixin = _make_app_mixin(_access_level="admin")
        mixin._session_tracker.current_role = Role.USER
        mixin._sb.is_alive.return_value = True

        mixin._check_session_timeout()

        mixin._set_status.assert_not_called()
        mixin._sb.disconnect.assert_not_called()

    def test_no_timeout_keeps_session(self):
        mixin = _make_app_mixin(_access_level="admin")
        mixin._session_tracker.current_role = Role.ADMIN

        mixin._check_session_timeout()

        assert mixin._access_level == "admin"
        mixin._set_status.assert_not_called()

    def test_user_level_returns_early(self):
        mixin = _make_app_mixin(_access_level="user")

        mixin._check_session_timeout()

        mixin._set_status.assert_not_called()


class TestDisconnectColor:
    def test_disconnect_uses_neon_red(self):
        mixin = _make_ssh_mixin()
        mixin._sb.is_alive.return_value = True

        mixin._toggle_connect()

        mixin._set_status.assert_called_once_with("Desconectado", C.NEON_RED)

    def test_header_initial_dot_is_red(self):
        from pathlib import Path

        src = (Path(__file__).resolve().parents[1] / "src"
               / "huawei_manager" / "app.py").read_text(encoding="utf-8")
        lines = src.splitlines()
        start = next(i for i, ln in enumerate(lines)
                     if "self._conn_state" in ln)
        dot_block = "\n".join(lines[start:start + 8])
        assert '"color": C.NEON_RED' in dot_block
        assert "NEON_PURP" not in dot_block

    def test_dashboard_conn_status_uses_red(self):
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
        from huawei_manager.tabs._contract import TabContext
        from huawei_manager.tabs.home import HomeTab

        sb_mock = MagicMock()
        sb_mock.is_alive.return_value = False
        ctx = TabContext(
            sb=sb_mock, audit=None, event_bus=MagicMock(),
            role=lambda: "admin", device=lambda: None,
            dispatch=lambda fn: fn() if callable(fn) else None,
            require_access=lambda level: True,
            spawn_io=lambda fn, *a: None, spawn_cpu=lambda fn, *a: None,
            watcher=MagicMock(), is_mock=lambda: False,
            toggle_mock=lambda: False, show_auth_dialog=lambda: None,
            watcher_results=lambda: None, set_watcher_results=MagicMock(),
            session=MagicMock(), run=MagicMock(), set_status=MagicMock(),
            touch_session=MagicMock(), cmd_validator=None, dry_run=None,
            get_last_config_command=lambda: None,
            set_last_config_command=MagicMock(),
            drv=lambda: MagicMock(), devices=lambda: [],
            show_page=MagicMock(),
            svc_mode=lambda: "mock",
            ui_bridge=lambda: None,
            ensure_device_ready=MagicMock(return_value=None),
            refresh_devices=MagicMock(),
            show_device_dialog=MagicMock(),
            delete_device=MagicMock(),
            on_device_selected=MagicMock(),
            clear_device_target=MagicMock(),
        )
        tab = HomeTab()
        page = tab.build(ctx)  # ref local: QWidget sem pai
        assert page is not None
        assert tab.state.conn_status is not None
        assert tab.state.conn_status.text() == "Desconectado"
        assert C.NEON_RED in tab.state.conn_status.styleSheet()
        assert "NEON_PURP" not in tab.state.conn_status.styleSheet()
