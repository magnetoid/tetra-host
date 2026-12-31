"""Tetra MCP server — the platform's third surface (dashboard ↔ CLI ↔ MCP parity).

Implements the Model Context Protocol's stdio transport by hand — JSON-RPC 2.0,
one message per line — so the CLI keeps its no-new-dependencies rule. Every tool
is a thin, typed wrapper over the same ``/api/v1`` contract the dashboard and CLI
use (via :class:`TetraClient`), so an AI agent sees exactly what a human sees.

Safety model (writes are human-gated):
- Read tools are always listed and callable.
- Write tools exist only when the operator starts the server with
  ``tetra mcp serve --allow-writes``, and every write call must ALSO pass
  ``confirm=true`` — two explicit human decisions before anything changes.
- Billable/platform-admin operations (Hetzner provisioning, plans, tenants) and
  DNS writes are deliberately NOT exposed at all.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, TextIO

import httpx

from tetra_cli.client import TetraClient, TetraError
from tetra_cli.tools import TOOLS

PROTOCOL_VERSION = "2025-11-25"
PROTOCOL_VERSIONS = (PROTOCOL_VERSION, "2025-06-18", "2025-03-26")
_SERVER_INFO = {"name": "tetra-mcp", "version": "1.0.0"}


# Everything else a tool is given becomes part of an address of the API, where a slash or a
# question mark would lead somewhere the tool was never meant to go, such as a password.
_FREE_TEXT = frozenset({
    "address", "category", "commit", "confirm", "description", "engine", "environment_id", "git_url", "goto",
    "key", "name", "path", "period", "ref", "repository", "value", "version", "words",
})
_IN_ADDRESS = re.compile(r"[A-Za-z0-9@][\w.@:+-]*", re.ASCII)


def _unfit(arguments: dict, required: list[str]) -> str | None:
    """The first argument that can't be part of an address."""
    for name, value in arguments.items():
        if name in _FREE_TEXT or (value in (None, "") and name not in required):
            continue
        if not value and value != 0 or not _IN_ADDRESS.fullmatch(str(value)):
            return name
    return None


def _tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


_READS_ONLY = (
    "Write tools are disabled on this server — the operator must restart it "
    "with `tetra mcp serve --allow-writes` to enable them."
)


def changes_something(name: object) -> bool:
    """Whether the tool with this name changes something, so that looking isn't enough for it."""
    return any(tool["name"] == name and tool["write"] for tool in TOOLS)


class MCPServer:
    """Protocol-pure MCP message handler. Transports: :func:`serve_stdio`, and the panel's
    ``/mcp`` in ``app/modules/mcp/address.py``. ``refusal`` is what a tool that changes something
    answers when changes aren't allowed."""

    def __init__(
        self, client: TetraClient, *, allow_writes: bool = False, refusal: str = _READS_ONLY
    ) -> None:
        self.client = client
        self.allow_writes = allow_writes
        self.refusal = refusal

    def visible_tools(self) -> list[dict]:
        return [tool for tool in TOOLS if self.allow_writes or not tool["write"]]

    def handle_message(self, message: dict) -> dict | None:
        """Handle one JSON-RPC message; returns the response, or None for notifications."""
        method = message.get("method", "")
        message_id = message.get("id")
        if message_id is None:  # notifications (e.g. notifications/initialized) get no reply
            return None
        params = message.get("params")
        if not isinstance(params, dict):
            params = {}
        if method == "initialize":
            requested = params.get("protocolVersion")
            return self._result(message_id, {
                "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": _SERVER_INFO,
            })
        if method == "ping":
            return self._result(message_id, {})
        if method == "tools/list":
            return self._result(message_id, {
                "tools": [
                    {"name": t["name"], "description": t["description"],
                     "inputSchema": t["inputSchema"],
                     "annotations": {"readOnlyHint": not t["write"]}}
                    for t in self.visible_tools()
                ]
            })
        if method == "tools/call":
            return self._result(
                message_id, self._call(params.get("name", ""), params.get("arguments") or {})
            )
        return {
            "jsonrpc": "2.0", "id": message_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    @staticmethod
    def _result(message_id: Any, result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": message_id, "result": result}

    def _call(self, name: str, arguments: dict) -> dict:
        tool = next((t for t in TOOLS if t["name"] == name), None)
        if tool is None:
            return _tool_error(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            return _tool_error("Arguments must be an object.")
        if tool["write"]:
            if not self.allow_writes:
                return _tool_error(self.refusal)
            if arguments.get("confirm") is not True:
                return _tool_error(
                    "This tool changes live infrastructure. Get the human operator's approval, "
                    "then re-call it with confirm=true."
                )
        if unfit := _unfit(arguments, tool["inputSchema"].get("required", [])):
            return _tool_error(f"Invalid argument: {unfit} is not an id or a name.")
        try:
            payload = tool["handler"](self.client, arguments)
        except TetraError as exc:
            return _tool_error(str(exc))
        except httpx.TimeoutException:
            return _tool_error(
                "No answer yet. The work may still be going on, so look at the result before "
                "trying again."
            )
        except httpx.HTTPError as exc:
            return _tool_error(f"Tetra can't be reached: {exc}")
        except KeyError as exc:
            return _tool_error(f"Missing required argument: {exc.args[0]}")
        except (ValueError, TypeError) as exc:
            # Bad-typed arguments (e.g. a non-numeric alias_id) must come back as a
            # tool error, not kill the stdio loop.
            return _tool_error(f"Invalid argument: {exc}")
        text = payload if isinstance(payload, str) else json.dumps(payload, indent=2, default=str)
        return {"content": [{"type": "text", "text": text}], "isError": False}


def serve_stdio(
    client: TetraClient,
    *,
    allow_writes: bool = False,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> None:
    """Run the newline-delimited JSON-RPC loop until stdin closes."""
    server = MCPServer(client, allow_writes=allow_writes)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue  # MCP stdio: ignore anything that isn't a JSON-RPC message
        response = server.handle_message(message)
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
