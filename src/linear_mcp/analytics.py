"""Cycle velocity analytics and Markdown sprint digest generation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from linear_mcp.models import (
    ACTIVE_STATES,
    COMPLETED_STATES,
    TERMINAL_STATES,
    Cycle,
    CycleVelocityReport,
    Issue,
    StagedOperation,
    parse_iso_datetime,
    priority_label,
)


def _blocker_reasons(issue: Issue, state_map: dict[str, str]) -> list[str]:
    """Return human-readable reasons why an issue is currently blocked."""
    if issue.state in TERMINAL_STATES:
        return []
    reasons: list[str] = []
    if issue.state == "Blocked":
        reasons.append("state=Blocked")
    if any(lbl.lower() == "blocked" for lbl in issue.labels):
        reasons.append("label=blocked")
    unresolved: list[str] = []
    for dep in issue.blocked_by:
        dep_state = state_map.get(dep.upper())
        if dep_state is None:
            unresolved.append(f"{dep} (unknown)")
        elif dep_state not in COMPLETED_STATES:
            unresolved.append(f"{dep} ({dep_state})")
    if unresolved:
        reasons.append("depends on " + ", ".join(unresolved))
    return reasons


def compute_cycle_velocity(
    cycle: Cycle,
    issues: list[Issue],
    all_issue_states: dict[str, str],
    *,
    now: datetime | None = None,
) -> CycleVelocityReport:
    """Compute completion rates, carry-over items, blockers, and cycle time."""
    reference_now = now or datetime.now(timezone.utc)
    cycle_end = parse_iso_datetime(cycle.ends_at)
    cycle_past_due = cycle.status == "completed" or (
        cycle_end is not None and reference_now > cycle_end
    )

    total_issues = len(issues)
    completed_issues = 0
    in_progress_issues = 0
    todo_issues = 0
    canceled_issues = 0

    total_points = 0.0
    completed_points = 0.0
    carry_over_points = 0.0

    carry_over_items: list[dict[str, Any]] = []
    blocked_items: list[dict[str, Any]] = []
    state_breakdown: dict[str, int] = {}
    priority_breakdown: dict[str, int] = {}
    assignee_breakdown: dict[str, dict[str, Any]] = {}
    cycle_times_hours: list[float] = []

    for issue in issues:
        pts = float(issue.estimate) if issue.estimate is not None else 0.0
        state_breakdown[issue.state] = state_breakdown.get(issue.state, 0) + 1
        p_label = priority_label(issue.priority)
        priority_breakdown[p_label] = priority_breakdown.get(p_label, 0) + 1

        owner = issue.assignee or "Unassigned"
        if owner not in assignee_breakdown:
            assignee_breakdown[owner] = {
                "total": 0,
                "completed": 0,
                "points": 0.0,
                "completed_points": 0.0,
            }
        assignee_breakdown[owner]["total"] += 1
        assignee_breakdown[owner]["points"] += pts

        if issue.state == "Canceled":
            canceled_issues += 1
        elif issue.state in COMPLETED_STATES:
            completed_issues += 1
            total_points += pts
            completed_points += pts
            assignee_breakdown[owner]["completed"] += 1
            assignee_breakdown[owner]["completed_points"] += pts

            created_dt = parse_iso_datetime(issue.created_at)
            completed_dt = parse_iso_datetime(issue.completed_at)
            if created_dt is not None and completed_dt is not None and completed_dt >= created_dt:
                delta_hours = (completed_dt - created_dt).total_seconds() / 3600.0
                cycle_times_hours.append(delta_hours)
        else:
            total_points += pts
            if issue.state in ACTIVE_STATES:
                in_progress_issues += 1
            elif issue.state != "Blocked":
                todo_issues += 1

        # Blocker analysis
        reasons = _blocker_reasons(issue, all_issue_states)
        if reasons:
            blocked_items.append(
                {
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "state": issue.state,
                    "assignee": issue.assignee,
                    "priority": issue.priority,
                    "priority_label": p_label,
                    "blocked_by": list(issue.blocked_by),
                    "reasons": reasons,
                }
            )

        # Carry-over analysis:
        # 1) Explicitly carried over from a previous cycle (and still active or carried into this cycle),
        # 2) Or still unfinished after the cycle window has ended / completed.
        is_carry_over = False
        carry_reason = ""
        if issue.carried_over_from:
            is_carry_over = True
            carry_reason = f"carried over from {issue.carried_over_from}"
        elif cycle_past_due and issue.state not in TERMINAL_STATES:
            is_carry_over = True
            carry_reason = "unfinished past cycle end"

        if is_carry_over:
            carry_over_points += pts
            carry_over_items.append(
                {
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "state": issue.state,
                    "assignee": issue.assignee,
                    "estimate": issue.estimate,
                    "carried_over_from": issue.carried_over_from,
                    "reason": carry_reason,
                }
            )

    eligible_issues = total_issues - canceled_issues
    completion_rate_pct = (
        round((completed_issues / eligible_issues) * 100.0, 1) if eligible_issues > 0 else 0.0
    )
    points_completion_rate_pct = (
        round((completed_points / total_points) * 100.0, 1) if total_points > 0 else 0.0
    )
    avg_cycle_time_hours = (
        round(sum(cycle_times_hours) / len(cycle_times_hours), 2) if cycle_times_hours else None
    )

    return CycleVelocityReport(
        cycle_id=cycle.id,
        cycle_name=cycle.name,
        team_key=cycle.team_key,
        starts_at=cycle.starts_at,
        ends_at=cycle.ends_at,
        status=cycle.status,
        total_issues=total_issues,
        completed_issues=completed_issues,
        in_progress_issues=in_progress_issues,
        todo_issues=todo_issues,
        blocked_issues_count=len(blocked_items),
        canceled_issues=canceled_issues,
        completion_rate_pct=completion_rate_pct,
        total_points=round(total_points, 2),
        completed_points=round(completed_points, 2),
        points_completion_rate_pct=points_completion_rate_pct,
        carry_over_count=len(carry_over_items),
        carry_over_points=round(carry_over_points, 2),
        carry_over_items=carry_over_items,
        blocked_items=blocked_items,
        state_breakdown=dict(sorted(state_breakdown.items())),
        priority_breakdown=dict(sorted(priority_breakdown.items())),
        assignee_breakdown=dict(sorted(assignee_breakdown.items())),
        avg_cycle_time_hours=avg_cycle_time_hours,
    )


def render_markdown_digest(
    report: CycleVelocityReport,
    issues: list[Issue],
    *,
    include_blocked: bool = True,
    include_carryover: bool = True,
    staged_operations: list[StagedOperation] | None = None,
) -> str:
    """Render a structured Markdown sprint summary from a velocity report and issue list."""
    start_date = report.starts_at[:10]
    end_date = report.ends_at[:10]

    lines: list[str] = [
        f"# Sprint Digest: {report.cycle_name} ({report.cycle_id})",
        "",
        f"- Team: `{report.team_key}`",
        f"- Window: `{start_date}` to `{end_date}`",
        f"- Status: `{report.status}`",
        "",
        "## Velocity Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Issues Completed | {report.completed_issues} / {report.total_issues - report.canceled_issues} ({report.completion_rate_pct}%) |",
        f"| Story Points Completed | {report.completed_points:g} / {report.total_points:g} ({report.points_completion_rate_pct}%) |",
        f"| In Progress / Review | {report.in_progress_issues} |",
        f"| Todo / Backlog | {report.todo_issues} |",
        f"| Blocked Items | {report.blocked_issues_count} |",
        f"| Carry-Over Items | {report.carry_over_count} ({report.carry_over_points:g} pts) |",
    ]
    if report.avg_cycle_time_hours is not None:
        lines.append(f"| Average Cycle Time | {report.avg_cycle_time_hours} hours |")

    completed = [i for i in issues if i.state in COMPLETED_STATES]
    active = [i for i in issues if i.state in ACTIVE_STATES]

    lines.extend(["", "## Completed Highlights", ""])
    if completed:
        for item in completed:
            owner = f" (@{item.assignee})" if item.assignee else ""
            pts = f" [{item.estimate:g} pts]" if item.estimate is not None else ""
            lines.append(f"- `{item.identifier}` {item.title}{owner}{pts}")
    else:
        lines.append("- No completed issues recorded in this cycle yet.")

    lines.extend(["", "## Active Work", ""])
    if active:
        for item in active:
            owner = f" (@{item.assignee})" if item.assignee else ""
            lines.append(f"- `{item.identifier}` [{item.state}] {item.title}{owner}")
    else:
        lines.append("- No issues currently in progress or review.")

    if include_blocked:
        lines.extend(["", "## Blocked Items", ""])
        if report.blocked_items:
            for item in report.blocked_items:
                owner = f" (@{item['assignee']})" if item.get("assignee") else ""
                reason_text = "; ".join(item["reasons"])
                lines.append(
                    f"- `{item['identifier']}` [{item['priority_label']}] {item['title']}{owner} - {reason_text}"
                )
        else:
            lines.append("- None.")

    if include_carryover:
        lines.extend(["", "## Carry-Over Watchlist", ""])
        if report.carry_over_items:
            for item in report.carry_over_items:
                owner = f" (@{item['assignee']})" if item.get("assignee") else ""
                lines.append(
                    f"- `{item['identifier']}` [{item['state']}] {item['title']}{owner} - {item['reason']}"
                )
        else:
            lines.append("- None.")

    if staged_operations:
        lines.extend(["", "## Pending Staged Dry-Run Operations", ""])
        for op in staged_operations:
            lines.append(f"- `{op.staged_id}` `{op.operation}` on `{op.target}` ({op.created_at})")

    lines.append("")
    return "\n".join(lines)
