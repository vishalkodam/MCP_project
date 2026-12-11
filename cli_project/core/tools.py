"""Bridge between MCP servers and Anthropic's tool-use API.

Collects the tools exposed by every connected MCP server, converts them to
the shape the Anthropic Messages API expects, and routes the model's
``tool_use`` requests back to the owning server.

When two servers expose a tool with the same name, neither is dropped:
each colliding tool is exposed to the model as ``<server>__<tool>`` so
both stay callable, and the call is routed back to the owning server
under its original name. Tools whose names are unique keep their plain
name, so a single-server setup behaves exactly as before.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

from anthropic.types import Message, ToolResultBlockParam

logger = logging.getLogger(__name__)

_SEPARATOR = "__"


def _safe_server_id(server_id: str) -> str:
    """Make a server id safe to embed in an Anthropic tool name.

    Anthropic tool names allow letters, digits, ``_`` and ``-`` only,
    so any other character (e.g. a space in an ``mcp.json`` key) becomes
    an underscore.
    """
    return re.sub(r"[^a-zA-Z0-9_-]", "_", server_id)


def _exposed_name(server_id: str, tool_name: str, collides: bool) -> str:
    """The name the model sees for a tool.

    Colliding tools are namespaced as ``<server>__<tool>``; unique tools
    keep their plain name.
    """
    if collides:
        return f"{_safe_server_id(server_id)}{_SEPARATOR}{tool_name}"
    return tool_name


def _tool_schema(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "input_schema", None)
    if not schema:
        schema = getattr(tool, "inputSchema", None)
    return schema or {"type": "object", "properties": {}}


class ToolManager:
    """Maps MCP tools to Anthropic tool definitions and executes tool calls."""

    @staticmethod
    async def _collect(clients: dict[str, Any]) -> list[dict[str, Any]]:
        """Collect every tool once, with its exposed (possibly namespaced) name.

        Each entry holds the exposed name the model sees, the owning
        client, the tool's original name on that server, and its
        description/schema. A tool name provided by more than one server
        is exposed as ``<server>__<tool>`` on each of them.
        """
        raw: list[tuple[str, Any, Any]] = []
        for client_id, client in clients.items():
            for tool in await client.list_tools():
                raw.append((client_id, client, tool))
        counts = Counter(tool.name for _, _, tool in raw)
        collected: list[dict[str, Any]] = []
        seen: set[str] = set()
        for client_id, client, tool in raw:
            exposed = _exposed_name(client_id, tool.name, counts[tool.name] > 1)
            if exposed in seen:
                # A server already exposes a tool under this exact name
                # (e.g. it literally defines "<server>__<tool>"): keep the
                # first one and warn instead of sending Anthropic a
                # duplicate tool name.
                logger.warning(
                    "Tool name %r is still ambiguous after namespacing; "
                    "using the first server that provides it.",
                    exposed,
                )
                continue
            seen.add(exposed)
            collected.append(
                {
                    "exposed_name": exposed,
                    "client": client,
                    "original_name": tool.name,
                    "description": tool.description or "",
                    "input_schema": _tool_schema(tool),
                }
            )
        return collected

    @staticmethod
    async def get_all_tools(clients: dict[str, Any]) -> list[dict[str, Any]]:
        """Return every MCP tool as an Anthropic tool definition."""
        tools = [
            {
                "name": entry["exposed_name"],
                "description": entry["description"],
                "input_schema": entry["input_schema"],
            }
            for entry in await ToolManager._collect(clients)
        ]
        logger.debug("Collected %d tools from %d MCP client(s).", len(tools), len(clients))
        return tools

    @staticmethod
    async def _owner_map(clients: dict[str, Any]) -> dict[str, tuple[Any, str]]:
        """Map exposed tool name -> (owning client, original tool name)."""
        return {
            entry["exposed_name"]: (entry["client"], entry["original_name"])
            for entry in await ToolManager._collect(clients)
        }

    @staticmethod
    async def execute_tool_requests(
        clients: dict[str, Any], response: Message
    ) -> list[ToolResultBlockParam]:
        """Execute every ``tool_use`` block in a model response.

        Returns Anthropic ``tool_result`` blocks ready to append to the
        conversation.
        """
        owners = await ToolManager._owner_map(clients)
        results: list[ToolResultBlockParam] = []

        for block in response.content:
            if block.type != "tool_use":
                continue

            owner = owners.get(block.name)
            if owner is None:
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"Unknown tool: {block.name}",
                        "is_error": True,
                    }
                )
                continue

            client, original_name = owner
            try:
                logger.info("Calling MCP tool %r with %s", block.name, block.input)
                text = await client.call_tool(original_name, block.input or {})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": text,
                    }
                )
            except Exception as exc:
                logger.exception("MCP tool %r failed", block.name)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"Tool {block.name} failed: {exc}",
                        "is_error": True,
                    }
                )

        return results
