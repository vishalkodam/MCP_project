# MCP Chat

A command-line chat app where **Claude** answers questions with help from your
own documents — wired up through the **[Model Context Protocol (MCP)](https://modelcontextprotocol.io)**.

Type normally to chat. Mention a document with `@` to pull it into context, or
run a server-side prompt with `/`. Everything the model can do with your files
lives in a real MCP server, so the same tools also work from Claude Desktop,
Claude Code, or any other MCP client.

The app lives in [`cli_project/`](cli_project/) — see
[`cli_project/README.md`](cli_project/README.md) for full setup, usage, and
configuration. This page covers the project architecture.

## Architecture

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

### Components

| Piece | Role |
|---|---|
| `cli_project/main.py` | Entry point. Parses flags, loads extra servers from `mcp.json`, wires the CLI to the chat loop. |
| `cli_project/core/cli.py` | Terminal UI (prompt-toolkit): input, Tab completion for `@` mentions and `/` commands, keybindings. |
| `cli_project/core/cli_chat.py` | `@doc` mention expansion and `/command` handling before a message reaches the model. |
| `cli_project/core/chat.py` | The tool-use conversation loop: sends history to Claude, executes `tool_use` blocks, feeds results back, streams replies. |
| `cli_project/core/claude.py` | Thin Anthropic Messages API wrapper (streaming + non-streaming). |
| `cli_project/core/tools.py` | `ToolManager` — bridges MCP and Anthropic: converts each MCP tool schema into an Anthropic `input_schema`, routes calls to the owning server, namespaces colliding tool names as `<server>__<tool>`. |
| `cli_project/core/servers.py` | Loads extra MCP servers from `mcp.json` (stdio `command`/`args`/`env`/`cwd` and Streamable HTTP `url` entries). |
| `cli_project/core/history.py` | Conversation history persistence (atomic JSON writes to `~/.mcp_chat/history.json`). |
| `cli_project/core/usage.py` | Token usage and estimated cost reporting per turn and per session. |
| `cli_project/mcp_client.py` | Async MCP client wrapper over stdio and Streamable HTTP, with spawn retries (exponential backoff) and per-session tool-schema caching. |
| `cli_project/mcp_server.py` | FastMCP document server: tools (read, edit, append, create with confirmation, search, inspect, refresh), the `docs://documents` resource, and `/summarize` + `/format` prompts. Runs over stdio or HTTP; `Dockerfile` packages it standalone. |
| `cli_project/docs/` | Your documents live here (Markdown, text, PDF, Word). |
| `cli_project/tests/` | pytest suite covering the server, document store, tools bridge, client, history, usage, and streaming. |

### How a turn flows

1. You type in the CLI; `@mentions` inline document contents and `/commands`
   expand into prompts.
2. `core/chat.py` sends the conversation to Claude with the tool definitions
   `ToolManager` built from every connected MCP server.
3. When Claude emits a `tool_use` block, `ToolManager` routes it through
   `MCPClient` to the server that owns that tool (stdio subprocess or HTTP).
4. The document server executes against `docs/` and returns the result; the
   loop feeds it back to Claude until it produces a final answer, streamed
   token-by-token with usage and cost printed after the turn.

## Quick start

```bash
cd cli_project
cp .env.example .env   # add ANTHROPIC_API_KEY and CLAUDE_MODEL
uv run main.py         # or: pip install -e . && python main.py
```

Full instructions, configuration reference, and Docker usage are in
[`cli_project/README.md`](cli_project/README.md).

## Project docs

- [`ROADMAP.md`](ROADMAP.md) — 30-day improvement roadmap and progress
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — setup, tests, and contribution guide
