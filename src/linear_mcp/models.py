"""Domain models and validation helpers for linear_mcp."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

PRIORITY_LABELS: dict[int, str] = {
    0: "No priority",
    1: "Urgent",
    2: "High",
    3: "Medium",
    4: "Low",
}

CANONICAL_STATES: tuple[str, ...] = (
    "Backlog",
    "Todo",
    "In Progress",
    "In Review",
    "Blocked",
    "Done",
    "Canceled",
)

STATE_ALIASES: dict[str, str] = {
    "backlog": "Backlog",
    "triage": "Backlog",
    "todo": "Todo",
    "to do": "Todo",
    "unstarted": "Todo",
    "in progress": "In Progress",
    "in_progress": "In Progress",
    "started": "In Progress",
    "doing": "In Progress",
    "in review": "In Review",
    "in_review": "In Review",
    "review": "In Review",
    "blocked": "Blocked",
    "on hold": "Blocked",
    "done": "Done",
    "completed": "Done",
    "complete": "Done",
    "closed": "Done",
    "canceled": "Canceled",
    "cancelled": "Canceled",
    "duplicate": "Canceled",
}

COMPLETED_STATES: frozenset[str] = frozenset({"Done"})
TERMINAL_STATES: frozenset[str] = frozenset({"Done", "Canceled"})
ACTIVE_STATES: frozenset[str] = frozenset({"In Progress", "In Review"})


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with second precision."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 date or datetime string into an aware UTC datetime."""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_state(state: str) -> str:
    """Normalize a workflow state name to canonical casing."""
    cleaned = state.strip()
    if not cleaned:
        raise ValueError("State cannot be empty.")
    canonical = STATE_ALIASES.get(cleaned.lower())
    if canonical is not None:
        return canonical
    # Accept exact canonical match or preserve custom team workflow state if non-empty
    return cleaned


def validate_priority(priority: int) -> int:
    """Validate Linear priority integer (0=None, 1=Urgent, 2=High, 3=Medium, 4=Low)."""
    if isinstance(priority, bool) or not isinstance(priority, int):
        raise ValueError("Priority must be an integer between 0 and 4.")
    if priority < 0 or priority > 4:
        raise ValueError(f"Priority must be between 0 and 4, got {priority}.")
    return priority


def priority_label(priority: int) -> str:
    """Return human-readable label for a Linear priority integer."""
    return PRIORITY_LABELS.get(priority, "Unknown")


@dataclass(slots=True)
class Team:
    """Represents a Linear team."""

    key: str
    name: str
    remote_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Cycle:
    """Represents a Linear sprint/cycle."""

    id: str
    team_key: str
    number: int
    name: str
    starts_at: str
    ends_at: str
    status: str = "active"  # upcoming | active | completed
    remote_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class StateTransition:
    """Audit record for an issue state change."""

    id: int
    issue_identifier: str
    from_state: str
    to_state: str
    comment: str | None
    changed_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Issue:
    """Represents a Linear issue stored in the local SQLite mirror or fetched live."""

    identifier: str
    team_key: str
    title: str
    description: str = ""
    state: str = "Todo"
    priority: int = 3
    assignee: str | None = None
    cycle_id: str | None = None
    labels: list[str] = field(default_factory=list)
    estimate: float | None = None
    blocked_by: list[str] = field(default_factory=list)
    carried_over_from: str | None = None
    remote_id: str | None = None
    url: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    completed_at: str | None = None
    source: str = "local"  # local | live | staged

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["priority_label"] = priority_label(self.priority)
        return data


@dataclass(slots=True)
class StagedOperation:
    """Represents a dry-run mutation staged locally without modifying live Linear."""

    staged_id: str
    operation: str  # create_issue | update_state
    target: str
    payload: dict[str, Any]
    preview: dict[str, Any]
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class IssueFilter:
    """Filter criteria for listing issues."""

    team: str | None = None
    state: str | None = None
    assignee: str | None = None
    cycle: str | None = None
    label: str | None = None
    priority: int | None = None
    blocked_only: bool = False
    search: str | None = None
    limit: int = 50
    include_staged: bool = False


@dataclass(slots=True)
class CycleVelocityReport:
    """Computed velocity, carry-over, and blocker metrics for a cycle."""

    cycle_id: str
    cycle_name: str
    team_key: str
    starts_at: str
    ends_at: str
    status: str
    total_issues: int
    completed_issues: int
    in_progress_issues: int
    todo_issues: int
    blocked_issues_count: int
    canceled_issues: int
    completion_rate_pct: float
    total_points: float
    completed_points: float
    points_completion_rate_pct: float
    carry_over_count: int
    carry_over_points: float
    carry_over_items: list[dict[str, Any]]
    blocked_items: list[dict[str, Any]]
    state_breakdown: dict[str, int]
    priority_breakdown: dict[str, int]
    assignee_breakdown: dict[str, dict[str, Any]]
    avg_cycle_time_hours: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
