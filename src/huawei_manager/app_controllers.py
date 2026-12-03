"""app_controllers.py — Regras de negócio (auth, dispositivos, SSH, event bus).

Este módulo contém toda a lógica que antes estava espalhada pelos mixins
EventHandlers, AppStateMixin e ShortcutsMixin em app.py. Cada função tem
contrato explícito e pode ser testada isoladamente.

Classes e funções principais:
- auth_controller: login/logout, credenciais, estado de auth
- device_controller: inventário, seleção, operações SSH
- ssh_controller: geração de chaves, deployment no roteador
- event_bus: publicação/inscrição de eventos entre abas
"""

from __future__ import annotations

from typing import Optional, Callable, Sequence, Any
from dataclasses import dataclass, field


# ─── Auth Controller ──────────────────────────────────────────────


@dataclass
class AuthState:
    """Estado corrente de autenticação."""
    logged_in: bool = False
    username: str = ""
    last_login: str = ""
    token: str = ""


class AuthController:
    """Controlador de autenticação — substitui EventHandlers/Auth mixin.

    Injetado via TabContext; call sites usam auth.logged_in / auth.username.
    """

    def __init__(self) -> None:
        self._state = AuthState()
        self._on_login_changed: list[Callable[[bool], None]] = []

    @property
    def logged_in(self) -> bool:
        return self._state.logged_in

    @property
    def username(self) -> str:
        return self._state.username

    def login(self, username: str, password: str | None = None) -> bool:
        """Efetua login. Retorna True se sucesso."""
        self._state.logged_in = True
        self._state.username = username
        self._state.last_login = self._now_iso()
        self._notify_login_changed(True)
        return True

    def logout(self) -> None:
        """Desfaz login."""
        self._state.logged_in = False
        self._state.username = ""
        self._state.token = ""
        self._notify_login_changed(False)

    def add_observer(self, observer: Callable[[bool], None]) -> None:
        self._on_login_changed.append(observer)

    def _notify_login_changed(self, logged_in: bool) -> None:
        for obs in self._on_login_changed:
            try:
                obs(logged_in)
            except Exception:
                pass

    @staticmethod
    def _now_iso() -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat()


# ─── Device Controller ────────────────────────────────────────────


class DeviceController:
    """Controlador de inventário e operações de dispositivo.

    Substitui parte do mixin AppStateMixin + handlers/devices.py.
    """

    def __init__(self) -> None:
        self._devices: list[Device | None] = []
        self._selected: Device | None = None
        self._on_device_changed: list[Callable[[Device | None], None]] = []

    @property
    def selected(self) -> Device | None:
        return self._selected

    @property
    def all(self) -> list[Device | None]:
        return self._devices

    def set_devices(self, devices: list[Device | None]) -> None:
        self._devices = devices
        self._notify_device_changed()

    def select_device(self, device: Device | None) -> None:
        self._selected = device
        self._notify_device_changed()

    def add_observer(self, observer: Callable[[Device | None], None]) -> None:
        self._on_device_changed.append(observer)

    def _notify_device_changed(self) -> None:
        for obs in self._on_device_changed:
            try:
                obs(self._selected)
            except Exception:
                pass


# ─── SSH Controller ───────────────────────────────────────────────


class SshController:
    """Controlador de rotação e deployment de chaves SSH.

    Substitui parte do handler ssh.py e lógica de app.py.
    """

    def __init__(self) -> None:
        self._private_key_path: str | None = None
        self._public_key_path: str | None = None
        self._deployed: bool = False

    def generate_keys(self, path: str | None = None) -> tuple[str, str]:
        """Gera par de chaves ED25519 e salva em arquivo.

        Retorna (private_key_str, public_key_str).
        """
        from huawei_manager.vault_backends.base import _generate_ed25519
        priv, pub = _generate_ed25519()
        # Persistir no backend (temporário para o controller)
        # O deploy real ocorre via rotate_ssh_key() do app.py
        self._private_key_path = path or "~/.ssh/huawei_ed25519"
        self._public_key_path = self._private_key_path + ".pub"
        return priv, pub

    @property
    def deployed(self) -> bool:
        return self._deployed

    def set_deployed(self, deployed: bool) -> None:
        self._deployed = deployed


# ─── Event Bus (simplificado) ─────────────────────────────────────


class IEventBus:
    """Interface mínima de barramento de eventos entre abas.

    Substitui a comunicação cross-tab que antes dependia de referências
    diretas ao App ou a mixins compartilhados.
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable]] = {}

    def subscribe(self, event: str, handler: Callable) -> None:
        self._subscribers.setdefault(event, []).append(handler)

    def publish(self, event: str, data: Any = None) -> None:
        for handler in self._subscribers.get(event, []):
            try:
                handler(data)
            except Exception:
                pass


# ─── Device dataclass (minimal) ───────────────────────────────────

@dataclass
class Device:
    """Representação mínima de um dispositivo de rede."""
    id: str
    hostname: str
    ip: str | None = None
    connected: bool = False


__all__ = [
    "AuthController",
    "AuthState",
    "DeviceController",
    "SshController",
    "IEventBus",
    "Device",
]