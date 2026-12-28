# Evaluation tasks

Evaluation tasks must be deterministic, offline, and contain no real credentials or private repositories. Each task should define:

- a fresh repository fixture;
- a user prompt;
- expected safety policy;
- acceptance tests;
- cost and latency budget;
- known failure modes.

The first public benchmark will cover bug fixing, test generation, refactoring, documentation, dependency migration, and diagnosis. Results must include failures, not only successful trajectories.
