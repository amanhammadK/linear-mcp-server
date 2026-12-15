"""Tests for cycle velocity analytics and Markdown sprint digest generation."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from linear_mcp.models import Cycle, Issue
from linear_mcp.service import LinearService


def test_cycle_velocity_metrics_and_dependency_unblocking(tmp_path: Path) -> None:
    svc = LinearService(db_path=tmp_path / "analytics.db", mode="local")
    svc.seed_workspace()

    # Fixed reference date inside Cycle 12 window
    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    report = svc.cycle_velocity(cycle="ENG-C12", now=now)

    assert report["cycle_id"] == "ENG-C12"
    assert report["total_issues"] == 6
    assert report["completed_issues"] == 2
    assert report["completion_rate_pct"] == 33.3
    assert report["total_points"] == 16.0
    assert report["completed_points"] == 8.0
    assert report["points_completion_rate_pct"] == 50.0
    assert report["carry_over_count"] == 2
    assert report["carry_over_points"] == 5.0
    assert report["blocked_issues_count"] == 1
    assert report["blocked_items"][0]["identifier"] == "ENG-104"
    assert any("OPS-21" in r for r in report["blocked_items"][0]["reasons"])
    assert report["avg_cycle_time_hours"] is not None
    assert report["avg_cycle_time_hours"] > 0

    # Add an issue blocked solely by OPS-21 (without Blocked state/label)
    svc.create_issue(
        team="ENG",
        title="Verify webhook rotation telemetry",
        state="Todo",
        cycle="ENG-C12",
        blocked_by=["OPS-21"],
        estimate=1.0,
    )
    rep_with_dep = svc.cycle_velocity(cycle="ENG-C12", now=now)
    assert rep_with_dep["blocked_issues_count"] == 2

    # Completing OPS-21 resolves dependency blocker for ENG-107
    svc.update_state(identifier="OPS-21", state="Done")
    rep_after_unblock = svc.cycle_velocity(cycle="ENG-C12", now=now)
    assert rep_after_unblock["blocked_issues_count"] == 1
    assert [b["identifier"] for b in rep_after_unblock["blocked_items"]] == ["ENG-104"]


def test_cycle_velocity_marks_unfinished_past_due_items_as_carryover(tmp_path: Path) -> None:
    svc = LinearService(db_path=tmp_path / "past.db", mode="local")
    svc.store.upsert_cycle(
        Cycle(
            id="ENG-C10",
            team_key="ENG",
            number=10,
            name="Cycle 10",
            starts_at="2026-10-01T00:00:00Z",
            ends_at="2026-10-14T00:00:00Z",
            status="completed",
        )
    )
    svc.store.upsert_issue(
        Issue(
            identifier="ENG-1",
            team_key="ENG",
            title="Done item",
            state="Done",
            cycle_id="ENG-C10",
            estimate=3.0,
            created_at="2026-10-01T00:00:00Z",
            completed_at="2026-10-03T00:00:00Z",
        )
    )
    svc.store.upsert_issue(
        Issue(
            identifier="ENG-2",
            team_key="ENG",
            title="Unfinished slip",
            state="In Progress",
            cycle_id="ENG-C10",
            estimate=5.0,
        )
    )
    svc.store.upsert_issue(
        Issue(
            identifier="ENG-3",
            team_key="ENG",
            title="Dropped item",
            state="Canceled",
            cycle_id="ENG-C10",
            estimate=2.0,
        )
    )

    rep = svc.cycle_velocity(cycle="ENG-C10")
    # Canceled is excluded from eligible denominator: 1 / 2 = 50%
    assert rep["completion_rate_pct"] == 50.0
    assert rep["carry_over_count"] == 1
    assert rep["carry_over_items"][0]["identifier"] == "ENG-2"
    assert rep["carry_over_items"][0]["reason"] == "unfinished past cycle end"
    assert rep["avg_cycle_time_hours"] == 48.0


def test_export_digest_markdown_sections_and_toggles(tmp_path: Path) -> None:
    svc = LinearService(db_path=tmp_path / "digest.db", mode="local")
    svc.seed_workspace()
    svc.create_issue(team="ENG", title="Draft ticket", dry_run=True)

    full = svc.export_digest(cycle="ENG-C12", include_staged=True)
    md = full["markdown"]
    assert "# Sprint Digest: Cycle 12 - Local Mirror & Analytics (ENG-C12)" in md
    assert "## Velocity Summary" in md
    assert "## Completed Highlights" in md
    assert "`ENG-101`" in md
    assert "## Blocked Items" in md
    assert "`ENG-104`" in md
    assert "## Carry-Over Watchlist" in md
    assert "## Pending Staged Dry-Run Operations" in md

    minimal = svc.export_digest(
        cycle="ENG-C12",
        include_blocked=False,
        include_carryover=False,
        include_staged=False,
    )
    assert "## Blocked Items" not in minimal["markdown"]
    assert "## Carry-Over Watchlist" not in minimal["markdown"]
    assert "## Pending Staged Dry-Run Operations" not in minimal["markdown"]
