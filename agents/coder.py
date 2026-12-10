from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from agents.claude_cli import EDIT_TOOLS, ClaudeCLIError, run_claude
from agents.settings import settings_for, use_claude_cli
from graph.agent_state import AgentState
from project.workspace import current_diff, git
from tools.dev_tools import make_file_tools

MAX_TOOL_STEPS = 25

SYSTEM = """You are a senior software engineer working inside an existing repository.
Use the tools to inspect files before changing them. Follow the project's conventions.
To change a file, call write_file with the COMPLETE new file content; use delete_file
to remove one. Keep files reasonably small: split large CSS/JS/HTML into several files.
Only touch files needed for the task. When you are done, reply with a short
summary of what you changed (no tool call)."""

RUN_HINT = """
You can run commands with run_command (allowed programs: {allowed}). Use it to install
dependencies and check that the project builds. Make sure build output and
dependency folders (e.g. node_modules/, dist/) are listed in .gitignore."""


def _feedback(state: AgentState) -> str:
    """What the coder must fix this round: failing tests take priority over review."""
    if state.get("iteration", 0) == 0:
        return ""
    if not state.get("test_passed"):
        return f"The tests/lint FAILED on your previous change. Fix them.\n\n{state.get('test_output', '')}"
    if state.get("verdict") == "changes_requested":
        return f"The reviewer requested changes. Address every point.\n\n{state.get('review', '')}"
    return ""


CLI_SYSTEM = """You are a senior software engineer working inside an existing repository
(an isolated git worktree). Inspect files before changing them and follow the project's
conventions. Only touch files needed for the task; keep files reasonably small.
Do not commit, do not create branches, and do not start long-running servers.
When you are done, reply with a short summary of what you changed."""


def _task_message(state: AgentState) -> str:
    cfg = state.get("config", {})
    msg = f"""Task:
{state["task"]}

Plan:
{state["plan"]}

Project conventions:
{cfg.get("conventions") or "(none provided)"}
"""
    if fb := _feedback(state):
        msg += f"\n---\n{fb}\n\nCurrent diff vs. base branch:\n{state.get('diff', '')}"
    return msg


def _restore_protected(workdir: Path, protected: list[str]) -> list[str]:
    """Undo any change the session made to protected paths (defence in depth)."""
    touched = []
    for p in protected:
        p = p.rstrip("/")
        if p == ".git":
            continue  # Claude Code never edits .git; git commands on it make no sense
        if git(workdir, "status", "--porcelain", "--", p, check=False).strip():
            git(workdir, "restore", "--source=HEAD", "--staged", "--worktree", "--", p, check=False)
            git(workdir, "clean", "-fdq", "--", p, check=False)
            touched.append(p)
    return touched


def _claude_cli_coder():
    settings = settings_for("coder")

    def run(state: AgentState) -> dict:
        iteration = state.get("iteration", 0) + 1
        workdir = Path(state["workdir"]).resolve()
        cfg = state.get("config", {})
        protected = cfg.get("protected_paths", [])
        allowed = cfg.get("allowed_commands", [])

        tools = EDIT_TOOLS + (["Bash"] if allowed else [])
        allowed_rules = [f"Bash({c}:*)" for c in allowed]
        # `//` = absolute path in Claude Code permission rules.
        disallowed_rules = []
        for p in protected:
            pattern = f"//{workdir.as_posix().lstrip('/')}/{p.rstrip('/')}"
            for t in ("Edit", "Write"):
                disallowed_rules += [f"{t}({pattern})", f"{t}({pattern}/**)"]

        system = CLI_SYSTEM
        if allowed:
            system += (f"\nYou may run these programs with Bash: {', '.join(allowed)}. "
                       "Make sure build output and dependency folders are in .gitignore.")

        try:
            summary = run_claude(
                _task_message(state), workdir, settings,
                tools=tools, permission_mode=settings.permission_mode, system=system,
                allowed_rules=allowed_rules, disallowed_rules=disallowed_rules, label="coder",
            )
        except ClaudeCLIError as e:
            summary = f"(coder failed: {e})"

        history = [f"coder: iteration {iteration} done (claude-cli)"]
        if touched := _restore_protected(workdir, protected):
            history.append(f"coder: reverted changes to protected paths: {', '.join(touched)}")

        return {
            "diff": current_diff(workdir),
            "coder_summary": summary,
            "iteration": iteration,
            "history": history,
        }

    return run


def coder_agent():
    if use_claude_cli("coder"):
        return _claude_cli_coder()

    from agents.llm import get_llm

    def run(state: AgentState) -> dict:
        iteration = state.get("iteration", 0) + 1
        workdir = Path(state["workdir"])
        cfg = state.get("config", {})

        allowed = cfg.get("allowed_commands", [])
        tools = make_file_tools(workdir, cfg.get("protected_paths", []),
                                allowed, cfg.get("cmd_timeout", 600))
        by_name = {t.name: t for t in tools}
        llm = get_llm("coder").bind_tools(tools)
        system = SYSTEM + (RUN_HINT.format(allowed=", ".join(allowed)) if allowed else "")

        messages = [SystemMessage(system), HumanMessage(_task_message(state))]
        summary = "(coder hit the tool-step limit)"

        for _ in range(MAX_TOOL_STEPS):
            ai = llm.invoke(messages)
            messages.append(ai)
            if not ai.tool_calls:
                summary = ai.content
                break
            for call in ai.tool_calls:
                t = by_name.get(call["name"])
                try:
                    result = t.invoke(call["args"]) if t else f"ERROR: unknown tool {call['name']}"
                except Exception as e:  # surface tool errors to the model instead of crashing
                    result = f"ERROR: {e}"
                messages.append(ToolMessage(str(result), tool_call_id=call["id"]))

        return {
            "diff": current_diff(workdir),
            "coder_summary": summary,
            "iteration": iteration,
            "history": [f"coder: iteration {iteration} done"],
        }

    return run
