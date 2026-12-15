"""Stdio JSON-RPC 2.0 Model Context Protocol (MCP) server for Linear workflows."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from linear_mcp import __version__
from linear_mcp.graphql_client import LinearAPIError
from linear_mcp.service import LinearService

DEFAULT_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2024-11-05", "2025-03-26"})

# Standard JSON-RPC 2.0 error codes
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_issues",
        "description": (
            "List Linear issues from the local SQLite mirror or live GraphQL API with "
            "filters for team, workflow state, assignee, cycle, label, priority, and blockers."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "team": {"type": "string", "description": "Team key filter, e.g. ENG."},
                "state": {
                    "type": "string",
                    "description": "Workflow state name, e.g. Todo, In Progress, Blocked, Done.",
                },
                "assignee": {"type": "string", "description": "Assignee name or handle."},
                "cycle": {"type": "string", "description": "Cycle ID, number, or name."},
                "label": {"type": "string", "description": "Exact label name filter."},
                "priority": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 4,
                    "description": "Linear priority (0=None, 1=Urgent, 2=High, 3=Medium, 4=Low).",
                },
                "blocked_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, return only blocked issues or issues with unresolved dependencies.",
                },
                "search": {
                    "type": "string",
                    "description": "Case-insensitive substring search across identifier, title, and description.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                    "description": "Maximum number of issues to return.",
                },
                "include_staged": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include locally staged dry-run issues in results.",
                },
                "refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Refresh local SQLite mirror from live Linear API before querying.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "List Linear Issues",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "get_issue",
        "description": (
            "Fetch complete details for a single Linear issue by identifier (e.g. ENG-101) "
            "or remote UUID, including blocker status, cycle metadata, and state transition history."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "identifier": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Issue identifier (e.g. ENG-101) or remote UUID.",
                },
                "refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Refresh this issue from live Linear API when available.",
                },
            },
            "required": ["identifier"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Get Linear Issue",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "create_issue",
        "description": (
            "Create a Linear issue in the local SQLite workspace or live Linear workspace. "
            "Supports dry_run=true to validate and stage the mutation locally without committing."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "team": {"type": "string", "minLength": 1, "description": "Team key, e.g. ENG."},
                "title": {"type": "string", "minLength": 1, "description": "Issue title."},
                "description": {
                    "type": "string",
                    "default": "",
                    "description": "Markdown description.",
                },
                "priority": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 4,
                    "default": 3,
                    "description": "Priority level (0=None, 1=Urgent, 2=High, 3=Medium, 4=Low).",
                },
                "state": {
                    "type": "string",
                    "default": "Todo",
                    "description": "Initial workflow state.",
                },
                "assignee": {"type": "string", "description": "Optional assignee handle."},
                "cycle": {"type": "string", "description": "Optional cycle ID, number, or name."},
                "labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of labels to attach.",
                },
                "estimate": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Story point estimate.",
                },
                "blocked_by": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Issue identifiers blocking this issue.",
                },
                "dry_run": {
                    "type": "boolean",
                    "default": False,
                    "description": "Validate and stage locally without committing to live or active issue store.",
                },
            },
            "required": ["team", "title"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Create Linear Issue",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "update_state",
        "description": (
            "Transition a Linear issue to a new workflow state and record an audit entry. "
            "Supports dry_run=true to stage the transition safely without modifying live state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "identifier": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Issue identifier, e.g. ENG-104.",
                },
                "state": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Target workflow state, e.g. In Progress, In Review, Blocked, Done.",
                },
                "comment": {
                    "type": "string",
                    "description": "Optional transition note recorded in history or posted as a comment.",
                },
                "dry_run": {
                    "type": "boolean",
                    "default": False,
                    "description": "Stage transition in dry-run queue without modifying issue state.",
                },
            },
            "required": ["identifier", "state"],
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Update Issue State",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "cycle_velocity",
        "description": (
            "Compute sprint velocity analytics for a cycle: issue and story point completion rates, "
            "carry-over items, blocked items with unresolved dependencies, and average cycle time."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cycle": {
                    "type": "string",
                    "description": "Cycle ID, name, or number. Defaults to active or latest cycle.",
                },
                "team": {"type": "string", "description": "Optional team key filter, e.g. ENG."},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Compute Cycle Velocity",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "export_digest",
        "description": (
            "Generate a structured Markdown sprint summary for a cycle including velocity metrics, "
            "completed highlights, active work, blocked items, and carry-over watchlist."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cycle": {
                    "type": "string",
                    "description": "Cycle ID, name, or number. Defaults to active or latest cycle.",
                },
                "team": {"type": "string", "description": "Optional team key filter, e.g. ENG."},
                "include_blocked": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include blocked items section.",
                },
                "include_carryover": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include carry-over watchlist section.",
                },
                "include_staged": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include pending dry-run staged operations.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Export Sprint Markdown Digest",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]

TOOL_SCHEMA_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOL_DEFINITIONS}


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error}


def _validate_tool_args(tool_name: str, arguments: Any) -> dict[str, Any]:
    schema = TOOL_SCHEMA_MAP[tool_name]["inputSchema"]
    if arguments is None:
        args: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        args = arguments
    else:
        raise ValueError("Tool arguments must be a JSON object.")

    allowed = set(schema.get("properties", {}).keys())
    unknown = sorted(set(args.keys()) - allowed)
    if unknown:
        raise ValueError(f"Unknown argument(s) for {tool_name}: {', '.join(unknown)}")

    for req_key in schema.get("required", []):
        if req_key not in args or args[req_key] is None:
            raise ValueError(f"Missing required argument '{req_key}' for {tool_name}.")
        if isinstance(args[req_key], str) and not args[req_key].strip():
            raise ValueError(f"Argument '{req_key}' for {tool_name} cannot be empty.")

    return args


class MCPServer:
    """JSON-RPC 2.0 MCP server operating over newline-delimited stdio."""

    def __init__(self, service: LinearService) -> None:
        self.service = service
        self.initialized = False

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        """Process one decoded JSON-RPC message and return a response or None for notifications."""
        if not isinstance(message, dict):
            return _jsonrpc_error(None, ERR_INVALID_REQUEST, "Request must be a JSON object.")

        if message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(
                message.get("id"),
                ERR_INVALID_REQUEST,
                "Invalid or missing 'jsonrpc' version (expected '2.0').",
            )

        method = message.get("method")
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(
                message.get("id"),
                ERR_INVALID_REQUEST,
                "Request missing valid 'method' string.",
            )

        is_notification = "id" not in message
        req_id = message.get("id")
        params = message.get("params")

        if params is not None and not isinstance(params, dict):
            if is_notification:
                return None
            return _jsonrpc_error(req_id, ERR_INVALID_PARAMS, "'params' must be a JSON object.")
        params_dict: dict[str, Any] = params or {}

        # Notifications do not receive JSON-RPC responses
        if method == "notifications/initialized":
            self.initialized = True
            return None
        if method.startswith("notifications/"):
            return None

        if is_notification:
            return None

        if method == "initialize":
            client_version = params_dict.get("protocolVersion")
            negotiated = (
                client_version
                if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS
                else DEFAULT_PROTOCOL_VERSION
            )
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "linear-mcp-server",
                        "version": __version__,
                    },
                    "instructions": (
                        "Local-cache and dry-run-safe Linear issue tracking server. "
                        "Pass dry_run=true to create_issue or update_state to stage changes safely."
                    ),
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})

        if method == "tools/call":
            return self._handle_tool_call(req_id, params_dict)

        return _jsonrpc_error(req_id, ERR_METHOD_NOT_FOUND, f"Method not found: {method}")

    def _handle_tool_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name:
            return _jsonrpc_error(req_id, ERR_INVALID_PARAMS, "Missing tool 'name' in tools/call.")
        if tool_name not in TOOL_SCHEMA_MAP:
            return _jsonrpc_error(req_id, ERR_INVALID_PARAMS, f"Unknown tool: {tool_name}")

        try:
            args = _validate_tool_args(tool_name, params.get("arguments"))
        except ValueError as exc:
            return _jsonrpc_error(req_id, ERR_INVALID_PARAMS, str(exc))

        try:
            payload = self._dispatch_tool(tool_name, args)
        except (ValueError, KeyError, LinearAPIError) as exc:
            return _jsonrpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            )
        except Exception as exc:  # pragma: no cover - unexpected safeguard
            return _jsonrpc_error(req_id, ERR_INTERNAL, f"Internal server error: {exc}")

        if tool_name == "export_digest":
            text_out = str(payload["markdown"])
        else:
            text_out = json.dumps(payload, indent=2)

        return _jsonrpc_result(
            req_id,
            {
                "content": [{"type": "text", "text": text_out}],
                "structuredContent": payload,
                "isError": False,
            },
        )

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "list_issues":
            return self.service.list_issues(
                team=args.get("team"),
                state=args.get("state"),
                assignee=args.get("assignee"),
                cycle=args.get("cycle"),
                label=args.get("label"),
                priority=args.get("priority"),
                blocked_only=bool(args.get("blocked_only", False)),
                search=args.get("search"),
                limit=int(args.get("limit", 50)),
                include_staged=bool(args.get("include_staged", False)),
                refresh=bool(args.get("refresh", False)),
            )
        if name == "get_issue":
            return self.service.get_issue(
                str(args["identifier"]),
                refresh=bool(args.get("refresh", False)),
            )
        if name == "create_issue":
            return self.service.create_issue(
                team=str(args["team"]),
                title=str(args["title"]),
                description=str(args.get("description", "")),
                priority=int(args.get("priority", 3)),
                state=str(args.get("state", "Todo")),
                assignee=args.get("assignee"),
                cycle=args.get("cycle"),
                labels=args.get("labels"),
                estimate=args.get("estimate"),
                blocked_by=args.get("blocked_by"),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "update_state":
            return self.service.update_state(
                identifier=str(args["identifier"]),
                state=str(args["state"]),
                comment=args.get("comment"),
                dry_run=bool(args.get("dry_run", False)),
            )
        if name == "cycle_velocity":
            return self.service.cycle_velocity(
                cycle=args.get("cycle"),
                team=args.get("team"),
            )
        if name == "export_digest":
            return self.service.export_digest(
                cycle=args.get("cycle"),
                team=args.get("team"),
                include_blocked=bool(args.get("include_blocked", True)),
                include_carryover=bool(args.get("include_carryover", True)),
                include_staged=bool(args.get("include_staged", False)),
            )
        raise ValueError(f"Unhandled tool: {name}")

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
        """Read newline-delimited JSON-RPC requests from stdin and write responses to stdout."""
        in_stream = stdin if stdin is not None else sys.stdin
        out_stream = stdout if stdout is not None else sys.stdout

        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                decoded = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = _jsonrpc_error(None, ERR_PARSE, f"Parse error: {exc.msg}")
            else:
                resp = self.handle_message(decoded)

            if resp is not None:
                out_stream.write(json.dumps(resp, separators=(",", ":")) + "\n")
                out_stream.flush()
        return 0
