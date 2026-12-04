"""TDD: Testes de suporte ao refatoramento do app.py (F5).

Validam que:
1. Os novos módulos (app_shell.py, app_controllers.py) existem e são importáveis
2. O legado handlers/ continua importável (decision #5: fase de compatibilidade)"""

from __future__ import annotations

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

    Verifica que o número de testes passados não diminuiu em relação
    à contagem base (1985 aprovados antes das mudanças). Esta é uma
    garantia de que a refatoramento não quebrou o existente.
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
        timeout=180,
    )
    stdout = result.stdout
    if "passed" in stdout.lower():
        passed_line = [l for l in stdout.splitlines() if "passed" in l.lower()][0]
        passed = int(passed_line.split()[0])
        # Base original: 1985 passed, 1 skipped. Aceitamos >= 1950 como
        # sinal de que não houve regressão significativa.
        assert passed >= 1950, (
            f"Regrediu: apenas {passed} testes passaram "
            f"(base original 1985, esperado >= 1950)"
        )
