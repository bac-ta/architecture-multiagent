import operator
from typing import Annotated, Literal, Optional, TypedDict

Verdict = Literal["approved", "changes_requested"]


class AgentState(TypedDict, total=False):
    # Input
    task: str
    max_iterations: int

    # Workspace (set by main before the graph starts)
    repo_path: str        # the user's repo
    workdir: str          # isolated git worktree agents edit
    branch: str
    config: dict          # ProjectConfig.to_dict()
    artifacts_dir: str    # screenshots/logs; outside the worktree so they never enter the diff

    # Artifacts produced by workers
    plan: Optional[str]
    diff: Optional[str]           # git diff of the worktree after the coder ran
    coder_summary: Optional[str]  # coder's own description of what it changed
    test_passed: Optional[bool]
    test_output: Optional[str]
    preview_report: Optional[str]  # browser check summary (console errors, overflow, ...)
    screenshots: list[str]         # paths of the latest preview screenshots
    review: Optional[str]
    verdict: Optional[Verdict]

    # Orchestration bookkeeping
    iteration: int            # number of coder runs so far
    verified_iteration: int   # iteration the latest verifier run refers to
    reviewed_iteration: int   # iteration the latest review refers to
    history: Annotated[list[str], operator.add]  # append-only trace of steps
