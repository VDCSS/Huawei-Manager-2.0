"""Watcher contínuo — monitora o projeto a cada N segundos enquanto ativo.

Regras: um scan por vez, nenhuma publicação depois de ``stop()`` e nenhuma
publicação quando a assinatura dos resultados não mudou.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QObject, QTimer

from huawei_manager.agents import AgentResult
from huawei_manager.agents.runner import run_all

log = logging.getLogger("huawei.agents")


class Watcher:
    """Watcher baseado em QTimer que varre o projeto em perfil rápido."""

    def __init__(self, parent: QObject, on_update: Callable[[list[AgentResult]], None]) -> None:
        self._on_update = on_update
        self._active = False
        self._cache: tuple[tuple[object, ...], ...] | None = None
        self._timer = QTimer(parent)
        self._timer.timeout.connect(self._tick)
        self._interval_ms = 60_000
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="watcher")
        self._scanning = False
        self._cancel = Event()
        self._last_resolved = 0

    def start(self, interval_s: int = 60) -> None:
        if self._active:
            self.set_interval(interval_s)
            return
        self._active = True
        self._cancel = Event()
        self.set_interval(interval_s)
        log.info("Watcher iniciado (intervalo=%ds)", interval_s)
        self._tick()
        self._timer.start(self._interval_ms)

    def stop(self) -> None:
        self._active = False
        self._cancel.set()
        if self._timer.isActive():
            self._timer.stop()
        log.info("Watcher parado")

    def set_interval(self, seconds: int) -> None:
        """Atualiza o intervalo (s) — reinicia o timer se estiver ativo."""
        self._interval_ms = max(1_000, int(seconds * 1000))
        if self._timer.isActive():
            self._timer.start(self._interval_ms)

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def is_scanning(self) -> bool:
        return self._scanning

    @property
    def last_resolved_count(self) -> int:
        return self._last_resolved

    def shutdown(self, wait: bool = False) -> None:
        """Para o timer e finaliza o pool de threads (wait=False = não bloqueia closeEvent)."""
        self.stop()
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def _tick(self) -> None:
        if not self._active or self._scanning:
            return
        self._scanning = True
        try:
            self._executor.submit(self._run_scan)
        except RuntimeError:
            # Executor shut down — reseta flag
            self._scanning = False
            log.warning("Watcher: executor rejeitou scan (shutdown?)")

    def _run_scan(self) -> None:
        try:
            from huawei_manager.agents.baseline import (
                load_fingerprints,
                load_fingerprints_by_agent,
                mark_new,
                save_baseline,
            )

            previous = load_fingerprints()
            previous_by_agent = load_fingerprints_by_agent()
            results = run_all(profile="rapido", cancel_event=self._cancel)
            if not self._active:
                return
            results, _new_count, resolved_count = mark_new(
                results, previous, previous_by_agent=previous_by_agent,
            )
            signature = tuple(result.signature() for result in results)
            if signature != self._cache:
                self._cache = signature
                self._last_resolved = resolved_count
                save_baseline(results, profile="rapido")
                self._on_update(results)
        except Exception as exc:  # noqa: BLE001 - watcher nunca derruba a UI
            log.warning("Watcher: erro no scan — %s", exc)
        finally:
            self._scanning = False
