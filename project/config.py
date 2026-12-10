from dataclasses import dataclass, field
from pathlib import Path

import yaml

CONFIG_FILE = ".agent.yaml"


@dataclass
class PreviewConfig:
    """Visual check: serve the site, open it in a headless browser, take screenshots."""
    enabled: bool = False
    # Command that serves the built site. Empty = serve `static_dir` with a built-in
    # static file server. `{port}` is replaced with a free port.
    serve_cmd: str = ""
    static_dir: str = "."                    # used when serve_cmd is empty
    pages: list[str] = field(default_factory=lambda: ["/"])
    viewports: list[list[int]] = field(default_factory=lambda: [[1280, 800], [390, 844]])
    startup_timeout: int = 30                # seconds to wait for the server to accept connections
    fail_on_console_errors: bool = True      # JS errors / failed requests fail the verifier

    @classmethod
    def from_dict(cls, data: dict | None) -> "PreviewConfig":
        data = data or {}
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ProjectConfig:
    test_cmd: str = ""
    lint_cmd: str = ""
    # Run once in a fresh worktree before linting/testing, e.g. "npm ci".
    setup_cmd: str = ""
    conventions: str = ""
    protected_paths: list[str] = field(default_factory=lambda: [".git/", ".env"])
    # Programs the coder may run via its run_command tool (matched on the first word).
    # Empty = the tool is not offered.
    allowed_commands: list[str] = field(default_factory=list)
    base_branch: str = ""          # empty = current HEAD of the repo
    cmd_timeout: int = 600         # seconds per test/lint/coder command
    preview: PreviewConfig = field(default_factory=PreviewConfig)

    @classmethod
    def load(cls, repo: Path) -> "ProjectConfig":
        path = repo / CONFIG_FILE
        if not path.exists():
            return cls()
        data = yaml.safe_load(path.read_text()) or {}
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        known["preview"] = PreviewConfig.from_dict(known.get("preview"))
        cfg = cls(**known)
        # Always protect git internals and secrets, even if the yaml omits them.
        for p in (".git/", ".env"):
            if p not in cfg.protected_paths:
                cfg.protected_paths.append(p)
        return cfg

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["preview"] = dict(self.preview.__dict__)
        return d
