"""Testes de consistência documental — Fase F4.

Valida a consistência interna entre o código e os números declarados em
documentos (README.md, AGENTS.md). Quando o código difere dos docs, o teste
fala qual número está correto no código, para orientar a atualização dos
documentos em F6.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from huawei_manager.services_data import SERVICE_REGISTRY
from huawei_manager.tabs import _TAB_META
from huawei_manager.tabs._contract import TabContext


def test_tabs_meta_count_matches_sidebar():
    """_TAB_META tem uma entrada por aba real; ordem = sidebar."""
    keys = [m.key for m in _TAB_META]
    assert len(keys) == len(set(keys)), f"Chaves duplicadas: {keys}"
    # 11 abas reais no código. Docs (README, AGENTS) declaram 10 — atualizar F6.
    assert len(_TAB_META) == 11, f"Esperadas 11 abas, encontradas {len(_TAB_META)}"


def test_tabs_meta_module_factory_builds():
    """Cada module_factory constrói um TabModule sem exceção."""
    for meta in _TAB_META:
        module = meta.module_factory()
        assert hasattr(module, "build"), f"{meta.key}: sem build()"
        assert hasattr(module, "dispose"), f"{meta.key}: sem dispose()"


def test_tab_context_field_count():
    """TabContext tem 35 campos (docs declaram 34 — atualizar F6)."""
    fields = [f.name for f in dataclasses.fields(TabContext)]
    assert len(fields) == 35, f"Esperados 35 campos, encontrados {len(fields)}: {fields}"


def test_service_registry_unique_ids():
    """SERVICE_REGISTRY não tem IDs duplicados."""
    ids = [s.id for s in SERVICE_REGISTRY]
    assert len(ids) == len(set(ids)), f"IDs duplicados no catálogo: {[i for i in ids if ids.count(i) > 1]}"
    # 164 serviços no código. README declara 144 — atualizar F6.
    assert len(SERVICE_REGISTRY) == 164, f"Esperados 164 serviços, encontrados {len(SERVICE_REGISTRY)}"


def test_doc_references_no_deleted_mvp():
    """Docs versionados não referenciam o diretório MVP deletado.

    ``AGENTS.md`` é local-only (está no ``.gitignore``), então só é
    checado quando presente — no CI apenas ``README.md`` é validado.
    """
    docs = [p for p in (Path("README.md"), Path("AGENTS.md")) if p.is_file()]
    assert Path("README.md") in docs, "README.md ausente do repo"
    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        assert "huawei-manager-mvp-main" not in text, f"{doc} referencia huawei-manager-mvp-main deletado"
        assert "mvp-desktop" not in text, f"{doc} referencia mvp-desktop deletado"


def test_doc_references_real_inventory_files():
    """Docs referenciam os nomes reais de arquivo (device_*, não vnf_*)."""
    readme = Path("README.md").read_text(encoding="utf-8")
    for fake in ("vnf_models.py", "vnf_crypto.py", "vnf_inventory.py"):
        assert fake not in readme, f"README referencia arquivo inexistente: {fake}"
