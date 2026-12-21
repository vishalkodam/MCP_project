# MCP Chat

A command-line chat app where **Claude** answers your questions with help from
your own documents — wired up through the **[Model Context Protocol (MCP)](https://modelcontextprotocol.io)**.

Type normally to chat. Mention a document with `@` to pull it into context, or
run a server-side prompt with `/`. Everything the model can do with your files
lives in a real MCP server, so the same tools also work from Claude Desktop,
Claude Code, or any other MCP client.

## Features

- 💬 Chat with Claude (Anthropic Messages API) from your terminal
- ⚡ Replies stream token-by-token as the model generates them
- 📊 Token usage and estimated cost printed after every turn (with session total)
- 💾 Conversation history persists to disk between sessions — `/history` browses it
- 📄 `@doc.md` mentions — inline any document into your question (with Tab completion)
- ⌨️ `/summarize`, `/format` prompt commands, also Tab-completed
- 🛠️ MCP tools the model calls on its own: read, edit, append, create (with a mid-call confirmation prompt), search (plain text or regex), and inspect (word count / size / type) documents
- 👀 `refresh_docs` reports what changed in `docs/` (added / modified / removed) since the last check — the `docs://documents` resource itself is already read live from disk on every call
- 📦 Real document parsing: Markdown, text, **PDF**, and **Word** files
- 🌐 Server runs over **stdio** locally or **Streamable HTTP** for remote clients
- 🐳 `Dockerfile` runs the document server standalone over HTTP — no API key needed
- 🔁 Server connection retries with exponential backoff when the subprocess fails to spawn (3 retries, starting at 0.5 s)
- 🗂️ Tool schemas are cached per session — the server is only asked once per connection, not on every turn (`refresh_tools()` re-lists when tools change)
- 🧩 Extra MCP servers load from `mcp.json` — stdio (`command`/`args`) and Streamable HTTP (`url`) entries connect automatically alongside the document server
- 🏷️ Tools with the same name on different servers are namespaced as `<server>__<tool>` instead of first-wins, so both stay callable
- ✅ Test suite, linting, and CI included

## Tech stack

| Layer   | Technology | Version |
|---------|------------|---------|
| MCP server & client | [FastMCP](https://gofastmcp.com) | 4.x (spec `2026-07-28`) |
| Model API | [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python) | 1.x |
| CLI | prompt-toolkit | 3.x |
| Doc parsing | pypdf, python-docx | latest |
| Env / packaging | python-dotenv, uv or pip | — |
| Dev | pytest, pytest-asyncio, ruff | — |

Requires **Python 3.10+** and an Anthropic API key.

## Quickstart

### 1. Configure

```bash
cd cli_project
cp .env.example .env
# edit .env: set ANTHROPIC_API_KEY and CLAUDE_MODEL (e.g. claude-sonnet-5)
```

### 2. Install

With uv (recommended):

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
```

Or plain pip:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

### 3. Add documents

Drop `.md`, `.txt`, `.pdf`, or `.docx` files into `cli_project/docs/`.
Two samples are included so it works out of the box.

### 4. Chat

```bash
python main.py
```

```
> Tell me about @welcome.md
> /summarize notes.md
```

Extra MCP server scripts can be passed as arguments and their tools become
available to the model too:

```bash
python main.py /path/to/other_server.py
```

### Multiple servers (`mcp.json`)

For a standing set of extra servers, list them in `mcp.json` (same shape as
Claude Desktop's `mcpServers` map) — it is picked up automatically, or pass
`--config` to point at another file:

```bash
cp mcp.json.example mcp.json
# edit mcp.json, then just run:
python main.py
```

```json
{
  "mcpServers": {
    "other-server": {
      "command": "python",
      "args": ["path/to/other_server.py"]
    },
    "remote-docs": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

A stdio entry needs `command` (plus optional `args`, `env`, `cwd`); an HTTP
entry needs `url`. Each server is keyed by its name (shown by `/tools`).
A missing `mcp.json` simply means no extra servers; a malformed one fails
loudly at startup with a message naming the problem.

`env` sets per-server environment variables for the spawned subprocess
(on top of the small safe set the MCP SDK inherits, like `PATH` and
`HOME`). Values may reference the chat process's own environment as
`${VAR}` or `$VAR` — so a secret can live in `.env` instead of `mcp.json`;
`$$` writes a literal `$`. A reference to a variable that isn't set fails
loudly at startup.

## Usage

### `@` mentions

Type `@` and start typing a file name — Tab completes it. The document's full
text is attached to your question as context.

### `/` commands

Commands are prompts defined by the MCP server. They Tab-complete, including
their document argument:

- `/summarize <doc>` — bullet-point summary of a document
- `/format <doc>` — ask the model to rewrite a document in clean Markdown
  (it uses the `edit_document` tool to apply changes)

Built-in commands handled by the CLI itself:

- `/clear` — reset the conversation history (no arguments needed)
- `/tools` — list every available MCP tool with its description, grouped by
  server (no arguments needed)
- `/history` — list every turn of the saved conversation (persisted to disk
  between sessions); `/history N` prints the full text of turn N

### Elicitation: confirming before creating

`create_doc` is an elicitation example: before writing anything, the server
asks the client mid-call to confirm the file name. The name is validated
first (invalid names and existing files fail without prompting), and a
declined, cancelled, or "no" answer creates nothing — the tool just reports
`created: false`. Clients that don't support elicitation get a tool error.

One protocol wrinkle: the `2026-07-28` era removed the server-initiated
back-channel, so elicitation only works over a legacy-era connection. An
in-process FastMCP client opts into that with `Client(mcp, mode="legacy",
elicitation_handler=...)`, where the handler answers the confirmation
(a plain `True`/`False`, or an `ElicitResult` for decline/cancel).

### Remote server mode

Serve the document tools over Streamable HTTP for other MCP clients:

```bash
python mcp_server.py --transport http --port 8000
```

Then point the chat at it:

```bash
MCP_TRANSPORT=http MCP_SERVER_URL=http://localhost:8000/mcp python main.py
```

Or register it in Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "documents": {
      "url": "http://localhost:8000/mcp",
      "transport": "http"
    }
  }
}
```

### Docker (standalone server)

Run just the document server in a container — no Anthropic API key needed,
since the chat CLI is not part of the image:

```bash
docker build -t mcp-docs cli_project
docker run --rm -p 8000:8000 mcp-docs
```

The server then speaks Streamable HTTP at `http://localhost:8000/mcp`
(point the chat or Claude Desktop at it as above). The image binds
`0.0.0.0:8000` (`MCP_HOST` / `MCP_PORT` override it) and serves the sample
documents baked into `/app/docs`. To serve your own documents instead,
mount them over that directory:

```bash
docker run --rm -p 8000:8000 -v "$PWD/my-docs:/app/docs" mcp-docs
```

## Project structure

```
cli_project/
├── main.py            # CLI entrypoint: config, server startup, chat loop
├── mcp_server.py      # FastMCP server: tools, resources, prompts, doc store
├── mcp_client.py      # Async client wrapper (stdio + Streamable HTTP)
├── Dockerfile         # Standalone document server image (HTTP on :8000)
├── core/
│   ├── chat.py        # Tool-use conversation loop
│   ├── cli_chat.py    # @ mentions and / command handling
│   ├── cli.py         # prompt-toolkit UI: completion, history, keybindings
│   ├── claude.py      # Anthropic API wrapper
│   ├── history.py     # conversation history persistence (JSON on disk)
│   ├── usage.py       # token usage + estimated cost reporting
│   └── tools.py       # MCP tools <-> Anthropic tool definitions bridge
├── docs/              # Your documents live here
└── tests/             # pytest suite (server, tools, document store)
```

## How it fits together

```mermaid
flowchart LR
    user([You]) --> cli["main.py<br/>prompt-toolkit CLI"]
    cli --> chat["core/chat.py<br/>tool-use loop"]
    chat <--> claude["Claude<br/>Anthropic Messages API"]
    chat --> tools["core/tools.py<br/>ToolManager"]
    tools --> client["mcp_client.py<br/>MCPClient"]
    client -->|"stdio or Streamable HTTP"| server["mcp_server.py<br/>FastMCP: tools, resources, prompts"]
    server <--> docs[("docs/<br/>.md · .txt · .pdf · .docx")]
    config["mcp.json<br/>extra servers"] -.-> client
    chat <--> history[("~/.mcp_chat/history.json")]
```

`core/tools.py` converts each MCP tool schema into an Anthropic `input_schema`
and routes the model's `tool_use` blocks back to the server that owns them.
Tools offered by more than one server are namespaced as `<server>__<tool>` so
every server's tools stay callable.

## Development

```bash
cd cli_project
python -m pytest -q          # run tests
ruff check .                 # lint
ruff format .                # format
```

CI (`.github/workflows/ci.yml`) runs lint + tests on Python 3.10–3.13 for every
push and pull request.

## Configuration reference

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Anthropic API key (required) | — |
| `CLAUDE_MODEL` | Model ID, e.g. `claude-sonnet-5` (required) | — |
| `DOCS_DIR` | Where the server looks for documents | `cli_project/docs` |
| `MCP_TRANSPORT` | `stdio` or `http` | `stdio` |
| `MCP_HOST` | Host the server binds in `http` mode | `127.0.0.1` (`0.0.0.0` in Docker) |
| `MCP_PORT` | Port the server binds in `http` mode | `8000` |
| `MCP_SERVER_URL` | Server URL for `http` transport | `http://localhost:8000/mcp` |

## Roadmap

See [ROADMAP.md](../ROADMAP.md) — it's also the backlog for the daily
improvement commits landing on this repo.

