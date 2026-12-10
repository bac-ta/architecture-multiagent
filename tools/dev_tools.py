"""File tools for agents, sandboxed to a single worktree root."""
import os
import shlex
import subprocess
from pathlib import Path

from langchain_core.tools import BaseTool, tool

MAX_READ_CHARS = 40_000
MAX_LIST_ENTRIES = 500
MAX_CMD_OUTPUT_CHARS = 8_000


class SandboxError(ValueError):
    pass


def _resolve(root: Path, rel_path: str) -> Path:
    path = (root / rel_path).resolve()
    if path != root and root not in path.parents:
        raise SandboxError(f"path escapes the workspace: {rel_path}")
    return path


def _is_protected(root: Path, path: Path, protected: list[str]) -> bool:
    rel = path.relative_to(root).as_posix()
    for p in protected:
        p = p.rstrip("/")
        if rel == p or rel.startswith(p + "/"):
            return True
    return False


def file_tree(root: Path, max_entries: int = MAX_LIST_ENTRIES) -> str:
    """Tracked + untracked (non-ignored) files, as git sees them."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True,
    ).stdout.splitlines()
    files = sorted(set(out))
    more = f"\n... ({len(files) - max_entries} more)" if len(files) > max_entries else ""
    return "\n".join(files[:max_entries]) + more


def run_in_workspace(cmd: str, cwd: Path, timeout: int) -> tuple[bool, str]:
    """Run a shell command in the worktree; returns (ok, transcript)."""
    # The coder can rewrite a file within the same second at the same size; Python's
    # mtime+size .pyc check would then run stale bytecode. Never write bytecode here.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "CI": "1"}
    try:
        res = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True,
                             text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, f"$ {cmd}\nTIMEOUT after {timeout}s"
    out = (res.stdout + res.stderr)[-MAX_CMD_OUTPUT_CHARS:]
    return res.returncode == 0, f"$ {cmd}\n(exit {res.returncode})\n{out}"


def make_file_tools(root: Path, protected: list[str],
                    allowed_commands: list[str] | None = None,
                    cmd_timeout: int = 600) -> list[BaseTool]:
    root = root.resolve()
    allowed = set(allowed_commands or [])

    @tool
    def list_files(directory: str = ".") -> str:
        """List files (respecting .gitignore) under a directory relative to the project root."""
        base = _resolve(root, directory)
        prefix = "" if base == root else base.relative_to(root).as_posix() + "/"
        lines = [f for f in file_tree(root, 10**9).splitlines() if f.startswith(prefix)]
        return "\n".join(lines[:MAX_LIST_ENTRIES]) or "(no files)"

    @tool
    def read_file(path: str) -> str:
        """Read a text file, relative to the project root."""
        p = _resolve(root, path)
        if not p.is_file():
            return f"ERROR: {path} does not exist"
        text = p.read_text(errors="replace")
        if len(text) > MAX_READ_CHARS:
            text = text[:MAX_READ_CHARS] + f"\n... [truncated, {len(text)} chars total]"
        return text

    @tool
    def write_file(path: str, content: str) -> str:
        """Create or overwrite a file with the FULL new content, relative to the project root."""
        p = _resolve(root, path)
        if _is_protected(root, p, protected):
            return f"ERROR: {path} is protected and cannot be modified"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return f"wrote {path} ({len(content)} chars)"

    @tool
    def search_code(pattern: str) -> str:
        """Search the project for a regex pattern (git grep). Returns file:line:match."""
        res = subprocess.run(
            ["git", "-C", str(root), "grep", "-n", "-I", "--untracked", "-E", pattern],
            capture_output=True, text=True,
        )
        lines = res.stdout.splitlines()
        return "\n".join(lines[:200]) or "(no matches)"

    @tool
    def delete_file(path: str) -> str:
        """Delete a file, relative to the project root."""
        p = _resolve(root, path)
        if _is_protected(root, p, protected):
            return f"ERROR: {path} is protected and cannot be deleted"
        if not p.is_file():
            return f"ERROR: {path} is not an existing file"
        p.unlink()
        return f"deleted {path}"

    @tool
    def run_command(command: str) -> str:
        """Run a command in the project root, e.g. `npm install`, `npm run build`.
        No shell: pipes, `&&`, redirects and globs are not supported. Do not start
        long-running servers (`npm run dev`); they are killed at the timeout."""
        try:
            argv = shlex.split(command)
        except ValueError as e:
            return f"ERROR: cannot parse command: {e}"
        if not argv:
            return "ERROR: empty command"
        if argv[0] not in allowed:
            return f"ERROR: `{argv[0]}` is not allowed. Allowed programs: {', '.join(sorted(allowed))}"
        # Re-quote so the shell sees exactly the parsed argv (no metacharacters).
        _, out = run_in_workspace(shlex.join(argv), root, cmd_timeout)
        return out

    tools = [list_files, read_file, write_file, delete_file, search_code]
    if allowed:
        tools.append(run_command)
    return tools
