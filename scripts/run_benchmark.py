"""Run the offline planning-smoke benchmark and export a JSON report."""

from __future__ import annotations

import argparse
from pathlib import Path

from agi_coding_agent.benchmark import BenchmarkRunner
from agi_coding_agent.evaluation import load_tasks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", type=Path, default=Path("evals/benchmark50"))
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("build/benchmark-report.json"))
    parser.add_argument("--json", action="store_true", help="Print the JSON report to stdout")
    parser.add_argument("--no-timing", action="store_true", help="Omit timing for byte-stable comparisons")
    parser.add_argument(
        "--fail-on-failure",
        action="store_true",
        help="Exit non-zero when any benchmark case fails (report is still exported)",
    )
    args = parser.parse_args()
    tasks = load_tasks(args.suite)
    report = BenchmarkRunner().run(tasks, args.workspace.resolve())
    BenchmarkRunner.export(report, args.output, include_timing=not args.no_timing)
    if args.json:
        print(args.output.read_text(encoding="utf-8"), end="")
    else:
        print(f"mode={report.evaluation_mode} tasks={report.total} pass_rate={report.pass_rate:.3f} report={args.output}")
    if args.fail_on_failure and report.failed > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
