"""Executor unificado dos agentes de varredura.

Cada scan roda em uma thread própria e é coletado com timeout individual.
Um scan lento ou com erro vira um ``AgentResult`` de falha e não derruba o lote.
A ordem final segue o registry, independentemente da ordem de conclusão.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import replace
from pathlib import Path
from threading import Event
from time import perf_counter

from huawei_manager.agents import AgentResult, Status
from huawei_manager.agents.registry import AgentSpec, specs_for

log = logging.getLogger("huawei.agents.runner")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def _normalize(result: AgentResult, spec: AgentSpec, duration_ms: int) -> AgentResult:
    """Garante nome, agente e fingerprint consistentes com o registry."""
    result.name = spec.id
    if result.findings:
        result.findings = [
            replace(f, agent=spec.id, fingerprint="") for f in result.findings
        ]
    result.duration_ms = duration_ms
    return result


def _failure(spec: AgentSpec, status: Status, summary: str, duration_ms: int) -> AgentResult:
    log.warning("Agente %s: %s", spec.id, summary)
    return AgentResult(
        name=spec.id,
        status=status,
        summary=summary,
        duration_ms=duration_ms,
        error=summary,
    )


def _run_spec(spec: AgentSpec) -> AgentResult:
    """Executa um scan isoladamente, medindo duração e convertendo exceções."""
    started = perf_counter()
    try:
        result = spec.scan(PROJECT_ROOT)
    except Exception as exc:  # noqa: BLE001 - isolamento proposital por scan
        log.exception("Agente %s falhou", spec.id)
        return _failure(
            spec,
            "failed",
            f"Exceção: {exc}",
            int((perf_counter() - started) * 1000),
        )
    return _normalize(result, spec, int((perf_counter() - started) * 1000))


def run_all(
    profile: str = "completo",
    only: Sequence[str] | None = None,
    cancel_event: Event | None = None,
) -> list[AgentResult]:
    """Roda os agentes do perfil e devolve os resultados na ordem do registry."""
    specs = specs_for(profile, only)
    if not specs:
        return []

    results: dict[str, AgentResult] = {}
    futures: dict[str, Future[AgentResult]] = {}
    executor = ThreadPoolExecutor(
        max_workers=min(len(specs), 8), thread_name_prefix="agent-scan"
    )

    try:
        for spec in specs:
            if cancel_event is not None and cancel_event.is_set():
                results[spec.id] = _failure(spec, "failed", "Cancelado", 0)
                continue
            futures[spec.id] = executor.submit(_run_spec, spec)

        for spec in specs:
            if spec.id in results:
                continue
            future = futures.get(spec.id)
            if future is None:
                results[spec.id] = _failure(spec, "failed", "Não executado", 0)
                continue
            if cancel_event is not None and cancel_event.is_set():
                future.cancel()
                results[spec.id] = _failure(spec, "failed", "Cancelado", 0)
                continue
            try:
                results[spec.id] = future.result(timeout=spec.timeout_s)
            except FutureTimeout:
                future.cancel()
                results[spec.id] = _failure(
                    spec,
                    "timeout",
                    f"Timeout (>{spec.timeout_s:g}s)",
                    int(spec.timeout_s * 1000),
                )
            except Exception as exc:  # noqa: BLE001 - falha de coleta isolada
                results[spec.id] = _failure(
                    spec,
                    "failed",
                    f"Falha ao coletar resultado: {exc}",
                    0,
                )
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    return [
        results.get(spec.id) or _failure(spec, "failed", "Sem resultado", 0)
        for spec in specs
    ]
