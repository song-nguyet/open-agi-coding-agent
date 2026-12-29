"""List or approve mined memory candidates into an approved MemoryStore JSONL."""

from __future__ import annotations

import argparse
from pathlib import Path

from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.memory_approval import (
    MemoryApproval,
    approve_memory_candidate,
    load_memory_candidates,
    memory_candidate_fingerprint,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--memory-file", type=Path, default=None)
    parser.add_argument("--candidate-id", default=None)
    parser.add_argument("--operator", default=None)
    parser.add_argument("--fingerprint", default=None)
    parser.add_argument("--expires-at", default=None)
    parser.add_argument("--list", action="store_true", help="List candidate ids and fingerprints")
    args = parser.parse_args()
    try:
        candidates = load_memory_candidates(args.candidates)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    if args.list or args.candidate_id is None:
        for candidate in candidates:
            print(f"{candidate.candidate_id} {memory_candidate_fingerprint(candidate)}")
        return 0
    if not args.memory_file or not args.operator or not args.fingerprint:
        raise SystemExit(
            "error: --memory-file, --operator, and --fingerprint are required for approval"
        )
    selected = next((item for item in candidates if item.candidate_id == args.candidate_id), None)
    if selected is None:
        raise SystemExit("error: candidate not found")
    store = MemoryStore(args.memory_file)
    try:
        record = approve_memory_candidate(
            selected,
            MemoryApproval(args.fingerprint, args.operator),
            store,
            expires_at=args.expires_at,
        )
    except (PermissionError, ValueError) as exc:
        raise SystemExit(f"error: {exc}") from exc
    print(f"approved record_id={record.record_id} memory={args.memory_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
