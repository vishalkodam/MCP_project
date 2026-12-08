"""Tests for loading extra MCP servers from mcp.json (Day 13).

Day 14: per-server env vars — ``${VAR}`` / ``$VAR`` interpolation from the
host environment, loud failure on undefined variables, and an end-to-end
check that a configured env var actually reaches the spawned server.
"""

import json
import sys

import pytest
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

from core.servers import ServerConfig, client_for, load_servers_config
from mcp_client import MCPClient


def _write_config(tmp_path, data):
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_stdio_entry_parsed(tmp_path):
    path = _write_config(
        tmp_path,
        {
            "mcpServers": {
                "calculator": {
                    "command": "python",
                    "args": ["calc.py"],
                    "env": {"DEBUG": "1"},
                    "cwd": "/tmp",
                }
            }
        },
    )
    configs = load_servers_config(path)
    assert list(configs) == ["calculator"]
    config = configs["calculator"]
    assert config == ServerConfig(
        name="calculator",
        kind="stdio",
        command="python",
        args=["calc.py"],
        env={"DEBUG": "1"},
        cwd="/tmp",
    )


def test_http_entry_parsed(tmp_path):
    path = _write_config(tmp_path, {"mcpServers": {"remote": {"url": "http://localhost:8000/mcp"}}})
    configs = load_servers_config(path)
    assert configs["remote"] == ServerConfig(
        name="remote", kind="http", url="http://localhost:8000/mcp"
    )


def test_stdio_defaults_are_empty(tmp_path):
    path = _write_config(tmp_path, {"mcpServers": {"s": {"command": "node"}}})
    config = load_servers_config(path)["s"]
    assert config.args == []
    assert config.env == {}
    assert config.cwd is None


def test_bare_map_without_mcpservers_wrapper(tmp_path):
    path = _write_config(tmp_path, {"s": {"url": "http://localhost:9000/mcp"}})
    configs = load_servers_config(path)
    assert configs["s"].kind == "http"


def test_missing_file_returns_empty(tmp_path):
    assert load_servers_config(tmp_path / "no-such.json") == {}


def test_malformed_json_raises(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        load_servers_config(path)


def test_top_level_must_be_object(tmp_path):
    path = _write_config(tmp_path, ["calculator"])
    with pytest.raises(ValueError, match="must be an object"):
        load_servers_config(path)


def test_mcpservers_must_be_object(tmp_path):
    path = _write_config(tmp_path, {"mcpServers": ["calculator"]})
    with pytest.raises(ValueError, match="'mcpServers' must be an object"):
        load_servers_config(path)


def test_entry_without_url_or_command_raises(tmp_path):
    path = _write_config(tmp_path, {"mcpServers": {"s": {"args": ["x.py"]}}})
    with pytest.raises(ValueError, match="needs 'url'"):
        load_servers_config(path)


def test_entry_with_both_url_and_command_raises(tmp_path):
    path = _write_config(
        tmp_path,
        {"mcpServers": {"s": {"command": "python", "url": "http://localhost:8000/mcp"}}},
    )
    with pytest.raises(ValueError, match="either 'url'"):
        load_servers_config(path)


def test_entry_must_be_object(tmp_path):
    path = _write_config(tmp_path, {"mcpServers": {"s": "python"}})
    with pytest.raises(ValueError, match="must be an object"):
        load_servers_config(path)


def test_non_string_args_raise(tmp_path):
    path = _write_config(tmp_path, {"mcpServers": {"s": {"command": "python", "args": [1]}}})
    with pytest.raises(ValueError, match="'args' must be a list of strings"):
        load_servers_config(path)


def test_non_string_env_values_raise(tmp_path):
    path = _write_config(
        tmp_path, {"mcpServers": {"s": {"command": "python", "env": {"DEBUG": 1}}}}
    )
    with pytest.raises(ValueError, match="'env' must be an object of string values"):
        load_servers_config(path)


def test_client_for_stdio_builds_stdio_transport():
    config = ServerConfig(
        name="calc", kind="stdio", command="python", args=["calc.py"], env={"K": "V"}
    )
    client = client_for(config)
    assert isinstance(client, MCPClient)
    assert isinstance(client._transport, StdioTransport)
    assert client._transport.command == "python"
    assert client._transport.args == ["calc.py"]


def test_client_for_http_builds_http_transport():
    config = ServerConfig(name="remote", kind="http", url="http://localhost:8000/mcp")
    client = client_for(config)
    assert isinstance(client._transport, StreamableHttpTransport)


def test_mcp_client_command_label():
    client = MCPClient(command="python", args=["calc.py"])
    assert client._label == "python calc.py"
    assert isinstance(client._transport, StdioTransport)


def test_mcp_client_needs_one_of_script_command_url():
    with pytest.raises(ValueError, match="needs a server script, a command, or a URL"):
        MCPClient()


def test_env_value_interpolates_host_variables(monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_CHAT_TEST_SECRET", "s3cr3t")
    path = _write_config(
        tmp_path,
        {
            "mcpServers": {
                "s": {
                    "command": "python",
                    "env": {
                        "API_KEY": "${MCP_CHAT_TEST_SECRET}",
                        "MODE": "prefix-$MCP_CHAT_TEST_SECRET-suffix",
                        "PLAIN": "no-reference",
                    },
                }
            }
        },
    )
    config = load_servers_config(path)["s"]
    assert config.env == {
        "API_KEY": "s3cr3t",
        "MODE": "prefix-s3cr3t-suffix",
        "PLAIN": "no-reference",
    }


def test_env_value_undefined_variable_raises(monkeypatch, tmp_path):
    monkeypatch.delenv("MCP_CHAT_TEST_NO_SUCH_VAR", raising=False)
    path = _write_config(
        tmp_path,
        {
            "mcpServers": {
                "s": {"command": "python", "env": {"API_KEY": "${MCP_CHAT_TEST_NO_SUCH_VAR}"}}
            }
        },
    )
    with pytest.raises(ValueError, match="undefined variable 'MCP_CHAT_TEST_NO_SUCH_VAR'"):
        load_servers_config(path)


def test_env_value_double_dollar_is_literal(monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_CHAT_TEST_SECRET", "s3cr3t")
    path = _write_config(
        tmp_path,
        {"mcpServers": {"s": {"command": "python", "env": {"COST": "$$5"}}}},
    )
    assert load_servers_config(path)["s"].env == {"COST": "$5"}


_ENV_PROBE_SERVER = '''\
import os
from fastmcp import FastMCP

mcp = FastMCP("env-probe")


@mcp.tool()
def probe() -> str:
    """Return the PROBE_VAR env var."""
    return os.environ.get("PROBE_VAR", "<missing>")


if __name__ == "__main__":
    mcp.run(transport="stdio")
'''


async def test_config_env_reaches_spawned_server(monkeypatch, tmp_path):
    """An interpolated env var from mcp.json is visible to the server process."""
    monkeypatch.setenv("MCP_CHAT_TEST_SECRET", "s3cr3t")
    server_script = tmp_path / "env_probe_server.py"
    server_script.write_text(_ENV_PROBE_SERVER, encoding="utf-8")
    path = _write_config(
        tmp_path,
        {
            "mcpServers": {
                "probe": {
                    "command": sys.executable,
                    "args": [str(server_script)],
                    "env": {"PROBE_VAR": "${MCP_CHAT_TEST_SECRET}"},
                }
            }
        },
    )
    config = load_servers_config(path)["probe"]
    assert config.env == {"PROBE_VAR": "s3cr3t"}
    async with client_for(config) as client:
        # call_tool appends the structured output after the text result.
        result = await client.call_tool("probe", {})
        assert result.startswith("s3cr3t")
