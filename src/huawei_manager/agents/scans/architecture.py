"""Agente: integridade da arquitetura de abas (TabModule/TabContext)."""

from __future__ import annotations

import ast
import logging
import re
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.architecture")

EXPECTED_TABS = 11
EXPECTED_CONTEXT_FIELDS = 35
TABS_DIR = Path("src/huawei_manager/tabs")
TESTS_DIR = Path("tests/tabs")


def _parse_module(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None


def _tab_meta_keys(tree: ast.Module) -> list[str]:
    keys: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            target_names = {
                t.id for t in node.targets if isinstance(t, ast.Name)
            }
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_names = {node.target.id}
        else:
            continue
        if "_TAB_META" not in target_names:
            continue
        value = node.value
        if not isinstance(value, ast.Tuple | ast.List):
            continue
        for elt in value.elts:
            if not isinstance(elt, ast.Call):
                continue
            func = elt.func
            name = func.id if isinstance(func, ast.Name) else (
                func.attr if isinstance(func, ast.Attribute) else ""
            )
            if name != "_TabMeta":
                continue
            key = ""
            if elt.args and isinstance(elt.args[0], ast.Constant) and isinstance(elt.args[0].value, str):
                key = elt.args[0].value
            for kw in elt.keywords:
                if kw.arg == "key" and isinstance(kw.value, ast.Constant):
                    key = str(kw.value.value)
            if key:
                keys.append(key)
    return keys


def _context_fields(tree: ast.Module) -> int | None:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "TabContext":
            return sum(isinstance(child, ast.AnnAssign) for child in node.body)
    return None


ALLOWED_SHARED = frozenset({"_contract", "_ui", "__init__"})


def _imports_forbidden(tree: ast.Module, own_dir: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module = alias.name
                if module == "huawei_manager.app" or module.startswith("huawei_manager.app."):
                    found.append((node.lineno, module))
                elif module.startswith("huawei_manager.tabs."):
                    parts = module.split(".")
                    other = parts[2] if len(parts) > 2 else ""
                    if other and other not in ALLOWED_SHARED and other != own_dir:
                        found.append((node.lineno, module))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level >= 2:
                other = module.split(".")[0] if module else ""
                if other and other not in ALLOWED_SHARED and other != own_dir:
                    found.append((node.lineno, f"{'.' * node.level}{module}"))
                elif not module:
                    for alias in node.names:
                        if alias.name not in ALLOWED_SHARED and alias.name != own_dir:
                            found.append((node.lineno, f"{'.' * node.level}{alias.name}"))
                continue
            if not module:
                continue
            if module == "huawei_manager.app" or module.startswith("huawei_manager.app."):
                found.append((node.lineno, module))
            elif module == "huawei_manager":
                for alias in node.names:
                    if alias.name == "app":
                        found.append((node.lineno, f"{module}.{alias.name}"))
            elif module == "huawei_manager.tabs":
                for alias in node.names:
                    if alias.name not in ALLOWED_SHARED and alias.name != own_dir:
                        found.append((node.lineno, f"{module}.{alias.name}"))
            elif module.startswith("huawei_manager.tabs."):
                parts = module.split(".")
                other = parts[2] if len(parts) > 2 else ""
                if other and other not in ALLOWED_SHARED and other != own_dir:
                    found.append((node.lineno, module))
    return found


def scan(root: Path) -> AgentResult:
    findings: list[AgentFinding] = []
    tabs_file = root / TABS_DIR / "__init__.py"
    contract_file = root / TABS_DIR / "_contract.py"

    if not tabs_file.is_file():
        findings.append(AgentFinding(
            path=str(TABS_DIR / "__init__.py"),
            message="Registry de abas ausente",
            severity="error", rule_id="ARCH001", category="arquitetura",
            suggestion="Crie tabs/__init__.py com _TAB_META",
        ))
        return AgentResult(name="architecture", status="ok",
                           summary="Registry de abas ausente", findings=findings)

    tabs_tree = _parse_module(tabs_file)
    keys = _tab_meta_keys(tabs_tree) if tabs_tree else []
    if len(keys) != EXPECTED_TABS:
        findings.append(AgentFinding(
            path=str(TABS_DIR / "__init__.py"),
            message=f"_TAB_META tem {len(keys)} abas; esperado {EXPECTED_TABS}",
            severity="error", rule_id="ARCH004", category="arquitetura",
            suggestion="Atualize o registry ou o número esperado",
        ))
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        findings.append(AgentFinding(
            path=str(TABS_DIR / "__init__.py"),
            message=f"Chaves duplicadas em _TAB_META: {', '.join(duplicates)}",
            severity="error", rule_id="ARCH004", category="arquitetura",
            suggestion="Use uma key única por aba",
        ))

    for key in keys:
        dirname = key.replace("-", "_")
        tab_dir = root / TABS_DIR / dirname
        for required in ("__init__.py", "page.py"):
            if not (tab_dir / required).is_file():
                findings.append(AgentFinding(
                    path=str(TABS_DIR / dirname / required),
                    message=f"Aba '{key}' sem {required}",
                    severity="error", rule_id="ARCH001", category="arquitetura",
                    suggestion="Crie o arquivo ou ajuste a key/diretório",
                ))
        tests_dir = root / TESTS_DIR / dirname
        if not tests_dir.is_dir() or not list(tests_dir.glob("test_*.py")):
            findings.append(AgentFinding(
                path=str(TESTS_DIR / dirname),
                message=f"Aba '{key}' sem testes em tests/tabs/{dirname}/",
                severity="warning", rule_id="ARCH001", category="arquitetura",
                suggestion="Adicione um teste de página/handlers",
            ))
        if tab_dir.is_dir():
            for path in tab_dir.glob("*.py"):
                tree = _parse_module(path)
                if tree is None:
                    continue
                for line, module in _imports_forbidden(tree, dirname):
                    findings.append(AgentFinding(
                        path=str(path.relative_to(root)), line=line,
                        message=f"Import cruzado proibido: {module}",
                        severity="error", rule_id="ARCH002", category="arquitetura",
                        suggestion="Use o event bus ou uma fachada read-only no App",
                    ))

    contract_tree = _parse_module(contract_file) if contract_file.is_file() else None
    count = _context_fields(contract_tree) if contract_tree else None
    if count != EXPECTED_CONTEXT_FIELDS:
        findings.append(AgentFinding(
            path=str(TABS_DIR / "_contract.py"),
            message=f"TabContext tem {count if count is not None else '?'} campos; esperado {EXPECTED_CONTEXT_FIELDS}",
            severity="error", rule_id="ARCH003", category="arquitetura",
            suggestion="Atualize o contrato e os testes de consistência",
        ))

    if tabs_tree is not None:
        doc = ast.get_docstring(tabs_tree) or ""
        if re.search(r"\b10 abas\b", doc):
            findings.append(AgentFinding(
                path=str(TABS_DIR / "__init__.py"), line=1,
                message="Docstring ainda declara 10 abas",
                severity="info", rule_id="ARCH005", category="arquitetura",
                suggestion="Atualize para 11 abas",
            ))

    n = len(findings)
    summary = f"{n} problema(s) de arquitetura de abas" if n else "Arquitetura de abas OK"
    return AgentResult(name="architecture", status="ok", summary=summary, findings=findings)
