"""Agente: constantes de constants.py sem uso em Python, QSS, UI ou docs."""

from __future__ import annotations

import ast
import logging
import re
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.cross_ref")

CONST_MODULE = "huawei_manager.constants"
TEXT_SUFFIXES = frozenset({".qss", ".css", ".ui", ".md", ".json", ".yaml", ".yml", ".toml", ".txt"})
IGNORE_PARTS = frozenset({".venv", ".git", "graphify-out", "__pycache__", "node_modules", ".pytest_cache"})


def _const_definitions(path: Path) -> list[tuple[str, int]]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    result: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    result.append((target.id, node.lineno))
    return result


def _python_uses(root: Path) -> tuple[set[str], set[str]]:
    used: set[str] = set()
    all_aliases: set[str] = set()
    for base in (root / "src", root / "tests"):
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            file_aliases: set[str] = set()
            nodes = list(ast.walk(tree))
            for node in nodes:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == CONST_MODULE:
                            name = alias.asname or alias.name
                            file_aliases.add(name)
                            all_aliases.add(name)
                elif isinstance(node, ast.ImportFrom):
                    if node.module == CONST_MODULE:
                        used |= {alias.name for alias in node.names if alias.name != "*"}
                    elif node.module == "huawei_manager":
                        for alias in node.names:
                            if alias.name == "constants":
                                name = alias.asname or alias.name
                                file_aliases.add(name)
                                all_aliases.add(name)
            for node in nodes:
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id.isupper():
                    used.add(node.id)
                elif isinstance(node, ast.Attribute) and node.attr.isupper():
                    if isinstance(node.value, ast.Name) and node.value.id in file_aliases:
                        used.add(node.attr)
    return used, all_aliases


def _text_uses(root: Path) -> set[str]:
    used: set[str] = set()
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if any(part in IGNORE_PARTS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in re.finditer(r"\b[A-Z][A-Z0-9_]{2,}\b", text):
            used.add(match.group(0))
    return used


def scan(root: Path) -> AgentResult:
    """Cruza definições de constants.py com referências em código e assets."""
    const_file = root / "src" / "huawei_manager" / "constants.py"
    if not const_file.is_file():
        return AgentResult(
            name="cross_ref", status="error",
            summary="constants.py não encontrado", findings=[],
        )

    definitions = _const_definitions(const_file)
    python_used, _aliases = _python_uses(root)
    used = python_used | _text_uses(root)
    findings = [
        AgentFinding(
            path="src/huawei_manager/constants.py",
            line=line,
            message=f"Constante '{name}' definida mas não referenciada",
            severity="info", rule_id="XREF001", category="qualidade",
            suggestion="Remova a constante ou adicione uso",
        )
        for name, line in definitions
        if name not in used
    ]

    n = len(findings)
    summary = f"{n} constante(s) de constants.py não referenciada(s)" if n else "Cross-refs OK"
    return AgentResult(name="cross_ref", status="ok", summary=summary, findings=findings)
