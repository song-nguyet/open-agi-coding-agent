"""List mined memory candidates or approve one exact candidate into MemoryStore."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.memory_mining import (
    MemoryMiningError,
    MemoryPromotionApproval,
    load_memory_candidates,
    memory_candidate_fingerprint,
    promote_memory_candidate,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--memory-file", type=Path, default=None)
    parser.add_argument("--candidate-id", default=None)
    parser.add_argument("--operator", default="")
    parser.add_argument("--fingerprint", default="")
    parser.add_argument("--expires-at", default=None)
    args = parser.parse_args(argv)
    try:
        candidates = load_memory_candidates(args.candidates)
        if args.list:
            for candidate in candidates:
                print(
                    f"{candidate.candidate_id} "
                    f"fingerprint={memory_candidate_fingerprint(candidate)}"
                )
            return 0
        if args.memory_file is None or not args.candidate_id:
            raise MemoryMiningError(
                "--memory-file and --candidate-id are required for approval"
            )
        selected = next(
            (candidate for candidate in candidates if candidate.candidate_id == args.candidate_id),
            None,
        )
        if selected is None:
            raise MemoryMiningError("memory candidate not found")
        record = promote_memory_candidate(
            selected,
            MemoryPromotionApproval(args.fingerprint, args.operator),
            MemoryStore(args.memory_file),
            expires_at=args.expires_at,
        )
    except (MemoryMiningError, PermissionError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"approved {record.record_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
