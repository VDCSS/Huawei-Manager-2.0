"""Baseline persistente de achados — diff (novos/resolvidos) e exportação.

O baseline guarda apenas fingerprints + metadados mínimos (sem conteúdo sensível).
Formato JSON versionado para evolução segura.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from huawei_manager.agents import AgentFinding, AgentResult

log = logging.getLogger("huawei.agents.baseline")

SCHEMA_VERSION = 1
DEFAULT_BASELINE_PATH = Path.home() / ".cache" / "huawei-manager" / "agents-baseline.json"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _load_payload(path: Path) -> dict[str, Any]:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        log.warning("Baseline inválido (%s): %s", path, exc)
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    raw_dict = cast("dict[object, object]", raw)
    for key, value in raw_dict.items():
        if isinstance(key, str):
            out[key] = value
    return out


def _default_path(path: Path | None) -> Path:
    if path is not None:
        return path
    env = os.environ.get("HUAWEI_AGENTS_BASELINE")
    if env:
        return Path(env)
    return DEFAULT_BASELINE_PATH


def load_fingerprints(path: Path | None = None) -> set[str]:
    """Carrega fingerprints do baseline. Falha fechada: erro → conjunto vazio."""
    data = _load_payload(_default_path(path))
    if data.get("version") != SCHEMA_VERSION:
        return set()
    fps_raw = data.get("fingerprints")
    if not isinstance(fps_raw, list):
        return set()
    fps_list = cast("list[object]", fps_raw)
    return {fp for fp in fps_list if isinstance(fp, str) and fp}


def load_fingerprints_by_agent(path: Path | None = None) -> dict[str, set[str]]:
    """Carrega fingerprints agrupados por agente (merge por perfil)."""
    resolved = _default_path(path)
    data = _load_payload(resolved)
    if data.get("version") != SCHEMA_VERSION:
        return {}
    by_agent_raw = data.get("by_agent")
    if not isinstance(by_agent_raw, dict):
        # compat: baseline antigo sem by_agent
        fps = load_fingerprints(resolved)
        return {"__all__": fps} if fps else {}
    by_agent_dict = cast("dict[object, object]", by_agent_raw)
    out: dict[str, set[str]] = {}
    for agent, fps in by_agent_dict.items():
        if not isinstance(agent, str) or not isinstance(fps, list):
            continue
        fps_list = cast("list[object]", fps)
        out[agent] = {fp for fp in fps_list if isinstance(fp, str) and fp}
    return out


def save_baseline(
    results: list[AgentResult],
    *,
    path: Path | None = None,
    profile: str = "completo",
) -> None:
    """Persiste fingerprints dos achados atuais (cache persistente).

    Faz merge por agente: agentes não presentes nesta execução preservam seus
    fingerprints anteriores (importante para perfil rápido não apagar completo).
    """
    resolved = _default_path(path)
    by_agent = load_fingerprints_by_agent(resolved)
    by_agent.pop("__all__", None)
    for result in results:
        by_agent[result.name] = {
            f.fingerprint for f in result.findings if f.fingerprint
        }

    fingerprints = sorted({fp for fps in by_agent.values() for fp in fps})
    payload: dict[str, Any] = {
        "version": SCHEMA_VERSION,
        "saved_at": _now_iso(),
        "profile": profile,
        "fingerprints": fingerprints,
        "finding_count": len(fingerprints),
        "by_agent": {name: sorted(fps) for name, fps in sorted(by_agent.items())},
    }
    resolved.parent.mkdir(parents=True, exist_ok=True)
    tmp = resolved.with_suffix(resolved.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(resolved)


def mark_new(
    results: list[AgentResult],
    previous: set[str],
    *,
    previous_by_agent: dict[str, set[str]] | None = None,
) -> tuple[list[AgentResult], int, int]:
    """Marca achados novos e retorna (resultados, novos, resolvidos).

    - *novos*: fingerprints presentes agora mas ausentes no baseline anterior.
    - *resolvidos*: fingerprints do baseline anterior ausentes agora, contando
      apenas agentes presentes nesta execução (evita falso "resolvido" quando
      um perfil parcial roda).
    Quando não há baseline anterior, nada é marcado como novo/resolvido.
    """
    has_scoped_baseline = bool(previous_by_agent) and "__all__" not in (previous_by_agent or {})
    if not previous and not has_scoped_baseline:
        return results, 0, 0

    ran_agents = {r.name for r in results}
    if has_scoped_baseline and previous_by_agent is not None:
        previous_scope = {fp for agent in ran_agents for fp in previous_by_agent.get(agent, set())}
    else:
        previous_scope = previous

    current = {
        f.fingerprint
        for r in results
        for f in r.findings
        if f.fingerprint
    }
    resolved = len(previous_scope - current)

    new_count = 0
    marked: list[AgentResult] = []
    for result in results:
        if has_scoped_baseline and previous_by_agent is not None:
            # Agente ainda sem baseline salvo não deve marcar tudo como "novo".
            baseline_fps: set[str] | None = (
                previous_by_agent[result.name]
                if result.name in previous_by_agent
                else None
            )
        else:
            baseline_fps = previous

        new_findings: list[AgentFinding] = []
        changed = False
        for finding in result.findings:
            is_new = baseline_fps is not None and finding.fingerprint not in baseline_fps
            if is_new:
                new_count += 1
            if is_new != finding.is_new:
                new_findings.append(replace(finding, is_new=is_new))
                changed = True
            else:
                new_findings.append(finding)
        if changed:
            marked.append(AgentResult(
                name=result.name,
                status=result.status,
                summary=result.summary,
                findings=new_findings,
                duration_ms=result.duration_ms,
                error=result.error,
            ))
        else:
            marked.append(result)
    return marked, new_count, resolved


def _finding_dict(finding: AgentFinding) -> dict[str, Any]:
    return {
        "severity": finding.severity,
        "agent": finding.agent,
        "rule_id": finding.rule_id,
        "path": finding.path,
        "line": finding.line,
        "message": finding.message,
        "suggestion": finding.suggestion,
        "category": finding.category,
        "fingerprint": finding.fingerprint,
        "is_new": finding.is_new,
    }


def results_to_dict(
    results: list[AgentResult],
    *,
    profile: str = "completo",
    new_count: int = 0,
    resolved_count: int = 0,
) -> dict[str, Any]:
    """Serializa resultados para JSON estável (exportação/CLI)."""
    total = sum(len(r.findings) for r in results)
    by_severity = {"error": 0, "warning": 0, "info": 0}
    for r in results:
        for f in r.findings:
            by_severity[f.severity] = by_severity.get(f.severity, 0) + 1
    return {
        "version": SCHEMA_VERSION,
        "generated_at": _now_iso(),
        "profile": profile,
        "summary": {
            "agents": len(results),
            "findings": total,
            "new": new_count,
            "resolved": resolved_count,
            "by_severity": by_severity,
            "failed": sum(1 for r in results if r.status == "failed"),
            "timeouts": sum(1 for r in results if r.status == "timeout"),
            "duration_ms": sum(r.duration_ms for r in results),
        },
        "results": [
            {
                "name": r.name,
                "status": r.status,
                "summary": r.summary,
                "duration_ms": r.duration_ms,
                "error": r.error,
                "findings": [_finding_dict(f) for f in r.findings],
            }
            for r in results
        ],
    }


def export_json(
    results: list[AgentResult],
    path: Path,
    *,
    profile: str = "completo",
    new_count: int = 0,
    resolved_count: int = 0,
) -> Path:
    """Exporta resultados como JSON."""
    payload = results_to_dict(results, profile=profile, new_count=new_count, resolved_count=resolved_count)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def export_markdown(
    results: list[AgentResult],
    path: Path,
    *,
    profile: str = "completo",
    new_count: int = 0,
    resolved_count: int = 0,
) -> Path:
    """Exporta resultados como Markdown."""
    payload = results_to_dict(results, profile=profile, new_count=new_count, resolved_count=resolved_count)
    summary = payload["summary"]
    sev = summary["by_severity"]
    lines: list[str] = [
        "# Relatório de Varredura — Huawei Manager",
        "",
        f"- Gerado em: {payload['generated_at']}",
        f"- Perfil: {profile}",
        (
            f"- Agentes: {summary['agents']} | Achados: {summary['findings']}"
            f" | Novos: {summary['new']} | Resolvidos: {summary['resolved']}"
        ),
        (
            f"- Severidade: {sev.get('error', 0)} erros, "
            f"{sev.get('warning', 0)} avisos, {sev.get('info', 0)} infos"
        ),
        (
            f"- Duração: {summary['duration_ms'] / 1000:.1f}s"
            f" | Falhas: {summary['failed']} | Timeouts: {summary['timeouts']}"
        ),
        "",
    ]
    for r in results:
        lines.append(f"## {r.name} — {r.status.upper()}")
        lines.append("")
        lines.append(f"{r.summary} ({r.duration_ms} ms)")
        lines.append("")
        if not r.findings:
            lines.append("_Sem achados._")
            lines.append("")
            continue
        lines.append("| Sev. | Novo | Regra | Arquivo:Linha | Mensagem | Sugestão |")
        lines.append("|---|---:|---|---|---|---|")
        for f in r.findings:
            loc = f"{f.path}:{f.line}" if f.line else f.path
            novo = "sim" if f.is_new else ""
            msg = f.message.replace("|", "\\|").replace("\n", " ")
            sug = f.suggestion.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {f.severity} | {novo} | {f.rule_id} | `{loc}` | {msg} | {sug} |")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
