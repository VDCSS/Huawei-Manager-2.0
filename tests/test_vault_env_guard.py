"""Guarda de fase F0 para o backend de secrets EnvBackend.

Contrato de contenção:
- EnvBackend(env_path=...) lê e grava SOMENTE naquele arquivo; nunca toca o
  .env da raiz do repositório.
- EnvBackend() sem caminho usa ~/.config/huawei-manager/.env (não o diretório
  do projeto).
- put() grava com permissão 600 e de forma atômica (temp + os.replace).
"""

from __future__ import annotations

import importlib
import os
import stat
from pathlib import Path

import huawei_manager.vault_backends.backends_env as backends_env
from huawei_manager.vault import EnvBackend

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_ENV = REPO_ROOT / ".env"


def _env_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_env_backend_grava_somente_no_arquivo_declarado(tmp_path) -> None:
    env_file = tmp_path / "secrets.env"
    backend = EnvBackend(env_path=env_file)

    backend.put("ROUTER_TEST_KEY", "teste-valor-123")
    assert backend.get("ROUTER_TEST_KEY") == "teste-valor-123"
    assert "ROUTER_TEST_KEY=" in _env_text(env_file)

    # Outra instância apontando para o mesmo arquivo lê o que foi gravado:
    # o arquivo declarado é a fonte da verdade, não o ambiente do projeto.
    backend2 = EnvBackend(env_path=env_file)
    assert backend2.get("ROUTER_TEST_KEY") == "teste-valor-123"

    # .env da raiz do repositório não pode ser lido nem escrito por este backend.
    before = _env_text(REPO_ENV)
    backend.put("ROUTER_TEST_KEY", "teste-valor-456")
    assert _env_text(REPO_ENV) == before


def test_env_backend_sem_caminho_usa_home_config(monkeypatch, tmp_path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    # DEFAULT_ENV_PATH é capturado na importação do módulo (backends_env.py:13),
    # então recarrega o módulo para ler o HOME do sandbox antes de instanciar
    # um backend sem caminho declarado.
    importlib.reload(backends_env)
    backend = backends_env.EnvBackend()
    assert backend._env_path == home / ".config" / "huawei-manager" / ".env"
    assert backend._env_path != REPO_ENV


def test_env_backend_put_chmod_600(tmp_path) -> None:
    env_file = tmp_path / "secrets.env"
    backend = EnvBackend(env_path=env_file)
    backend.put("ROUTER_PERM_KEY", "valor-permissao")
    mode = stat.S_IMODE(env_file.stat().st_mode)
    assert mode == 0o600, f"permissão esperada 0o600, obtida {oct(mode)}"


def test_env_backend_put_e_atomico(tmp_path, monkeypatch) -> None:
    env_file = tmp_path / "secrets.env"
    backend = EnvBackend(env_path=env_file)

    replaced: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def spy_replace(src, dst, *args, **kwargs):
        replaced.append((Path(src), Path(dst)))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", spy_replace)
    backend.put("ROUTER_ATOMIC_KEY", "valor-atomico")

    assert replaced, "put() não usou renomeação atômica (os.replace) para gravar"
    src, dst = replaced[-1]
    assert dst == env_file
    assert src.parent == env_file.parent  # mesmo filesystem → rename atômico
    assert backend.get("ROUTER_ATOMIC_KEY") == "valor-atomico"
    # Nenhum arquivo temporário órfão fica para trás.
    orphans = [p for p in tmp_path.iterdir() if p.name != env_file.name]
    assert not orphans, f"arquivos temporários órfãos: {orphans}"
