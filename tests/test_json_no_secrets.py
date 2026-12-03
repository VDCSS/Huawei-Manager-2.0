"""Guarda de fase F0 para segredos em JSON de inventário e fixtures.

Contrato de contenção: nenhum arquivo JSON sob
src/huawei_manager/data/vnf_inventory.json nem os fixtures em tests/fixtures
pode conter os campos ``password`` ou ``ssh_key`` preenchidos (não vazios).
Valores encontrados são ofuscados na mensagem de falha — nunca impressos.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
INVENTORY = REPO_ROOT / "src" / "huawei_manager" / "data" / "vnf_inventory.json"
FIXTURES = REPO_ROOT / "tests" / "fixtures"

SECRET_FIELDS = ("password", "ssh_key")
# Detecta "password": "qualquer coisa não vazia" / "ssh_key": "..." fora de
# JSON estruturado (ex.: fixtures de texto).
_JSON_SECRET = re.compile(r'"(?:password|ssh_key)"\s*:\s*"([^"]*)"')


def _scan_obj(obj, location: str, findings: list[tuple[str, str]]) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in SECRET_FIELDS and isinstance(value, str) and value.strip():
                findings.append((location, key))
            _scan_obj(value, f"{location}.{key}", findings)
    elif isinstance(obj, list):
        for index, item in enumerate(obj):
            _scan_obj(item, f"{location}[{index}]", findings)


def _collect_files() -> list[Path]:
    files = [INVENTORY]
    if FIXTURES.is_dir():
        files.extend(sorted(p for p in FIXTURES.rglob("*") if p.is_file()))
    return files


@pytest.mark.parametrize(
    "path", _collect_files(), ids=lambda p: str(p.relative_to(REPO_ROOT))
)
def test_json_file_has_no_filled_secret_fields(path: Path) -> None:
    findings: list[tuple[str, str]] = []
    rel = str(path.relative_to(REPO_ROOT))

    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        _scan_obj(data, rel, findings)
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in _JSON_SECRET.finditer(text):
            if match.group(1).strip():
                field = match.group(0).split(":", 1)[0].strip('" ')
                findings.append((rel, field))

    assert not findings, (
        f"Campos secretos preenchidos encontrados em {rel}:\n"
        + "\n".join(f"  - {loc}::{field} = <preenchido>" for loc, field in findings)
    )
