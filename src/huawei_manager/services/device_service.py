"""DeviceService — Servico de dominio para gestao de devices."""

from __future__ import annotations

import logging
from typing import Any, Optional

from huawei_manager.device_crypto import _encrypt_val, _noop_resolver
from huawei_manager.device_models import Device
from huawei_manager.device_repository import DeviceRepository

log = logging.getLogger("huawei.device_service")


class DeviceService:
    """Servico de dominio para gestao de devices.

    Args:
        inventory_path: Caminho para o arquivo JSON de inventario (apenas legacy).
        resolve_env: Callable que resolve nome de var de ambiente -> valor.
        repository: Repository SQLite opcional. Quando fornecido, SIEMPRE usado
            como fonte unica de verdade — nunca cai back para JSON.
    """

    def __init__(
        self,
        inventory_path: str,
        resolve_env: Optional[Any] = None,
        repository: Optional[DeviceRepository] = None,
    ) -> None:
        self._inventory_path = inventory_path
        self._resolve_env = resolve_env or _noop_resolver
        self._repository = repository

    def load_inventory(self) -> list[Device]:
        """Carrega dispositivos do repositorio SQLite.

        O repository, se fornecido, e a fonte unica de verdade.
        Se nao houver repository, tenta carregar do JSON de legado,
            mas emite aviso forte de que esse caminho sera removido em futuro.
        """
        if self._repository is not None:
            devices = self._repository.list_devices()
            # Se repository retornou vazio e ha JSON de legado, avisa.
            if not devices:
                log.warning(
                    "DeviceService.load_inventory: repository retornou vazio. "
                    "JSON de legado (%s) nao sera usado como fallback — "
                    "configure repository ou migre dados antigos.",
                    self._inventory_path,
                )
            return devices
        # Fallback para JSON de legado (nao recomendado).
        log.warning(
            "DeviceService.load_inventory: sem repository SQLite. "
            "Carregando JSON de legado (%s) — caminho removido em futura versao.",
            self._inventory_path,
        )
        devices = load_devices(self._inventory_path)
        for d in devices:
            if d.password_env and not d.password:
                try:
                    resolved = self._resolve_env(d.password_env)
                except Exception:
                    log.exception(
                        "Falha ao resolver password_env '%s' para device %s",
                        d.password_env, d.name,
                    )
                    continue
                if resolved:
                    d.password = resolved
                    log.debug(
                        "Device %s: password_env '%s' resolvido",
                        d.name, d.password_env,
                    )
                else:
                    log.warning(
                        "Device %s: password_env '%s' retornou vazio",
                        d.name, d.password_env,
                    )
        return devices

    def save_inventory(
        self, devices: list[Device], allow_deletion: bool = False
    ) -> None:
        """Salva dispositivos no repositorio SQLite.

        O repository, se fornecido, e a fonte unica de verdade.
        Se nao houver repository, falha fechado: nao grava em JSON de legado.

        Args:
            devices: Lista completa de dispositivos a persistir.
            allow_deletion: Se True, permite remover dispositivos que
                existiam mas nao estao mais na lista. Se False (padrao),
                levanta ValueError se houver delecoes — evitando perda
                acidental de dados por lista parcial.
        """
        if self._repository is not None:
            existing = {d.id for d in self._repository.list_devices()}
            current = {d.id for d in devices}
            removed = existing - current
            if removed and not allow_deletion:
                raise ValueError(
                    "save_inventory: lista parcial removeria device(s) sem "
                    f"allow_deletion=True: {sorted(removed)}. Passe "
                    "allow_deletion=True apenas quando a remocao for intencional."
                )
            for d in devices:
                self._repository.create_device(d)
            for removed_id in removed:
                self._repository.delete_device(removed_id)
        else:
            # Nenhum repository: falha fechada — nao grava em JSON de legado.
            raise RuntimeError(
                "DeviceService.save_inventory: sem repository SQLite. "
                "Gravacao em JSON de legado nao permitida. "
                "Forneca um repository ou migre os dados antes."
            )
