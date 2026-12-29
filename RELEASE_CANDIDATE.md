# Release candidate evidence

## Current candidate

This repository remains `0.1.0.dev0`. The following checks are automated evidence for the next release candidate:

- supported Python CI: 3.11, 3.12, 3.13;
- `ruff check .`;
- `mypy src`;
- offline pytest suite;
- CLI help/version/plan/run/draft-preview smoke checks;
- gated 50-task planning-smoke benchmark (`--fail-on-failure`) with uploaded schema-versioned report;
- draft transport contract tests;
- security regression tests.

## Not yet a v1.0 claim

The benchmark is a planning-smoke suite over synthetic metadata. It does not prove implementation success, coding ability, or AGI. The security checklist still requires human review, dependency/build review, and recorded known risks before a v1.0 release.

## Release procedure

1. Run all CI checks on the exact commit.
2. Run `scripts/run_benchmark.py --no-timing --fail-on-failure` and archive the report.
3. Complete `SECURITY_REVIEW_CHECKLIST.md` with linked evidence.
4. Review `CHANGELOG.md`, migration notes, and rollback steps.
5. Obtain maintainer approval.
6. Tag and publish only after all gates pass.
