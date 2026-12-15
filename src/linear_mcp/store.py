"""Local SQLite workspace mirror and dry-run staging store."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from linear_mcp.models import (
    COMPLETED_STATES,
    TERMINAL_STATES,
    Cycle,
    Issue,
    IssueFilter,
    StagedOperation,
    StateTransition,
    Team,
    normalize_state,
    utc_now_iso,
    validate_priority,
)

DEFAULT_DB_PATH = Path.home() / ".linear-mcp" / "workspace.db"

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS teams (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    remote_id TEXT
);

CREATE TABLE IF NOT EXISTS cycles (
    id TEXT PRIMARY KEY,
    team_key TEXT NOT NULL,
    number INTEGER NOT NULL,
    name TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    remote_id TEXT,
    FOREIGN KEY (team_key) REFERENCES teams(key) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS issues (
    identifier TEXT PRIMARY KEY,
    team_key TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'Todo',
    priority INTEGER NOT NULL DEFAULT 3,
    assignee TEXT,
    cycle_id TEXT,
    labels_json TEXT NOT NULL DEFAULT '[]',
    estimate REAL,
    blocked_by_json TEXT NOT NULL DEFAULT '[]',
    carried_over_from TEXT,
    remote_id TEXT,
    url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    source TEXT NOT NULL DEFAULT 'local',
    FOREIGN KEY (team_key) REFERENCES teams(key) ON DELETE CASCADE,
    FOREIGN KEY (cycle_id) REFERENCES cycles(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS state_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_identifier TEXT NOT NULL,
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    comment TEXT,
    changed_at TEXT NOT NULL,
    FOREIGN KEY (issue_identifier) REFERENCES issues(identifier) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS staged_operations (
    staged_id TEXT PRIMARY KEY,
    operation TEXT NOT NULL,
    target TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    preview_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_issues_team_state ON issues(team_key, state);
CREATE INDEX IF NOT EXISTS idx_issues_cycle ON issues(cycle_id);
CREATE INDEX IF NOT EXISTS idx_issues_assignee ON issues(assignee);
CREATE INDEX IF NOT EXISTS idx_history_issue ON state_history(issue_identifier);
"""


class LocalSQLiteStore:
    """SQLite-backed offline mirror and staging repository for Linear entities."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ------------------------------------------------------------------
    # Teams and Cycles
    # ------------------------------------------------------------------

    def upsert_team(self, team: Team) -> Team:
        key = team.key.strip().upper()
        if not key:
            raise ValueError("Team key cannot be empty.")
        normalized = Team(key=key, name=team.name.strip() or key, remote_id=team.remote_id)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO teams (key, name, remote_id)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    name = excluded.name,
                    remote_id = COALESCE(excluded.remote_id, teams.remote_id)
                """,
                (normalized.key, normalized.name, normalized.remote_id),
            )
        return normalized

    def ensure_team(self, team_key: str, name: str | None = None) -> Team:
        key = team_key.strip().upper()
        if not key:
            raise ValueError("Team key cannot be empty.")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT key, name, remote_id FROM teams WHERE key = ?", (key,)
            ).fetchone()
            if row is not None:
                return Team(key=row["key"], name=row["name"], remote_id=row["remote_id"])
            team = Team(key=key, name=name or key)
            conn.execute(
                "INSERT INTO teams (key, name, remote_id) VALUES (?, ?, ?)",
                (team.key, team.name, team.remote_id),
            )
            return team

    def list_teams(self) -> list[Team]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, name, remote_id FROM teams ORDER BY key").fetchall()
        return [Team(key=r["key"], name=r["name"], remote_id=r["remote_id"]) for r in rows]

    def upsert_cycle(self, cycle: Cycle) -> Cycle:
        team_key = cycle.team_key.strip().upper()
        self.ensure_team(team_key)
        normalized = Cycle(
            id=cycle.id.strip(),
            team_key=team_key,
            number=cycle.number,
            name=cycle.name.strip(),
            starts_at=cycle.starts_at,
            ends_at=cycle.ends_at,
            status=cycle.status.strip().lower(),
            remote_id=cycle.remote_id,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cycles (id, team_key, number, name, starts_at, ends_at, status, remote_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    team_key = excluded.team_key,
                    number = excluded.number,
                    name = excluded.name,
                    starts_at = excluded.starts_at,
                    ends_at = excluded.ends_at,
                    status = excluded.status,
                    remote_id = COALESCE(excluded.remote_id, cycles.remote_id)
                """,
                (
                    normalized.id,
                    normalized.team_key,
                    normalized.number,
                    normalized.name,
                    normalized.starts_at,
                    normalized.ends_at,
                    normalized.status,
                    normalized.remote_id,
                ),
            )
        return normalized

    def list_cycles(self, team_key: str | None = None) -> list[Cycle]:
        with self._connect() as conn:
            if team_key:
                rows = conn.execute(
                    """
                    SELECT id, team_key, number, name, starts_at, ends_at, status, remote_id
                    FROM cycles WHERE UPPER(team_key) = UPPER(?)
                    ORDER BY number DESC
                    """,
                    (team_key.strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, team_key, number, name, starts_at, ends_at, status, remote_id
                    FROM cycles ORDER BY team_key, number DESC
                    """
                ).fetchall()
        return [
            Cycle(
                id=r["id"],
                team_key=r["team_key"],
                number=r["number"],
                name=r["name"],
                starts_at=r["starts_at"],
                ends_at=r["ends_at"],
                status=r["status"],
                remote_id=r["remote_id"],
            )
            for r in rows
        ]

    def resolve_cycle(self, cycle_ref: str | None, team_key: str | None = None) -> Cycle | None:
        """Resolve a cycle by id, name, or number; if omitted, pick active then latest cycle."""
        cycles = self.list_cycles(team_key=team_key)
        if not cycles:
            return None
        if cycle_ref is None or not cycle_ref.strip():
            for c in cycles:
                if c.status == "active":
                    return c
            return cycles[0]

        needle = cycle_ref.strip().lower()
        for c in cycles:
            if c.id.lower() == needle or c.name.lower() == needle:
                return c
        if needle.isdigit():
            target_num = int(needle)
            for c in cycles:
                if c.number == target_num:
                    return c
        # Partial match fallback on name
        for c in cycles:
            if needle in c.name.lower():
                return c
        return None

    # ------------------------------------------------------------------
    # Issues
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_issue(row: sqlite3.Row) -> Issue:
        return Issue(
            identifier=row["identifier"],
            team_key=row["team_key"],
            title=row["title"],
            description=row["description"],
            state=row["state"],
            priority=row["priority"],
            assignee=row["assignee"],
            cycle_id=row["cycle_id"],
            labels=json.loads(row["labels_json"]),
            estimate=row["estimate"],
            blocked_by=json.loads(row["blocked_by_json"]),
            carried_over_from=row["carried_over_from"],
            remote_id=row["remote_id"],
            url=row["url"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            source=row["source"],
        )

    def next_identifier(self, team_key: str, *, dry_run: bool = False) -> str:
        """Generate the next sequential issue identifier for a team."""
        key = team_key.strip().upper()
        if dry_run:
            with self._connect() as conn:
                count = conn.execute(
                    "SELECT COUNT(*) AS c FROM staged_operations WHERE operation = 'create_issue'"
                ).fetchone()["c"]
            return f"{key}-DRY-{count + 1:03d}"

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT identifier FROM issues WHERE UPPER(team_key) = ?",
                (key,),
            ).fetchall()
        max_num = 0
        prefix = f"{key}-"
        for row in rows:
            ident = row["identifier"]
            if ident.startswith(prefix):
                suffix = ident[len(prefix) :]
                if suffix.isdigit():
                    max_num = max(max_num, int(suffix))
        return f"{key}-{max_num + 1}"

    def upsert_issue(self, issue: Issue) -> Issue:
        team_key = issue.team_key.strip().upper()
        self.ensure_team(team_key)
        state = normalize_state(issue.state)
        priority = validate_priority(issue.priority)
        now = utc_now_iso()
        completed_at = issue.completed_at
        if state in COMPLETED_STATES and not completed_at:
            completed_at = now
        elif state not in COMPLETED_STATES:
            completed_at = None

        normalized = Issue(
            identifier=issue.identifier.strip().upper(),
            team_key=team_key,
            title=issue.title.strip(),
            description=issue.description,
            state=state,
            priority=priority,
            assignee=issue.assignee.strip() if issue.assignee else None,
            cycle_id=issue.cycle_id,
            labels=[lbl.strip() for lbl in issue.labels if lbl.strip()],
            estimate=issue.estimate,
            blocked_by=[b.strip().upper() for b in issue.blocked_by if b.strip()],
            carried_over_from=issue.carried_over_from,
            remote_id=issue.remote_id,
            url=issue.url,
            created_at=issue.created_at or now,
            updated_at=issue.updated_at or now,
            completed_at=completed_at,
            source=issue.source,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO issues (
                    identifier, team_key, title, description, state, priority,
                    assignee, cycle_id, labels_json, estimate, blocked_by_json,
                    carried_over_from, remote_id, url, created_at, updated_at,
                    completed_at, source
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(identifier) DO UPDATE SET
                    team_key = excluded.team_key,
                    title = excluded.title,
                    description = excluded.description,
                    state = excluded.state,
                    priority = excluded.priority,
                    assignee = excluded.assignee,
                    cycle_id = excluded.cycle_id,
                    labels_json = excluded.labels_json,
                    estimate = excluded.estimate,
                    blocked_by_json = excluded.blocked_by_json,
                    carried_over_from = excluded.carried_over_from,
                    remote_id = COALESCE(excluded.remote_id, issues.remote_id),
                    url = COALESCE(excluded.url, issues.url),
                    updated_at = excluded.updated_at,
                    completed_at = excluded.completed_at,
                    source = excluded.source
                """,
                (
                    normalized.identifier,
                    normalized.team_key,
                    normalized.title,
                    normalized.description,
                    normalized.state,
                    normalized.priority,
                    normalized.assignee,
                    normalized.cycle_id,
                    json.dumps(normalized.labels),
                    normalized.estimate,
                    json.dumps(normalized.blocked_by),
                    normalized.carried_over_from,
                    normalized.remote_id,
                    normalized.url,
                    normalized.created_at,
                    normalized.updated_at,
                    normalized.completed_at,
                    normalized.source,
                ),
            )
        return normalized

    def get_issue(self, identifier: str) -> Issue | None:
        key = identifier.strip()
        if not key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM issues
                WHERE UPPER(identifier) = UPPER(?) OR remote_id = ?
                """,
                (key, key),
            ).fetchone()
        return self._row_to_issue(row) if row is not None else None

    def get_state_history(self, identifier: str) -> list[StateTransition]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, issue_identifier, from_state, to_state, comment, changed_at
                FROM state_history
                WHERE UPPER(issue_identifier) = UPPER(?)
                ORDER BY id ASC
                """,
                (identifier.strip(),),
            ).fetchall()
        return [
            StateTransition(
                id=r["id"],
                issue_identifier=r["issue_identifier"],
                from_state=r["from_state"],
                to_state=r["to_state"],
                comment=r["comment"],
                changed_at=r["changed_at"],
            )
            for r in rows
        ]

    def update_issue_state(
        self,
        identifier: str,
        new_state: str,
        *,
        comment: str | None = None,
    ) -> tuple[Issue, StateTransition]:
        issue = self.get_issue(identifier)
        if issue is None:
            raise KeyError(f"Issue not found: {identifier}")
        target_state = normalize_state(new_state)
        now = utc_now_iso()
        completed_at = now if target_state in COMPLETED_STATES else None
        if target_state in COMPLETED_STATES and issue.completed_at:
            completed_at = issue.completed_at

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE issues
                SET state = ?, updated_at = ?, completed_at = ?
                WHERE identifier = ?
                """,
                (target_state, now, completed_at, issue.identifier),
            )
            cur = conn.execute(
                """
                INSERT INTO state_history (issue_identifier, from_state, to_state, comment, changed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (issue.identifier, issue.state, target_state, comment, now),
            )
            transition_id = int(cur.lastrowid or 0)

        updated = self.get_issue(issue.identifier)
        assert updated is not None
        transition = StateTransition(
            id=transition_id,
            issue_identifier=issue.identifier,
            from_state=issue.state,
            to_state=target_state,
            comment=comment,
            changed_at=now,
        )
        return updated, transition

    def list_issues(self, flt: IssueFilter | None = None) -> list[Issue]:
        f = flt or IssueFilter()
        clauses: list[str] = []
        params: list[Any] = []

        if f.team:
            clauses.append("UPPER(team_key) = UPPER(?)")
            params.append(f.team.strip())
        if f.state:
            clauses.append("LOWER(state) = LOWER(?)")
            params.append(normalize_state(f.state))
        if f.assignee:
            clauses.append("LOWER(COALESCE(assignee, '')) = LOWER(?)")
            params.append(f.assignee.strip())
        if f.cycle:
            resolved = self.resolve_cycle(f.cycle, team_key=f.team)
            cycle_id = resolved.id if resolved is not None else f.cycle.strip()
            clauses.append("cycle_id = ?")
            params.append(cycle_id)
        if f.priority is not None:
            clauses.append("priority = ?")
            params.append(validate_priority(f.priority))
        if f.search:
            clauses.append(
                "(LOWER(title) LIKE ? OR LOWER(description) LIKE ? OR LOWER(identifier) LIKE ?)"
            )
            pattern = f"%{f.search.strip().lower()}%"
            params.extend([pattern, pattern, pattern])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM issues {where} ORDER BY priority ASC, updated_at DESC, identifier ASC"

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        issues = [self._row_to_issue(r) for r in rows]

        if f.label:
            needle = f.label.strip().lower()
            issues = [i for i in issues if any(lbl.lower() == needle for lbl in i.labels)]

        if f.blocked_only:
            all_states = self.get_issue_state_map()
            issues = [i for i in issues if self.is_issue_blocked(i, all_states)]

        if f.include_staged:
            for op in self.list_staged(operation="create_issue"):
                preview = op.preview
                staged_issue = Issue(
                    identifier=str(preview.get("identifier", op.staged_id)),
                    team_key=str(preview.get("team_key", "")),
                    title=str(preview.get("title", "")),
                    description=str(preview.get("description", "")),
                    state=str(preview.get("state", "Todo")),
                    priority=int(preview.get("priority", 3)),
                    assignee=preview.get("assignee"),
                    cycle_id=preview.get("cycle_id"),
                    labels=list(preview.get("labels", [])),
                    estimate=preview.get("estimate"),
                    blocked_by=list(preview.get("blocked_by", [])),
                    created_at=op.created_at,
                    updated_at=op.created_at,
                    source="staged",
                )
                if f.team and staged_issue.team_key.upper() != f.team.strip().upper():
                    continue
                if f.state and staged_issue.state.lower() != normalize_state(f.state).lower():
                    continue
                issues.append(staged_issue)

        limit = max(1, min(f.limit, 500))
        return issues[:limit]

    def get_issue_state_map(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT identifier, state FROM issues").fetchall()
        return {r["identifier"].upper(): r["state"] for r in rows}

    @staticmethod
    def is_issue_blocked(issue: Issue, state_map: dict[str, str]) -> bool:
        if issue.state in TERMINAL_STATES:
            return False
        if issue.state == "Blocked":
            return True
        if any(lbl.lower() == "blocked" for lbl in issue.labels):
            return True
        for dep in issue.blocked_by:
            dep_state = state_map.get(dep.upper())
            if dep_state is None or dep_state not in COMPLETED_STATES:
                return True
        return False

    # ------------------------------------------------------------------
    # Staged dry-run operations
    # ------------------------------------------------------------------

    def record_staged_operation(
        self,
        operation: str,
        target: str,
        payload: dict[str, Any],
        preview: dict[str, Any],
    ) -> StagedOperation:
        now = utc_now_iso()
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) AS c FROM staged_operations").fetchone()["c"]
            staged_id = f"STAGE-{count + 1:04d}"
            while (
                conn.execute(
                    "SELECT 1 FROM staged_operations WHERE staged_id = ?", (staged_id,)
                ).fetchone()
                is not None
            ):
                count += 1
                staged_id = f"STAGE-{count + 1:04d}"
            conn.execute(
                """
                INSERT INTO staged_operations (
                    staged_id, operation, target, payload_json, preview_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (staged_id, operation, target, json.dumps(payload), json.dumps(preview), now),
            )
        return StagedOperation(
            staged_id=staged_id,
            operation=operation,
            target=target,
            payload=payload,
            preview=preview,
            created_at=now,
        )

    def list_staged(self, operation: str | None = None) -> list[StagedOperation]:
        with self._connect() as conn:
            if operation:
                rows = conn.execute(
                    """
                    SELECT staged_id, operation, target, payload_json, preview_json, created_at
                    FROM staged_operations WHERE operation = ?
                    ORDER BY created_at DESC, staged_id DESC
                    """,
                    (operation,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT staged_id, operation, target, payload_json, preview_json, created_at
                    FROM staged_operations
                    ORDER BY created_at DESC, staged_id DESC
                    """
                ).fetchall()
        return [
            StagedOperation(
                staged_id=r["staged_id"],
                operation=r["operation"],
                target=r["target"],
                payload=json.loads(r["payload_json"]),
                preview=json.loads(r["preview_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def clear_staged(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM staged_operations")
            return cur.rowcount

    def set_sync_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_meta (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, value, utc_now_iso()),
            )

    def get_sync_meta(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM sync_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row is not None else None

    # ------------------------------------------------------------------
    # Sample seed data for offline triage & testing
    # ------------------------------------------------------------------

    def seed_sample_data(self) -> dict[str, int]:
        """Populate a realistic local engineering workspace for offline triage."""
        teams = [
            Team(key="ENG", name="Core Engineering"),
            Team(key="OPS", name="Infrastructure & Reliability"),
        ]
        for team in teams:
            self.upsert_team(team)

        cycles = [
            Cycle(
                id="ENG-C11",
                team_key="ENG",
                number=11,
                name="Cycle 11 - API Hardening",
                starts_at="2026-11-16T00:00:00Z",
                ends_at="2026-11-30T00:00:00Z",
                status="completed",
            ),
            Cycle(
                id="ENG-C12",
                team_key="ENG",
                number=12,
                name="Cycle 12 - Local Mirror & Analytics",
                starts_at="2026-12-01T00:00:00Z",
                ends_at="2026-12-15T00:00:00Z",
                status="active",
            ),
            Cycle(
                id="OPS-C4",
                team_key="OPS",
                number=4,
                name="Cycle 4 - CI Observability",
                starts_at="2026-12-01T00:00:00Z",
                ends_at="2026-12-15T00:00:00Z",
                status="active",
            ),
        ]
        for cycle in cycles:
            self.upsert_cycle(cycle)

        issues = [
            Issue(
                identifier="ENG-101",
                team_key="ENG",
                title="Add SQLite WAL mode and index coverage for mirror queries",
                description="Enable WAL journaling and composite indexes for team/state filters.",
                state="Done",
                priority=2,
                assignee="nina",
                cycle_id="ENG-C12",
                labels=["storage", "performance"],
                estimate=3.0,
                created_at="2026-12-01T09:00:00Z",
                updated_at="2026-12-03T15:00:00Z",
                completed_at="2026-12-03T15:00:00Z",
            ),
            Issue(
                identifier="ENG-102",
                team_key="ENG",
                title="Implement dry-run staging queue for issue mutations",
                description="Stage create_issue and update_state mutations locally before live writes.",
                state="Done",
                priority=1,
                assignee="omar",
                cycle_id="ENG-C12",
                labels=["mcp", "safety"],
                estimate=5.0,
                created_at="2026-12-01T10:30:00Z",
                updated_at="2026-12-05T16:30:00Z",
                completed_at="2026-12-05T16:30:00Z",
            ),
            Issue(
                identifier="ENG-103",
                team_key="ENG",
                title="Migrate GraphQL pagination to cursor-based batching",
                description="Avoid dropping issues on workspaces with more than 100 active tickets.",
                state="In Progress",
                priority=2,
                assignee="nina",
                cycle_id="ENG-C12",
                labels=["graphql", "sync"],
                estimate=3.0,
                carried_over_from="ENG-C11",
                created_at="2026-11-24T11:00:00Z",
                updated_at="2026-12-10T12:00:00Z",
            ),
            Issue(
                identifier="ENG-104",
                team_key="ENG",
                title="Rotate webhook signing keys for Linear sync worker",
                description="Waiting on security review of key storage path in OPS-21.",
                state="Blocked",
                priority=1,
                assignee="priya",
                cycle_id="ENG-C12",
                labels=["security", "blocked"],
                estimate=2.0,
                blocked_by=["OPS-21"],
                carried_over_from="ENG-C11",
                created_at="2026-11-26T08:00:00Z",
                updated_at="2026-12-11T09:00:00Z",
            ),
            Issue(
                identifier="ENG-105",
                team_key="ENG",
                title="Generate Markdown sprint digest with carry-over metrics",
                description="Export weekly digest summarizing completed, blocked, and carried-over items.",
                state="In Review",
                priority=3,
                assignee="omar",
                cycle_id="ENG-C12",
                labels=["analytics", "cli"],
                estimate=2.0,
                created_at="2026-12-04T14:00:00Z",
                updated_at="2026-12-12T17:00:00Z",
            ),
            Issue(
                identifier="ENG-106",
                team_key="ENG",
                title="Document offline triage workflow for release engineers",
                description="Add CLI examples for local-only mode and dry-run staging.",
                state="Todo",
                priority=4,
                assignee="priya",
                cycle_id="ENG-C12",
                labels=["docs"],
                estimate=1.0,
                created_at="2026-12-06T09:00:00Z",
                updated_at="2026-12-06T09:00:00Z",
            ),
            Issue(
                identifier="OPS-21",
                team_key="OPS",
                title="Provision KMS envelope encryption for webhook secrets",
                description="Required before ENG-104 can roll out automated key rotation.",
                state="In Progress",
                priority=1,
                assignee="devon",
                cycle_id="OPS-C4",
                labels=["security", "infra"],
                estimate=3.0,
                created_at="2026-12-02T10:00:00Z",
                updated_at="2026-12-12T11:00:00Z",
            ),
        ]
        for issue in issues:
            self.upsert_issue(issue)

        return {"teams": len(teams), "cycles": len(cycles), "issues": len(issues)}
