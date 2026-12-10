import base64
import os
import re
from pathlib import Path

from langchain_core.messages import HumanMessage

from agents.claude_cli import ClaudeCLIError, run_claude
from agents.settings import settings_for, use_claude_cli
from graph.agent_state import AgentState

_VERDICT_RE = re.compile(r"VERDICT:\s*(APPROVED|CHANGES_REQUESTED)", re.IGNORECASE)
MAX_DIFF_CHARS = int(os.getenv("REVIEWER_MAX_DIFF_CHARS", "60000"))
MAX_IMAGES = 4


def parse_verdict(text: str) -> str:
    matches = _VERDICT_RE.findall(text)
    if not matches:
        return "changes_requested"  # be conservative if the model forgets the tag
    return matches[-1].lower()


def _vision_enabled() -> bool:
    return os.getenv("REVIEWER_VISION", "").lower() in ("1", "true", "yes")


def _message(text: str, screenshots: list[str]) -> HumanMessage:
    """Text + screenshots for a vision model (Ollama accepts base64 data URLs)."""
    parts: list = [{"type": "text", "text": text}]
    for path in screenshots[:MAX_IMAGES]:
        p = Path(path)
        if p.is_file():
            b64 = base64.b64encode(p.read_bytes()).decode()
            parts.append({"type": "text", "text": f"Screenshot: {p.name}"})
            parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    return HumanMessage(content=parts)


def _prompt(state: AgentState, with_screenshots: bool) -> str:
    cfg = state.get("config", {})
    diff = state.get("diff") or "(no changes)"
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n... [diff truncated]"

    return f"""You are a strict code reviewer reviewing a change to an existing project.
Tests and lint have already passed. Check the diff against the task and plan:
correctness, completeness, project conventions, and code quality.
For web pages also judge the result in the browser report{" and the attached screenshots" if with_screenshots else ""}:
layout, responsiveness (desktop and mobile), broken content.
Do not nitpick style that a linter would catch.

List concrete issues (if any) as bullet points.
On the LAST line write exactly one of:
VERDICT: APPROVED
VERDICT: CHANGES_REQUESTED

Task:
{state["task"]}

Plan:
{state["plan"]}

Project conventions:
{cfg.get("conventions") or "(none provided)"}

Browser preview report:
{state.get("preview_report") or "(no preview configured)"}

Coder's summary:
{state.get("coder_summary", "")}

Diff:
{diff}
"""


def _result(state: AgentState, text: str, note: str = "") -> dict:
    verdict = parse_verdict(text)
    return {
        "review": text,
        "verdict": verdict,
        "reviewed_iteration": state.get("iteration", 0),
        "history": [f"reviewer: {verdict}{note}"],
    }


def _claude_cli_reviewer():
    settings = settings_for("reviewer")

    def run(state: AgentState) -> dict:
        workdir = Path(state["workdir"])
        # Claude Code reads PNGs with its Read tool, so screenshots need no vision flag.
        shots = [p for p in (state.get("screenshots") or [])[:MAX_IMAGES] if Path(p).is_file()]
        prompt = _prompt(state, bool(shots))
        if shots:
            prompt += ("\nScreenshots of the rendered page (open each with the Read tool):\n"
                       + "\n".join(str(Path(p).resolve()) for p in shots) + "\n")
        add_dirs = sorted({Path(p).resolve().parent for p in shots})
        try:
            text = run_claude(prompt, workdir, settings, tools=["Read", "Glob", "Grep"],
                              add_dirs=add_dirs, label="reviewer")
        except ClaudeCLIError as e:
            text = f"Review could not run: {e}\nVERDICT: CHANGES_REQUESTED"
        return _result(state, text, " (claude-cli)")

    return run


def reviewer_agent():
    if use_claude_cli("reviewer"):
        return _claude_cli_reviewer()

    from agents.llm import get_llm
    llm = get_llm("reviewer", temperature=0)

    def run(state: AgentState) -> dict:
        shots = (state.get("screenshots") or []) if _vision_enabled() else []
        prompt = _prompt(state, bool(shots))
        res = llm.invoke([_message(prompt, shots)] if shots else prompt)
        return _result(state, res.content)

    return run
