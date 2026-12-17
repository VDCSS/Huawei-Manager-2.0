"""Modelo de dados dos agentes de varredura do projeto."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Literal

Severity = Literal["error", "warning", "info"]
Status = Literal["ok", "info", "warning", "error", "timeout", "failed"]

_SEVERITY_RANK: dict[str, int] = {"info": 1, "warning": 2, "error": 3}
_SEVERITY_BY_RANK: dict[int, Severity] = {1: "info", 2: "warning", 3: "error"}


@dataclass(frozen=True)
class AgentFinding:
    """Um achado individual de um agente.

    ``path`` é relativo à raiz do projeto. ``line`` é 1-based quando conhecido.
    ``fingerprint`` é derivado de ``(agent, rule_id, path, line, message)`` para
    permitir deduplicação e, no futuro, baseline de achados conhecidos.
    """

    path: str
    message: str
    severity: Severity = "info"
    agent: str = ""
    rule_id: str = ""
    line: int | None = None
    suggestion: str = ""
    category: str = ""
    fingerprint: str = ""
    doc_url: str = ""
    is_new: bool = False

    def __post_init__(self) -> None:
        if not self.fingerprint:
            raw = f"{self.agent}|{self.rule_id}|{self.path}|{self.line}|{self.message}"
            object.__setattr__(
                self, "fingerprint",
                hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()[:16],
            )


# Compatibilidade temporária com código/testes antigos. O nome novo é AgentFinding.
AgentItem = AgentFinding


@dataclass
class AgentResult:
    name: str
    status: Status
    summary: str
    findings: list[AgentFinding] = field(default_factory=list[AgentFinding])
    duration_ms: int = 0
    error: str | None = None

    def __post_init__(self) -> None:
        """Deriva o status do pior achado, preservando timeout/failed."""
        if self.status in ("timeout", "failed"):
            return
        worst = max(
            (_SEVERITY_RANK.get(f.severity, 0) for f in self.findings), default=0
        )
        if worst > _SEVERITY_RANK.get(self.status, 0):
            self.status = _SEVERITY_BY_RANK[worst]

    @property
    def items(self) -> list[AgentFinding]:
        """Alias de compatibilidade para ``findings``."""
        return self.findings

    def signature(self) -> tuple[object, ...]:
        """Assinatura estável (ignora ``duration_ms``) para o watcher."""
        return (
            self.name,
            self.status,
            self.summary,
            self.error,
            tuple(
                (f.agent, f.rule_id, f.path, f.line, f.severity, f.message)
                for f in self.findings
            ),
        )
