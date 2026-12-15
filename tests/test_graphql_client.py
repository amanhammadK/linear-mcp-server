"""Tests for LinearGraphQLClient and live/auto mirroring behavior."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from linear_mcp.graphql_client import LinearAPIError, LinearGraphQLClient
from linear_mcp.service import LinearService


def _fake_transport_factory(responses: list[tuple[int, dict[str, Any]]]):
    calls: list[dict[str, Any]] = []

    def transport(
        url: str, headers: dict[str, str], body: bytes, timeout: float
    ) -> tuple[int, bytes]:
        decoded = json.loads(body.decode("utf-8"))
        calls.append({"url": url, "headers": headers, "body": decoded, "timeout": timeout})
        status, payload = responses.pop(0)
        return status, json.dumps(payload).encode("utf-8")

    return transport, calls


def test_graphql_sync_and_live_mutations_mirror_to_sqlite(tmp_path: Path) -> None:
    teams_payload = {
        "data": {
            "teams": {
                "nodes": [
                    {
                        "id": "team-uuid-1",
                        "key": "ENG",
                        "name": "Engineering",
                        "states": {
                            "nodes": [
                                {"id": "st-todo", "name": "Todo", "type": "unstarted"},
                                {"id": "st-done", "name": "Done", "type": "completed"},
                            ]
                        },
                        "cycles": {
                            "nodes": [
                                {
                                    "id": "cyc-uuid-1",
                                    "number": 5,
                                    "name": "Cycle 5",
                                    "startsAt": "2026-12-01T00:00:00Z",
                                    "endsAt": "2026-12-20T00:00:00Z",
                                    "completedAt": None,
                                }
                            ]
                        },
                    }
                ]
            }
        }
    }
    issues_payload = {
        "data": {
            "issues": {
                "nodes": [
                    {
                        "id": "iss-uuid-1",
                        "identifier": "ENG-50",
                        "title": "Fix race condition in sync worker",
                        "description": "Use transactional upsert.",
                        "priority": 1,
                        "estimate": 3,
                        "url": "https://linear.app/demo/issue/ENG-50",
                        "createdAt": "2026-12-02T10:00:00Z",
                        "updatedAt": "2026-12-03T10:00:00Z",
                        "completedAt": None,
                        "team": {"id": "team-uuid-1", "key": "ENG", "name": "Engineering"},
                        "state": {"id": "st-todo", "name": "Todo", "type": "unstarted"},
                        "assignee": {"name": "alice", "email": "alice@example.com"},
                        "cycle": {
                            "id": "cyc-uuid-1",
                            "number": 5,
                            "name": "Cycle 5",
                            "startsAt": "2026-12-01T00:00:00Z",
                            "endsAt": "2026-12-20T00:00:00Z",
                        },
                        "labels": {"nodes": [{"name": "backend"}]},
                        "relations": {
                            "nodes": [
                                {"type": "blocked_by", "relatedIssue": {"identifier": "ENG-49"}}
                            ]
                        },
                    }
                ]
            }
        }
    }
    created_payload = {
        "data": {
            "issueCreate": {
                "success": True,
                "issue": {
                    "id": "iss-uuid-2",
                    "identifier": "ENG-51",
                    "title": "Add circuit breaker",
                    "description": "",
                    "priority": 2,
                    "estimate": 2,
                    "url": "https://linear.app/demo/issue/ENG-51",
                    "createdAt": "2026-12-04T10:00:00Z",
                    "updatedAt": "2026-12-04T10:00:00Z",
                    "completedAt": None,
                    "team": {"id": "team-uuid-1", "key": "ENG", "name": "Engineering"},
                    "state": {"id": "st-todo", "name": "Todo", "type": "unstarted"},
                    "assignee": None,
                    "cycle": {"id": "cyc-uuid-1", "number": 5, "name": "Cycle 5"},
                    "labels": {"nodes": []},
                },
            }
        }
    }

    transport, calls = _fake_transport_factory(
        [
            (200, teams_payload),
            (200, issues_payload),
            (200, teams_payload),
            (200, created_payload),
        ]
    )
    client = LinearGraphQLClient("lin_api_test_key", transport=transport)
    svc = LinearService(db_path=tmp_path / "mirror.db", mode="live", client=client)

    sync_res = svc.sync_from_live()
    assert sync_res["synced_teams"] == 1
    assert sync_res["synced_cycles"] == 1
    assert sync_res["synced_issues"] == 1

    mirrored = svc.store.get_issue("ENG-50")
    assert mirrored is not None
    assert mirrored.blocked_by == ["ENG-49"]
    assert mirrored.labels == ["backend"]

    created = svc.create_issue(team="ENG", title="Add circuit breaker", priority=2, estimate=2)
    assert created["source"] == "live_mirrored"
    assert created["issue"]["identifier"] == "ENG-51"
    assert calls[0]["headers"]["Authorization"] == "lin_api_test_key"


def test_graphql_error_and_auto_fallback_to_cache(tmp_path: Path) -> None:
    transport, _ = _fake_transport_factory(
        [
            (401, {"message": "Unauthorized"}),
            (200, {"errors": [{"message": "Rate limit exceeded"}]}),
        ]
    )
    client = LinearGraphQLClient("bad_key", transport=transport)

    with pytest.raises(LinearAPIError, match="Unauthorized") as exc_info:
        client.list_issues()
    assert exc_info.value.status_code == 401

    # In auto mode, refresh failure falls back cleanly to local SQLite cache with warning
    svc = LinearService(db_path=tmp_path / "fallback.db", mode="auto", client=client)
    svc.seed_workspace()
    res = svc.list_issues(team="ENG", refresh=True)
    assert res["source"] == "local_cache"
    assert res["count"] == 6
    assert "Rate limit exceeded" in res["warning"]
