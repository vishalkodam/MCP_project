# Contributing

Thanks for helping improve MCP Chat. This guide covers local setup, running
the checks, and the commit style used in this repo.

## Setup

Requires **Python 3.10+**.

```bash
git clone https://github.com/vishalkodam/MCP_project.git
cd MCP_project/cli_project
python -m venv .venv
source .venv/bin/activate
pip install fastmcp anthropic prompt-toolkit python-dotenv pypdf python-docx \
    pytest pytest-asyncio ruff
cp .env.example .env   # set ANTHROPIC_API_KEY and CLAUDE_MODEL
```

> Note: `pip install -e ".[dev]"` currently fails because hatchling can't
> determine which files to ship, so install the dependency set directly as
> shown above until the packaging config is fixed.

Run the app with `python main.py`, or the standalone document server with
`python mcp_server.py --transport http --port 8000` (also available via the
`Dockerfile` in `cli_project/`).

## Tests and lint

Run all three before pushing — CI runs the same checks:

```bash
cd cli_project
ruff check .
ruff format --check .
python -m pytest -q
```

New behavior needs a test. Tests live in `cli_project/tests/` and use
`pytest-asyncio` in auto mode, so `async def test_...` functions work
without extra markers. Keep tests hermetic: fake the Anthropic client and
MCP servers rather than calling real APIs.

## Commit style

- One focused change per commit.
- Subject line: short imperative summary, e.g. `Add /tools chat command`.
  Roadmap work is prefixed with its day: `Day 17: Add CONTRIBUTING.md`.
- Body (when needed): bullet points explaining what changed and why, plus
  the test count if it changed.
- If your change completes a `ROADMAP.md` item, check it off in the same
  commit.

## Pull requests

Keep PRs small and scoped to one change. Describe what changed, how you
tested it, and link any related roadmap item. Make sure `ruff` and the full
test suite pass locally before requesting review.
