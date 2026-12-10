import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class WorkspaceError(RuntimeError):
    pass


def git(cwd: Path, *args: str, check: bool = True) -> str:
    res = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and res.returncode != 0:
        raise WorkspaceError(f"git {' '.join(args)} failed:\n{res.stderr.strip()}")
    return res.stdout


@dataclass
class Workspace:
    repo: Path       # the user's repository (never modified directly)
    workdir: Path    # isolated git worktree the agents work in
    branch: str


def create_worktree(repo: Path, base_branch: str = "", task_id: str | None = None) -> Workspace:
    """Create an isolated worktree on a new branch `agent/<task_id>`.

    Lives next to the repo in `<repo>.worktrees/<task_id>` so the user's
    checkout is untouched. Remove with `git worktree remove <path>`.
    """
    repo = repo.resolve()
    if not git(repo, "rev-parse", "--is-inside-work-tree", check=False).strip() == "true":
        raise WorkspaceError(f"{repo} is not a git repository")
    if not git(repo, "rev-parse", "--verify", "HEAD", check=False).strip():
        raise WorkspaceError(f"{repo} has no commits yet; make an initial commit first")

    task_id = task_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    branch = f"agent/{task_id}"
    workdir = repo.parent / f"{repo.name}.worktrees" / task_id
    workdir.parent.mkdir(parents=True, exist_ok=True)

    git(repo, "worktree", "add", "-b", branch, str(workdir), base_branch or "HEAD")
    return Workspace(repo=repo, workdir=workdir, branch=branch)


def current_diff(workdir: Path) -> str:
    """Diff of everything changed in the worktree, including new files."""
    # Never stage dependency folders, even if the project forgot to .gitignore them.
    git(workdir, "add", "-A", "--", ".", ":(exclude,glob)**/node_modules/**")
    return git(workdir, "diff", "--cached", "--stat", "--patch")
