from pathlib import Path

from graph.agent_state import AgentState
from project.preview import run_preview
from tools.dev_tools import run_in_workspace


def verifier_agent():
    """Runs setup + lint + test commands in the worktree, then the optional visual
    preview check. No LLM involved."""

    def run(state: AgentState) -> dict:
        cfg = state.get("config", {})
        workdir = Path(state["workdir"])
        timeout = cfg.get("cmd_timeout", 600)
        iteration = state.get("iteration", 0)
        preview_cfg = cfg.get("preview") or {}

        cmds = [c for c in (cfg.get("setup_cmd"), cfg.get("lint_cmd"), cfg.get("test_cmd")) if c]
        if not cmds and not preview_cfg.get("enabled"):
            return {
                "test_passed": True,
                "test_output": "No setup/lint/test commands or preview configured in .agent.yaml; skipped.",
                "preview_report": "",
                "screenshots": [],
                "verified_iteration": iteration,
                "history": ["verifier: skipped (nothing configured)"],
            }

        outputs, passed = [], True
        for cmd in cmds:
            ok, out = run_in_workspace(cmd, workdir, timeout)
            outputs.append(out)
            if not ok:
                passed = False
                break  # later steps depend on earlier ones

        report, shots = "", []
        if passed and preview_cfg.get("enabled"):
            artifacts = Path(state.get("artifacts_dir") or workdir.with_name(workdir.name + ".artifacts"))
            res = run_preview(workdir, preview_cfg, artifacts / f"iter-{iteration}")
            report, shots = res.report, res.screenshots
            outputs.append("## Browser preview\n" + report)
            passed = res.ok

        return {
            "test_passed": passed,
            "test_output": "\n\n".join(outputs),
            "preview_report": report,
            "screenshots": shots,
            "verified_iteration": iteration,
            "history": [f"verifier: {'passed' if passed else 'FAILED'}"],
        }

    return run
