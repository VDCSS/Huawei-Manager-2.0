"""Agente: encontra definições privadas sem uso em src/ e tests/.

A análise é global (todos os arquivos) para não marcar como morto um método
usado via ``self._x`` em outro módulo. Só reporta nomes privados (``_x``)
com alta confiança: ignora dunders, stubs de ``Protocol``, blocos
``TYPE_CHECKING``, nomes exportados em ``__all__`` e métodos registrados por
decorador (Qt ``@Slot``, pytest ``@fixture`` etc.).
"""

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.dead_code")

DECORATOR_ESCAPES: frozenset[str] = frozenset({
    "Slot", "fixture", "overload", "abstractmethod", "property",
    "cached_property", "validator", "field_validator", "model_validator",
    "on_event", "route", "task",
})

PYTEST_HOOKS: frozenset[str] = frozenset({
    "setup_method", "teardown_method", "setup_class", "teardown_class",
    "setup", "teardown", "main", "run",
})


@dataclass(frozen=True)
class _Definition:
    name: str
    path: str
    line: int


def _py_files(root: Path, subdir: str) -> list[Path]:
    base = root / subdir
    return sorted(base.rglob("*.py")) if base.is_dir() else []


def _base_names(node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names: set[str] = set()
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def _is_type_checking(node: ast.If) -> bool:
    test = node.test
    return isinstance(test, ast.Name) and test.id == "TYPE_CHECKING"


def _collect_all_names(tree: ast.AST) -> set[str]:
    """Nomes exportados via ``__all__``."""
    exported: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            continue
        value = node.value
        if isinstance(value, ast.List | ast.Tuple):
            for elt in value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    exported.add(elt.value)
    return exported


class _DefinitionCollector(ast.NodeVisitor):
    """Coleta definições, ignorando TYPE_CHECKING e corpos de Protocol."""

    def __init__(self, rel: str) -> None:
        self.rel = rel
        self.definitions: list[_Definition] = []
        self.protocol_depth = 0
        self._type_checking_depth = 0

    def visit_If(self, node: ast.If) -> None:
        if _is_type_checking(node):
            self._type_checking_depth += 1
            for child in node.body:
                self.visit(child)
            self._type_checking_depth -= 1
            for child in node.orelse:
                self.visit(child)
            return
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if not self._type_checking_depth:
            self.definitions.append(_Definition(node.name, self.rel, node.lineno))
        is_protocol = "Protocol" in _base_names(node)
        if is_protocol:
            self.protocol_depth += 1
        for child in node.body:
            self.visit(child)
        if is_protocol:
            self.protocol_depth -= 1

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not self._type_checking_depth and not self.protocol_depth:
            if not (_decorator_names(node) & DECORATOR_ESCAPES):
                self.definitions.append(_Definition(node.name, self.rel, node.lineno))
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if not self._type_checking_depth:
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.startswith("_"):
                    self.definitions.append(_Definition(target.id, self.rel, node.lineno))
        self.generic_visit(node)


def _collect_src_definitions(root: Path) -> tuple[list[_Definition], set[str]]:
    definitions: list[_Definition] = []
    escaped: set[str] = set()

    for path in _py_files(root, "src"):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        rel = str(path.relative_to(root))
        escaped |= _collect_all_names(tree)
        collector = _DefinitionCollector(rel)
        collector.visit(tree)
        definitions.extend(collector.definitions)

    return definitions, escaped


def _collect_uses(root: Path) -> set[str]:
    used: set[str] = set()
    for subdir in ("src", "tests"):
        for path in _py_files(root, subdir):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    used.add(node.id)
                elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                    used.add(node.attr)
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if alias.name != "*":
                            used.add(alias.name)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if node.value.startswith("_") and len(node.value) > 1:
                        used.add(node.value)
    return used


def scan(root: Path) -> AgentResult:
    """Reporta definições privadas de src/ nunca referenciadas em src/ ou tests/."""
    definitions, escaped = _collect_src_definitions(root)
    used = _collect_uses(root)
    findings: list[AgentFinding] = []
    seen: set[str] = set()

    for definition in definitions:
        name = definition.name
        if not name.startswith("_") or name.startswith("__"):
            continue
        if name == "_" or name in PYTEST_HOOKS or name in escaped or name in used:
            continue
        if name in seen:
            continue
        seen.add(name)
        findings.append(AgentFinding(
            path=definition.path,
            line=definition.line,
            message=f"'{name}' definido mas nunca referenciado",
            severity="warning",
            rule_id="DEAD001",
            category="qualidade",
            suggestion="Remova a definição ou adicione uso/teste",
        ))

    n = len(findings)
    summary = f"{n} definição(ões) privada(s) sem uso" if n else "Nenhum código morto"
    return AgentResult(name="dead_code", status="ok", summary=summary, findings=findings)
