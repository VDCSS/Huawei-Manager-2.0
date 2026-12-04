"""Compat shim: modais da feature de bloqueio da aba Servição.

Os dois diálogos vivem agora em módulos próprios; este módulo só
reexporta os símbolos públicos para não quebrar os call sites
existentes (``tabs/services/handlers.py`` e os testes).

Migração final: importar direto de
``huawei_manager.widgets.block_internet_dialog`` /
``huawei_manager.widgets.block_site_dialog`` e remover este shim.
"""
from __future__ import annotations

from huawei_manager.widgets.block_internet_dialog import (
    BlockInternetDecision,
    BlockInternetDialog,
)
from huawei_manager.widgets.block_site_dialog import (
    BlockSiteDecision,
    BlockSiteDialog,
)

__all__ = [
    "BlockInternetDecision",
    "BlockInternetDialog",
    "BlockSiteDecision",
    "BlockSiteDialog",
]
