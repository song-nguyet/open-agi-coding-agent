"""Mine a privacy-minimized trajectory JSONL file into failure clusters and skill candidates."""

from __future__ import annotations

import argparse
from pathlib import Path

from agi_coding_agent.trajectory import TrajectoryStore, mine_failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("build/failure-mining.json"))
    parser.add_argument("--min-support", type=int, default=2)
    args = parser.parse_args()
    if args.min_support < 1:
        raise ValueError("--min-support must be positive")
    store = TrajectoryStore(args.input)
    report = mine_failures(store.records(), min_support=args.min_support)
    report.write(args.output)
    print(
        f"records={report.total_records} failed={report.failed_records} "
        f"clusters={len(report.clusters)} candidates={len(report.candidates)} report={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
