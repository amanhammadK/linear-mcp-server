"""Additional unit tests for model validation, edge cases, and live state updates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from linear_mcp.cli import main
from linear_mcp.graphql_client import LinearAPIError, LinearGraphQLClient
from linear_mcp.models import (
    Cycle,
    normalize_state,
    parse_iso_datetime,
    priority_label,
    validate_priority,
)
from linear_mcp.service import LinearService


def test_normalize_state_and_priority_helpers() -> None:
    assert normalize_state("in_progress") == "In Progress"
    assert normalize_state("cancelled") == "Canceled"
    assert normalize_state("QA Verification") == "QA Verification"
    with pytest.raises(ValueError, match="empty"):
        normalize_state("   ")

    assert validate_priority(0) == 0
    assert validate_priority(4) == 4
    assert priority_label(1) == "Urgent"
    assert priority_label(99) == "Unknown"
    with pytest.raises(ValueError, match="integer"):
        validate_priority(True)  # type: ignore[arg-type]


def test_parse_iso_datetime_handles_z_and_invalid() -> None:
    dt = parse_iso_datetime("2026-12-15T10:30:00Z")
    assert dt is not None
    assert dt.year == 2026 and dt.hour == 10
    assert parse_iso_datetime("not-a-date") is None
    assert parse_iso_datetime(None) is None


def test_empty_cycle_velocity_handles_zero_division(tmp_path: Path) -> None:
    svc = LinearService(db_path=tmp_path / "empty_cycle.db", mode="local")
    svc.store.upsert_cycle(
        Cycle(
            id="ENG-C1",
            team_key="ENG",
            number=1,
            name="Empty Cycle",
            starts_at="2026-12-01T00:00:00Z",
            ends_at="2026-12-15T00:00:00Z",
            status="active",
        )
    )
    rep = svc.cycle_velocity(cycle="ENG-C1")
    assert rep["total_issues"] == 0
    assert rep["completion_rate_pct"] == 0.0
    assert rep["points_completion_rate_pct"] == 0.0
    assert rep["avg_cycle_time_hours"] is None


def test_live_update_state_posts_mutation_and_comment(tmp_path: Path) -> None:
    recorded_queries: list[str] = []
    responses: list[tuple[int, dict[str, Any]]] = [
        (
            200,
            {
                "data": {
                    "teams": {
                        "nodes": [
                            {
                                "id": "t-1",
                                "key": "ENG",
                                "name": "Engineering",
                                "states": {
                                    "nodes": [{"id": "s-done", "name": "Done", "type": "completed"}]
                                },
                                "cycles": {"nodes": []},
                            }
                        ]
                    }
                }
            },
        ),
        (
            200,
            {
                "data": {
                    "issueUpdate": {
                        "success": True,
                        "issue": {
                            "id": "i-1",
                            "identifier": "ENG-9",
                            "title": "Fix timeout",
                            "description": "",
                            "priority": 2,
                            "estimate": 1,
                            "team": {"id": "t-1", "key": "ENG", "name": "Engineering"},
                            "state": {"id": "s-done", "name": "Done", "type": "completed"},
                            "labels": {"nodes": []},
                        },
                    }
                }
            },
        ),
        (
            200,
            {"data": {"commentCreate": {"success": True, "comment": {"id": "c-1", "body": "ok"}}}},
        ),
    ]

    def transport(
        url: str, headers: dict[str, str], body: bytes, timeout: float
    ) -> tuple[int, bytes]:
        parsed = json.loads(body.decode("utf-8"))
        recorded_queries.append(parsed["query"])
        status, payload = responses.pop(0)
        return status, json.dumps(payload).encode("utf-8")

    client = LinearGraphQLClient("lin_live_key", transport=transport)
    svc = LinearService(db_path=tmp_path / "live_upd.db", mode="live", client=client)
    from linear_mcp.models import Issue

    svc.store.upsert_issue(
        Issue(
            identifier="ENG-9",
            team_key="ENG",
            title="Fix timeout",
            state="In Progress",
            remote_id="i-1",
        )
    )

    res = svc.update_state(identifier="ENG-9", state="Done", comment="Verified in staging")
    assert res["source"] == "live_mirrored"
    assert res["issue"]["state"] == "Done"
    assert any("CommentCreate" in q for q in recorded_queries)


def test_graphql_client_rejects_malformed_json() -> None:
    def bad_transport(
        url: str, headers: dict[str, str], body: bytes, timeout: float
    ) -> tuple[int, bytes]:
        return 200, b"<html>502 Bad Gateway</html>"

    client = LinearGraphQLClient("key", transport=bad_transport)
    with pytest.raises(LinearAPIError, match="Invalid JSON"):
        client.list_issues()


def test_cli_staged_clear_and_text_list(tmp_path: Path, capsys) -> None:
    db = str(tmp_path / "staged_cli.db")
    assert main(["--db", db, "--mode", "local", "seed"]) == 0
    capsys.readouterr()

    assert main(["--db", db, "--mode", "local", "list-issues", "--blocked-only"]) == 0
    out = capsys.readouterr().out
    assert "ENG-104" in out

    assert (
        main(
            [
                "--db",
                db,
                "--mode",
                "local",
                "create-issue",
                "--team",
                "ENG",
                "--title",
                "Temp draft",
                "--dry-run",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert main(["--db", db, "--mode", "local", "staged", "--clear"]) == 0
    assert "Cleared 1 staged operation(s)." in capsys.readouterr().out
