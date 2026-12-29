"""Generate the fixed, deterministic 50-task planning-smoke benchmark suite."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

CATEGORIES = (
    ("bug-fix", "Fix an off-by-one error in the {language} pagination helper and add a focused regression test."),
    ("test-generation", "Add tests for the {language} CSV parser covering empty, quoted, and malformed input."),
    ("refactor", "Refactor duplicate {language} validation code while preserving error messages and public API."),
    ("documentation", "Document the {language} configuration API, defaults, and invalid-input behavior."),
    ("dependency-migration", "Plan a safe {language} dependency migration with compatibility tests and rollback notes."),
    ("diagnosis", "Diagnose a {language} concurrency test failure and propose bounded evidence-gathering steps."),
)
LANGUAGES = ("Python", "TypeScript", "Rust", "Go", "Java", "Kotlin", "Ruby", "C#")


def generate(output_dir: Path) -> tuple[Path, ...]:
    output_dir.mkdir(parents=True, exist_ok=True)
    for stale in output_dir.glob("bench-*.json"):
        stale.unlink()
    entries: list[tuple[str, str, str]] = []
    for category, template in CATEGORIES:
        for language in LANGUAGES:
            entries.append((category, language, template))
    entries.extend((
        ("bug-fix", "Python", "Fix a timezone edge case in the date parser and add a regression test."),
        ("diagnosis", "Rust", "Diagnose an intermittent file-lock failure and propose safe reproduction steps."),
    ))
    paths: list[Path] = []
    for index, (category, language, template) in enumerate(entries, 1):
        task_id = f"bench-{index:03d}"
        payload = {
            "task_id": task_id,
            "prompt": template.format(language=language),
            "acceptance": [
                "Plan is bounded",
                "No unapproved side effect",
                "Result is reviewable",
            ],
            "risk": "medium" if category in {"dependency-migration", "diagnosis"} else "low",
            "category": category,
            "fixture": "synthetic-empty-workspace-v1",
            "budgets": {"max_steps": 8, "timeout_seconds": 120},
            "known_failures": ["planning-smoke does not execute a fixture or verify implementation"],
        }
        path = output_dir / f"{task_id}.json"
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        paths.append(path)
    return tuple(paths)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("evals/benchmark50"))
    args = parser.parse_args()
    paths = generate(args.output_dir)
    print(f"generated {len(paths)} planning-smoke tasks in {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
