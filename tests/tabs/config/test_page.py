"""Testes de UI da aba Configuração Atual (TabModule lifecycle).

Cobrem construção, attach idempotente, dispose e as fachadas de
fetch/out_widget usadas pelo shell (F6 — cobertura de ``config/page.py``).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QWidget

from huawei_manager.tabs.config.page import ConfigTab
from tests.fixtures.tab_ctx import make_ctx


def test_build_and_dispose(qtbot):
    tab = ConfigTab()
    widget = tab.build(make_ctx())
    qtbot.addWidget(widget)

    assert isinstance(widget, QWidget)
    assert tab.state.out is not None
    assert tab.out_widget() is tab.state.out

    tab.dispose()
    assert tab.state.out is None


def test_attach_is_idempotent():
    tab = ConfigTab()
    first, second = make_ctx(), make_ctx()
    tab.attach(first)
    tab.attach(second)
    assert tab._ctx is first


def test_fetch_without_ctx_is_noop():
    ConfigTab().fetch_config()  # guard _ctx is None — não levanta


def test_fetch_dispatches_via_run():
    tab = ConfigTab()
    tab.attach(make_ctx(run=lambda fn, *a: fn(*a)))
    tab._handlers.fetch_config = MagicMock()
    tab.fetch_config()
    tab._handlers.fetch_config.assert_called_once()


def test_h_raises_before_build():
    with pytest.raises(RuntimeError, match="não foi construído"):
        ConfigTab()._h()
