"""Factory de ``TabContext`` fake para testes de abas.

Centraliza a montagem dos 35 campos do contrato (``tabs/_contract.py``)
para evitar duplicação em cada ``tests/tabs/<aba>/test_page.py``.

Uso:
    from tests.fixtures.tab_ctx import make_ctx

    ctx = make_ctx()
    ctx = make_ctx(role=lambda: "user")  # override pontual
"""

from __future__ import annotations

from unittest.mock import MagicMock

from huawei_manager.tabs._contract import TabContext


def make_ctx(**overrides: object) -> TabContext:
    """Retorna um ``TabContext`` fake com os campos obrigatórios.

    Por padrão todos os collaborators são ``MagicMock`` e os callables
    são no-ops seguros (``role`` -> "admin", ``device`` -> None, etc.).
    Overrides substituem campos pontualmente.
    """
    fields: dict[str, object] = dict(
        sb=MagicMock(),
        audit=MagicMock(),
        event_bus=MagicMock(),
        role=lambda: "admin",
        device=lambda: None,
        dispatch=lambda fn, *a: fn(*a) if callable(fn) else None,
        require_access=lambda level: True,
        spawn_io=lambda fn, *a: fn(*a) if callable(fn) else None,
        spawn_cpu=lambda fn, *a: fn(*a) if callable(fn) else None,
        watcher=MagicMock(),
        is_mock=lambda: False,
        toggle_mock=lambda: False,
        show_auth_dialog=lambda: None,
        watcher_results=lambda: None,
        set_watcher_results=MagicMock(),
        session=MagicMock(),
        run=MagicMock(),
        set_status=MagicMock(),
        touch_session=MagicMock(),
        cmd_validator=None,
        dry_run=None,
        get_last_config_command=MagicMock(return_value=None),
        set_last_config_command=MagicMock(),
        drv=MagicMock(),
        devices=lambda: [],
        show_page=MagicMock(),
        svc_mode=lambda: "mock",
        ui_bridge=lambda: None,
        ensure_device_ready=MagicMock(return_value=None),
        refresh_devices=MagicMock(),
        show_device_dialog=MagicMock(),
        on_device_selected=MagicMock(),
        delete_device=MagicMock(),
        clear_device_target=MagicMock(),
    )
    fields.update(overrides)
    ctx = TabContext(**fields)  # type: ignore[arg-type]
    return ctx
