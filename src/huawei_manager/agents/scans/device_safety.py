"""Agente: invariantes de segurança de operações em dispositivos.

Regras de alta confiança (sem heurística sobre o catálogo de serviços):

``DEV001`` ``audit_log.py`` expõe o schema de auditoria completo + hash chain.
``DEV002`` ``device_inventory.py`` cifra ``password``/``ssh_key`` ao salvar.
``DEV003`` ``@require_role`` não existe neste projeto (usar ``role_meets``).
``DEV007`` divergência entre ``AGENTS.md`` e o código do inventário.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.device_safety")

AUDIT_FILE = Path("src/huawei_manager/audit_log.py")
INVENTORY_FILE = Path("src/huawei_manager/device_inventory.py")
AGENTS_FILE = Path("AGENTS.md")

AUDIT_FIELDS: frozenset[str] = frozenset(
    {"timestamp", "op", "user", "host", "status", "duration_ms", "session_id", "category"}
)

IGNORE_PARTS: frozenset[str] = frozenset(
    {".venv", "__pycache__", ".git", ".pytest_cache", ".ruff_cache", "graphify-out"}
)


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None


def _class_fields(tree: ast.Module, class_name: str) -> set[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {
                child.target.id
                for child in node.body
                if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name)
            }
    return set()


def _audit_findings(root: Path) -> list[AgentFinding]:
    path = root / AUDIT_FILE
    if not path.is_file():
        return []
    tree = _parse(path)
    if tree is None:
        return [AgentFinding(
            path=str(AUDIT_FILE), message="audit_log.py não pôde ser analisado",
            severity="warning", rule_id="DEV001", category="dispositivos",
            suggestion="Corrija o erro de sintaxe do módulo",
        )]

    findings: list[AgentFinding] = []
    fields = _class_fields(tree, "AuditEntry")
    missing = AUDIT_FIELDS - fields
    if missing:
        findings.append(AgentFinding(
            path=str(AUDIT_FILE),
            message=f"Schema de auditoria sem campos: {', '.join(sorted(missing))}",
            severity="warning", rule_id="DEV001", category="dispositivos",
            suggestion="Preserve os campos do schema ao estender AuditEntry",
        ))

    text = path.read_text(encoding="utf-8", errors="ignore")
    if "hmac" not in text or "previous_hash" not in text:
        findings.append(AgentFinding(
            path=str(AUDIT_FILE),
            message="Hash chain/HMAC ausente no log de auditoria",
            severity="warning", rule_id="DEV001", category="dispositivos",
            suggestion="Mantenha HMAC-SHA256 + hash chain em audit_log.py",
        ))
    return findings


def _save_devices_calls(tree: ast.Module) -> list[ast.Call]:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "save_devices":
            return [
                child for child in ast.walk(node)
                if isinstance(child, ast.Call)
                and (
                    (isinstance(child.func, ast.Name) and child.func.id == "_encrypt_val")
                    or (isinstance(child.func, ast.Attribute) and child.func.attr == "_encrypt_val")
                )
            ]
    return []


def _inventory_findings(root: Path) -> list[AgentFinding]:
    path = root / INVENTORY_FILE
    if not path.is_file():
        return []
    tree = _parse(path)
    if tree is None:
        return []

    calls = _save_devices_calls(tree)
    if len(calls) < 2:
        return [AgentFinding(
            path=str(INVENTORY_FILE),
            message="save_devices não cifra password e ssh_key (esperado 2 chamadas a _encrypt_val)",
            severity="error", rule_id="DEV002", category="dispositivos",
            suggestion="Cifre password/ssh_key antes de gravar o inventário",
        )]
    return []


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def _require_role_findings(root: Path) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    for base in (root / "src", root / "tests"):
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if any(part in IGNORE_PARTS for part in path.parts):
                continue
            tree = _parse(path)
            if tree is None:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    continue
                if "require_role" not in _decorator_names(node):
                    continue
                findings.append(AgentFinding(
                    path=str(path.relative_to(root)), line=node.lineno,
                    message="@require_role não existe; use role_meets/require_access",
                    severity="warning", rule_id="DEV003", category="dispositivos",
                    suggestion="Verifique o papel com role_meets() ou ctx.require_access()",
                ))
    return findings


def _doc_divergence(root: Path) -> list[AgentFinding]:
    doc = root / AGENTS_FILE
    inventory = root / INVENTORY_FILE
    if not doc.is_file() or not inventory.is_file():
        return []
    text = doc.read_text(encoding="utf-8", errors="ignore")
    lowered = text.lower()
    has_password_claim = (
        "não persiste password" in lowered or "nao persiste password" in lowered
    )
    # Forma precisa ("não persiste password em claro") não é divergência.
    clarified = (
        "não persiste password em claro" in lowered
        or "nao persiste password em claro" in lowered
    )
    if not has_password_claim or clarified:
        return []
    if "_encrypt_val" not in inventory.read_text(encoding="utf-8", errors="ignore"):
        return []
    return [AgentFinding(
        path=str(AGENTS_FILE),
        message="AGENTS.md diz que o inventário não persiste password, mas o código cifra e persiste",
        severity="info", rule_id="DEV007", category="dispositivos",
        suggestion="Atualize o texto para 'não persiste password em claro'",
    )]


def scan(root: Path) -> AgentResult:
    """Checa invariantes de auditoria, inventário e RBAC de dispositivos."""
    findings = [
        *_audit_findings(root),
        *_inventory_findings(root),
        *_require_role_findings(root),
        *_doc_divergence(root),
    ]
    n = len(findings)
    summary = f"{n} problema(s) de segurança de dispositivo" if n else "Operações de dispositivo OK"
    return AgentResult(name="device_safety", status="ok", summary=summary, findings=findings)
