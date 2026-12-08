"""CLI de varredura (P2): ``python -m huawei_manager.agents``.

Uso:
    python -m huawei_manager.agents scan [--profile rapido|completo]
        [--json out.json] [--md out.md] [--save-baseline] [--no-baseline]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from huawei_manager.agents.baseline import (
    DEFAULT_BASELINE_PATH,
    export_json,
    export_markdown,
    load_fingerprints,
    load_fingerprints_by_agent,
    mark_new,
    save_baseline,
)
from huawei_manager.agents.runner import run_all


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="huawei-manager-agents", description="Agentes de varredura")
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="Executa a varredura do projeto")
    scan.add_argument("--profile", choices=["rapido", "completo"], default="completo")
    scan.add_argument("--json", dest="json_out", default="", help="Exporta JSON para o caminho")
    scan.add_argument("--md", dest="md_out", default="", help="Exporta Markdown para o caminho")
    scan.add_argument("--baseline", default=str(DEFAULT_BASELINE_PATH), help="Arquivo de baseline")
    scan.add_argument("--save-baseline", action="store_true", help="Salva baseline após o scan")
    scan.add_argument("--no-baseline", action="store_true", help="Ignora baseline (não marca novos)")
    scan.add_argument("--fail-on", choices=["none", "warning", "error"], default="none",
                      help="Código de saída não-zero se houver achados >= severidade")
    return parser


def _severity_exit(results: list[object], fail_on: str) -> int:
    if fail_on == "none":
        return 0
    rank = {"info": 1, "warning": 2, "error": 3}
    threshold = rank[fail_on]
    for r in results:
        findings = getattr(r, "findings", [])
        for f in findings:
            if rank.get(getattr(f, "severity", "info"), 0) >= threshold:
                return 1
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    profile = str(args.profile)
    baseline_path = Path(str(args.baseline))
    previous: set[str] = set() if args.no_baseline else load_fingerprints(baseline_path)
    previous_by_agent: dict[str, set[str]] = {} if args.no_baseline else load_fingerprints_by_agent(baseline_path)

    results = run_all(profile=profile)
    results, new_count, resolved_count = mark_new(
        results, previous, previous_by_agent=previous_by_agent,
    )

    if args.save_baseline:
        save_baseline(results, path=baseline_path, profile=profile)

    if args.json_out:
        export_json(results, Path(args.json_out), profile=profile,
                    new_count=new_count, resolved_count=resolved_count)
    if args.md_out:
        export_markdown(results, Path(args.md_out), profile=profile,
                        new_count=new_count, resolved_count=resolved_count)

    total = sum(len(r.findings) for r in results)
    errors = sum(1 for r in results for f in r.findings if f.severity == "error")
    warnings = sum(1 for r in results for f in r.findings if f.severity == "warning")
    infos = sum(1 for r in results for f in r.findings if f.severity == "info")
    sys.stdout.write(
        f"profile={profile} agents={len(results)} findings={total} new={new_count} resolved={resolved_count}\n"
    )
    sys.stdout.write(f"errors={errors} warnings={warnings} infos={infos}\n")
    for r in results:
        sys.stdout.write(f"- {r.name}: {r.status} ({r.duration_ms}ms) — {r.summary}\n")
    return _severity_exit(list(results), str(args.fail_on))


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "scan":
        return cmd_scan(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
