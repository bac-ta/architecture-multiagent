"""Run Claude Code headless (`claude -p`) as an agent backend.

Uses whatever account the `claude` CLI is logged in with (e.g. a Claude Pro
subscription). API-key variables are removed from the child environment so a
key in .env or the shell can never silently switch billing to the API.
"""
import json
import os
import subprocess
from pathlib import Path

from agents.settings import LLMSettings

# Never let the CLI pick up API credentials: we want subscription (OAuth) auth.
_STRIP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

READ_ONLY_TOOLS = ["Read", "Glob", "Grep"]
EDIT_TOOLS = ["Read", "Glob", "Grep", "Edit", "Write"]


class ClaudeCLIError(RuntimeError):
    pass


def run_claude(
    prompt: str,
    cwd: Path,
    settings: LLMSettings,
    *,
    tools: list[str],
    permission_mode: str = "dontAsk",
    system: str | None = None,
    allowed_rules: list[str] | None = None,
    disallowed_rules: list[str] | None = None,
    add_dirs: list[Path] | None = None,
    label: str = "claude",
) -> str:
    """Run one headless Claude Code session in `cwd` and return its final text.

    tools             built-in tools the session may use at all (e.g. ["Read", "Edit"])
    permission_mode   "dontAsk" denies anything not pre-approved; "acceptEdits"
                      auto-approves file edits inside the working directories
    allowed_rules     extra permission rules to auto-approve, e.g. "Bash(ls:*)"
    disallowed_rules  permission rules to deny, e.g. "Edit(//abs/path/.github/**)"
    """
    cmd = [
        settings.cli_bin, "-p",
        "--output-format", "json",
        "--no-session-persistence",
        "--permission-mode", permission_mode,
        "--tools", ",".join(tools),
        "--allowedTools", *(tools + (allowed_rules or [])),
    ]
    if disallowed_rules:
        cmd += ["--disallowedTools", *disallowed_rules]
    if settings.model:
        cmd += ["--model", settings.model]
    if settings.effort:
        cmd += ["--effort", settings.effort]
    if system:
        cmd += ["--append-system-prompt", system]
    for d in add_dirs or []:
        cmd += ["--add-dir", str(d)]

    env = {k: v for k, v in os.environ.items() if k not in _STRIP_ENV}
    try:
        # The prompt goes over stdin: diffs can be too long for a command-line argument.
        res = subprocess.run(cmd, input=prompt, cwd=cwd, env=env, capture_output=True,
                             text=True, timeout=settings.timeout)
    except FileNotFoundError:
        raise ClaudeCLIError(f"`{settings.cli_bin}` not found; install Claude Code or set CLAUDE_CLI_BIN")
    except subprocess.TimeoutExpired:
        raise ClaudeCLIError(f"claude -p timed out after {settings.timeout}s (CLAUDE_TIMEOUT)")

    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        detail = (res.stderr or res.stdout).strip()[-2000:]
        raise ClaudeCLIError(f"claude -p failed (exit {res.returncode}):\n{detail}")

    if data.get("is_error") or res.returncode != 0:
        detail = data.get("result") or data.get("subtype") or res.stderr.strip()
        raise ClaudeCLIError(f"claude -p returned an error: {detail}")
    _log_usage(label, settings.model, data)
    return data.get("result") or ""


def _log_usage(label: str, model: str | None, data: dict) -> None:
    """Print token usage of one call, so cache hits and per-role cost are visible.

    total_cost_usd is the API-equivalent price; on a subscription (Pro) nothing is
    billed per token, but it shows the relative weight of each call.
    """
    u = data.get("usage") or {}
    print(f"  [{label}:{model or 'default'}] in={u.get('input_tokens', 0)} "
          f"cache_write={u.get('cache_creation_input_tokens', 0)} "
          f"cache_read={u.get('cache_read_input_tokens', 0)} "
          f"out={u.get('output_tokens', 0)} turns={data.get('num_turns', '?')} "
          f"~${data.get('total_cost_usd') or 0:.4f}", flush=True)
