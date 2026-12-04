"""Testes de UI da aba Info do Sistema (TabModule lifecycle).

Cobrem construção, attach idempotente, dispose e as fachadas de
fetch/out_widget usadas pelo shell (F6 — cobertura de ``info/page.py``).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QWidget

from huawei_manager.tabs.info.page import InfoTab
from tests.fixtures.tab_ctx import make_ctx


def test_build_and_dispose(qtbot):
    tab = InfoTab()
    widget = tab.build(make_ctx())
    qtbot.addWidget(widget)

    assert isinstance(widget, QWidget)
    assert tab.state.out is not None
    assert tab.out_widget() is tab.state.out

    tab.dispose()
    assert tab.state.out is None


def test_attach_is_idempotent():
    tab = InfoTab()
    first, second = make_ctx(), make_ctx()
    tab.attach(first)
    tab.attach(second)
    assert tab._ctx is first


def test_fetch_without_ctx_is_noop():
    InfoTab().fetch_info()  # guard _ctx is None — não levanta


def test_fetch_dispatches_via_run():
    tab = InfoTab()
    tab.attach(make_ctx(run=lambda fn, *a: fn(*a)))
    tab._handlers.fetch_info = MagicMock()
    tab.fetch_info()
    tab._handlers.fetch_info.assert_called_once()


def test_h_raises_before_build():
    with pytest.raises(RuntimeError, match="não foi construído"):
        InfoTab()._h()
