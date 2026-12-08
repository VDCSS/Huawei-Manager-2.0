from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import huawei_manager.constants as C
from huawei_manager.sdn_controller.event_queue import Event, EventType

if TYPE_CHECKING:
    from collections.abc import Sequence

    from huawei_manager._protocols import AppCoreProtocol
    from huawei_manager.agents import AgentResult

log = logging.getLogger("huawei_manager")


class AppStateMixin:
    def _on_sdn_event(self: AppCoreProtocol, ev: Event | None) -> None:
        if ev is None:
            return
        try:
            if ev.type is EventType.DEVICE_DISCONNECTED:
                for d in self._devices:
                    if d.id == ev.source:
                        d.status = "offline"
                canvas = self._topo_canvas_widget()
                if canvas is not None:
                    canvas.set_device_status(ev.source, "offline")
                self._tick_dashboard()
            elif ev.type is EventType.DEVICE_CONNECTED:
                for d in self._devices:
                    if d.id == ev.source:
                        d.status = "online"
                canvas = self._topo_canvas_widget()
                if canvas is not None:
                    canvas.set_device_status(ev.source, "online")
                self._tick_dashboard()
            elif ev.type is EventType.CONFIG_CHANGED:
                self._tick_dashboard()
            elif ev.type is EventType.ALERT:
                # Gap 2: alerta push (trap SNMP / syslog). Observável no log
                # e reflete no dashboard; UI dedicada é evolução futura.
                log.info("alerta recebido: %s", ev.payload)
                self._tick_dashboard()
            else:
                log.debug("_on_sdn_event sem efeito na UI: %s/%s", ev.type.name, ev.source)
        except Exception:
            log.exception("_on_sdn_event falhou (type=%s, source=%s)", ev.type, ev.source)

    def _tick_dashboard(self: AppCoreProtocol) -> None:
        if self._current_page == "home":
            self._refresh_dashboard()

    def _tick_devices(self: AppCoreProtocol) -> None:
        self._spawn_io(self._refresh_devices)

    def _check_session_timeout(self: AppCoreProtocol) -> None:
        if self._access_level == "user":
            return
        new_role = self._session_tracker.current_role
        if new_role.value != self._access_level:
            self._access_level = new_role.value
            self._sb.set_access_role("user")
            self._mock_mode = False
            self._watcher.stop()
            self._username = ""
            self._close_profile_dialog()
            # Requisito: inatividade derruba SOMENTE o acesso elevado —
            # a sessão SSH do device permanece aberta. (O logout manual
            # continua desconectando em handlers/auth.py.)
            self._drop_inaccessible_pages()
            self._rebuild_for_access_change()
            # Se o device segue conectado, o indicador de conexão é a
            # verdade da UI e não pode ser sobrescrito por "Sessão expirada".
            if not self._sb.is_alive():
                self._set_status("Sessão expirada — acesso user", C.NEON_AMBER)
            log.info("Acesso: timeout de sessao — resetado para user")

    def _set_status(self: AppCoreProtocol, text: str, color: str) -> None:
        # Estado centralizado: os widgets reais pertencem à aba Topologia
        # (os atributos do App são redirecionados quando ela é construída).
        state = getattr(self, "_conn_state", None)
        if isinstance(state, dict):
            state["text"] = text
            state["color"] = color
        self._dispatch(self._apply_conn_state)

    def _set_conn_btn(self: AppCoreProtocol, text: str = "  CONECTAR  ",
                      disabled: bool = False) -> None:
        state = getattr(self, "_conn_state", None)
        if isinstance(state, dict):
            state["btn"] = text
            state["disabled"] = disabled
        self._dispatch(self._apply_conn_state)

    def _on_watcher_update(self: AppCoreProtocol,
                           results: Sequence[AgentResult]) -> None:
        self._watcher_results = tuple(results)  # snapshot (R18) — cópia imutável
        self._dispatch(self._update_gerencia_if_active)

    def _update_gerencia_if_active(self: AppCoreProtocol) -> None:
        if self._current_page != "gerencia":
            return
        from huawei_manager.tabs import tab_by_key

        td = tab_by_key(self._tabs, "gerencia")
        module = getattr(td.module, "update_results", None) if td is not None else None
        if callable(module):
            module(self._watcher_results or ())
        else:
            self._rebuild_page("gerencia")
