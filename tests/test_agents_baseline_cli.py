"""Testes para agents/baseline.py e agents/cli.py."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from huawei_manager.agents import AgentFinding, AgentResult
from huawei_manager.agents.baseline import (
    export_json,
    export_markdown,
    load_fingerprints,
    load_fingerprints_by_agent,
    mark_new,
    results_to_dict,
    save_baseline,
)
from huawei_manager.agents.cli import main


def _finding(
    path: str = "src/a.py",
    message: str = "msg",
    severity: str = "info",
    agent: str = "security",
    line: int | None = 1,
    suggestion: str = "fix",
) -> AgentFinding:
    return AgentFinding(
        path=path,
        message=message,
        severity=severity,  # type: ignore[arg-type]
        agent=agent,
        line=line,
        suggestion=suggestion,
        rule_id="R1",
    )


def _result(name: str, findings: list[AgentFinding] | None = None, duration_ms: int = 10) -> AgentResult:
    return AgentResult(
        name=name,
        status="ok",
        summary=f"{name} ok",
        findings=findings or [],
        duration_ms=duration_ms,
    )


class TestBaselinePersistence:
    def test_missing_or_corrupt_baseline_fails_closed(self, tmp_path: Path) -> None:
        missing = tmp_path / "missing.json"
        assert load_fingerprints(missing) == set()
        assert load_fingerprints_by_agent(missing) == {}

        corrupt = tmp_path / "corrupt.json"
        corrupt.write_text("{not-json", encoding="utf-8")
        assert load_fingerprints(corrupt) == set()
        assert load_fingerprints_by_agent(corrupt) == {}

        wrong_ver = tmp_path / "v99.json"
        wrong_ver.write_text(json.dumps({"version": 99, "fingerprints": ["x"]}), encoding="utf-8")
        assert load_fingerprints(wrong_ver) == set()
        assert load_fingerprints_by_agent(wrong_ver) == {}

    def test_save_merges_by_agent_across_profiles(self, tmp_path: Path) -> None:
        baseline = tmp_path / "baseline.json"
        f_sec = _finding(agent="security", message="sec1")
        f_dead = _finding(agent="dead_code", message="dead1")
        save_baseline(
            [_result("security", [f_sec]), _result("dead_code", [f_dead])],
            path=baseline,
            profile="completo",
        )

        f_sec2 = _finding(agent="security", message="sec2")
        save_baseline([_result("security", [f_sec2])], path=baseline, profile="rapido")

        by_agent = load_fingerprints_by_agent(baseline)
        assert by_agent["security"] == {f_sec2.fingerprint}
        assert by_agent["dead_code"] == {f_dead.fingerprint}
        assert load_fingerprints(baseline) == {f_sec2.fingerprint, f_dead.fingerprint}

    def test_legacy_baseline_without_by_agent(self, tmp_path: Path) -> None:
        baseline = tmp_path / "legacy.json"
        baseline.write_text(json.dumps({"version": 1, "fingerprints": ["abc"]}), encoding="utf-8")
        assert load_fingerprints_by_agent(baseline) == {"__all__": {"abc"}}


class TestMarkNew:
    def test_no_baseline_marks_nothing_new(self) -> None:
        r = _result("security", [_finding()])
        marked, new_count, resolved = mark_new([r], set(), previous_by_agent={})
        assert new_count == 0
        assert resolved == 0
        assert marked[0].findings[0].is_new is False

    def test_empty_saved_baseline_still_detects_new_finding(self) -> None:
        """Baseline salvo com 0 achados para o agente deve detectar regressão depois."""
        f_new = _finding(agent="security", message="nova falha")
        marked, new_count, resolved = mark_new(
            [_result("security", [f_new])],
            set(),
            previous_by_agent={"security": set()},
        )
        assert new_count == 1
        assert resolved == 0
        assert marked[0].findings[0].is_new is True

    def test_partial_baseline_does_not_mark_unbaselined_agent_as_new(self) -> None:
        """Rodar completo após rápido não marca todos os achados inéditos como novos."""
        f_sec = _finding(agent="security", message="known")
        f_dead = _finding(agent="dead_code", message="existing")
        marked, new_count, resolved = mark_new(
            [_result("security", [f_sec]), _result("dead_code", [f_dead])],
            {f_sec.fingerprint},
            previous_by_agent={"security": {f_sec.fingerprint}},
        )
        assert new_count == 0
        assert resolved == 0
        assert marked[0].findings[0].is_new is False
        assert marked[1].findings[0].is_new is False

    def test_resolved_counts_only_agents_in_current_run(self) -> None:
        f_sec = _finding(agent="security", message="fixed")
        f_dead = _finding(agent="dead_code", message="still_there")
        marked, new_count, resolved = mark_new(
            [_result("security", [])],
            {f_sec.fingerprint, f_dead.fingerprint},
            previous_by_agent={
                "security": {f_sec.fingerprint},
                "dead_code": {f_dead.fingerprint},
            },
        )
        assert new_count == 0
        assert resolved == 1
        assert marked[0].findings == []


class TestExport:
    def test_export_json_and_markdown_escape(self, tmp_path: Path) -> None:
        f = _finding(
            severity="error",
            message="pipe | e\nquebra",
            suggestion="use | outro\nlinha",
        )
        res = [_result("security", [f], duration_ms=250)]
        d = results_to_dict(res, profile="rapido", new_count=1, resolved_count=2)
        assert d["summary"]["findings"] == 1
        assert d["summary"]["by_severity"]["error"] == 1
        assert d["summary"]["new"] == 1
        assert d["summary"]["resolved"] == 2

        json_path = export_json(res, tmp_path / "out.json", profile="rapido", new_count=1, resolved_count=2)
        parsed = json.loads(json_path.read_text(encoding="utf-8"))
        assert parsed["profile"] == "rapido"
        assert len(parsed["results"]) == 1

        md_path = export_markdown(res, tmp_path / "out.md", profile="rapido", new_count=1, resolved_count=2)
        md = md_path.read_text(encoding="utf-8")
        assert "pipe \\| e quebra" in md
        assert "use \\| outro linha" in md
        assert "Novos: 1 | Resolvidos: 2" in md


class TestCli:
    def test_help_when_no_subcommand(self) -> None:
        assert main([]) == 0

    def test_scan_exports_saves_baseline_and_respects_fail_on(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        f_warn = _finding(severity="warning", agent="security")
        fake_results = [_result("security", [f_warn])]
        baseline = tmp_path / "baseline.json"
        json_out = tmp_path / "report.json"
        md_out = tmp_path / "report.md"

        with patch("huawei_manager.agents.cli.run_all", return_value=fake_results):
            rc_ok = main([
                "scan",
                "--profile", "rapido",
                "--baseline", str(baseline),
                "--save-baseline",
                "--json", str(json_out),
                "--md", str(md_out),
                "--fail-on", "error",
            ])
            rc_fail = main([
                "scan",
                "--profile", "rapido",
                "--no-baseline",
                "--fail-on", "warning",
            ])

        assert rc_ok == 0
        assert rc_fail == 1
        assert baseline.is_file()
        assert json_out.is_file()
        assert md_out.is_file()
        out = capsys.readouterr().out
        assert "profile=rapido agents=1 findings=1" in out
