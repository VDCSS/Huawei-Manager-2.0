"""Agente: credenciais hardcoded, comandos perigosos e exposição de secrets."""

from __future__ import annotations

import ast
import logging
import re
import stat
from pathlib import Path

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.security")

IGNORE_PARTS: frozenset[str] = frozenset({
    ".venv", "__pycache__", ".git", ".pytest_cache", ".ruff_cache",
    "node_modules", "graphify-out", "logs",
})

IGNORE_FILES: frozenset[str] = frozenset({
    ".env",              # ambiente lab — credenciais dummy propositais
    ".env.example",      # template
    "secrets.enc.yaml",  # SOPS-encriptado
})

TEXT_SUFFIXES: frozenset[str] = frozenset({
    ".py", ".sh", ".bash", ".env", ".txt", ".yaml", ".yml",
    ".toml", ".cfg", ".json", ".ini",
})

PLACEHOLDERS: frozenset[str] = frozenset({
    "", "password", "passwd", "secret", "token", "apikey", "api_key",
    "dummy", "test", "testing", "example", "changeme", "change-me",
    "your-password", "your_password", "your-token", "your_token",
    "none", "null", "***", "********",
})

CREDENTIAL_RE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|apikey)\b\s*[=:]\s*[\"']([^\"']{4,})[\"']"
)
PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----")
AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
URL_CREDENTIAL_RE = re.compile(r"(?i)\b(?:https?|ftp)://[^/\s:@]+:[^/\s@]+@")
VERIFY_FALSE_RE = re.compile(r"\bverify\s*=\s*False\b")
SHELL_TRUE_RE = re.compile(r"\bshell\s*=\s*True\b")
PICKLE_RE = re.compile(r"\bpickle\.loads?\s*\(")
WEAK_HASH_RE = re.compile(r"\bhashlib\.(?:md5|sha1)\s*\(")


def _files(root: Path) -> list[Path]:
    """Varre áreas de produção/config — testes têm fixtures sintéticas."""
    bases = [
        root / "src",
        root / "setup",
        root / "share" / "shell",
        root / "scripts",
    ]
    result: list[Path] = []
    for base in bases:
        if not base.exists():
            continue
        paths = [base] if base.is_file() else list(base.rglob("*"))
        for path in paths:
            if not path.is_file():
                continue
            if any(part in IGNORE_PARTS for part in path.parts):
                continue
            if path.name in IGNORE_FILES:
                continue
            if path.suffix.lower() in TEXT_SUFFIXES or path.name.startswith(".env"):
                result.append(path)
    for path in (root / "pyproject.toml", root / ".sops.yaml"):
        if path.is_file():
            result.append(path)
    return result


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in PLACEHOLDERS:
        return True
    if lowered.startswith(("<", "${", "{{", "%(", "gAAAA")):
        return True
    return set(lowered) <= {"*", "x", "-"}


def _is_suppressed(line: str) -> bool:
    lowered = line.lower()
    return "# nosec" in lowered or "noqa: s" in lowered or "pragma: allowlist secret" in lowered


def _credential_finding(line: str, match: re.Match[str]) -> bool:
    value = match.group(2)
    if _is_placeholder(value):
        return False
    # Membros de Enum/StrEnum com valor sentinela (ex.: PASSWORD = "password").
    target = line.split(match.group(0), 1)[0].strip()
    if target.isupper() and value.strip().lower() in PLACEHOLDERS:
        return False
    return True


def _scan_text(rel: str, text: str) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    is_test = rel.startswith("tests/")

    for lineno, line in enumerate(text.splitlines(), start=1):
        if _is_suppressed(line):
            continue
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue

        match = CREDENTIAL_RE.search(line)
        if match and _credential_finding(line, match):
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="Credencial em texto claro",
                severity="error", rule_id="SEC001", category="seguranca",
                suggestion="Use SecretsBackend/vault.py em vez de string literal",
                doc_url="AGENTS.md#segurança-primeiro-fail-closed",
            ))

        if PRIVATE_KEY_RE.search(line):
            # Chaves em fixtures de teste são sintéticas; não reportar.
            if not is_test:
                findings.append(AgentFinding(
                    path=rel, line=lineno,
                    message="Chave privada incorporada no código",
                    severity="error", rule_id="SEC002", category="seguranca",
                    suggestion="Mova a chave para o secrets backend",
                ))

        if AWS_KEY_RE.search(line):
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="Credencial AWS hardcoded",
                severity="error", rule_id="SEC003", category="seguranca",
                suggestion="Use variável de ambiente/secrets backend",
            ))

        if URL_CREDENTIAL_RE.search(line):
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="Credencial embutida em URL",
                severity="error", rule_id="SEC004", category="seguranca",
                suggestion="Remova user:password da URL e use o secrets backend",
            ))

        if VERIFY_FALSE_RE.search(line):
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="Verificação TLS desabilitada",
                severity="error", rule_id="SEC005", category="seguranca",
                suggestion="Habilite a verificação TLS; em teste, use mock",
            ))

        if SHELL_TRUE_RE.search(line):
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="subprocess executado via shell",
                severity="warning", rule_id="SEC006", category="seguranca",
                suggestion="Passe uma lista de argumentos e evite shell",
            ))

        if PICKLE_RE.search(line):
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="desserialização com pickle",
                severity="warning", rule_id="SEC008", category="seguranca",
                suggestion="Prefira JSON ou valide a origem do dado",
            ))

        if WEAK_HASH_RE.search(line) and "usedforsecurity=False" not in line:
            findings.append(AgentFinding(
                path=rel, line=lineno,
                message="Hash criptograficamente fraco (md5/sha1)",
                severity="warning", rule_id="SEC009", category="seguranca",
                suggestion="Use sha256/blake2 para integridade",
            ))

    return findings


def _eval_exec_findings(rel: str, text: str) -> list[AgentFinding]:
    """Detecta chamadas ao builtin eval/exec sem confundir ``Qt.exec()``."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    findings: list[AgentFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id not in {"eval", "exec"}:
            continue
        findings.append(AgentFinding(
            path=rel, line=node.lineno,
            message=f"Uso de {node.func.id}()",
            severity="warning", rule_id="SEC007", category="seguranca",
            suggestion="Evite avaliação dinâmica de código",
        ))
    return findings


def _world_writable(root: Path) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    candidates = [
        root / "src" / "huawei_manager" / "data",
        root / "setup",
        root / "share" / "shell",
    ]
    for base in candidates:
        if not base.exists():
            continue
        paths = [base] if base.is_file() else list(base.rglob("*"))
        for path in paths:
            if not path.is_file():
                continue
            try:
                mode = path.stat().st_mode
            except OSError:
                continue
            if mode & stat.S_IWOTH:
                findings.append(AgentFinding(
                    path=str(path.relative_to(root)),
                    message="Arquivo world-writable",
                    severity="warning", rule_id="SEC010", category="seguranca",
                    suggestion=f"Rode: chmod o-w {path}",
                ))
    return findings


def scan(root: Path) -> AgentResult:
    """Varre o projeto por segredos hardcoded, comandos perigosos e permissões."""
    findings: list[AgentFinding] = []
    seen: set[tuple[str, int, str]] = set()

    for path in _files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = str(path.relative_to(root))
        for finding in _scan_text(rel, text):
            key = (finding.path, finding.line or 0, finding.rule_id)
            if key in seen:
                continue
            seen.add(key)
            findings.append(finding)
        if path.suffix == ".py":
            findings.extend(_eval_exec_findings(rel, text))

    findings.extend(_world_writable(root))

    n = len(findings)
    summary = f"{n} problema(s) de segurança" if n else "Nenhum problema de segurança"
    return AgentResult(name="security", status="ok", summary=summary, findings=findings)
