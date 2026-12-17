"""Agente: imports reais × dependências declaradas no pyproject.toml.

Usa ``sys.stdlib_module_names`` e ``tomllib`` (sem listas hardcoded) e cobre
dependências opcionais (``[project.optional-dependencies]``) e grupos
(``[dependency-groups]``). Imports relativos são locais por definição.
"""

from __future__ import annotations

import ast
import logging
import re
import sys
import tomllib
from pathlib import Path
from typing import cast

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.deps")

LOCAL_PACKAGES: frozenset[str] = frozenset({
    "agents", "huawei_manager", "tests", "_factories", "ensure_env",
    "setup", "src",
})

# Pacotes de ferramentas de desenvolvimento que não são importados pelo código.
DEV_TOOLS: frozenset[str] = frozenset({
    "pytest", "pytest-cov", "pytest-qt", "ruff", "pyright",
})

# Backports/shims de stdlib: necessários em alguns Pythons, mas não importados
# pelo código do projeto (ex.: standard-telnetlib provê `telnetlib` para napalm).
SHIM_PACKAGES: frozenset[str] = frozenset({"standard-telnetlib"})

# Nome da distribuição → módulo importável (quando diferem).
DIST_TO_MODULE: dict[str, str] = {
    "python-dotenv": "dotenv",
    "pyyaml": "yaml",
    "argon2-cffi": "argon2",
    "napalm-huawei-vrp": "napalm_huawei_vrp",
    "standard-telnetlib": "telnetlib",
    "pytest-cov": "pytest_cov",
    "pytest-qt": "pytestqt",
    "pyside6": "pyside6",
}

_SPEC_RE = re.compile(r"[<>=!~;\s\[]")


def _normalize_dist(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(raw: str) -> str:
    name = _SPEC_RE.split(raw.strip(), maxsplit=1)[0]
    return _normalize_dist(name)


def _module_candidates(dist: str) -> set[str]:
    normalized = _normalize_dist(dist)
    candidates = {normalized.replace("-", "_")}
    alias = DIST_TO_MODULE.get(normalized)
    if alias:
        candidates.add(alias)
    return candidates


def _collect_imports(root: Path) -> dict[str, tuple[str, int]]:
    """Top-level import → (arquivo, linha) da primeira ocorrência."""
    imports: dict[str, tuple[str, int]] = {}
    for base in (root / "src", root / "tests", root / "setup"):
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if ".venv" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            rel = str(path.relative_to(root))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        module = alias.name.split(".")[0]
                        imports.setdefault(module, (rel, node.lineno))
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0 or not node.module:
                        continue
                    module = node.module.split(".")[0]
                    imports.setdefault(module, (rel, node.lineno))
    return imports


def _as_table(value: object) -> dict[str, object]:
    """Normaliza um valor TOML desconhecido para ``dict[str, object]``."""
    if not isinstance(value, dict):
        return {}
    table = cast("dict[object, object]", value)
    return {str(key): item for key, item in table.items()}


def _as_str_list(value: object) -> list[str]:
    """Normaliza um valor TOML desconhecido para lista de strings."""
    if not isinstance(value, list):
        return []
    items = cast("list[object]", value)
    return [item for item in items if isinstance(item, str)]


def _parse_declared(root: Path) -> tuple[dict[str, str], set[str]]:
    """Retorna (dist → origem, módulos declarados) do pyproject.toml."""
    pyproject = root / "pyproject.toml"
    declared: dict[str, str] = {}
    if not pyproject.is_file():
        return declared, set()

    try:
        parsed: object = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return declared, set()

    data = _as_table(parsed)
    project = _as_table(data.get("project"))
    for raw in _as_str_list(project.get("dependencies")):
        declared[_requirement_name(raw)] = "runtime"

    options = _as_table(project.get("optional-dependencies"))
    for group, entries in options.items():
        for raw in _as_str_list(entries):
            declared[_requirement_name(raw)] = f"optional:{group}"

    for group, entries in _as_table(data.get("dependency-groups")).items():
        for raw in _as_str_list(entries):
            declared[_requirement_name(raw)] = f"group:{group}"

    modules: set[str] = set()
    for dist in declared:
        modules |= _module_candidates(dist)
    return declared, modules


def scan(root: Path) -> AgentResult:
    """Cruza imports reais com as dependências declaradas."""
    imports = _collect_imports(root)
    declared, declared_modules = _parse_declared(root)
    findings: list[AgentFinding] = []

    if not (root / "pyproject.toml").is_file():
        findings.append(AgentFinding(
            path="pyproject.toml",
            message="pyproject.toml não encontrado",
            severity="warning", rule_id="DEP000", category="dependencias",
            suggestion="Crie o pyproject.toml com as dependências do projeto",
        ))

    stdlib = set(sys.stdlib_module_names) | set(sys.builtin_module_names) | {"__future__"}
    for module, (path, line) in sorted(imports.items()):
        lowered = module.lower()
        if lowered in stdlib or lowered in LOCAL_PACKAGES:
            continue
        if lowered in declared_modules:
            continue
        findings.append(AgentFinding(
            path=path, line=line,
            message=f"Dependência não declarada: {module}",
            severity="warning", rule_id="DEP001", category="dependencias",
            suggestion="Adicione ao [project.dependencies] ou a um extra dev",
        ))

    imported_lower = {m.lower() for m in imports}
    for dist, origin in sorted(declared.items()):
        if dist in DEV_TOOLS or dist in SHIM_PACKAGES:
            continue
        candidates = {m.lower() for m in _module_candidates(dist)}
        if candidates & imported_lower:
            continue
        findings.append(AgentFinding(
            path="pyproject.toml",
            message=f"Dependência declarada mas não importada: {dist} ({origin})",
            severity="info", rule_id="DEP002", category="dependencias",
            suggestion="Remova a dependência ou use-a no código",
        ))

    n = len(findings)
    summary = f"{n} inconsistência(s) de dependências" if n else "Dependências OK"
    return AgentResult(name="deps", status="ok", summary=summary, findings=findings)
