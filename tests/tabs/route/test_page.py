"""Testes de UI da aba Roteamento (TabModule lifecycle + filtro).

Cobrem construção, attach idempotente, dispose, fachadas de fetch e a
tradução label→fkey do combobox (F6 — cobertura de ``route/page.py``).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QWidget

from huawei_manager.tabs.route.page import RouteTab
from tests.fixtures.tab_ctx import make_ctx


def test_build_and_dispose(qtbot):
    tab = RouteTab()
    widget = tab.build(make_ctx())
    qtbot.addWidget(widget)

    assert isinstance(widget, QWidget)
    assert tab.state.out is not None
    assert tab.state.filter_cb is not None
    assert tab.out_widget() is tab.state.out

    tab.dispose()
    assert tab.state.out is None
    assert tab.state.filter_cb is None


def test_attach_is_idempotent():
    tab = RouteTab()
    first, second = make_ctx(), make_ctx()
    tab.attach(first)
    tab.attach(second)
    assert tab._ctx is first


def test_filter_label_without_build_uses_state_var():
    tab = RouteTab()
    tab.state.filter_var = "Qualquer"
    assert tab.filter_label() == "Qualquer"


def test_filter_label_after_build_reads_combobox(qtbot):
    tab = RouteTab()
    widget = tab.build(make_ctx())
    qtbot.addWidget(widget)
    assert tab.filter_label() == "Tabela de Rotas do Roteador"


def test_fetch_route_without_ui_uses_routing():
    tab = RouteTab()
    tab.attach(make_ctx(run=lambda fn, *a: fn(*a)))
    tab._handlers.fetch_route = MagicMock()
    tab.fetch_route()
    tab._handlers.fetch_route.assert_called_once_with("routing")


def test_fetch_route_maps_selected_label_to_fkey(qtbot):
    tab = RouteTab()
    widget = tab.build(make_ctx(run=lambda fn, *a: fn(*a)))
    qtbot.addWidget(widget)

    tab.state.filter_cb.setCurrentText("Vizinhos BGP (Roteamento entre Sistemas)")
    tab._handlers.fetch_route = MagicMock()
    tab.fetch_route()
    tab._handlers.fetch_route.assert_called_once_with("bgp")


def test_fetch_route_without_ctx_is_noop():
    RouteTab().fetch_route()  # guard _ctx is None — não levanta


def test_h_raises_before_build():
    with pytest.raises(RuntimeError, match="não foi construído"):
        RouteTab()._h()
