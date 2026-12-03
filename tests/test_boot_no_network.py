"""Guarda de fase F0 para o boot da aplicação (python -m huawei_manager).

Contrato de contenção: com QT_QPA_PLATFORM=offscreen o boot não abre
conexões TCP e não grava nada em sessions/ nem logs/ dentro do diretório
do projeto.
"""

from __future__ import annotations

import socket
from pathlib import Path
from unittest.mock import MagicMock

import netmiko
import pytest

import huawei_manager
import huawei_manager.app as _app_module
from huawei_manager import _app, _config

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_SESSIONS = PROJECT_ROOT / "sessions"
PROJECT_LOGS = PROJECT_ROOT / "logs"


def _list_dir(path: Path) -> tuple[str, ...]:
    if not path.is_dir():
        return ()
    return tuple(sorted(p.name for p in path.iterdir()))


@pytest.fixture
def sealed_socket(monkeypatch):
    """Recusa qualquer conexão TCP e registra tentativas."""
    connect_calls: list[tuple] = []

    def refuse_connect(self, addr):
        connect_calls.append(addr)
        raise ConnectionRefusedError(f"conexão recusada em teste: {addr}")

    monkeypatch.setattr(socket.socket, "connect", refuse_connect)

    netmiko_calls: list = []

    def refuse_netmiko(*args, **kwargs):
        netmiko_calls.append((args, kwargs))
        raise ConnectionRefusedError("netmiko recusado em teste")

    monkeypatch.setattr(netmiko, "ConnectHandler", refuse_netmiko)
    return connect_calls, netmiko_calls


def test_boot_offscreen_zero_network_and_zero_project_writes(
    monkeypatch, tmp_path, sealed_socket
) -> None:
    connect_calls, netmiko_calls = sealed_socket

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    # Isola estado global do _config: testes anteriores podem ter
    # inicializado o módulo ou deixado .env residual que vaza para aqui.
    _config._INITIALIZED = False
    _config._secrets = None
    env_residual = Path.home() / ".config" / "huawei-manager" / ".env"
    env_residual.unlink(missing_ok=True)

    # Diretórios de boot redirecionados para tmp: init() não pode gravar
    # em logs/ nem em nenhum outro lugar do projeto.
    tmp_proj = tmp_path / "proj"
    tmp_proj.mkdir()
    monkeypatch.setattr(_config, "PROJECT_ROOT", tmp_proj)
    monkeypatch.setattr(_config, "LOG_DIR", tmp_proj / "logs")

    # GUI offscreen sem bloqueio e sem janela real: main() executa o boot,
    # mas não entra no loop de eventos.
    fake_app = MagicMock()
    fake_app.exec = lambda: None
    fake_window = MagicMock()
    monkeypatch.setattr(_app, "get_app", lambda: fake_app)
    monkeypatch.setattr(_app_module, "HuaweiRouterApp", lambda: fake_window)

    sessions_before = _list_dir(PROJECT_SESSIONS)
    logs_before = _list_dir(PROJECT_LOGS)

    huawei_manager.main()

    sessions_after = _list_dir(PROJECT_SESSIONS)
    logs_after = _list_dir(PROJECT_LOGS)

    assert connect_calls == [], f"conexões TCP tentadas no boot: {connect_calls}"
    assert netmiko_calls == [], f"ConnectHandler instanciado no boot: {netmiko_calls}"
    assert sessions_before == sessions_after, "sessions/ do projeto gravado no boot"
    assert logs_before == logs_after, "logs/ do projeto gravado no boot"
    # Sanidade: o boot realmente rodou e gravou logs fora do projeto.
    assert (tmp_proj / "logs").is_dir()
