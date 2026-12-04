"""Execução de serviços — handlers da aba Serviços (F2-services).

Extraído de ``handlers/services.py`` (``ServicesMixin``, a última mixin
grande) do plano ``plano-abas-independentes.md``: a classe injetada
:class:`ServicesHandlers` ``(ctx, state)`` lê só o :class:`TabContext`
e escreve via ``_ui.write``/``_ui.loading`` (agendamento na thread GUI
vem do ``dispatch`` do TabContext).
"""
from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from huawei_manager.audit_log import AuditLogger
from huawei_manager.basic_config.vrp_version import VrpVersion, detect_vrp_version
from huawei_manager.command import audit_config_op
from huawei_manager.exceptions import SdnError, SdnValidationError
from huawei_manager.sdn_controller.authz import role_meets
from huawei_manager.sdn_controller.event_queue import Event, EventType
from huawei_manager.sdn_controller.events import CommandExecutedPayload
from huawei_manager.sdn_controller.validator import _DEFAULT_DENY_PATTERNS
from huawei_manager.services import ServiceDef
from huawei_manager.services.acl_presets import (
    AclBlockProfile,
    device_key,
    load_profile,
)
from huawei_manager.services.block_cli import (
    anchors_for,
)
from huawei_manager.services.form_registry import (
    check_anchors,
    get_form_spec,
    render_form,
)
from huawei_manager.services.form_spec import RenderedForm
from huawei_manager.services.traffic_policy import (
    TrafficPolicyChain,
)
from huawei_manager.services.traffic_policy_presets import (
    load_preset,
    save_preset,
)
from huawei_manager.tabs import _ui
from huawei_manager.tabs.services.command_plan import (
    _build_service_allow_patterns,
    _chain_of,
    _preset_of,
    _template_to_pattern,  # noqa: F401 — re-export p/ testes
)
from huawei_manager.tabs.services.executor import ServicesExecutorMixin
from huawei_manager.widgets.block_internet_dialog import (
    BlockInternetDialog,
)
from huawei_manager.widgets.block_site_dialog import (
    BlockSiteDialog,
)

if TYPE_CHECKING:
    from huawei_manager.tabs._contract import TabContext
    from huawei_manager.tabs.services.state import ServicesState

log = logging.getLogger(__name__)


class ServicesHandlers(ServicesExecutorMixin):
    """Execução de serviços (mock/cli/NAPALM) — só TabContext + ServicesState."""

    def __init__(self, ctx: TabContext, state: ServicesState) -> None:
        self._ctx = ctx
        self._state = state

    def preview_form(self, svc: ServiceDef) -> None:
        """Mostra o bloco que seria enviado — não aplica nada."""
        rendered = self._render_form_or_report(svc)
        if rendered is None:
            return
        lines = list(rendered.lines)
        body = "\n".join(f"  {line}" for line in lines)
        _ui.write(
            self._state.output,
            f"Pré-visualização — {svc.name} ({len(lines)} linha(s)):\n"
            f"{'─' * 40}\n{body}\n{'─' * 40}\n"
            "Nada foi aplicado ao dispositivo.",
            self._ctx.dispatch,
        )

    def consult_form(self, svc: ServiceDef) -> None:
        """Consulta o estado já aplicado no device (somente leitura)."""
        if not svc.form_kind:
            return
        spec = get_form_spec(svc.form_kind)
        command = spec.consult_command
        if not command:
            _ui.write(
                self._state.output,
                f"Erro: '{svc.name}' não possui comando de consulta.",
                self._ctx.dispatch,
            )
            return
        if not self._ctx.sb.is_alive():
            _ui.write(self._state.output,
                      "Erro: Sem sessão SSH ativa. Conecte-se primeiro.",
                      self._ctx.dispatch)
            return

        def _do() -> None:
            _ui.loading(self._state.output, f"Consultando: {command}…",
                        self._ctx.dispatch)
            try:
                output = self._ctx.sb.send_command(command)
            except SdnError as exc:
                _ui.write(self._state.output,
                          f"Erro: Falha na consulta: {exc}",
                          self._ctx.dispatch)
                return
            _ui.write(
                self._state.output,
                f">  {command}\n{'─' * 40}\n{output}",
                self._ctx.dispatch,
            )

        self._ctx.spawn_io(_do)

    def _render_form_or_report(self, svc: ServiceDef) -> RenderedForm | None:
        """Renderiza o formulário; em caso de erro, reporta na saída."""
        form = self._state.form_state
        if form is None:
            _ui.write(
                self._state.output,
                "Erro: Formulário indisponível — selecione o serviço novamente.",
                self._ctx.dispatch,
            )
            return None
        try:
            return render_form(svc.form_kind or "", form.values())
        except SdnValidationError as err:
            _ui.write(
                self._state.output,
                f"Erro: Formulário inválido: {err}",
                self._ctx.dispatch,
            )
            return None

    def block_internet(self) -> None:
        """Abre o modal "Bloquear Internet" e executa a decisão.

        Fluxo: perfil por device (D2) → estado do binding detectado no
        device (ou cache com aviso de estado estimado) → modal com
        revisão obrigatória (D4) → execução com snapshot/verify/rollback.
        Persistência **somente** com ``result.ok`` + save marcado + papel
        admin (D3/D6).
        """
        svc = self._state.current_svc
        if svc is None or svc.form_kind != "acl":
            _ui.write(
                self._state.output,
                "Erro: Bloquear Internet disponível apenas no serviço de ACL.",
                self._ctx.dispatch,
            )
            return
        if not self._ctx.require_access("admin"):
            _ui.write(
                self._state.output,
                "Erro: Permissão negada: configuração de dispositivo exige "
                "papel admin.",
                self._ctx.dispatch,
            )
            return
        mode = self._ctx.svc_mode()
        if mode == "napalm":
            _ui.write(
                self._state.output,
                "Erro: Modo NAPALM não suporta aplicação de blocos VRP neste "
                "serviço. Alterne para o modo CLI/SSH padrão.",
                self._ctx.dispatch,
            )
            return

        device = self._ctx.device()
        if device is None:
            _ui.write(self._state.output,
                      "Erro: Nenhum device selecionado.",
                      self._ctx.dispatch)
            return
        key = device_key(str(device.name), str(device.host))
        try:
            profile = load_profile(None, key)
            preset = load_preset(key, "internet")
        except SdnValidationError as exc:
            _ui.write(self._state.output, f"Erro: {exc} — nada foi aplicado.",
                      self._ctx.dispatch)
            return

        chain = _chain_of(preset)
        applied, source = self._detect_applied(profile, chain)
        dialog = BlockInternetDialog(
            profile=profile,
            applied=applied,
            applied_source=source,
            can_save=role_meets(self._ctx.role(), "admin"),
            chain=chain,
        )
        dialog.set_device_key(key)
        if not dialog.exec():
            _ui.write(self._state.output, "Operação cancelada pelo usuário.",
                      self._ctx.dispatch)
            return
        decision = dialog.get_decision()

        if decision.config_action == "save":
            self._save_chain_config(
                chain=decision.chain,
                key=key,
                flow="internet",
                acl_number=decision.profile.acl_number,
                interface=decision.profile.interface,
                direction=decision.profile.direction,
                applied=bool(preset.applied) if preset is not None else False,
                preexisting=decision.profile.created_from_snapshot,
            )
            return

        if not self._ctx.sb.is_alive():
            _ui.write(self._state.output,
                      "Erro: Sem sessão SSH ativa. Conecte-se primeiro.",
                      self._ctx.dispatch)
            return
        if self._ctx.ensure_device_ready("aplicar o bloqueio") is None:
            return
        self._ctx.spawn_io(lambda: self._run_block(decision, key))

    def block_site(self) -> None:
        """Abre o modal "Bloquear site" e executa a decisão.

        Fluxo B: estratégia → destinos → aplicação → **revisão
        obrigatória** (D4) → execução com snapshot/verify/rollback.
        Save somente com ``result.ok`` + save marcado + papel admin
        (D3/D6); sem JSON de perfil (D2 é exclusivo do Bloquear
        Internet).
        """
        svc = self._state.current_svc
        if svc is None or svc.form_kind != "acl":
            _ui.write(
                self._state.output,
                "Erro: Bloquear site disponível apenas no serviço de ACL.",
                self._ctx.dispatch,
            )
            return
        if not self._ctx.require_access("admin"):
            _ui.write(
                self._state.output,
                "Erro: Permissão negada: configuração de dispositivo exige "
                "papel admin.",
                self._ctx.dispatch,
            )
            return
        mode = self._ctx.svc_mode()
        if mode == "napalm":
            _ui.write(
                self._state.output,
                "Erro: Modo NAPALM não suporta aplicação de blocos VRP neste "
                "serviço. Alterne para o modo CLI/SSH padrão.",
                self._ctx.dispatch,
            )
            return

        device = self._ctx.device()
        if device is None:
            _ui.write(self._state.output,
                      "Erro: Nenhum device selecionado.",
                      self._ctx.dispatch)
            return
        key = device_key(str(device.name), str(device.host))
        try:
            preset = load_preset(key, "site")
        except SdnValidationError as exc:
            _ui.write(self._state.output, f"Erro: {exc} — nada foi aplicado.",
                      self._ctx.dispatch)
            return
        chain = _chain_of(preset)

        dialog = BlockSiteDialog(
            can_save=role_meets(self._ctx.role(), "admin"),
            chain=chain,
        )
        if not dialog.exec():
            _ui.write(self._state.output, "Operação cancelada pelo usuário.",
                      self._ctx.dispatch)
            return
        decision = dialog.get_decision()

        if decision.config_action == "save":
            self._save_chain_config(
                chain=decision.chain,
                key=key,
                flow="site",
                acl_number=decision.acl_number,
                interface=decision.interface,
                direction=decision.direction,
                applied=bool(preset.applied) if preset is not None else False,
                preexisting=False,
            )
            return

        if not self._ctx.sb.is_alive():
            _ui.write(self._state.output,
                      "Erro: Sem sessão SSH ativa. Conecte-se primeiro.",
                      self._ctx.dispatch)
            return
        if self._ctx.ensure_device_ready("aplicar o bloqueio") is None:
            return
        self._ctx.spawn_io(lambda: self._run_block_site(decision, key))

    def _save_chain_config(
        self,
        *,
        chain: TrafficPolicyChain | None,
        key: str,
        flow: str,
        acl_number: int,
        interface: str,
        direction: str,
        applied: bool,
        preexisting: bool,
    ) -> None:
        """Persiste a cadeia editada no JSON local (sem tocar no device).

        Não exige sessão SSH: ``Editar cadeia`` só salva a configuração.
        A auditoria registra ``block_action=chain-save`` para distinguir
        de uma aplicação real. Falha de JSON falha fechado.
        """
        if chain is None:
            _ui.write(self._state.output,
                      "Erro: Cadeia inválida — nada foi salvo.",
                      self._ctx.dispatch)
            return
        session = self._ctx.session
        audit: AuditLogger | None = self._ctx.audit
        svc = self._state.current_svc
        svc_name = svc.name if svc is not None else "Serviço"
        try:
            save_preset(_preset_of(
                key, flow, acl_number=acl_number, interface=interface,
                direction=direction, chain=chain, applied=applied,
                preexisting=preexisting,
            ))
        except SdnValidationError as exc:
            _ui.write(self._state.output, f"Erro: {exc} — nada foi salvo.",
                      self._ctx.dispatch)
            audit_config_op(
                audit, op="config_apply",
                user=getattr(session, "_user", "unknown"),
                host=getattr(session, "_host", "unknown"),
                session_id=getattr(session, "_session_id", None),
                status="error", service=svc_name, backend="cli",
                form_kind="acl", saved=False, block_action="chain-save",
            )
            return
        _ui.write(
            self._state.output,
            f"✓ Cadeia salva localmente: {chain.classifier} / "
            f"{chain.behavior} / {chain.policy} ({flow}).\n"
            "Nada foi enviado ao dispositivo — use 'Atualizar cadeia' "
            "para trocá-lo.",
            self._ctx.dispatch,
        )
        audit_config_op(
            audit, op="config_apply",
            user=getattr(session, "_user", "unknown"),
            host=getattr(session, "_host", "unknown"),
            session_id=getattr(session, "_session_id", None),
            status="ok", service=svc_name, backend="cli",
            form_kind="acl", saved=False, block_action="chain-save",
        )
        self._ctx.event_bus.put(Event(
            EventType.CONFIG_CHANGED, source="service",
            payload=CommandExecutedPayload(
                command=f"Cadeia ({flow})",
                data={"mode": "cli", "form_kind": "acl",
                      "status": "ok", "saved": False,
                      "block_action": "chain-save"},
            ),
        ))

    def _detect_applied(
        self,
        profile: AclBlockProfile | None,
        chain: TrafficPolicyChain | None = None,
    ) -> tuple[bool, str]:
        """Binding na interface: consulta real ou cache do JSON.

        Returns:
            ``(applied, fonte)`` — ``"device"`` = verificado no
            running-config; ``"cache"`` = MOCK/offline (estado estimado
            a partir do campo ``applied`` do perfil, exibido com aviso).
        """
        if profile is None:
            return False, "cache"
        if not self._ctx.sb.is_alive():
            return bool(profile.applied), "cache"
        try:
            running = self._ctx.sb.send_command("display current-configuration")
        except SdnError:
            return bool(profile.applied), "cache"
        missing = check_anchors(
            running, anchors_for(profile, "apply", chain=chain))
        return (not missing), "device"

    def rollback_last(self) -> None:
        """Desfaz a última configuração aplicada **nesta aba** (rollback).

        O alvo é o snapshot registrado pela própria aba Serviços — o
        rollback da Config Básica (e vice-versa) é independente: cada aba
        desfaz apenas o que ela mesma aplicou.

        O rollback roda apenas na running-config — para persistir a
        reversão, marque "Salvar" e aplique novamente.
        """
        last_cmd = self._state.last_config_command
        if last_cmd is None:
            _ui.write(
                self._state.output,
                "Erro: Nenhuma configuração anterior aplicada nesta aba "
                "para reverter.",
                self._ctx.dispatch,
            )
            return

        def _do() -> None:
            _ui.loading(self._state.output, "Executando rollback…",
                        self._ctx.dispatch)
            try:
                res = last_cmd.rollback()
            except SdnError as exc:
                _ui.write(self._state.output,
                          f"Erro: Falha durante o rollback: {exc}",
                          self._ctx.dispatch)
                return
            _ui.write(
                self._state.output,
                f"{res.message}\n(A reversão vale apenas para a "
                "running-config — marque 'Salvar' e aplique novamente para "
                "persistir.)",
                self._ctx.dispatch,
            )
            self._ctx.event_bus.put(Event(
                EventType.CONFIG_CHANGED, source="service",
                payload=CommandExecutedPayload(
                    command="service-rollback",
                    data={"status": res.status, "rollback": True},
                )))

        self._ctx.spawn_io(_do)

    def _detect_vrp_version(self) -> VrpVersion:
        """Detecta a versão VRP do device (cache por host)."""
        session = self._ctx.session
        host = getattr(session, "_host", None)
        state = self._state
        if state.vrp_version is not None and state.vrp_host == host:
            return state.vrp_version
        try:
            output = self._ctx.sb.send_command("display version")
        except Exception:
            # justificativa: a detecção é best-effort; sem versão identificada
            # o fluxo assume VRP8 (fail-closed no commit) — ver
            # requires_commit(UNKNOWN).
            output = ""
        version = detect_vrp_version(output or "")
        state.vrp_version = version
        state.vrp_host = host
        return version

    def _save_enabled(self) -> bool:
        """Persistência na startup-config — desmarcada por padrão."""
        chk = self._state.save_chk
        return bool(chk.isChecked()) if chk is not None else False

    def validate_service(self, svc: ServiceDef,
                         final_cmds: list[str]) -> list[tuple[str, str]]:
        """Valida comandos finais do serviço contra allowlist e deny-list.

        Args:
            svc: Definição do serviço (template + comandos concretos).
            final_cmds: Comandos finais pós-substituição de parâmetros.

        Returns:
            Lista de ``(cmd, reason)`` rejeitados; vazia = todos ok.
        """
        if svc.config_template is not None:
            # Em serviços com template tipado, a validação de formato e tipagem
            # já foi concluída pelo ConfigTemplate; checamos deny patterns e allow
            deny_patterns = [re.compile(p, re.IGNORECASE) for p in _DEFAULT_DENY_PATTERNS]
            rejected: list[tuple[str, str]] = []
            for c in final_cmds:
                if any(p.search(c) for p in deny_patterns):
                    rejected.append((c, "destrutivo"))
            return rejected

        allow_patterns = _build_service_allow_patterns(svc)
        deny_patterns = [re.compile(p, re.IGNORECASE)
                         for p in _DEFAULT_DENY_PATTERNS]
        rejected: list[tuple[str, str]] = []
        for c in final_cmds:
            allowed = any(p.search(c) for p in allow_patterns)
            denied = any(p.search(c) for p in deny_patterns)
            if denied or not allowed:
                rejected.append((c, "destrutivo" if denied
                                 else "fora do template do serviço"))
        return rejected
