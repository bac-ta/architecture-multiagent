"""LLM backend configuration, read from the environment (.env).

LLM_BACKEND picks the default backend for every agent; <ROLE>_BACKEND
(PLANNER_BACKEND, CODER_BACKEND, REVIEWER_BACKEND) overrides it per role:
  ollama      local models via langchain-ollama (see agents/llm.py)
  claude-cli  Claude Code headless (`claude -p`), billed to the logged-in
              Claude subscription (e.g. Pro), not to an API key

Model resolution per role (first set wins):
  <ROLE>_MODEL  ->  backend default (CLAUDE_MODEL / OLLAMA_MODEL)  ->  built-in default
"""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

BACKENDS = ("ollama", "claude-cli")

_BACKEND_MODEL_VAR = {"ollama": "OLLAMA_MODEL", "claude-cli": "CLAUDE_MODEL"}
_DEFAULT_MODEL = {"claude-cli": "sonnet"}  # ollama defaults per role live in agents/llm.py


@dataclass(frozen=True)
class LLMSettings:
    backend: str
    model: str | None      # None = let the backend pick its own default
    effort: str | None     # claude-cli: low | medium | high | ...
    timeout: int           # seconds per claude-cli call
    cli_bin: str
    permission_mode: str   # claude-cli permission mode for the coder


def backend(role: str) -> str:
    var = f"{role.upper()}_BACKEND"
    if not os.getenv(var):
        var = "LLM_BACKEND"
    name = os.getenv(var, "ollama").strip().lower()
    if name not in BACKENDS:
        raise ValueError(f"{var}={name!r} is not supported; use one of {', '.join(BACKENDS)}")
    return name


def use_claude_cli(role: str) -> bool:
    return backend(role) == "claude-cli"


def settings_for(role: str) -> LLMSettings:
    name = backend(role)
    model = (os.getenv(f"{role.upper()}_MODEL")
             or os.getenv(_BACKEND_MODEL_VAR[name])
             or _DEFAULT_MODEL.get(name))
    return LLMSettings(
        backend=name,
        model=model,
        effort=os.getenv("CLAUDE_EFFORT") or None,
        timeout=int(os.getenv("CLAUDE_TIMEOUT", "900")),
        cli_bin=os.getenv("CLAUDE_CLI_BIN", "claude"),
        permission_mode=os.getenv("CLAUDE_PERMISSION_MODE", "acceptEdits"),
    )
