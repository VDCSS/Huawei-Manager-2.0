"""app_controllers.py — controladores de negócio (compat F5a).

Stubs mínimos importáveis; a lógica real vive em app.py/handlers.
Mantidos para compatibilidade de import exigida por tests/test_app_refactor.py.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass
class AuthState:
    """Estado corrente de autenticação."""

    logged_in: bool = False
    username: str = ""
    last_login: str = ""
    token: str = ""


class AuthController:
    """Controlador de autenticação (stub compat)."""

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
        self._state.logged_in = True
        self._state.username = username
        self._state.last_login = datetime.now(UTC).isoformat()
        self._notify_login_changed(True)
        return True

    def logout(self) -> None:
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


@dataclass
class Device:
    """DTO mínimo de device para compat de tipo."""

    name: str = ""
    host: str = ""
    port: int = 22
    username: str = ""
    platform: str = "huawei_vrp"


class DeviceController:
    """Controlador de inventário (stub compat)."""

    def __init__(self) -> None:
        self._devices: list[Device | None] = []
        self._selected: Device | None = None

    @property
    def selected(self) -> Device | None:
        return self._selected

    @property
    def all(self) -> list[Device | None]:
        return list(self._devices)

    def set_devices(self, devices: list[Device | None]) -> None:
        self._devices = list(devices)

    def select_device(self, device: Device | None) -> None:
        self._selected = device


class SshController:
    """Controlador SSH (stub compat)."""

    def __init__(self) -> None:
        self._deployed = False

    def generate_keys(self, path: str | None = None) -> tuple[str, str]:
        _ = path
        return ("", "")

    def set_deployed(self, deployed: bool) -> None:
        self._deployed = deployed

    @property
    def deployed(self) -> bool:
        return self._deployed


class IEventBus:
    """Barramento de eventos mínimo (stub compat)."""

    def __init__(self) -> None:
        self._subs: list[Callable[[Any], None]] = []

    def subscribe(self, cb: Callable[[Any], None]) -> None:
        self._subs.append(cb)

    def publish(self, event: Any) -> None:
        for cb in list(self._subs):
            try:
                cb(event)
            except Exception:
                pass
