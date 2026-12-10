import argparse
import sys
from pathlib import Path

from graph.workflow import build_graph
from project.config import ProjectConfig
from project.workspace import WorkspaceError, create_worktree


def parse_args():
    p = argparse.ArgumentParser(description="Run the multi-agent orchestrator on a git repository.")
    p.add_argument("--repo", required=True, type=Path, help="Path to the target git repository")
    p.add_argument("--task", required=True, help="What to build or change")
    p.add_argument("--max-iterations", type=int, default=3)
    p.add_argument("--task-id", help="Name for the worktree/branch (default: timestamp)")
    return p.parse_args()


def main():
    args = parse_args()
    repo = args.repo.expanduser().resolve()
    cfg = ProjectConfig.load(repo)

    try:
        ws = create_worktree(repo, cfg.base_branch, args.task_id)
    except WorkspaceError as e:
        sys.exit(f"error: {e}")

    artifacts_dir = ws.workdir.with_name(ws.workdir.name + ".artifacts")
    print(f"Worktree: {ws.workdir}\nBranch:   {ws.branch}\n")

    app = build_graph()
    initial_state = {
        "task": args.task,
        "max_iterations": args.max_iterations,
        "repo_path": str(ws.repo),
        "workdir": str(ws.workdir),
        "branch": ws.branch,
        "config": cfg.to_dict(),
        "artifacts_dir": str(artifacts_dir),
    }

    final = {}
    for chunk in app.stream(initial_state, stream_mode="values", config={"recursion_limit": 100}):
        final = chunk
        if chunk.get("history"):
            print("•", chunk["history"][-1])

    print("\n=== RESULT ===")
    print(f"tests passed: {final.get('test_passed')}  |  review: {final.get('verdict')}  "
          f"|  iterations: {final.get('iteration')}")
    print("\n=== TEST OUTPUT ===\n" + (final.get("test_output") or ""))
    print("\n=== REVIEW ===\n" + (final.get("review") or ""))
    if final.get("screenshots"):
        print("\n=== SCREENSHOTS ===\n" + "\n".join(final["screenshots"]))
    print(f"\nChanges are staged (not committed) in {ws.workdir} on branch {ws.branch}.")
    print(f"Inspect:  git -C {ws.workdir} diff --cached")
    print(f"Discard:  git -C {ws.repo} worktree remove --force {ws.workdir} && "
          f"git -C {ws.repo} branch -D {ws.branch} && rm -rf {artifacts_dir}")


if __name__ == "__main__":
    main()
