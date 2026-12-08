"""Testes unitários para o Watcher (agents/watcher.py)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from huawei_manager.agents import AgentFinding, AgentResult
from huawei_manager.agents.watcher import Watcher


@pytest.fixture(autouse=True)
def _isolate_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUAWEI_AGENTS_BASELINE", str(tmp_path / "baseline.json"))


def _result(name: str = "x", message: str = "m") -> AgentResult:
    return AgentResult(
        name=name, status="ok", summary="s",
        findings=[AgentFinding(path="a.py", message=message)],
    )


def _watcher(on_update: MagicMock | None = None) -> Watcher:
    return Watcher(MagicMock(), on_update=on_update or MagicMock())


class TestLifecycle:
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_stop_sets_active_false_and_cancels(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        w._active = True
        w.stop()
        assert w._active is False
        assert w._cancel.is_set()

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_start_sets_active_and_cancels_tick(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        with patch.object(w, "_tick") as mock_tick:
            w.start()
        assert w._active is True
        mock_tick.assert_called_once()

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_start_when_active_updates_interval_without_tick(
        self, mock_qtimer: MagicMock
    ) -> None:
        w = _watcher()
        w._active = True
        w._timer.isActive.return_value = False  # type: ignore[attr-defined]
        with patch.object(w, "_tick") as mock_tick:
            w.start(interval_s=30)
        assert w._interval_ms == 30_000
        mock_tick.assert_not_called()

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_start_starts_timer(self, mock_qtimer: MagicMock) -> None:
        timer_inst = mock_qtimer.return_value
        timer_inst.isActive.return_value = False
        w = _watcher()
        with patch.object(w, "_tick"):
            w.start(interval_s=30)
        timer_inst.start.assert_called_once_with(30_000)

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_stop_stops_active_timer(self, mock_qtimer: MagicMock) -> None:
        timer_inst = mock_qtimer.return_value
        timer_inst.isActive.return_value = True
        w = _watcher()
        w._active = True
        w.stop()
        timer_inst.stop.assert_called_once()

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_set_interval_clamps_minimum(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        w.set_interval(0)
        assert w._interval_ms == 1_000

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_is_active_property(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        assert w.is_active is False
        w._active = True
        assert w.is_active is True

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_shutdown_cancels_futures(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        w._active = True
        with patch.object(w._executor, "shutdown") as mock_shutdown:
            w.shutdown()
        mock_shutdown.assert_called_once_with(wait=False, cancel_futures=True)
        assert w._active is False

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_shutdown_wait_true(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        with patch.object(w._executor, "shutdown") as mock_shutdown:
            w.shutdown(wait=True)
        mock_shutdown.assert_called_once_with(wait=True, cancel_futures=True)


class TestTick:
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_tick_submits_scan(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        w._active = True
        with patch.object(w._executor, "submit") as mock_submit:
            w._tick()
        mock_submit.assert_called_once()
        assert w.is_scanning is True

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_tick_skips_when_inactive(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        with patch.object(w._executor, "submit") as mock_submit:
            w._tick()
        mock_submit.assert_not_called()

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_tick_skips_if_already_scanning(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        w._active = True
        w._scanning = True
        with patch.object(w._executor, "submit") as mock_submit:
            w._tick()
        mock_submit.assert_not_called()

    @patch("huawei_manager.agents.watcher.QTimer")
    def test_tick_survives_shutdown_executor(self, mock_qtimer: MagicMock) -> None:
        w = _watcher()
        w._active = True
        with patch.object(w._executor, "submit", side_effect=RuntimeError("down")):
            w._tick()
        assert w.is_scanning is False


class TestRunScan:
    @patch("huawei_manager.agents.watcher.run_all")
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_publishes_on_change(
        self, mock_qtimer: MagicMock, mock_run_all: MagicMock
    ) -> None:
        results = [_result()]
        mock_run_all.return_value = results
        on_update = MagicMock()
        w = _watcher(on_update)
        w._active = True
        w._run_scan()
        on_update.assert_called_once_with(results)
        mock_run_all.assert_called_once_with(
            profile="rapido", cancel_event=w._cancel
        )

    @patch("huawei_manager.agents.watcher.run_all")
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_skips_when_signature_unchanged(
        self, mock_qtimer: MagicMock, mock_run_all: MagicMock
    ) -> None:
        result = _result()
        mock_run_all.return_value = [result]
        on_update = MagicMock()
        w = _watcher(on_update)
        w._active = True
        w._run_scan()
        w._run_scan()
        assert on_update.call_count == 1

    @patch("huawei_manager.agents.watcher.run_all")
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_signature_change_republishes(
        self, mock_qtimer: MagicMock, mock_run_all: MagicMock
    ) -> None:
        on_update = MagicMock()
        w = _watcher(on_update)
        w._active = True
        mock_run_all.return_value = [_result(message="first")]
        w._run_scan()
        mock_run_all.return_value = [_result(message="second")]
        w._run_scan()
        assert on_update.call_count == 2
        assert w.last_resolved_count == 1

    @patch("huawei_manager.agents.watcher.run_all")
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_no_publish_after_stop(
        self, mock_qtimer: MagicMock, mock_run_all: MagicMock
    ) -> None:
        mock_run_all.return_value = [_result()]
        on_update = MagicMock()
        w = _watcher(on_update)
        w._active = False
        w._run_scan()
        on_update.assert_not_called()

    @patch("huawei_manager.agents.watcher.run_all")
    @patch("huawei_manager.agents.watcher.QTimer")
    def test_failure_resets_scanning_flag(
        self, mock_qtimer: MagicMock, mock_run_all: MagicMock
    ) -> None:
        mock_run_all.side_effect = RuntimeError("boom")
        w = _watcher()
        w._active = True
        w._scanning = True
        w._run_scan()
        assert w.is_scanning is False
