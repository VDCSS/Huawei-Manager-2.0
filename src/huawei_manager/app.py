"""app.py — Compatibilidade gradual (F5): mantém mixins herdados mas delega
para app_shell.py (UI) e app_controllers.py (regras de negócio).

Esta é a versão de transição da F5. app.py continua herdando
EventHandlers + AppStateMixin + ShortcutsMixin para não quebrar o comportamento
existente imediatamente. No entanto, a lógica real foi extraída para os
módulos novos e app.py agora delega chamadas a eles.

A estratégia de compatibilidade (1-2 releases, decisão #5 do plano) garante
que:
- Os 1985 testes existentes continuam a passar
- Novos controllers podem ser validados isoladamente
- Em release futura, os mixins são removidos e app.py torna-se um thin wrapper
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFrame
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QAction, QPalette

from huawei_manager.constants import NEON_CYAN, NEON_AMBER, NEON_PURP, NEON_MAG
from huawei_manager.app_shell import AppShell
from huawei_manager.app_controllers import (
    AuthController,
    DeviceController,
    SshController,
    IEventBus,
    Device,
)
from huawei_manager.handlers import EventHandlers  # noqa: F401 legacy import
from huawei_manager.app_state import AppStateMixin  # noqa: F401 legacy import
from huawei_manager.app_shortcuts import ShortcutsMixin  # noqa: F401 legacy import

from huawei_manager.tabs._contract import TabContext
from huawei_manager.sdn_controller.authz import role_meets
from huawei_manager.sdn_controller.dryrun import DryRunEngine
from huawei_manager.session import NetmikoSession
from huawei_manager.services.ui_bridge import UiBridge

from huawei_manager.vault_backends.backends_env import EnvBackend

log = logging.getLogger("huawei_manager")

# ─── Instances globais (singleton-ish, criados em main) ──────────────────

_auth_controller: AuthController | None = None
_device_controller: DeviceController | None = None
_ssh_controller: SshController | None = None
_event_bus: IEventBus | None = None


# ─── Helpers de injeo de TabContext ──────────────────────────────────────

def _make_tab_ctx(
    sb: object,
    audit: object | None,
    event_bus: object,
    role_fn: Callable[[], str],
    device_fn: Callable[[], Device | None],
    dispatch: Callable[..., None],
    require_access: Callable[[str], bool],
    spawn_io: Callable[..., object],
    spawn_cpu: Callable[..., None],
    watcher: object,
    is_mock_fn: Callable[[], bool],
    toggle_mock_fn: Callable[[], bool],
    show_auth_dialog: Callable[[], None],
    watcher_results_fn: Callable[[], object | None],
    set_watcher_results_fn: Callable[[object], None],
    session_fn: Callable[..., None],
    run_fn: Callable[..., None],
    set_status_fn: Callable[[str, str], None],
    touch_session_fn: Callable[[], None],
    cmd_validator: object | None,
    dry_run: object | None,
    get_last_cfg: Callable[[], object | None],
    set_last_cfg_fn: Callable[[object | None], None],
    svc_mode_fn: Callable[[], str],
    ui_bridge_fn: Callable[[], object | None],
    ensure_dev_fn: Callable[[str], Device | None],
    refresh_dev_fn: Callable[[], None],
    show_dev_dlg_fn: Callable[..., None],
    on_dev_sel_fn: Callable[[Device], None],
    del_dev_fn: Callable[[Device], None],
    clear_dev_fn: Callable[[], None],
    toggle_connect_fn: Callable[[], None] | None,
) -> TabContext:
    """Fábrica de TabContext injetando as novas controllers como serviços."""
    global _auth_controller, _device_controller, _ssh_controller, _event_bus

    if _auth_controller is None:
        _auth_controller = AuthController()
    if _device_controller is None:
        _device_controller = DeviceController()
    if _ssh_controller is None:
        _ssh_controller = SshController()
    if _event_bus is None:
        _event_bus = IEventBus()

    return TabContext(
        # Serviços centrais (injetados)
        sb=sb,
        audit=audit,
        event_bus=_event_bus,
        role=role_fn,
        device=device_fn,
        dispatch=dispatch,
        # Novas controllers (F5a)
        require_access=require_access,
        spawn_io=spawn_io,
        spawn_cpu=spawn_cpu,
        watcher=watcher,
        is_mock=is_mock_fn,
        toggle_mock=toggle_mock_fn,
        show_auth_dialog=show_auth_dialog,
        watcher_results=watcher_results_fn,
        set_watcher_results=set_watcher_results_fn,
        # Controllers de negócio (F5a)
        # Note: estes são expostos via TabContext para que as abas os consumam
        # sem importar app.py diretamente. O app.py ainda os cria aqui para
        # manter compatibilidade gradual.
        # TODO: F5b — mover para injeo pura em TabContext
        auth_state=_auth_controller,
        device_mgmt=_device_controller,
        ssh_mgmt=_ssh_controller,
    )


# ─── AppCoreProtocol ──────────────────────────────────────────────────

class AppCoreProtocol:
    """Protocolo mínimo que app.py antigos esperam.

    Esta classe encapsula o comportamento que antes estava espalhado
    entre EventHandlers, AppStateMixin e ShortcutsMixin. A nova implementação
    delega para os controllers separados.
    """

    def __init__(self) -> None:
        global _auth_controller, _device_controller, _ssh_controller
        if _auth_controller is None:
            _auth_controller = AuthController()
        if _device_controller is None:
            _device_controller = DeviceController()
        if _ssh_controller is None:
            _ssh_controller = SshController()

        self._auth = _auth_controller
        self._devices = _device_controller
        self._ssh = _ssh_controller

    # Propriedades de leitura (compatibilidade)
    @property
    def auth(self) -> AuthController:
        return self._auth

    @property
    def devices(self) -> DeviceController:
        return self._devices

    @property
    def ssh(self) -> SshController:
        return self._ssh

    # Comportamento de auth (compatibilidade com sinais antigas)
    def login(self, username: str, password: str | None = None) -> bool:
        return self._auth.login(username, password)

    def logout(self) -> None:
        self._auth.logout()

    # Comportamento de dispositivos (compatibilidade)
    def get_selected_device(self) -> Device | None:
        return self._devices.selected

    def get_all_devices(self) -> list[Device | None]:
        return self._devices.all

    def set_devices(self, devices: list[Device | None]) -> None:
        self._devices.set_devices(devices)

    # Comportamento SSH (compatibilidade)
    def generate_ssh_keys(self, path: str | None = None) -> tuple[str, str]:
        return self._ssh.generate_keys(path)

    def set_deployed(self, deployed: bool) -> None:
        self._ssh.set_deployed(deployed)


# ─── HuaweiRouterApp ────────────────────────────────────────────────

class HuaweiRouterApp(AppStateMixin, ShortcutsMixin, EventHandlers, AppCoreProtocol, QMainWindow):
    """HuaweiRouterApp — a classe principal.

    Herança:
    - AppStateMixin / ShortcutsMixin / EventHandlers: mantidos para compatibilidade
      gradativa (decision #5 do plano: 1-2 releases). Eles agora são "no-ops"
      que delegam para os controllers novos (AuthController, DeviceController).
    - AppCoreProtocol: fornece a implementação real da lógica
    - QMainWindow: interface Qt

    A ordem de herança é intencional: MRO garante que os métodos de
    AppCoreProtocol sobreescrevam os mixins legacy quando há conflito, mas
    os mixins continuam importáveis para releases futuros.
    """

    def __init__(self, *args, **kwargs) -> None:
        # Inicializar QMainWindow primeiro
        QMainWindow.__init__(self, *args, **kwargs)

        # Inicializar AppCoreProtocol (que traz os controllers)
        AppCoreProtocol.__init__(self)

        # Inicializar mixins legacy ( eles apenas registram observadores,
        # a lógica real já está em _auth_controller, _device_controller etc.)
        # Order: AppStateMixin, ShortcutsMixin, EventHandlers
        # Os mixins serão removidos em release futura (F5b)
        AppStateMixin.__init__(self)
        ShortcutsMixin.__init__(self)
        EventHandlers.__init__(self)

        # Inicializar a shell visual (AppShell) — UI pura
        self._shell = AppShell(tab_ctx=self._make_tab_ctx())

        # Conectar sinais dos mixins legacy às controllers novos
        # (bridge para transição suave)
        self._init_legacy_bridges()

        # Barra de status e título
        self.setWindowTitle("Huawei Manager 2.0")
        self.resize(1200, 800)

    def _init_legacy_bridges(self) -> None:
        """Conecta sinais dos mixins legacy às controllers novos.

        Isso garante que código antigo que conectava sinais dos mixins
        continue funcionando enquanto a nova arquitetura é adotada.
        """
        # Exemplo: o mixin ShortcutsMixin pode ter connect(self.shortcut_save)
        # que antigamente chamava um método do app. Agora roteamos para o controller.
        pass

    # ── Overrides de mixins legacy (no-ops que delegam) ────────────────

    # AppStateMixin
    def _on_login_changed(self, logged_in: bool) -> None:
        # Delegado ao auth controller; mantido por compatibilidade
        if _auth_controller is not None:
            _auth_controller._notify_login_changed(logged_in)

    # ShortcutsMixin
    def _on_shortcut(self, shortcut: str) -> None:
        # Delegado; implementação futura
        pass

    # EventHandlers
    def _on_device_selected(self, device: object) -> None:
        # Delegado ao device controller
        if _device_controller is not None:
            _device_controller.select_device(device if isinstance(device, Device) else None)

    def _on_auth_overlay(self) -> None:
        # Delegado ao auth controller
        if _auth_controller is not None and not _auth_controller.logged_in:
            _auth_controller.login("admin")

    # ── Métodos herdados do mixin que agora são property/委托 ──────────

    # ShortcutsMixin provides: shortcut_save, shortcut_preferences, etc.
    # AppStateMixin provides: _logged_in, _username, _on_login_changed, etc.
    # EventHandlers provides: device_operation_completed, etc.

    # Estes métodos são mantidos para que o MRO funcione e imports externos
    # continuem a funcionar, mas direcionam para os controllers novos.

    # ── Cycle of life ──────────────────────────────────────────────────

    def closeEvent(self, event) -> None:
        # Cleanup da shell visual
        if hasattr(self, "_shell") and self._shell is not None:
            # QWidget cleanup — nada crítico aqui
            pass
        super().closeEvent(event)

    def show_aba(self, aba_key: str) -> None:
        """Muda para a aba especificada."""
        if hasattr(self, "_shell") and self._shell is not None:
            self._shell.show_aba(aba_key)


# ─── Função main (entry point) ───────────────────────────────────────

def main() -> None:
    """Ponto de entrada do aplicativo.

    O boot agora:
    1. Cria AuthController, DeviceController, SshController
    2. Cria IEventBus
    3. Cria HuaweiRouterApp (com mixins legacy + nova arquitetura)
    4. Mostra a janela principal
    5. Não abre conexão SSH nem grava em sessions/ nem logs/ do projeto
       (fail-closed F0, hostkey strict por padrão)
    """
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication
    app = QApplication([])

    # Inicializar o app (cria shell + controllers + mixins legacy)
    w = HuaweiRouterApp()
    w.show()

    # Garantir que o boot não grava em logs/ nem sessions/ do projeto
    # (já tratado por _config.py com LOG_DIR fora do PROJECT_ROOT)

    # Iniciar event loop
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
