"""End-to-end tests for the stdio JSON-RPC 2.0 MCP server protocol."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from linear_mcp.mcp_server import (
    ERR_INVALID_PARAMS,
    ERR_INVALID_REQUEST,
    ERR_METHOD_NOT_FOUND,
    ERR_PARSE,
    MCPServer,
)
from linear_mcp.service import LinearService


def _run_mcp_session(server: MCPServer, lines: list[str]) -> list[dict]:
    stdin = io.StringIO("\n".join(lines) + "\n")
    stdout = io.StringIO()
    exit_code = server.serve(stdin=stdin, stdout=stdout)
    assert exit_code == 0
    return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]


def test_mcp_lifecycle_tools_list_and_all_six_tools(tmp_path: Path) -> None:
    svc = LinearService(db_path=tmp_path / "mcp.db", mode="local")
    svc.seed_workspace()
    server = MCPServer(svc)

    messages = [
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "pytest"}},
            }
        ),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "list_issues", "arguments": {"team": "ENG"}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "get_issue", "arguments": {"identifier": "ENG-104"}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "create_issue",
                    "arguments": {
                        "team": "ENG",
                        "title": "Dry-run MCP ticket",
                        "priority": 2,
                        "dry_run": True,
                    },
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "update_state",
                    "arguments": {
                        "identifier": "ENG-106",
                        "state": "In Progress",
                        "comment": "Picked up via MCP",
                    },
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "cycle_velocity", "arguments": {"cycle": "ENG-C12"}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "export_digest",
                    "arguments": {"cycle": "ENG-C12", "include_staged": True},
                },
            }
        ),
    ]

    responses = _run_mcp_session(server, messages)
    # 9 requests produce 9 responses; notifications/initialized emits nothing
    assert len(responses) == 9
    assert server.initialized is True
    assert [r["id"] for r in responses] == [1, 2, 3, 4, 5, 6, 7, 8, 9]

    # initialize
    init_res = responses[0]["result"]
    assert init_res["protocolVersion"] == "2025-03-26"
    assert init_res["serverInfo"]["name"] == "linear-mcp-server"
    assert "tools" in init_res["capabilities"]

    # ping
    assert responses[1]["result"] == {}

    # tools/list with schemas and annotations
    tools = responses[2]["result"]["tools"]
    tool_names = [t["name"] for t in tools]
    assert tool_names == [
        "list_issues",
        "get_issue",
        "create_issue",
        "update_state",
        "cycle_velocity",
        "export_digest",
    ]
    by_name = {t["name"]: t for t in tools}
    assert by_name["list_issues"]["annotations"]["readOnlyHint"] is True
    assert by_name["list_issues"]["annotations"]["destructiveHint"] is False
    assert by_name["create_issue"]["annotations"]["readOnlyHint"] is False
    assert "team" in by_name["create_issue"]["inputSchema"]["required"]

    # list_issues
    assert responses[3]["result"]["isError"] is False
    assert responses[3]["result"]["structuredContent"]["count"] == 6

    # get_issue
    assert responses[4]["result"]["structuredContent"]["is_blocked"] is True

    # create_issue (dry_run)
    create_sc = responses[5]["result"]["structuredContent"]
    assert create_sc["dry_run"] is True
    assert create_sc["committed"] is False

    # update_state
    upd_sc = responses[6]["result"]["structuredContent"]
    assert upd_sc["issue"]["state"] == "In Progress"

    # cycle_velocity
    vel_sc = responses[7]["result"]["structuredContent"]
    assert vel_sc["cycle_id"] == "ENG-C12"
    assert vel_sc["completion_rate_pct"] == 33.3

    # export_digest
    digest_text = responses[8]["result"]["content"][0]["text"]
    assert "# Sprint Digest:" in digest_text
    assert "## Pending Staged Dry-Run Operations" in digest_text


def test_mcp_jsonrpc_error_codes_and_tool_errors(tmp_path: Path) -> None:
    svc = LinearService(db_path=tmp_path / "mcp_err.db", mode="local")
    server = MCPServer(svc)

    lines = [
        "{not valid json",
        json.dumps({"jsonrpc": "1.0", "id": 10, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "id": 11, "method": "unknown/method"}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "nonexistent_tool", "arguments": {}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "create_issue", "arguments": {"team": "ENG"}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {"name": "get_issue", "arguments": {"identifier": "ENG-1", "extra": 1}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "get_issue", "arguments": {"identifier": "ENG-404"}},
            }
        ),
    ]

    responses = _run_mcp_session(server, lines)
    assert responses[0]["error"]["code"] == ERR_PARSE
    assert responses[1]["error"]["code"] == ERR_INVALID_REQUEST
    assert responses[2]["error"]["code"] == ERR_METHOD_NOT_FOUND
    assert responses[3]["error"]["code"] == ERR_INVALID_PARAMS
    assert responses[4]["error"]["code"] == ERR_INVALID_PARAMS
    assert responses[5]["error"]["code"] == ERR_INVALID_PARAMS
    # Missing issue returns MCP tool-level isError=True result
    assert responses[6]["result"]["isError"] is True
    assert "ENG-404" in responses[6]["result"]["content"][0]["text"]


def test_mcp_serve_subprocess_end_to_end(tmp_path: Path) -> None:
    db_path = tmp_path / "subproc.db"
    svc = LinearService(db_path=db_path, mode="local")
    svc.seed_workspace()

    env = dict(os.environ)
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src_dir + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("LINEAR_API_KEY", None)

    stdin_payload = (
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "cycle_velocity", "arguments": {"team": "ENG"}},
                    }
                ),
            ]
        )
        + "\n"
    )

    proc = subprocess.run(
        [sys.executable, "-m", "linear_mcp", "--db", str(db_path), "--mode", "local", "serve"],
        input=stdin_payload,
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 3
    assert lines[0]["result"]["serverInfo"]["name"] == "linear-mcp-server"
    assert len(lines[1]["result"]["tools"]) == 6
    assert lines[2]["result"]["structuredContent"]["cycle_id"] == "ENG-C12"
