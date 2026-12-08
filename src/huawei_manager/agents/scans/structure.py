"""Agente: valida estrutura de diretórios e arquivos esperados."""

from __future__ import annotations

import logging
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.structure")

REQUIRED_DIRS: tuple[str, ...] = (
    "src/huawei_manager",
    "src/huawei_manager/data",
    "src/huawei_manager/tabs",
    "src/huawei_manager/tabs/gerencia",
    "tests",
    "tests/tabs",
    "share/icons",
    "share/shell",
    "share/shell/completion",
    "setup",
)

REQUIRED_FILES: tuple[str, ...] = (
    "src/huawei_manager/__init__.py",
    "src/huawei_manager/app.py",
    "src/huawei_manager/tabs/__init__.py",
    "src/huawei_manager/tabs/_contract.py",
    "src/huawei_manager/tabs/_ui.py",
    "src/huawei_manager/tabs/gerencia/page.py",
    "src/huawei_manager/handlers/__init__.py",
    "src/huawei_manager/session.py",
    "src/huawei_manager/topology.py",
    "src/huawei_manager/vault.py",
    "src/huawei_manager/services/__init__.py",
    "src/huawei_manager/utils.py",
    "src/huawei_manager/audit_log.py",
    "src/huawei_manager/constants.py",
    "src/huawei_manager/widgets/__init__.py",
    "src/huawei_manager/_config.py",
    "pyproject.toml",
    "Makefile",
    "setup/install.sh",
    "README.md",
    "AGENTS.md",
)


def _finding(path: str, message: str, suggestion: str) -> AgentFinding:
    return AgentFinding(
        path=path,
        message=message,
        severity="error",
        rule_id="STR001",
        category="estrutura",
        suggestion=suggestion,
    )


def scan(root: Path) -> AgentResult:
    """Valida diretórios e arquivos obrigatórios do projeto."""
    findings: list[AgentFinding] = []

    for d in REQUIRED_DIRS:
        if not (root / d).is_dir():
            findings.append(_finding(d, f"Diretório obrigatório ausente: {d}", "Crie o diretório"))

    for f in REQUIRED_FILES:
        if not (root / f).is_file():
            findings.append(_finding(f, f"Arquivo obrigatório ausente: {f}", "Verifique se o arquivo existe"))

    n = len(findings)
    summary = f"{n} problema(s) de estrutura" if n else "Estrutura OK"
    return AgentResult(name="structure", status="ok", summary=summary, findings=findings)
