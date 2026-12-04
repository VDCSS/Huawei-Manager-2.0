"""Testes de UI da aba Tabela ARP (TabModule lifecycle).

Cobrem construção, attach idempotente, dispose e as fachadas de
fetch/out_widget usadas pelo shell (F6 — cobertura de ``arp/page.py``).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QWidget

from huawei_manager.tabs.arp.page import ArpTab
from tests.fixtures.tab_ctx import make_ctx


def test_build_and_dispose(qtbot):
    tab = ArpTab()
    widget = tab.build(make_ctx())
    qtbot.addWidget(widget)

    assert isinstance(widget, QWidget)
    assert tab.state.out is not None
    assert tab.out_widget() is tab.state.out

    tab.dispose()
    assert tab.state.out is None


def test_attach_is_idempotent():
    tab = ArpTab()
    first, second = make_ctx(), make_ctx()
    tab.attach(first)
    tab.attach(second)
    assert tab._ctx is first


def test_fetch_without_ctx_is_noop():
    ArpTab().fetch_arp()  # guard _ctx is None — não levanta


def test_fetch_dispatches_via_run():
    tab = ArpTab()
    tab.attach(make_ctx(run=lambda fn, *a: fn(*a)))
    tab._handlers.fetch_arp = MagicMock()
    tab.fetch_arp()
    tab._handlers.fetch_arp.assert_called_once()


def test_h_raises_before_build():
    with pytest.raises(RuntimeError, match="não foi construído"):
        ArpTab()._h()
