"""Visual check: serve the site, load each page in headless Chromium, take screenshots.

Collects JS console errors, uncaught exceptions, failed / 4xx-5xx requests and
horizontal overflow, so the coder and reviewer get feedback a diff can't show.
"""
import os
import re
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

MAX_ISSUES_PER_PAGE = 20


@dataclass
class PreviewResult:
    ok: bool
    report: str
    screenshots: list[str] = field(default_factory=list)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(port: int, proc: subprocess.Popen, log: Path, timeout: int) -> str | None:
    """None when the server accepts connections, otherwise an error message."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = log.read_text(errors="replace") if log.exists() else ""
            return f"server exited with code {proc.returncode} before accepting connections\n{out[-3000:]}"
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return None
        except OSError:
            time.sleep(0.3)
    return f"server did not accept connections on port {port} within {timeout}s"


def _start_server(workdir: Path, cfg: dict, port: int, log) -> subprocess.Popen:
    # Log to a file, not a pipe: a chatty server would block once the pipe buffer fills.
    if cfg.get("serve_cmd"):
        cmd = cfg["serve_cmd"].replace("{port}", str(port))
        return subprocess.Popen(cmd, shell=True, cwd=workdir, stdout=log,
                                stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                env={**os.environ, "PORT": str(port), "CI": "1"})
    static_dir = (workdir / cfg.get("static_dir", ".")).resolve()
    if workdir.resolve() not in (static_dir, *static_dir.parents):
        raise ValueError(f"static_dir escapes the workspace: {cfg.get('static_dir')}")
    return subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
         "--directory", str(static_dir)],
        stdout=log, stderr=subprocess.STDOUT, text=True, start_new_session=True,
    )


def _stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)  # kill the whole group (npm -> node -> ...)
        proc.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _slug(page: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", page).strip("_") or "index"


def run_preview(workdir: Path, cfg: dict, out_dir: Path) -> PreviewResult:
    try:
        from playwright.sync_api import Error as PWError, sync_playwright
    except ImportError:
        return PreviewResult(True, "Preview skipped: playwright is not installed "
                                   "(pip install playwright && playwright install chromium).")

    out_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    log_path = out_dir / "server.log"
    with open(log_path, "w") as log:
        try:
            server = _start_server(workdir, cfg, port, log)
        except ValueError as e:
            return PreviewResult(False, f"Preview FAILED: {e}")

    lines, shots, errors_found = [], [], False
    try:
        if err := _wait_for_port(port, server, log_path, cfg.get("startup_timeout", 30)):
            return PreviewResult(False, f"Preview FAILED: {err}")

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                for w, h in cfg.get("viewports") or [[1280, 800]]:
                    ctx = browser.new_context(viewport={"width": w, "height": h})
                    for page_path in cfg.get("pages") or ["/"]:
                        url = f"http://127.0.0.1:{port}/{page_path.lstrip('/')}"
                        issues: list[str] = []
                        page = ctx.new_page()
                        page.on("console", lambda m, i=issues: m.type == "error"
                                and i.append(f"console error: {m.text}"))
                        page.on("pageerror", lambda e, i=issues: i.append(f"uncaught exception: {e}"))
                        page.on("requestfailed", lambda r, i=issues: i.append(
                            f"request failed: {r.url} ({r.failure})"))
                        page.on("response", lambda r, i=issues: r.status >= 400
                                and i.append(f"HTTP {r.status}: {r.url}"))
                        try:
                            page.goto(url, wait_until="networkidle", timeout=30_000)
                        except PWError as e:
                            issues.append(f"navigation failed: {str(e).splitlines()[0]}")

                        warnings = []
                        try:
                            overflow = page.evaluate(
                                "document.documentElement.scrollWidth - window.innerWidth")
                            if overflow > 1:
                                warnings.append(f"horizontal overflow: page is {overflow}px wider "
                                                f"than the viewport")
                            if not page.title().strip():
                                warnings.append("page has no <title>")
                            shot = out_dir / f"{_slug(page_path)}-{w}x{h}.png"
                            page.screenshot(path=str(shot), full_page=True)
                            shots.append(str(shot))
                        except PWError as e:
                            issues.append(f"could not inspect page: {str(e).splitlines()[0]}")
                        page.close()

                        errors_found |= bool(issues)
                        status = "errors" if issues else ("warnings" if warnings else "ok")
                        lines.append(f"- {page_path} @ {w}x{h}: {status}")
                        lines += [f"    ERROR {x}" for x in issues[:MAX_ISSUES_PER_PAGE]]
                        lines += [f"    WARN  {x}" for x in warnings]
                    ctx.close()
            finally:
                browser.close()
    except PWError as e:
        return PreviewResult(False, f"Preview FAILED: browser error: {e}\n"
                                    f"(did you run `playwright install chromium`?)")
    finally:
        _stop_server(server)

    ok = not (errors_found and cfg.get("fail_on_console_errors", True))
    header = "Preview passed." if ok else "Preview FAILED (browser errors on the page)."
    return PreviewResult(ok, header + "\n" + "\n".join(lines) + f"\nScreenshots: {out_dir}", shots)
