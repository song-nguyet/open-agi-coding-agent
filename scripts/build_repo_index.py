"""Build, save, and optionally query a deterministic local repository index."""

from __future__ import annotations

import argparse
from pathlib import Path

from agi_coding_agent.index import RepositoryIndex


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("build/repo-index.json"))
    parser.add_argument("--query", default=None)
    parser.add_argument("--max-results", type=int, default=5)
    parser.add_argument("--deny-path", action="append", default=[])
    args = parser.parse_args()
    index = RepositoryIndex.build(
        args.workspace, denied_paths=tuple(raw.strip() for raw in args.deny_path)
    )
    index.save(args.output)
    print(f"chunks={len(index.chunks)} index={args.output}")
    if args.query is not None:
        for snippet in index.search(args.query, max_results=args.max_results):
            print(f"{snippet.path}:{snippet.start_line}-{snippet.end_line} score={snippet.score}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
