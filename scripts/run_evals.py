"""Run the deterministic planning benchmark without network access."""

from pathlib import Path

from agi_coding_agent.evaluation import load_tasks, replay_plans


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    tasks = load_tasks(root / "evals" / "tasks")
    results = replay_plans(tasks, root)
    print(f"replayed {len(results)} tasks")
    for task_id, status in results.items():
        print(f"{task_id}: {status}")
