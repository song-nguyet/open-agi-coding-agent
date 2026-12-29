"""Mine a privacy-minimized trajectory JSONL file into failure clusters and skill candidates."""

from __future__ import annotations

import argparse
from pathlib import Path

from agi_coding_agent.memory_mining import (
    export_memory_candidates,
    mine_memory_candidates,
)
from agi_coding_agent.trajectory import TrajectoryStore, mine_failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("build/failure-mining.json"))
    parser.add_argument("--min-support", type=int, default=2)
    parser.add_argument("--memory-output", type=Path, default=None)
    args = parser.parse_args()
    if args.min_support < 1:
        raise ValueError("--min-support must be positive")
    store = TrajectoryStore(args.input)
    records = store.records()
    report = mine_failures(records, min_support=args.min_support)
    report.write(args.output)
    memory_count = 0
    if args.memory_output is not None:
        memory_candidates = mine_memory_candidates(records, min_support=args.min_support)
        export_memory_candidates(memory_candidates, args.memory_output)
        memory_count = len(memory_candidates)
    print(
        f"records={report.total_records} failed={report.failed_records} "
        f"clusters={len(report.clusters)} candidates={len(report.candidates)} "
        f"memory={memory_count} report={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
