"""Registry único dos agentes de varredura.

Fonte de verdade para ordem, labels, perfis e timeouts. A UI e o runner
derivam tudo daqui; não hardcode listas de agentes em outros módulos.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from huawei_manager.agents import AgentResult
from huawei_manager.agents.scans import (
    architecture,
    cross_ref,
    dead_code,
    deps,
    device_safety,
    docs,
    repo_hygiene,
    security,
    structure,
    style,
)

PROFILES: tuple[str, ...] = ("rapido", "completo")

FAST_PROFILE: frozenset[str] = frozenset({"rapido", "completo"})


@dataclass(frozen=True)
class AgentSpec:
    id: str
    label: str
    description: str
    category: str
    scan: Callable[[Path], AgentResult]
    timeout_s: float = 15.0
    enabled: bool = True
    profiles: frozenset[str] = frozenset({"completo"})


AGENTS: tuple[AgentSpec, ...] = (
    AgentSpec(
        "structure",
        "Estrutura",
        "Diretórios, arquivos e contratos mínimos do projeto",
        "estrutura",
        structure.scan,
        timeout_s=10,
        profiles=FAST_PROFILE,
    ),
    AgentSpec(
        "dead_code",
        "Código morto",
        "Definições privadas sem uso em src/ e tests/",
        "qualidade",
        dead_code.scan,
        timeout_s=30,
    ),
    AgentSpec(
        "security",
        "Segurança",
        "Credenciais, comandos perigosos e padrões inseguros",
        "seguranca",
        security.scan,
        timeout_s=15,
        profiles=FAST_PROFILE,
    ),
    AgentSpec(
        "deps",
        "Dependências",
        "Imports não declarados, dependências não usadas e extras",
        "dependencias",
        deps.scan,
        timeout_s=30,
    ),
    AgentSpec(
        "style",
        "Estilo",
        "Convenções de nomes e `from __future__ import annotations`",
        "qualidade",
        style.scan,
        timeout_s=10,
    ),
    AgentSpec(
        "cross_ref",
        "Referências cruzadas",
        "Constantes de constants.py sem uso em Python, QSS, UI ou docs",
        "qualidade",
        cross_ref.scan,
        timeout_s=15,
    ),
    AgentSpec(
        "architecture",
        "Arquitetura",
        "Contrato de abas, TabContext e imports cruzados",
        "arquitetura",
        architecture.scan,
        timeout_s=15,
    ),
    AgentSpec(
        "docs",
        "Documentação",
        "Links quebrados e referências obsoletas em docs atuais",
        "docs",
        docs.scan,
        timeout_s=15,
    ),
    AgentSpec(
        "device_safety",
        "Dispositivos",
        "Auditoria, inventário cifrado e RBAC de operações",
        "dispositivos",
        device_safety.scan,
        timeout_s=15,
    ),
    AgentSpec(
        "repo_hygiene",
        "Higiene",
        "Conflitos, segredos versionados, prints e excepts bare",
        "higiene",
        repo_hygiene.scan,
        timeout_s=15,
        profiles=FAST_PROFILE,
    ),
)


def specs_for(profile: str, only: Sequence[str] | None = None) -> list[AgentSpec]:
    """Retorna os agentes do perfil (ou apenas os IDs informados), na ordem fixa."""
    if only is not None:
        wanted = set(only)
        return [spec for spec in AGENTS if spec.enabled and spec.id in wanted]
    return [spec for spec in AGENTS if spec.enabled and profile in spec.profiles]
