"""EnvBackend — lê variáveis do .env / ambiente."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from huawei_manager.vault_backends.base import SecretsBackend

log = logging.getLogger("huawei.vault")

DEFAULT_ENV_PATH = Path.home() / ".config" / "huawei-manager" / ".env"


class EnvBackend(SecretsBackend):
    """Lê variáveis do .env / ambiente. Padrão para lab."""

    def __init__(self, env_path: str | Path | None = None) -> None:
        from dotenv import load_dotenv

        if env_path:
            self._env_path = Path(env_path)
        else:
            self._env_path = DEFAULT_ENV_PATH
        # Nunca sobrescreve o ambiente do usuário com valores do .env do repositório.
        load_dotenv(dotenv_path=self._env_path, override=False)
        # Lock de instância: serializa a leitura-modificação-escrita atômica
        # de put(), evitando FileNotFoundError no os.replace sob concorrência.
        self._lock = threading.Lock()
        log.info("Secrets backend: %s", self.backend_name)

    def get(self, key: str, default: str = "") -> str:
        return os.getenv(key, default)

    def put(self, key: str, value: str) -> None:
        os.environ[key] = value
        self._env_path.parent.mkdir(parents=True, exist_ok=True)
        # Seção crítica: ler .env, montar linhas, gravar tmp e publicar com
        # os.replace. Serializada para evitar FileNotFoundError quando duas
        # threads publicam no mesmo arquivo concorrentemente.
        with self._lock:
            if not self._env_path.exists():
                self._env_path.write_text("", encoding="utf-8")
                os.chmod(self._env_path, 0o600)
            lines = self._env_path.read_text(encoding="utf-8").splitlines()
            new_lines: list[str] = []
            found = False
            for line in lines:
                stripped = line.strip()
                if stripped.startswith(f"{key}=") or stripped.startswith(f"{key} ="):
                    new_lines.append(f"{key}={value}")
                    found = True
                elif stripped.startswith(f"# {key}=") or stripped.startswith(f"# {key} ="):
                    continue
                else:
                    new_lines.append(line)
            if not found:
                new_lines.append(f"{key}={value}")
            content = "\n".join(new_lines) + "\n"
            # Gravação atômica: arquivo tmp no mesmo diretório + os.replace,
            # depois chmod 600 no arquivo publicado.
            tmp_path = self._env_path.with_name(self._env_path.name + ".tmp")
            try:
                tmp_path.write_text(content, encoding="utf-8")
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, self._env_path)
            except OSError:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            os.chmod(self._env_path, 0o600)
        log.debug("EnvBackend: persisted %s", key)

    @property
    def backend_name(self) -> str:
        return "env (.env)"
