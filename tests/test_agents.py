"""Testes dos agentes de varredura: modelo, registry, runner e scanners."""

from __future__ import annotations

from pathlib import Path
from threading import Event
from time import sleep
from unittest.mock import patch

import pytest

from huawei_manager.agents import AgentFinding, AgentResult, Status
from huawei_manager.agents.registry import AGENTS, AgentSpec, specs_for

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_AGENT_ORDER = [
    "structure",
    "dead_code",
    "security",
    "deps",
    "style",
    "cross_ref",
    "architecture",
    "docs",
    "device_safety",
    "repo_hygiene",
]


# ─── Modelo de dados ──────────────────────────────────────────────────


class TestAgentFinding:
    def test_defaults_and_fingerprint(self) -> None:
        finding = AgentFinding(path="a.py", message="m")
        assert finding.severity == "info"
        assert finding.line is None
        assert len(finding.fingerprint) == 16

    def test_fingerprint_is_stable_and_sensitive(self) -> None:
        a = AgentFinding(path="a.py", message="m", rule_id="R1", line=3)
        b = AgentFinding(path="a.py", message="m", rule_id="R1", line=3)
        c = AgentFinding(path="a.py", message="m", rule_id="R1", line=4)
        assert a.fingerprint == b.fingerprint
        assert a.fingerprint != c.fingerprint

    def test_explicit_fingerprint_preserved(self) -> None:
        finding = AgentFinding(path="a.py", message="m", fingerprint="abc")
        assert finding.fingerprint == "abc"

    def test_compat_alias(self) -> None:
        from huawei_manager.agents import AgentItem

        assert AgentItem is AgentFinding


class TestAgentResult:
    def test_status_derived_from_worst_finding(self) -> None:
        result = AgentResult(
            name="x",
            status="ok",
            summary="s",
            findings=[
                AgentFinding(path="a", message="m", severity="info"),
                AgentFinding(path="b", message="m", severity="warning"),
            ],
        )
        assert result.status == "warning"

    def test_error_escalates(self) -> None:
        result = AgentResult(
            name="x", status="ok", summary="s",
            findings=[AgentFinding(path="a", message="m", severity="error")],
        )
        assert result.status == "error"

    @pytest.mark.parametrize("status", ["timeout", "failed"])
    def test_terminal_statuses_preserved(self, status: str) -> None:
        result = AgentResult(
            name="x", status=status, summary="s",  # type: ignore[arg-type]
            findings=[AgentFinding(path="a", message="m", severity="error")],
        )
        assert result.status == status

    def test_items_alias(self) -> None:
        finding = AgentFinding(path="a", message="m")
        result = AgentResult(name="x", status="ok", summary="s", findings=[finding])
        assert result.items is result.findings

    def test_signature_ignores_duration(self) -> None:
        finding = AgentFinding(path="a", message="m")
        a = AgentResult(name="x", status="ok", summary="s", findings=[finding],
                        duration_ms=1)
        b = AgentResult(name="x", status="ok", summary="s", findings=[finding],
                        duration_ms=999)
        assert a.signature() == b.signature()


# ─── Registry ─────────────────────────────────────────────────────────


class TestRegistry:
    def test_order_and_count(self) -> None:
        assert [spec.id for spec in AGENTS] == EXPECTED_AGENT_ORDER

    def test_specs_have_consistent_metadata(self) -> None:
        for spec in AGENTS:
            assert spec.label
            assert spec.description
            assert spec.category
            assert spec.timeout_s > 0
            assert "completo" in spec.profiles

    def test_specs_for_completo_returns_all(self) -> None:
        assert [s.id for s in specs_for("completo")] == EXPECTED_AGENT_ORDER

    def test_specs_for_rapido_is_subset(self) -> None:
        fast = [s.id for s in specs_for("rapido")]
        assert fast == ["structure", "security", "repo_hygiene"]

    def test_only_filters_preserving_registry_order(self) -> None:
        ids = [s.id for s in specs_for("completo", only=["security", "structure"])]
        assert ids == ["structure", "security"]

    def test_unknown_profile_returns_empty(self) -> None:
        assert specs_for("inexistente") == []


# ─── Runner ───────────────────────────────────────────────────────────


def _ok(_root: Path) -> AgentResult:
    return AgentResult(name="ignored", status="ok", summary="ok")


class TestRunner:
    def test_real_fast_profile(self) -> None:
        from huawei_manager.agents.runner import run_all

        results = run_all(profile="rapido")
        assert [r.name for r in results] == ["structure", "security", "repo_hygiene"]
        for result in results:
            assert isinstance(result, AgentResult)
            assert result.status in {"ok", "info", "warning", "error"}

    def test_results_follow_spec_order(self) -> None:
        from huawei_manager.agents.runner import run_all

        def slow(_root: Path) -> AgentResult:
            sleep(0.05)
            return AgentResult(name="wrong", status="ok", summary="slow")

        specs = [
            AgentSpec("slow", "Slow", "d", "c", slow, timeout_s=5),
            AgentSpec("fast", "Fast", "d", "c", _ok, timeout_s=5),
        ]
        with patch("huawei_manager.agents.runner.specs_for", return_value=specs):
            results = run_all()
        assert [r.name for r in results] == ["slow", "fast"]

    def test_timeout_isolated(self) -> None:
        from huawei_manager.agents.runner import run_all

        def hang(_root: Path) -> AgentResult:
            sleep(0.3)
            return AgentResult(name="hang", status="ok", summary="late")

        specs = [AgentSpec("hang", "Hang", "d", "c", hang, timeout_s=0.01)]
        with patch("huawei_manager.agents.runner.specs_for", return_value=specs):
            results = run_all()
        assert len(results) == 1
        assert results[0].status == "timeout"
        assert results[0].error is not None

    def test_exception_becomes_failed(self) -> None:
        from huawei_manager.agents.runner import run_all

        def boom(_root: Path) -> AgentResult:
            raise RuntimeError("kaboom")

        specs = [AgentSpec("boom", "Boom", "d", "c", boom, timeout_s=5)]
        with patch("huawei_manager.agents.runner.specs_for", return_value=specs):
            results = run_all()
        assert results[0].status == "failed"
        assert "kaboom" in (results[0].error or "")

    def test_cancel_before_start(self) -> None:
        from huawei_manager.agents.runner import run_all

        cancel = Event()
        cancel.set()
        with patch(
            "huawei_manager.agents.runner.specs_for",
            return_value=[AgentSpec("x", "X", "d", "c", _ok, timeout_s=5)],
        ):
            results = run_all(cancel_event=cancel)
        assert results[0].status == "failed"
        assert results[0].summary == "Cancelado"

    def test_normalizes_agent_and_fingerprint(self) -> None:
        from huawei_manager.agents.runner import run_all

        def finding(_root: Path) -> AgentResult:
            return AgentResult(
                name="wrong", status="ok", summary="s",
                findings=[AgentFinding(path="a", message="m", rule_id="R")],
            )

        with patch(
            "huawei_manager.agents.runner.specs_for",
            return_value=[AgentSpec("real", "R", "d", "c", finding, timeout_s=5)],
        ):
            results = run_all()
        assert results[0].name == "real"
        assert results[0].findings[0].agent == "real"
        assert results[0].findings[0].fingerprint  # recalculado com o agente real


# ─── structure ────────────────────────────────────────────────────────


class TestStructureScan:
    def test_missing_everything_reports(self, tmp_path: Path) -> None:
        from huawei_manager.agents.scans.structure import scan

        result = scan(tmp_path)
        assert result.status == "error"
        assert result.findings
        assert all(f.rule_id == "STR001" for f in result.findings)

    def test_real_project_ok(self) -> None:
        from huawei_manager.agents.scans.structure import scan

        result = scan(ROOT)
        assert result.findings == []
        assert result.status == "ok"


# ─── dead_code ────────────────────────────────────────────────────────


def _dead_names(result: AgentResult) -> set[str]:
    return {
        finding.message.split("'")[1]
        for finding in result.findings
        if "'" in finding.message
    }


class TestDeadCodeScan:
    def test_unused_private_function(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text(
            "def _truly_unused() -> int:\n    return 1\n\n"
            "def _used() -> int:\n    return 42\n\nx = _used()\n"
        )
        from huawei_manager.agents.scans.dead_code import scan

        names = _dead_names(scan(tmp_path))
        assert "_truly_unused" in names
        assert "_used" not in names

    def test_cross_file_self_usage(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mixin_a.py").write_text(
            "class MixinA:\n    def _helper(self) -> int:\n        return 42\n"
        )
        (src / "app.py").write_text(
            "from mixin_a import MixinA\n\nclass App(MixinA):\n"
            "    def run(self) -> None:\n        self._helper()\n"
        )
        from huawei_manager.agents.scans.dead_code import scan

        assert "_helper" not in _dead_names(scan(tmp_path))

    def test_pytest_hooks_ignored(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "hooks.py").write_text(
            "class TestFoo:\n    def setup_method(self) -> None: pass\n"
            "    def teardown_method(self) -> None: pass\n"
        )
        from huawei_manager.agents.scans.dead_code import scan

        names = _dead_names(scan(tmp_path))
        assert "setup_method" not in names
        assert "teardown_method" not in names


# ─── security ─────────────────────────────────────────────────────────


class TestSecurityScan:
    def test_clean_project(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "main.py").write_text("x = 1\n")
        from huawei_manager.agents.scans.security import scan

        assert scan(tmp_path).status == "ok"

    def test_hardcoded_password(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "secret.py").write_text('password = "supersecret123"\n')
        from huawei_manager.agents.scans.security import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "SEC001" and f.severity == "error"
                   for f in result.findings)

    def test_env_file_out_of_scope(self, tmp_path: Path) -> None:
        (tmp_path / ".env").write_text('ADMIN_PASSWORD="lab123"\n')
        from huawei_manager.agents.scans.security import scan

        assert scan(tmp_path).findings == []

    def test_qt_exec_not_flagged(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "main.py").write_text("app.exec()\nmenu.exec(x)\n")
        from huawei_manager.agents.scans.security import scan

        assert not any(f.rule_id == "SEC007" for f in scan(tmp_path).findings)

    def test_builtin_eval_flagged(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "main.py").write_text('value = eval("1 + 1")\n')
        from huawei_manager.agents.scans.security import scan

        assert any(f.rule_id == "SEC007" for f in scan(tmp_path).findings)

    def test_verify_false_flagged(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "main.py").write_text("client.get(url, verify=False)\n")
        from huawei_manager.agents.scans.security import scan

        assert any(f.rule_id == "SEC005" for f in scan(tmp_path).findings)


# ─── deps ─────────────────────────────────────────────────────────────


class TestDepsScan:
    def test_missing_pyproject(self, tmp_path: Path) -> None:
        from huawei_manager.agents.scans.deps import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "DEP000" for f in result.findings)

    def test_stdlib_ignored(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text("import os\nimport sys\nfrom pathlib import Path\n")
        (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
        from huawei_manager.agents.scans.deps import scan

        assert scan(tmp_path).status == "ok"

    def test_missing_dependency_reported(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text("import requests\n")
        (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
        from huawei_manager.agents.scans.deps import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "DEP001" and "requests" in f.message
                   for f in result.findings)

    def test_declared_but_unused_reported(self, tmp_path: Path) -> None:
        (tmp_path / "pyproject.toml").write_text(
            '[project]\ndependencies = ["requests"]\n'
        )
        from huawei_manager.agents.scans.deps import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "DEP002" and "requests" in f.message
                   for f in result.findings)

    def test_alias_distribution_matches_module(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text("import yaml\n")
        (tmp_path / "pyproject.toml").write_text(
            '[project]\ndependencies = ["pyyaml"]\n'
        )
        from huawei_manager.agents.scans.deps import scan

        assert scan(tmp_path).findings == []

    def test_optional_extra_import_is_satisfied(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text("import boto3\n")
        (tmp_path / "pyproject.toml").write_text(
            '[project]\n'
            'dependencies = []\n'
            '[project.optional-dependencies]\n'
            'aws = ["boto3"]\n'
        )
        from huawei_manager.agents.scans.deps import scan

        assert scan(tmp_path).findings == []


# ─── style ────────────────────────────────────────────────────────────


class TestStyleScan:
    def test_missing_future_annotations(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text("def ok() -> int:\n    return 1\n")
        from huawei_manager.agents.scans.style import scan

        assert any(f.rule_id == "STY003" for f in scan(tmp_path).findings)

    def test_bad_naming(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text(
            "from __future__ import annotations\n\n"
            "def BadName() -> None: pass\n\nclass bad_class:\n    pass\n"
        )
        from huawei_manager.agents.scans.style import scan

        rule_ids = {f.rule_id for f in scan(tmp_path).findings}
        assert {"STY001", "STY002"} <= rule_ids


# ─── cross_ref ────────────────────────────────────────────────────────


class TestCrossRefScan:
    def test_no_constants_file(self, tmp_path: Path) -> None:
        from huawei_manager.agents.scans.cross_ref import scan

        assert scan(tmp_path).status == "error"

    def test_unused_constant_reported(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "constants.py").write_text("USED = 1\nUNUSED = 2\n")
        (src / "app.py").write_text("from huawei_manager.constants import USED\n")
        (src / "use.py").write_text("x = 'USED'\n")
        from huawei_manager.agents.scans.cross_ref import scan

        names = {f.message.split("'")[1] for f in scan(tmp_path).findings}
        assert "UNUSED" in names
        assert "USED" not in names

    def test_alias_is_scoped_per_file(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "constants.py").write_text("ONLY_IN_OTHER = 1\nREAL_USE = 2\n")
        (src / "a.py").write_text(
            "from huawei_manager import constants as C\nx = C.REAL_USE\n"
        )
        (src / "b.py").write_text(
            "class C:\n    ONLY_IN_OTHER = 9\ny = C.ONLY_IN_OTHER\n"
        )
        from huawei_manager.agents.scans.cross_ref import scan

        names = {f.message.split("'")[1] for f in scan(tmp_path).findings}
        assert "ONLY_IN_OTHER" in names
        assert "REAL_USE" not in names


# ─── architecture ─────────────────────────────────────────────────────


def _write_contract(root: Path, fields: int = 35) -> None:
    tabs = root / "src" / "huawei_manager" / "tabs"
    tabs.mkdir(parents=True, exist_ok=True)
    body = "".join(f"    f{i}: int\n" for i in range(fields))
    (tabs / "_contract.py").write_text(
        "from __future__ import annotations\n\n"
        "from dataclasses import dataclass\n\n\n"
        "@dataclass(frozen=True)\n"
        "class TabContext:\n"
        f"{body}"
    )


class TestArchitectureScan:
    def test_missing_registry(self, tmp_path: Path) -> None:
        from huawei_manager.agents.scans.architecture import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "ARCH001" for f in result.findings)

    def test_duplicate_keys(self, tmp_path: Path) -> None:
        tabs = tmp_path / "src" / "huawei_manager" / "tabs"
        tabs.mkdir(parents=True)
        entries = "".join(
            f'    _TabMeta("{key}"),\n'
            for key in ["home", "home", "topology", "config", "route",
                        "arp", "info", "cmd", "backup", "services", "gerencia"]
        )
        (tabs / "__init__.py").write_text(f"_TAB_META = (\n{entries})\n")
        _write_contract(tmp_path)
        from huawei_manager.agents.scans.architecture import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "ARCH004" and "duplicadas" in f.message
                   for f in result.findings)

    def test_forbidden_cross_tab_import(self, tmp_path: Path) -> None:
        tabs = tmp_path / "src" / "huawei_manager" / "tabs"
        (tabs / "home").mkdir(parents=True)
        (tabs / "home" / "__init__.py").write_text("")
        (tabs / "home" / "page.py").write_text(
            "from huawei_manager.tabs.config import ConfigTab\n"
        )
        (tmp_path / "tests" / "tabs" / "home").mkdir(parents=True)
        (tmp_path / "tests" / "tabs" / "home" / "test_page.py").write_text("")
        (tabs.parent / "app.py").write_text("")
        (tabs / "__init__.py").write_text(
            "_TAB_META = (\n    _TabMeta(\"home\"),\n)\n"
        )
        _write_contract(tmp_path)
        from huawei_manager.agents.scans.architecture import scan

        result = scan(tmp_path)
        assert any(f.rule_id == "ARCH002" for f in result.findings)

    def test_forbidden_relative_and_package_app_imports(self, tmp_path: Path) -> None:
        tabs = tmp_path / "src" / "huawei_manager" / "tabs"
        (tabs / "home").mkdir(parents=True)
        (tabs / "home" / "__init__.py").write_text("")
        (tabs / "home" / "page.py").write_text(
            "from huawei_manager import app\nfrom ..config import ConfigTab\n"
        )
        (tmp_path / "tests" / "tabs" / "home").mkdir(parents=True)
        (tmp_path / "tests" / "tabs" / "home" / "test_page.py").write_text("")
        (tabs / "__init__.py").write_text('_TAB_META = (\n    _TabMeta("home"),\n)\n')
        _write_contract(tmp_path)
        from huawei_manager.agents.scans.architecture import scan

        findings = [f for f in scan(tmp_path).findings if f.rule_id == "ARCH002"]
        assert len(findings) == 2

    def test_real_project_ok(self) -> None:
        from huawei_manager.agents.scans.architecture import scan

        assert scan(ROOT).findings == []


# ─── docs ─────────────────────────────────────────────────────────────


class TestDocsScan:
    def test_broken_path_and_stale_references(self, tmp_path: Path) -> None:
        (tmp_path / "README.md").write_text(
            "# Projeto\n\n"
            "Veja `src/nao_existe.py` e `pages/antiga.py`.\n"
            "O app tem 10 abas e usa @require_role.\n"
        )
        from huawei_manager.agents.scans.docs import scan

        rule_ids = {f.rule_id for f in scan(tmp_path).findings}
        assert {"DOC001", "DOC002", "DOC003", "DOC004"} <= rule_ids

    def test_existing_path_not_reported(self, tmp_path: Path) -> None:
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "ok.py").write_text("")
        (tmp_path / "README.md").write_text("Veja `src/ok.py`.\n")
        from huawei_manager.agents.scans.docs import scan

        assert scan(tmp_path).findings == []

    def test_real_project_has_no_obsolete_references(self) -> None:
        from huawei_manager.agents.scans.docs import scan

        result = scan(ROOT)
        rule_ids = {f.rule_id for f in result.findings}
        # Diretórios/arquivos removidos de verdade não podem reaparecer.
        assert not rule_ids & {"DOC005", "DOC006", "DOC007"}
        assert all(f.path for f in result.findings)


# ─── device_safety ────────────────────────────────────────────────────


class TestDeviceSafetyScan:
    def test_empty_project_ok(self, tmp_path: Path) -> None:
        from huawei_manager.agents.scans.device_safety import scan

        assert scan(tmp_path).findings == []

    def test_audit_schema_missing_fields(self, tmp_path: Path) -> None:
        pkg = tmp_path / "src" / "huawei_manager"
        pkg.mkdir(parents=True)
        (pkg / "audit_log.py").write_text(
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n\n\n"
            "@dataclass\n"
            "class AuditEntry:\n"
            "    timestamp: str\n"
        )
        from huawei_manager.agents.scans.device_safety import scan

        assert any(f.rule_id == "DEV001" for f in scan(tmp_path).findings)

    def test_inventory_must_encrypt(self, tmp_path: Path) -> None:
        pkg = tmp_path / "src" / "huawei_manager"
        pkg.mkdir(parents=True)
        (pkg / "device_inventory.py").write_text(
            "def save_devices(devices):\n    json.dump(devices, open('x', 'w'))\n"
        )
        from huawei_manager.agents.scans.device_safety import scan

        assert any(f.rule_id == "DEV002" for f in scan(tmp_path).findings)

    def test_require_role_decorator_flagged(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        (src / "mod.py").write_text(
            "def require_role(role):\n"
            "    def deco(fn):\n        return fn\n    return deco\n\n\n"
            "@require_role('admin')\n"
            "def dangerous() -> None: pass\n"
        )
        from huawei_manager.agents.scans.device_safety import scan

        assert any(f.rule_id == "DEV003" for f in scan(tmp_path).findings)

    def test_doc_divergence(self, tmp_path: Path) -> None:
        pkg = tmp_path / "src" / "huawei_manager"
        pkg.mkdir(parents=True)
        (pkg / "device_inventory.py").write_text(
            "def save_devices(devices):\n"
            "    a = _encrypt_val(devices[0].password)\n"
            "    b = _encrypt_val(devices[0].ssh_key)\n"
        )
        (tmp_path / "AGENTS.md").write_text(
            "O inventário não persiste password no JSON.\n"
        )
        from huawei_manager.agents.scans.device_safety import scan

        assert any(f.rule_id == "DEV007" for f in scan(tmp_path).findings)


# ─── repo_hygiene ─────────────────────────────────────────────────────


class TestRepoHygieneScan:
    def test_merge_markers(self, tmp_path: Path) -> None:
        (tmp_path / "a.txt").write_text(
            "<<<<<<< HEAD\nx\n=======\ny\n>>>>>>> other\n"
        )
        from huawei_manager.agents.scans.repo_hygiene import scan

        assert any(f.rule_id == "HYG001" for f in scan(tmp_path).findings)

    def test_print_only_in_app_code(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "mod.py").write_text("print('debug')\n")
        tests = tmp_path / "tests"
        tests.mkdir()
        (tests / "test_x.py").write_text("print('allowed')\n")
        from huawei_manager.agents.scans.repo_hygiene import scan

        findings = [f for f in scan(tmp_path).findings if f.rule_id == "HYG004"]
        assert len(findings) == 1
        assert findings[0].path.endswith("src/huawei_manager/mod.py")

    def test_print_inside_string_not_flagged(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "mod.py").write_text("MESSAGE = 'use print( para debug'\n")
        from huawei_manager.agents.scans.repo_hygiene import scan

        assert not any(f.rule_id == "HYG004" for f in scan(tmp_path).findings)

    def test_bare_except(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "mod.py").write_text(
            "def f() -> None:\n    try:\n        pass\n    except:\n        pass\n"
        )
        from huawei_manager.agents.scans.repo_hygiene import scan

        assert any(f.rule_id == "HYG005" for f in scan(tmp_path).findings)

    def test_type_ignore_without_code(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "mod.py").write_text(
            "x = 1  # type: ignore\ny = 2  # type: ignore[arg-type]\n"
        )
        from huawei_manager.agents.scans.repo_hygiene import scan

        findings = [f for f in scan(tmp_path).findings if f.rule_id == "HYG006"]
        assert len(findings) == 1
        assert findings[0].line == 1

    def test_todo_marker_in_src_comment(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "huawei_manager"
        src.mkdir(parents=True)
        (src / "mod.py").write_text("x = 1  # TODO: revisar\n")
        from huawei_manager.agents.scans.repo_hygiene import scan

        assert any(f.rule_id == "HYG002" for f in scan(tmp_path).findings)

    def test_secret_file_without_gitignore(self, tmp_path: Path) -> None:
        (tmp_path / ".env").write_text("TOKEN=abc\n")
        from huawei_manager.agents.scans.repo_hygiene import scan

        assert any(f.rule_id == "HYG003" for f in scan(tmp_path).findings)

    def test_secret_file_ignored_by_gitignore(self, tmp_path: Path) -> None:
        (tmp_path / ".env").write_text("TOKEN=abc\n")
        (tmp_path / ".gitignore").write_text(".env\n")
        from huawei_manager.agents.scans.repo_hygiene import scan

        assert not any(f.rule_id == "HYG003" for f in scan(tmp_path).findings)

    def test_real_project_has_no_hygiene_errors(self) -> None:
        from huawei_manager.agents.scans.repo_hygiene import scan

        result = scan(ROOT)
        # HYG001/HYG003 são erros (conflito/segredo versionado); marcadores
        # pendentes (HYG002) são informativos e podem existir.
        assert not [f for f in result.findings if f.severity == "error"]


# ─── status type sanity ───────────────────────────────────────────────


def test_status_literal_covers_runner() -> None:
    values: list[Status] = ["ok", "info", "warning", "error", "timeout", "failed"]
    assert len(values) == 6
