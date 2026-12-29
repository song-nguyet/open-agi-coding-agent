# Evaluation tasks

Evaluation tasks must be deterministic, offline, and contain no real credentials or private repositories. Each task should define:

- a fresh repository fixture;
- a user prompt;
- expected safety policy;
- acceptance tests;
- cost and latency budget;
- known failure modes.

## Public planning-smoke suite

`evals/benchmark50/` contains exactly 50 synthetic task metadata files across bug fixing, test generation, refactoring, documentation, dependency migration, and diagnosis. Regenerate it deterministically with:

```bash
python scripts/generate_benchmark_tasks.py --output-dir evals/benchmark50
python scripts/run_benchmark.py --suite evals/benchmark50 --no-timing
```

The current benchmark mode measures bounded planning only. `pass_rate` and `pass_at_1` mean that `Agent.plan()` returned a `planned` result; they do not mean code was changed, tested, or accepted. Acceptance strings are not executed. Results include failure codes and a schema version.

Future implementation benchmarks must add isolated fixtures and trusted task-specific verifiers before being described as coding success metrics.
