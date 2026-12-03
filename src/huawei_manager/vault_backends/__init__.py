"""vault_backends — Abstração de secrets (Fase 3)."""

from __future__ import annotations

import datetime
import logging
import os
from pathlib import Path
from typing import Any

from huawei_manager.vault_backends.backends_aws import AWSBackend
from huawei_manager.vault_backends.backends_crypto import CryptoEnvBackend
from huawei_manager.vault_backends.backends_env import EnvBackend
from huawei_manager.vault_backends.backends_sops import SopsBackend
from huawei_manager.vault_backends.backends_vault import VaultBackend
from huawei_manager.vault_backends.base import (
    SecretsBackend,
    _generate_ed25519,
    _set_ts_path,
)

log = logging.getLogger("huawei.vault")


def get_backend(
    project_root: str = "", env_path: str | Path | None = None
) -> SecretsBackend:
    kind = os.getenv("SECRETS_BACKEND", "env").lower()
    if kind == "vault":
        return VaultBackend()
    if kind == "aws":
        return AWSBackend()
    if kind == "sops":
        return SopsBackend()
    if kind == "crypto":
        key = os.getenv("SECRETS_KEY")
        return CryptoEnvBackend(encryption_key=key)
    if env_path is None:
        env_path = Path(project_root) / ".env" if project_root else None
    return EnvBackend(env_path=env_path)


def rotate_ssh_key(
    backend: SecretsBackend,
    netmiko_connection: Any = None,
) -> tuple[bool, str]:
    try:
        priv, pub = _generate_ed25519()

        key_path_str = backend.get("ROUTER_SSH_KEY", "").strip()
        if not key_path_str:
            key_path_str = "~/.ssh/huawei_ed25519"
        key_path = Path(key_path_str).expanduser()
        key_path.parent.mkdir(parents=True, exist_ok=True)
        key_path.write_text(priv)
        key_path.chmod(0o600)
        key_path.with_suffix(".pub").write_text(pub)

        deployed = False
        push_msg = "  (sem conexão SSH ativa — chave gerada localmente, não implantada no roteador)"
        if netmiko_connection and netmiko_connection.is_alive():
            # Username da própria conexão ativa (netmiko) — sem ler env.
            username = getattr(netmiko_connection, "username", None) or "admin"
            pub_b64 = pub.split()[1] if len(pub.split()) >= 2 else pub
            cmds = [
                "system-view",
                f"ssh user {username} authentication-type ed25519",
                f"ssh user {username} ed25519 public-key {pub_b64}",
                "return",
                "save",
            ]
            try:
                output = netmiko_connection.send_config_set(cmds, read_timeout=60)
                deployed = True
                push_msg = f"  Enviada ao roteador via CLI\n  {output[:200]}"
            except Exception as e:
                log.warning("Falha ao enviar chave SSH via CLI: %s", e)
                backend._record_rotation()
                log.info("Chave SSH rotacionada → %s (deployed=False)", key_path)
                return False, (
                    f"Falha ao implantar chave SSH no roteador: {e}\n"
                    f"  Chave privada : {key_path}\n"
                    f"  Chave pública : {key_path.with_suffix('.pub')}\n"
                    f"  Backend vault : {backend.backend_name}"
                )

        if deployed:
            backend.put("ROUTER_SSH_KEY", str(key_path))
            push_msg += "\n   Chave ativada para conexões futuras"

        backend._record_rotation()
        log.info("Chave SSH rotacionada → %s (deployed=%s)", key_path, deployed)

        if not deployed:
            return False, (
                "Chave ED25519 gerada localmente, mas não implantada no "
                "roteador (sem conexão SSH ativa).\n"
                f"  Chave privada : {key_path}\n"
                f"  Chave pública : {key_path.with_suffix('.pub')}\n"
            )

        return True, (
            f"Chave ED25519 rotacionada com sucesso!\n"
            f"{'─' * 50}\n"
            f"  Arquivo privado : {key_path}\n"
            f"  Arquivo público : {key_path.with_suffix('.pub')}\n"
            f"  Deploy no router: [OK]\n"
            f"  Backend vault   : {backend.backend_name}\n"
            f"{push_msg}\n"
            f"  Timestamp       : {datetime.datetime.now(datetime.UTC).isoformat()}"
        )

    except Exception as exc:
        log.error("Falha na rotação de chave: %s", exc)
        return False, f"Erro: Erro na rotação de chave:\n  {exc}"


__all__ = [
    "AWSBackend",
    "CryptoEnvBackend",
    "EnvBackend",
    "SecretsBackend",
    "SopsBackend",
    "VaultBackend",
    "_set_ts_path",
    "get_backend",
    "rotate_ssh_key",
]
