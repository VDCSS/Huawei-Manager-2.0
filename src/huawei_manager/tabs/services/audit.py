"""Auditoria de bloqueios do caminho NAPALM na aba Servi\u00e7\u00f5es.

Ex\u00edbio de ``handlers.py``. **N\u00e3o altera** o schema do
:class:`~huawei_manager.audit_log.AuditLogger` nem a hash chain \u2014 s\u00f3
emite entradas j\u00e1 suportadas pelo contrato existente.

Auditoria \u00e9 fail-closed: uma falha aqui nunca derruba a opera\u00e7\u00e3o.
"""
from __future__ import annotations

import logging

from huawei_manager.audit_log import AuditLogger
from huawei_manager.sdn_controller.napalm_backend import BACKEND_NAPALM

log = logging.getLogger(__name__)

def _audit_napalm_blocked(audit: AuditLogger | None, *, user: str,
                          host: str, session_id: str | None,
                          service: str, reason: str) -> None:
    """Registra no AuditLogger um bloqueio do caminho NAPALM.

    Preserva o schema de auditoria (``op``/``user``/``host``/``status``/
    ``session_id``/``category``); ``reason``/``backend``/``service`` entram no
    ``extra``. Auditoria nunca pode derrubar a operação (fail-closed).
    """
    if audit is None:
        return
    try:
        audit.log_operation(
            "config_apply",
            user=user,
            host=host,
            status="blocked",
            session_id=session_id,
            category="config",
            backend=BACKEND_NAPALM,
            service=service,
            reason=reason,
        )
    except Exception:  # justificativa: auditoria nunca derruba a operação
        log.exception("audit de bloqueio NAPALM falhou")

