from pathlib import Path

from agents.claude_cli import READ_ONLY_TOOLS, run_claude
from agents.settings import settings_for, use_claude_cli
from graph.agent_state import AgentState
from tools.dev_tools import file_tree


def _prompt(state: AgentState, tree: str) -> str:
    cfg = state.get("config", {})
    return f"""You are a senior software engineer planning a change to an EXISTING project.
Break the task into clear, numbered implementation steps.
Name the files you expect to create or modify. Keep it concise; do not write code.

Task:
{state["task"]}

Project conventions:
{cfg.get("conventions") or "(none provided)"}

Project files:
{tree or "(empty repository)"}
"""


def planner_agent():
    if use_claude_cli("planner"):
        settings = settings_for("planner")

        def run(state: AgentState) -> dict:
            workdir = Path(state["workdir"])
            prompt = _prompt(state, file_tree(workdir, max_entries=300))
            prompt += "\nYou may read files to understand the project. Reply with the plan only."
            plan = run_claude(prompt, workdir, settings, tools=READ_ONLY_TOOLS, label="planner")
            return {"plan": plan, "history": ["planner: plan created (claude-cli)"]}

        return run

    from agents.llm import get_llm
    llm = get_llm("planner")

    def run(state: AgentState) -> dict:
        tree = file_tree(Path(state["workdir"]), max_entries=300)
        res = llm.invoke(_prompt(state, tree))
        return {"plan": res.content, "history": ["planner: plan created"]}

    return run
