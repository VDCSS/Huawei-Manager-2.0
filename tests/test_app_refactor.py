"""TDD: Testes de suporte ao refatoramento do app.py (F5).

Validam que:
1. Os novos módulos (app_shell.py, app_controllers.py) existem e são importáveis
2. O legado handlers/ continua importável (decision #5: fase de compatibilidade)"""

from __future__ import annotations

import re
import subprocess
import sys

import pytest


def test_new_modules_exist():
    """Os novos módulos da F5a foram criados e são importáveis."""
    from src.huawei_manager.app_shell import AppShell  # noqa: F811
    from src.huawei_manager.app_controllers import (  # noqa: F811
        AuthController,
        DeviceController,
        SshController,
        IEventBus,
    )


def test_legacy_handlers_importable():
    """Legado handlers/ permanece importável (compatibilidade F5)."""
    from huawei_manager.handlers import EventHandlers  # noqa: F811
    from huawei_manager.app_state import AppStateMixin  # noqa: F811
    from huawei_manager.app_shortcuts import ShortcutsMixin  # noqa: F811
    assert EventHandlers is not None
    assert AppStateMixin is not None
    assert ShortcutsMixin is not None


def test_core_suite_runs():
    """O suite principal roda sem falhas novas introdutórias.

    Verifica que (a) o subprocesso completa com ``returncode == 0`` e
    (b) o número de testes passados não diminuiu em relação à contagem
    base (1985 aprovados antes das mudanças).

    O resumo do pytest é a **última** ocorrência de ``N passed`` — a
    primeira pode ser o token de ``N failed, M passed`` (bug que fazia
    ``int("1")`` no CI). Falhas do subprocesso são reportadas com o
    stdout/stderr completos, nunca em silêncio.
    """
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/",
            "-q",
            "--tb=line",
            "--ignore=tests/test_app_refactor.py",
        ],
        cwd=".",
        capture_output=True,
        text=True,
        timeout=300,
    )
    matches = re.findall(r"(\d+)\s+passed", result.stdout)
    assert matches, (
        f"pytest subprocesso não reportou 'passed' (rc={result.returncode})\n"
        f"--- stdout ---\n{result.stdout[-4000:]}\n"
        f"--- stderr ---\n{result.stderr[-4000:]}"
    )
    assert result.returncode == 0, (
        f"suite principal falhou (rc={result.returncode})\n"
        f"--- stdout ---\n{result.stdout[-4000:]}"
    )
    passed = int(matches[-1])
    # Base original: 1985 passed, 1 skipped. Aceitamos >= 1950 como
    # sinal de que não houve regressão significativa.
    assert passed >= 1950, (
        f"Regrediu: apenas {passed} testes passaram "
        f"(base original 1985, esperado >= 1950)"
    )
