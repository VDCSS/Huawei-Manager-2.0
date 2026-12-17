"""Agente: higiene do repositório (marcadores, segredos versionados, prints)."""

from __future__ import annotations

import ast
import io
import logging
import re
import subprocess
import tokenize
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.repo_hygiene")

IGNORE_PARTS: frozenset[str] = frozenset(
    {".venv", "__pycache__", ".git", ".pytest_cache", ".ruff_cache", "node_modules", "graphify-out"}
)
TEXT_SUFFIXES: frozenset[str] = frozenset(
    {".py", ".md", ".toml", ".yaml", ".yml", ".json", ".sh", ".bash", ".cfg", ".ini", ".txt"}
)
TYPING_IGNORE_RE = re.compile(r"#\s*type:\s*ignore(?!\[)")
MARKER_RE = re.compile(r"\b(?:TODO|FIXME|XXX|HACK)\b")
SECRET_FILE_RE = re.compile(r"(^|/)(?:\.env|secrets?[^/]*)$")
# Arquivos cifrados com SOPS são seguros para versionar.
SECRET_ALLOWLIST: frozenset[str] = frozenset({"secrets.enc.yaml"})


def _text_files(root: Path) -> list[Path]:
    result: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in IGNORE_PARTS for part in path.parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name.startswith(".env"):
            result.append(path)
    return sorted(result)


def _conflict_markers(rel: str, text: str) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    in_conflict = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        if line.startswith("<<<<<<<"):
            in_conflict = True
        if line.startswith(">>>>>>>") and in_conflict:
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="Marcador de conflito de merge não resolvido",
                severity="error", rule_id="HYG001", category="higiene",
                suggestion="Resolva o conflito e remova os marcadores",
            ))
            in_conflict = False
    return findings


def _comment_findings(path: Path, rel: str, source: str) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            comment = token.string
            if TYPING_IGNORE_RE.search(comment):
                findings.append(AgentFinding(
                    path=rel, line=token.start[0],
                    message="`# type: ignore` sem código de erro",
                    severity="info", rule_id="HYG006", category="higiene",
                    suggestion="Especifique o código: `# type: ignore[code]`",
                ))
            marker = MARKER_RE.search(comment)
            if path.suffix == ".py" and "src/huawei_manager" in rel and marker is not None:
                findings.append(AgentFinding(
                    path=rel, line=token.start[0],
                    message=f"Marcador pendente: {marker.group(0)}",
                    severity="info", rule_id="HYG002", category="higiene",
                    suggestion="Resolva ou registre a pendência numa issue",
                ))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return findings
    return findings


def _bare_except_findings(rel: str, tree: ast.Module) -> list[AgentFinding]:
    return [
        AgentFinding(
            path=rel, line=node.lineno,
            message="`except:` bare engole exceções",
            severity="warning", rule_id="HYG005", category="higiene",
            suggestion="Capture exceções específicas de exceptions.py",
        )
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler) and node.type is None
    ]


def _print_findings(rel: str, tree: ast.Module) -> list[AgentFinding]:
    if not rel.startswith("src/huawei_manager/") or rel.endswith("__main__.py"):
        return []
    findings: list[AgentFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else ""
        )
        if name == "print":
            findings.append(AgentFinding(
                path=rel, line=node.lineno,
                message="print() em código de aplicação",
                severity="warning", rule_id="HYG004", category="higiene",
                suggestion="Use logging estruturado",
            ))
    return findings


def _tracked_secret_files(root: Path) -> set[str]:
    try:
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=root, capture_output=True, text=True, timeout=5, check=False,
        )
        if proc.returncode == 0:
            return {
                line for line in proc.stdout.splitlines()
                if SECRET_FILE_RE.search(line)
                and line not in {".env.example"}
                and Path(line).name not in SECRET_ALLOWLIST
            }
    except (OSError, subprocess.SubprocessError):
        pass
    return set()


def _ignored_by_gitignore(root: Path) -> bool:
    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        return False
    text = gitignore.read_text(encoding="utf-8", errors="ignore")
    return any(
        line.strip().rstrip("/") in {".env", ".env*", "*.env", "secrets*"}
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )


def _secret_file_findings(root: Path) -> list[AgentFinding]:
    tracked = _tracked_secret_files(root)
    if tracked:
        return [
            AgentFinding(
                path=name,
                message="Arquivo de segredos versionado no git",
                severity="error", rule_id="HYG003", category="higiene",
                suggestion="Remova do índice (`git rm --cached`) e adicione ao .gitignore",
            )
            for name in sorted(tracked)
        ]

    if _ignored_by_gitignore(root):
        return []
    return [
        AgentFinding(
            path=str(path.relative_to(root)),
            message="Arquivo de segredos presente sem regra no .gitignore",
            severity="error", rule_id="HYG003", category="higiene",
            suggestion="Adicione ao .gitignore e mantenha apenas o .env.example",
        )
        for path in sorted(root.glob(".env*"))
        if path.is_file() and path.name != ".env.example"
    ]


def scan(root: Path) -> AgentResult:
    """Varre marcadores de merge, segredos versionados e anti-patterns."""
    findings: list[AgentFinding] = []
    for path in _text_files(root):
        try:
            source = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = str(path.relative_to(root))
        findings.extend(_conflict_markers(rel, source))
        if path.suffix == ".py":
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                continue
            findings.extend(_print_findings(rel, tree))
            findings.extend(_bare_except_findings(rel, tree))
            findings.extend(_comment_findings(path, rel, source))

    findings.extend(_secret_file_findings(root))

    n = len(findings)
    summary = f"{n} problema(s) de higiene" if n else "Higiene OK"
    return AgentResult(name="repo_hygiene", status="ok", summary=summary, findings=findings)
