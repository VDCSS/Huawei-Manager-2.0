"""Planejamento de comandos da aba Servi\u00e7\u00f5es (fun\u00e7\u00f5es puras).

Ex\u00edbio de ``handlers.py``: montagem de allowlist/deny-list, plano CLI de
atualiza\u00e7\u00e3o/exclus\u00e3o de cadeia ``traffic policy`` e persist\u00eancia do preset.

Nenhum destes s\u00edmbolos toca no dispositivo nem na UI \u2014 s\u00f3 computam
strings/estruturas, o que os torna test\u00e1veis sem Qt (princ\u00edpio DSRP).
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import NamedTuple

from huawei_manager.exceptions import SdnValidationError
from huawei_manager.sdn_controller.validator import _DEFAULT_DENY_PATTERNS
from huawei_manager.services import ServiceDef
from huawei_manager.services.block_cli import (
    chain_absence,
    chain_anchors,
    delete_chain_lines,
    update_chain_lines,
)
from huawei_manager.services.traffic_policy import (
    TrafficPolicyChain,
    render_chain,
)
from huawei_manager.services.traffic_policy_presets import (
    TrafficPolicyPreset,
    delete_preset,
    save_preset,
)

log = logging.getLogger(__name__)

def _template_to_pattern(tpl: str) -> re.Pattern[str]:
    """Converte um template de serviço em regex de allowlist.

    Placeholders ``<x>`` viram ``.+`` (aceitam valores multi-word, ex.:
    ``description <text>``); o texto literal é escapado.
    O template pode conter ``|`` como alternância de comandos possíveis
    (ex.: ``"shutdown | undo shutdown"``).
    """
    parts: list[str] = []
    pos = 0
    for m in re.finditer(r"<[^>]*>", tpl):
        parts.append(re.escape(tpl[pos:m.start()]))
        parts.append(r".+")
        pos = m.end()
    parts.append(re.escape(tpl[pos:]))
    return re.compile(r"^" + "".join(parts) + r"\s*$", re.IGNORECASE)


def _build_service_allow_patterns(svc: ServiceDef) -> list[re.Pattern[str]]:
    """Monta a allowlist a partir do template (description) e comandos concretos.

    Cada template entra como padrão literal (``<x>`` → ``.+``) E é quebrado em
    ``|`` como alternância de comandos possíveis (ex.: ``"shutdown | undo
    shutdown"``). O padrão literal é necessário para templates que usam ``|``
    como filtro de CLI (ex.: ``display current-configuration | include sysname``),
    onde a quebra por ``|`` produziria alternativas inúteis.
    """
    patterns: list[re.Pattern[str]] = []
    for tpl in [svc.description, *svc.cli_commands]:
        patterns.append(_template_to_pattern(tpl))
        for alt in tpl.split("|"):
            alt = alt.strip()
            if alt:
                patterns.append(_template_to_pattern(alt))
    return patterns


def _destructive_lines(lines: list[str]) -> list[str]:
    """Linhas do bloco que casam com a deny-list de política."""
    patterns = [re.compile(p, re.IGNORECASE) for p in _DEFAULT_DENY_PATTERNS]
    return [line for line in lines if any(p.search(line) for p in patterns)]


def _matches_any(line: str, patterns: tuple[str, ...]) -> bool:
    """A linha casa com algum dos padrões (regex, case-insensitive)?"""
    return any(re.search(p, line, re.IGNORECASE) for p in patterns)


def _chain_of(preset: TrafficPolicyPreset | None) -> TrafficPolicyChain | None:
    """Converte o preset persistido na cadeia usada pelo renderer/CLI."""
    if preset is None:
        return None
    return TrafficPolicyChain(
        classifier=preset.classifier,
        behavior=preset.behavior,
        policy=preset.policy,
        action=preset.behavior_action,
    )


def _preset_of(
    device_key: str,
    flow: str,
    *,
    acl_number: int,
    interface: str,
    direction: str,
    chain: TrafficPolicyChain,
    applied: bool,
    preexisting: bool,
) -> TrafficPolicyPreset:
    """Monta o preset (uma cadeia por device/fluxo) para persistência."""
    return TrafficPolicyPreset(
        device_key=device_key,
        flow=flow,
        classifier=chain.classifier,
        behavior=chain.behavior,
        policy=chain.policy,
        behavior_action=chain.action,
        acl_number=acl_number,
        interface=interface,
        direction=direction,
        applied=applied,
        preexisting=preexisting,
    )


class _ChainPlan(NamedTuple):
    """Bloco CLI + verificação + rollback de uma config de cadeia.

    ``anchors`` vazias = a verificação deve procurar **ausência** das
    linhas em ``absence`` (caso da exclusão); caso contrário exige a
    presença das âncoras no running-config.
    """

    lines: list[str]
    anchors: tuple[str, ...]
    absence: tuple[str, ...]
    rollback: Callable[[str], list[str]]


def _chain_plan(
    *,
    config_action: str,
    old: TrafficPolicyChain | None,
    new: TrafficPolicyChain,
    acl_number: int,
    interface: str,
    direction: str,
    preexisting: bool,
) -> _ChainPlan | None:
    """Plano CLI para ``update``/``delete`` de cadeia (``None`` = normal).

    Fail-closed: sem cadeia anterior persistida, nenhuma troca/remoção é
    planejada — o chamador deve abortar antes de tocar no dispositivo.
    """
    if config_action == "update" and old is not None:
        return _ChainPlan(
            lines=update_chain_lines(
                old, new, acl_number=acl_number, interface=interface,
                direction=direction, preexisting=preexisting,
            ),
            anchors=chain_anchors(
                new, acl_number=acl_number, interface=interface,
                direction=direction,
            ),
            absence=chain_absence(old, interface=interface, direction=direction),
            rollback=lambda _snapshot: update_chain_lines(
                new, old, acl_number=acl_number, interface=interface,
                direction=direction, preexisting=preexisting,
            ),
        )
    if config_action == "delete" and old is not None:
        return _ChainPlan(
            lines=delete_chain_lines(
                old, interface=interface, direction=direction,
                preexisting=preexisting,
            ),
            anchors=(),
            absence=chain_absence(old, interface=interface, direction=direction),
            rollback=lambda _snapshot: [
                *render_chain(old, str(acl_number))[0],
                f"interface {interface}",
                f"traffic-policy {old.policy} {direction}",
                "quit",
            ],
        )
    return None


def _save_chain_preset(
    key: str,
    flow: str,
    *,
    acl_number: int,
    interface: str,
    direction: str,
    chain: TrafficPolicyChain,
    applied: bool,
    preexisting: bool,
) -> bool:
    """Grava o preset da cadeia; falha de JSON volta ``False`` (fail-closed)."""
    try:
        save_preset(_preset_of(
            key, flow, acl_number=acl_number, interface=interface,
            direction=direction, chain=chain, applied=applied,
            preexisting=preexisting,
        ))
        return True
    except SdnValidationError as exc:
        log.warning("cadeia não persistida (%s/%s): %s", key, flow, exc)
        return False


def _delete_chain_preset(key: str, flow: str) -> bool:
    """Apaga o preset da cadeia; ausência é idempotente."""
    try:
        delete_preset(key, flow)
        return True
    except SdnValidationError as exc:
        log.warning("cadeia não removida (%s/%s): %s", key, flow, exc)
        return False

