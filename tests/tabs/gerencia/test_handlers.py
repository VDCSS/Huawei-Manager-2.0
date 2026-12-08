"""Testes do MaintenanceHandlers (tabs/gerencia/handlers.py).

Cobrem o handler injetado da aba Gerência (gerencia, Fase 1): RBAC via
ctx.require_access, montagem dos comandos make/install.sh, streaming com
cancelamento cooperativo/timeout e a publicação dos agentes no snapshot
global (ctx.set_watcher_results). Sem Qt: estado e ctx são fakes.
"""
from __future__ import annotations

import subprocess
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from huawei_manager._config import PROJECT_ROOT
from huawei_manager.agents import AgentFinding, AgentResult
from huawei_manager.agents.baseline import save_baseline
from huawei_manager.tabs._contract import TabContext
from huawei_manager.tabs.gerencia.handlers import MaintenanceHandlers
from huawei_manager.tabs.gerencia.state import GerenciaState
from tests.fixtures.tab_ctx import make_ctx


class _FakeProc:
    """Subprocess.Popen fake: stdout iterável, wait/kill controláveis."""

    def __init__(self, lines, returncode=0, wait_error=None):
        self.stdout = iter(lines)
        self.returncode = returncode
        self._wait_error = wait_error
        self.killed = False

    def poll(self):
        return None

    def wait(self, timeout=None):
        if self._wait_error is not None:
            raise self._wait_error
        return self.returncode

    def kill(self):
        self.killed = True


def _make_ctx(**overrides: Any) -> TabContext:
    """TabContext fake: tudo síncrono (dispatch/spawn executam na hora)."""
    defaults: dict[str, object] = dict(
        audit=None,
        role=lambda: 'tecnico',
        dispatch=lambda fn: fn() if callable(fn) else None,
        spawn_io=lambda fn, *args: fn(*args),
        spawn_cpu=lambda fn, *args: fn(*args),
        get_last_config_command=lambda: None,
        drv=lambda: MagicMock(),
        watcher=MagicMock(is_active=False, is_scanning=False),
        watcher_results=lambda: (),
        set_watcher_results=MagicMock(),
    )
    defaults.update(overrides)
    return make_ctx(**defaults)


def _make(**ctx_overrides: Any):
    """Monta (handlers, state, display, ctx) sem Qt."""
    state = GerenciaState()
    state.output = MagicMock()
    display = MagicMock()
    ctx = _make_ctx(**ctx_overrides)
    handlers = MaintenanceHandlers(ctx, state, display)
    return handlers, state, display, ctx


def _output_texts(out) -> list[str]:
    texts = [str(c.args[0]) for c in out.setPlainText.call_args_list]
    texts += [str(c.args[0]) for c in out.append.call_args_list]
    return texts


class TestRunDevCmd:
    def test_requires_tecnico(self):
        spawn = MagicMock()
        handlers, state, _display, _ctx = _make(
            require_access=lambda level: False, spawn_io=spawn)
        handlers.run_dev_cmd("all")
        spawn.assert_not_called()
        state.output.setPlainText.assert_not_called()

    def test_runs_make_ci_for_all(self):
        proc = _FakeProc(["linha 1\n", "linha 2\n"])
        with patch("subprocess.Popen", return_value=proc) as popen:
            handlers, state, _display, _ctx = _make()
            handlers.run_dev_cmd("all")

        popen.assert_called_once_with(
            ["make", "ci"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(PROJECT_ROOT),
        )
        texts = _output_texts(state.output)
        assert any("linha 1" in t and "linha 2" in t for t in texts)
        assert any("[OK]" in t and "Concluído" in t for t in texts)
        assert state.cancel_event is None

    def test_unknown_target_runs_true(self):
        proc = _FakeProc([])
        with patch("subprocess.Popen", return_value=proc) as popen:
            handlers, _state, _display, _ctx = _make()
            handlers.run_dev_cmd("inexistente")
        assert popen.call_args[0][0] == ["true"]

    def test_nonzero_exit_reported(self):
        proc = _FakeProc([], returncode=2)
        with patch("subprocess.Popen", return_value=proc):
            handlers, state, _display, _ctx = _make()
            handlers.run_dev_cmd("lint")
        assert any("exit 2" in t for t in _output_texts(state.output))

    def test_timeout_reported(self):
        proc = _FakeProc(
            [], wait_error=subprocess.TimeoutExpired("make test", 180))
        with patch("subprocess.Popen", return_value=proc):
            handlers, state, _display, _ctx = _make()
            handlers.run_dev_cmd("test")
        assert any("Timeout (180s)" in t for t in _output_texts(state.output))

    def test_cancel_during_stream_kills_process(self):
        handlers, state, _display, _ctx = _make()
        proc = _FakeProc(["linha\n"])
        original_iter = proc.stdout

        class _CancellingStdout:
            def __iter__(self):
                return self

            def __next__(self):
                line = next(original_iter)
                if state.cancel_event is not None:
                    state.cancel_event.set()
                return line

        proc.stdout = _CancellingStdout()
        with patch("subprocess.Popen", return_value=proc):
            handlers.spawn_stream(["make", "lint"], timeout_s=10, done_label="OK", cwd=".")

        assert proc.killed is True
        assert any("cancelado" in t for t in _output_texts(state.output))

    def test_stale_stream_does_not_clear_new_cancel_event(self):
        dispatched: list[Any] = []
        handlers, state, _display, _ctx = _make(
            dispatch=lambda fn: dispatched.append(fn),
        )
        proc = _FakeProc([])
        with patch("subprocess.Popen", return_value=proc):
            handlers.spawn_stream(["make", "lint"], timeout_s=10, done_label="OK", cwd=".")

        # Simula início de um novo processo antes dos callbacks antigos rodarem
        import threading
        newer_event = threading.Event()
        state.cancel_event = newer_event
        for fn in dispatched:
            fn()
        assert state.cancel_event is newer_event


class TestDevCommandMap:
    @pytest.mark.parametrize("target,expected", [
        ("lint", ["make", "lint"]),
        ("test", ["make", "test"]),
        ("typecheck", ["make", "typecheck"]),
        ("all", ["make", "ci"]),
    ])
    def test_maps_target_to_make(self, target, expected):
        proc = _FakeProc([])
        with patch("subprocess.Popen", return_value=proc) as popen:
            handlers, _state, _display, _ctx = _make()
            handlers.run_dev_cmd(target)
        assert popen.call_args[0][0] == expected


class TestRunSetup:
    def test_uses_install_script_with_setup_timeout(self):
        handlers, _state, _display, _ctx = _make()
        spawn = MagicMock()
        setattr(handlers, "spawn_stream", spawn)
        handlers.run_setup("check")
        args, kwargs = spawn.call_args
        assert args[0] == [
            str(PROJECT_ROOT / "setup" / "install.sh"), "install", "check"]
        assert kwargs["timeout_s"] == 120
        assert "install.sh install check" in kwargs["done_label"]

    def test_requires_tecnico(self):
        spawn = MagicMock()
        handlers, _state, _display, _ctx = _make(
            require_access=lambda level: False)
        setattr(handlers, "spawn_stream", spawn)
        handlers.run_setup("install")
        spawn.assert_not_called()


class TestRunAgents:
    def test_publishes_results_to_snapshot_and_display(self, tmp_path, monkeypatch):
        results = [AgentResult(name="structure", status="ok", summary="ok")]
        handlers, state, display, ctx = _make()
        baseline = tmp_path / "baseline.json"
        monkeypatch.setenv("HUAWEI_AGENTS_BASELINE", str(baseline))
        with patch("huawei_manager.agents.runner.run_all", return_value=results) as run_all:
            handlers.run_agents()
        run_all.assert_called_once_with(profile="completo")
        ctx.set_watcher_results.assert_called_once()
        published = ctx.set_watcher_results.call_args.args[0]
        assert len(published) == 1
        assert published[0].name == "structure"
        display.assert_called_once()
        assert state.resolved_count == 0
        assert baseline.exists()

    def test_uses_selected_profile(self, tmp_path, monkeypatch):
        results = [AgentResult(name="structure", status="ok", summary="ok")]
        handlers, state, _display, _ctx = _make()
        state.active_profile = "rapido"
        baseline = tmp_path / "baseline.json"
        monkeypatch.setenv("HUAWEI_AGENTS_BASELINE", str(baseline))
        with patch("huawei_manager.agents.runner.run_all", return_value=results) as run_all:
            handlers.run_agents()
        run_all.assert_called_once_with(profile="rapido")

    def test_marks_new_and_resolved_against_existing_baseline(self, tmp_path, monkeypatch):
        old_f = AgentFinding(path="src/old.py", message="old", agent="structure", rule_id="R1")
        new_f = AgentFinding(path="src/new.py", message="new", agent="structure", rule_id="R2")
        baseline = tmp_path / "baseline.json"
        monkeypatch.setenv("HUAWEI_AGENTS_BASELINE", str(baseline))
        save_baseline([AgentResult(name="structure", status="ok", summary="ok", findings=[old_f])], path=baseline)

        handlers, state, display, _ctx = _make()
        current = [AgentResult(name="structure", status="ok", summary="ok", findings=[new_f])]
        with patch("huawei_manager.agents.runner.run_all", return_value=current):
            handlers.run_agents()

        assert state.resolved_count == 1
        shown = display.call_args.args[0]
        assert shown[0].findings[0].is_new is True

    def test_blocks_while_watcher_scanning(self):
        spawn = MagicMock()
        handlers, state, _display, _ctx = _make(
            spawn_cpu=spawn,
            watcher=MagicMock(is_active=True, is_scanning=True))
        handlers.run_agents()
        spawn.assert_not_called()
        assert any("andamento" in t for t in _output_texts(state.output))

    def test_failure_is_reported_to_output(self):
        handlers, state, _display, _ctx = _make()
        with patch("huawei_manager.agents.runner.run_all",
                   side_effect=RuntimeError("boom")):
            handlers.run_agents()
        assert any("Erro nos agentes" in t for t in _output_texts(state.output))

    def test_requires_tecnico(self):
        spawn = MagicMock()
        handlers, _state, _display, _ctx = _make(
            require_access=lambda level: False, spawn_cpu=spawn)
        handlers.run_agents()
        spawn.assert_not_called()


class TestCancelAndClear:
    def test_sets_existing_event_and_clears_it(self):
        event = MagicMock()
        handlers, state, _display, _ctx = _make()
        state.cancel_event = event
        handlers.cancel_and_clear()
        event.set.assert_called_once()
        assert state.cancel_event is None

    def test_clears_output_when_no_event(self):
        handlers, state, _display, _ctx = _make()
        handlers.cancel_and_clear()
        state.output.setPlainText.assert_called_once_with("")

