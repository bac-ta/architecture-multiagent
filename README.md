# Architecture-multi-agents

A multi-agent system (LangGraph) that writes code in a git repository, mainly landing pages.
The agents work in a **separate git worktree**, so the original repository is never touched.

## How it works

```
                 ┌──────────────┐
      ┌─────────►│ orchestrator │◄─────────┐   every agent reports back to the
      │          └──────┬───────┘          │   orchestrator, which picks the next step
      │                 │                  │
  planner ──► coder ──► verifier ──► reviewer
  (plan)      (write    (lint/test/    (reads diff + screenshots,
              code)     screenshots)   APPROVED / CHANGES_REQUESTED)
                 ▲                          │
                 └──── fix (up to --max-iterations rounds)
```

| Agent | Uses an LLM? | Job |
|---|---|---|
| planner | yes | Reads the file tree and breaks the task into steps |
| coder | yes | Reads and edits files in the worktree |
| verifier | no | Runs `setup_cmd`, `lint_cmd`, `test_cmd`; opens the page in headless Chromium and takes desktop + mobile screenshots |
| reviewer | yes | Checks the diff, preview report and screenshots, then approves or requests changes |

## Setup (once)

Requirements: Python 3.10+, Git, Node.js (for `npx` to run the HTML linter), and
[Claude Code](https://claude.com/claude-code) logged in with a Claude account (Pro/Max).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium        # for preview screenshots
cp .env.example .env
claude auth status                 # should show "authMethod": "claude.ai"
```

If `claude` is not logged in: run `claude`, type `/login` and choose your Claude account.

## Usage

### 1. Prepare the target repository (once per project)

The target must be a git repository with at least one commit:

```bash
mkdir -p ~/Workspaces/my-landing && cd ~/Workspaces/my-landing
git init
cp ~/Workspaces/Python/Architecture-multi-agents/examples/agent.static.yaml .agent.yaml
git add . && git commit -m "init"
```

Pick the matching template from `examples/`:
- `agent.static.yaml`: plain HTML/CSS/JS, no build step.
- `agent.vite.yaml`: Vite project (vanilla/React/Vue), needs `npm`.

### 2. Run the agents

```bash
cd ~/Workspaces/Python/Architecture-multi-agents
source .venv/bin/activate
python main.py --repo ~/Workspaces/my-landing \
  --task "Build a landing page for a coffee shop: hero, menu, opening hours, contact form." \
  --max-iterations 2
```

| Argument | Required | Meaning |
|---|---|---|
| `--repo` | ✔ | Path to the target repository |
| `--task` | ✔ | What to build or change |
| `--max-iterations` | | Maximum number of fix rounds (default 3) |
| `--task-id` | | Name of the worktree/branch (default: timestamp) |

While running, the terminal prints each step (`• planner: plan created ...`) plus one token-usage line per Claude call:

```
[coder:sonnet] in=12 cache_write=3575 cache_read=18230 out=2400 turns=9 ~$0.0612
```
A larger `cache_read` means less of your usage limit is spent. `~$` is the API-equivalent price, for comparison only: a Pro subscription is not billed per token.

### 3. Check the result

The code lives in the worktree `<repo>.worktrees/<task_id>` on branch `agent/<task_id>`.
Changes are **staged, not committed**:

```bash
cd ~/Workspaces/my-landing.worktrees/<task_id>
git diff --cached                   # review the code
xdg-open index.html                 # open the page
git commit -m "Add landing page"    # if you're happy with it
```

Preview screenshots are in `<repo>.worktrees/<task_id>.artifacts/`.
To throw the result away, run the `Discard:` command printed at the end of the run.

## Configuration

### `.env`: model selection (in this directory)

| Variable | Default | Meaning |
|---|---|---|
| `LLM_BACKEND` | `ollama` | `claude-cli` (Claude Code, uses the logged-in account) or `ollama` (local models) |
| `PLANNER_BACKEND`, `CODER_BACKEND`, `REVIEWER_BACKEND` | `LLM_BACKEND` | Backend override per agent |
| `CLAUDE_MODEL` | `sonnet` | Default model: `haiku` / `sonnet` / `opus` |
| `PLANNER_MODEL`, `CODER_MODEL`, `REVIEWER_MODEL` | | Model per agent (must be a name that agent's backend knows) |
| `CLAUDE_EFFORT` | | `low` / `medium` / `high` / `xhigh` / `max` |
| `CLAUDE_TIMEOUT` | `900` | Seconds per `claude -p` call |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_NUM_CTX`, `CODER_NUM_CTX` | | Ollama settings |
| `REVIEWER_VISION` | | `1` = the Ollama reviewer may look at screenshots (needs a vision model) |

Recommended setup for a Pro subscription (already in `.env.example`):

```
LLM_BACKEND=claude-cli
CLAUDE_MODEL=sonnet
CLAUDE_EFFORT=medium
PLANNER_MODEL=haiku
```

> **Cost:** the `claude-cli` backend strips `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN`
> before each call, so it always uses the logged-in Claude subscription and never bills the API.
> Each call counts against the subscription's usage limits. Claude Code caches prompts
> automatically (1-hour TTL), so later rounds are cheaper than the first.

**Ollama (fallback when the usage limit is reached):** only worth it with an NVIDIA GPU with ≥ 12GB VRAM.
CPU-only inference is very slow (about 4 tokens/s for a 7b model on an i5-12400); one coder round can take 20–40 minutes.

```
CODER_BACKEND=ollama
CODER_MODEL=qwen2.5-coder:7b
CODER_NUM_CTX=16384
```

### `.agent.yaml`: rules for the target repository (at its root)

| Field | Used by | Meaning |
|---|---|---|
| `setup_cmd` | verifier | Runs before lint/test, e.g. `npm install` |
| `lint_cmd`, `test_cmd` | verifier | On failure the coder must fix the code |
| `conventions` | planner, coder, reviewer | Project rules inserted into the prompts (colors, fonts, language, required sections...) |
| `protected_paths` | coder | Paths the coder may not edit (`.git/` and `.env` are always protected) |
| `allowed_commands` | coder | Programs the coder may run |
| `preview` | verifier | Serves the site and takes screenshots at several viewport sizes |
| `base_branch` | main.py | Branch to create the worktree from (default: HEAD) |
| `cmd_timeout` | verifier, coder | Seconds per command |

See `examples/` for complete examples.

## Project layout

```
main.py              CLI: creates the worktree, runs the graph, prints the result
graph/               LangGraph state + workflow (hub-and-spoke orchestrator)
agents/              orchestrator, planner, coder, verifier, reviewer
  settings.py        reads .env: backend/model per agent
  claude_cli.py      runs `claude -p` + logs token/cache usage
  llm.py             Ollama client
project/             .agent.yaml, git worktree, preview (Playwright)
tools/               file and command tools for the Ollama coder
examples/            sample .agent.yaml files
```
