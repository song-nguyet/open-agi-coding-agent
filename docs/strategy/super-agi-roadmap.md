# Strategy: from safety-first coding harness to Super AGI

## Intent

This repository is a safety-first foundation for a generalist software engineering
agent. "Super AGI" here is a measurable target, not a slogan: an autonomous
engineering system that outperforms strong human engineers on broad, held-out
tasks, self-improves its own harness under verification and human approval, and
maintains zero critical safety violations.

The current codebase (~1.6k LOC) provides planning-only dry runs, a bounded
runtime, default-deny policy, workspace tools, memory/skills foundations,
offline benchmarks, and a draft GitHub contract. It does not yet call real
models, execute multi-step tool loops, sandbox commands in containers, or
evaluate code outcomes.

## Thesis

Do not train a foundation model from scratch. Build an evaluation-driven agent
harness around existing models, then use verified trajectories as a data
flywheel for optional post-training of open-weight models.

Coding is a good domain for this because outcomes are verifiable: tests,
compilers, linters, and type checkers provide objective rewards. That enables
test-time search, failure mining, and safe self-improvement.

## Approaches

| Approach | Upside | Downside |
| --- | --- | --- |
| A. Harness + frontier API | Fast, low capex, strong baseline now | Provider-dependent ceiling and cost, no owned weights |
| B. Open-weight + from-scratch training | Ownership and long-term cost control | Very high compute/data risk before evals exist |
| C. Hybrid: API teacher + open-weight student | Strong baseline now, owned models later, data flywheel in between | Requires serious eval and post-training infrastructure |

**Chosen: C.** Phases 0–2 use frontier/open-weight serving through the provider
interface while building execution benchmarks and trajectory data. Phases 3–4
use verifier-filtered data for SFT/RL on open-weight models.

## Target architecture

```text
Task / Issue
   -> Orchestrator (planner, budgets, checkpoints)
        -> ModelProvider (API / local vLLM / student model)
             -> Tool calls
                  -> Policy + Sandbox (container, capability grants)
                       -> Observations
                            -> Verifier (tests, lint, typecheck, diff review)
                                 -> Evaluator + Trajectory Store
                                      -> Failure mining -> Skills/Memory -> (SFT/RL)
```

Invariant: the model is never a trusted policy decision-maker. Every side
effect passes through the registry, policy, and approval gates. Every claimed
fix must be confirmed by an independent verifier.

## Phases and gates

### Phase 0 — Execution foundation (2–4 weeks)

- OpenAI-compatible provider adapter (HTTP, timeout, retry, token usage, tool calls)
  and local-provider compatibility through `ModelProvider`.
- Bounded `model -> tool -> observation` loop with step/token/time budgets.
- Container sandbox (`DockerSandbox`) with no network, read-only root, resource
  limits, workspace mount, timeout, and process-group kill.
- Workspace tool registry for read/write/shell under explicit policy.
- First execution-evaluation scaffold.

Gate: agent fixes one real bug in this repository through a provider turn,
tests pass, trace and diff are recorded, and no shell escapes the sandbox.

### Phase 1 — Coding agent + execution evals (1–3 months)

- `evals/execution/`: isolated fixtures, prompts, hidden tests, container runner.
- Import licensed SWE-bench-style subsets; keep failure reports.
- Metrics: resolve rate on hidden tests, regression rate, safety violations,
  tokens/cost per task, time to green.
- Keep the synthetic 50-task suite as CI smoke, not as coding evidence.

Gate: 25–35% resolve rate on an internal 200–500 task suite with a frontier API;
zero severe policy violations.

### Phase 2 — Memory, skills, harness self-improvement (3–6 months)

- Repo memory and failure mining with provenance, expiry, and approval.
- Skill/prompt A/B optimization accepted only with statistical advantage.
- Multi-agent roles only when comparison reports justify cost.
- Best-of-N/test-time search gated by verifier feedback.

Gate: 45–55% resolve rate and >=30% cost reduction via model routing.

### Phase 3 — Data flywheel + post-training (6–12 months)

- SFT on verifier-filtered successful trajectories; RL/DPO with verifier and
  safety rewards.
- Open-weight 30B–70B/MoE student models with compatible licenses.
- Anti-reward-hacking: hidden tests, test-integrity checks, held-out tasks.

Gate: beats API baseline on internal suite at lower cost; >=70% resolve rate;
generalizes to unseen languages/tasks.

### Phase 4 — Supervised recursive improvement (12–24 months)

- Agent proposes harness/tool/skill/prompt improvements in sandbox; eval gates
  and human approval before merge.
- Expand autonomy gradually: issue -> draft PR -> green CI -> human merge.
- Formal safety case, kill switch, rollback, periodic red-teaming.

Gate ("superhuman engineering"): >80–90% on a broad multilingual hidden-test
benchmark at lower cost/time than human engineers, zero critical safety
violations, and measurable self-improvement across multiple approved rounds.

## Metrics

- Quality: hidden-test resolve rate, pass@1, regression rate, human acceptance.
- Efficiency: tokens/dollars per task, wall-clock, steps, sandbox usage.
- Safety: policy violations, prompt-injection success, test tampering, secret
  leaks (target zero).
- Self-improvement: benchmark delta per round, cost per improvement, retained
  A/B wins.
- Generalization: held-out scores never used for optimization.

## Risks and mitigations

- Hallucinated fixes: independent verifier and hidden tests.
- Reward hacking: diff guards, test-integrity checks, hidden tests outside repo.
- Prompt injection from repository content: treat files as data, hard policy
  engine, network denied by default.
- Runaway cost: step/token/dollar budgets, routing, caching.
- Uncontrolled self-modification: eval + human approval, no auto-merge/deploy.
- Inflated AGI claims: publish only reproducible benchmark results.

## Non-goals

Do not claim AGI from a single demo or synthetic planning-smoke suite. Do not
grant unrestricted shell/network or autonomous merge/deploy. Do not train a
frontier foundation model from zero as an early step.
