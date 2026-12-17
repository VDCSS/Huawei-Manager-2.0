"""Agente: consistência documental, links quebrados e referências obsoletas."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult, Severity

log = logging.getLogger("huawei.agents.docs")

BACKTICK_RE = re.compile(r"`([^`\n]{2,160})`")
LINK_RE = re.compile(r"\]\(([^)\s]{2,200})\)")
PATHLIKE_RE = re.compile(r"^(?:[\w./-]+/)?[\w.-]+\.(?:py|md|json|toml|yaml|yml|sh|bash|css|qss|ui|txt)$")
SKIP_CHARS = set("*{}<>|~$#()[]@:,")
IGNORE_PARTS: frozenset[str] = frozenset(
    {".venv", "node_modules", "graphify-out", ".git", "__pycache__", ".pytest_cache", ".omo"}
)

STALE_PATTERNS: tuple[tuple[str, str, Severity, str], ...] = (
    (r"\bpages/[\w.-]+", "Referência ao diretório pages/ (dissolvido em tabs/)", "warning", "DOC002"),
    (r"handlers/maintenance\.py", "Referência a handlers/maintenance.py (não existe)", "warning", "DOC002"),
    (r"@require_role", "Referência a @require_role (use role_meets/SessionTracker)", "warning", "DOC003"),
    (r"\b10 abas\b", "Documento ainda declara 10 abas (o código tem 11)", "info", "DOC004"),
    (r"huawei-manager-mvp-main", "Referência ao diretório MVP deletado", "error", "DOC005"),
    (r"mvp-desktop", "Referência ao diretório MVP deletado", "error", "DOC005"),
    (r"\bvnf_(?:models|crypto|inventory)\.py\b", "Referência a arquivo vnf_*.py inexistente", "error", "DOC006"),
    (r"\bSisyphus\b", "Referência ao agent Sisyphus (não existe neste harness)", "warning", "DOC007"),
)


def _docs(root: Path) -> list[Path]:
    result: list[Path] = []
    for name in ("README.md", "AGENTS.md"):
        path = root / name
        if path.is_file():
            result.append(path)
    for base in (root / "docs", root / ".opencode"):
        if base.is_dir():
            paths = sorted(base.rglob("*.md"))
            if base.name == ".opencode":
                paths = [p for p in paths if "skills" not in p.parts]
            result.extend(
                path for path in paths if not (set(path.parts) & IGNORE_PARTS)
            )
    return sorted(set(result))


PROJECT_PREFIXES = ("src/", "tests/", "docs/", ".opencode/", "share/", "setup/", "scripts/")


def _is_pathlike(token: str) -> bool:
    token = token.strip().strip("`'\"")
    if not token or any(ch in SKIP_CHARS or ch.isspace() for ch in token):
        return False
    if token.startswith(("http://", "https://", "mailto:", "#", "/")):
        return False
    if token.startswith(PROJECT_PREFIXES):
        return bool(PATHLIKE_RE.match(token) or token.endswith("/"))
    return False


def _target_exists(root: Path, token: str, doc_dir: Path) -> bool:
    cleaned = token.strip().strip("`'\"")
    if cleaned.startswith(("http://", "https://", "mailto:", "#")):
        return True
    cleaned = cleaned.split("#", 1)[0].split("?", 1)[0]
    if not cleaned:
        return True
    for base in (root, doc_dir):
        path = (base / cleaned).resolve()
        try:
            path.relative_to(root.resolve())
        except ValueError:
            return True
        if path.exists():
            return True
    return False


def scan(root: Path) -> AgentResult:
    findings: list[AgentFinding] = []
    seen: set[tuple[str, int, str]] = set()

    for path in _docs(root):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = str(path.relative_to(root))

        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule, message, severity, rule_id in STALE_PATTERNS:
                if re.search(rule, line) and (rel, lineno, rule_id) not in seen:
                    seen.add((rel, lineno, rule_id))
                    findings.append(AgentFinding(
                        path=rel, line=lineno, message=message,
                        severity=severity, rule_id=rule_id, category="docs",
                        suggestion="Atualize a documentação para o estado atual",
                    ))

            for match in BACKTICK_RE.finditer(line):
                token = match.group(1)
                if not _is_pathlike(token) or _target_exists(root, token, path.parent):
                    continue
                if "pages/" in token:
                    continue
                key = (rel, lineno, "DOC001")
                if key in seen:
                    continue
                seen.add(key)
                findings.append(AgentFinding(
                    path=rel, line=lineno,
                    message=f"Referência a caminho inexistente: {token}",
                    severity="error", rule_id="DOC001", category="docs",
                    suggestion="Crie o arquivo ou corrija a referência",
                ))

            for match in LINK_RE.finditer(line):
                token = match.group(1)
                if not _is_pathlike(token) or _target_exists(root, token, path.parent):
                    continue
                key = (rel, lineno, "DOC001:link")
                if key in seen:
                    continue
                seen.add(key)
                findings.append(AgentFinding(
                    path=rel, line=lineno,
                    message=f"Link para caminho inexistente: {token}",
                    severity="error", rule_id="DOC001", category="docs",
                    suggestion="Crie o arquivo ou corrija o link",
                ))

    n = len(findings)
    summary = f"{n} problema(s) de documentação" if n else "Documentação OK"
    return AgentResult(name="docs", status="ok", summary=summary, findings=findings)
