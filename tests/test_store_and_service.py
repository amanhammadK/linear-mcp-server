"""Tests for LocalSQLiteStore and LinearService local/staging workflows."""

from __future__ import annotations

from pathlib import Path

import pytest

from linear_mcp.service import LinearService


def _make_seeded_service(tmp_path: Path) -> LinearService:
    svc = LinearService(db_path=tmp_path / "workspace.db", mode="local")
    counts = svc.seed_workspace()["seeded"]
    assert counts == {"teams": 2, "cycles": 3, "issues": 7}
    return svc


def test_list_issues_filters_and_state_normalization(tmp_path: Path) -> None:
    svc = _make_seeded_service(tmp_path)

    eng_all = svc.list_issues(team="eng")
    assert eng_all["count"] == 6
    assert eng_all["source"] == "local_cache"

    in_prog = svc.list_issues(team="ENG", state="in_progress")
    assert [i["identifier"] for i in in_prog["issues"]] == ["ENG-103"]

    by_label = svc.list_issues(label="security")
    assert {i["identifier"] for i in by_label["issues"]} == {"ENG-104", "OPS-21"}

    by_search = svc.list_issues(search="WAL")
    assert [i["identifier"] for i in by_search["issues"]] == ["ENG-101"]

    blocked = svc.list_issues(blocked_only=True)
    assert [i["identifier"] for i in blocked["issues"]] == ["ENG-104"]


def test_create_issue_dry_run_stages_without_committing(tmp_path: Path) -> None:
    svc = _make_seeded_service(tmp_path)

    staged_res = svc.create_issue(
        team="ENG",
        title="Add Prometheus metrics endpoint",
        description="Expose query latency histograms.",
        priority=2,
        cycle="12",
        labels=["observability"],
        estimate=3.0,
        dry_run=True,
    )
    assert staged_res["dry_run"] is True
    assert staged_res["committed"] is False
    assert staged_res["staged_id"].startswith("STAGE-")
    assert staged_res["issue"]["identifier"] == "ENG-DRY-001"
    assert staged_res["mutation_payload"]["teamKey"] == "ENG"

    # Active issue count must be unchanged
    active = svc.list_issues(team="ENG")
    assert active["count"] == 6

    # Visible when include_staged=True
    with_staged = svc.list_issues(team="ENG", include_staged=True)
    assert with_staged["count"] == 7
    assert any(i["source"] == "staged" for i in with_staged["issues"])

    assert len(svc.list_staged()) == 1
    assert svc.clear_staged() == {"cleared": 1}
    assert svc.list_staged() == []


def test_create_issue_commit_and_update_state_history(tmp_path: Path) -> None:
    svc = _make_seeded_service(tmp_path)

    created = svc.create_issue(
        team="ENG",
        title="Support export to JSONL",
        priority=3,
        assignee="nina",
        cycle="ENG-C12",
        estimate=2.0,
    )
    assert created["committed"] is True
    ident = created["issue"]["identifier"]
    assert ident == "ENG-107"

    # Dry-run state update should not mutate state
    dry_upd = svc.update_state(identifier=ident, state="done", comment="preview", dry_run=True)
    assert dry_upd["dry_run"] is True
    assert svc.get_issue(ident)["issue"]["state"] == "Todo"

    # Real state update records transition history and sets completed_at
    upd = svc.update_state(identifier=ident, state="completed", comment="Merged PR #42")
    assert upd["committed"] is True
    assert upd["issue"]["state"] == "Done"
    assert upd["issue"]["completed_at"] is not None

    detail = svc.get_issue(ident)
    assert len(detail["state_history"]) == 1
    assert detail["state_history"][0]["from_state"] == "Todo"
    assert detail["state_history"][0]["to_state"] == "Done"
    assert detail["state_history"][0]["comment"] == "Merged PR #42"


def test_validation_and_error_handling(tmp_path: Path) -> None:
    svc = _make_seeded_service(tmp_path)

    with pytest.raises(ValueError, match="Priority"):
        svc.create_issue(team="ENG", title="Bad priority", priority=9)

    with pytest.raises(ValueError, match="title"):
        svc.create_issue(team="ENG", title="   ")

    with pytest.raises(ValueError, match="Estimate"):
        svc.create_issue(team="ENG", title="Negative points", estimate=-2.0)

    with pytest.raises(KeyError, match="ENG-999"):
        svc.get_issue("ENG-999")

    with pytest.raises(ValueError, match="LINEAR_API_KEY"):
        LinearService(db_path=tmp_path / "live.db", api_key="", mode="live")
