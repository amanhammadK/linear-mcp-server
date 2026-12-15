"""Unified Linear service orchestrating live GraphQL API and local SQLite mirror."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from linear_mcp.analytics import compute_cycle_velocity, render_markdown_digest
from linear_mcp.graphql_client import LinearAPIError, LinearGraphQLClient
from linear_mcp.models import (
    Cycle,
    Issue,
    IssueFilter,
    StagedOperation,
    normalize_state,
    utc_now_iso,
    validate_priority,
)
from linear_mcp.store import LocalSQLiteStore

VALID_MODES: frozenset[str] = frozenset({"auto", "local", "live"})


class LinearService:
    """Facade providing live GraphQL and local-first SQLite operations."""

    def __init__(
        self,
        store: LocalSQLiteStore | None = None,
        *,
        db_path: str | Path | None = None,
        api_key: str | None = None,
        mode: str = "auto",
        client: LinearGraphQLClient | None = None,
    ) -> None:
        normalized_mode = mode.strip().lower()
        if normalized_mode not in VALID_MODES:
            raise ValueError(f"Mode must be one of {sorted(VALID_MODES)}, got {mode!r}.")

        self.store = store if store is not None else LocalSQLiteStore(db_path=db_path)
        self.mode = normalized_mode

        resolved_key = api_key if api_key is not None else os.environ.get("LINEAR_API_KEY", "")
        if client is not None:
            self.client: LinearGraphQLClient | None = client
        elif resolved_key.strip() and self.mode != "local":
            self.client = LinearGraphQLClient(resolved_key.strip())
        else:
            self.client = None

        if self.mode == "live" and self.client is None:
            raise ValueError("Live mode requires LINEAR_API_KEY to be configured.")

        self._team_state_ids: dict[str, dict[str, str]] = {}

    @property
    def is_live_enabled(self) -> bool:
        return self.mode != "local" and self.client is not None

    def _ensure_remote_metadata(self) -> None:
        if self.client is None:
            return
        teams, cycles, state_ids = self.client.fetch_teams_and_cycles()
        for team in teams:
            self.store.upsert_team(team)
        for cycle in cycles:
            self.store.upsert_cycle(cycle)
        self._team_state_ids = state_ids

    # ------------------------------------------------------------------
    # Workspace management
    # ------------------------------------------------------------------

    def seed_workspace(self) -> dict[str, Any]:
        counts = self.store.seed_sample_data()
        return {
            "db_path": str(self.store.db_path),
            "seeded": counts,
        }

    def sync_from_live(self, *, team: str | None = None, limit: int = 100) -> dict[str, Any]:
        if self.client is None:
            raise LinearAPIError("Cannot sync from live Linear API without LINEAR_API_KEY.")
        teams, cycles, state_ids = self.client.fetch_teams_and_cycles()
        for t in teams:
            self.store.upsert_team(t)
        for c in cycles:
            self.store.upsert_cycle(c)
        self._team_state_ids = state_ids

        issues = self.client.list_issues(team_key=team, limit=limit)
        for issue in issues:
            self.store.upsert_issue(issue)
        self.store.set_sync_meta("last_sync_at", utc_now_iso())

        return {
            "synced_teams": len(teams),
            "synced_cycles": len(cycles),
            "synced_issues": len(issues),
            "db_path": str(self.store.db_path),
        }

    def list_staged(self) -> list[dict[str, Any]]:
        return [op.to_dict() for op in self.store.list_staged()]

    def clear_staged(self) -> dict[str, int]:
        return {"cleared": self.store.clear_staged()}

    # ------------------------------------------------------------------
    # Core Tool 1: list_issues
    # ------------------------------------------------------------------

    def list_issues(
        self,
        *,
        team: str | None = None,
        state: str | None = None,
        assignee: str | None = None,
        cycle: str | None = None,
        label: str | None = None,
        priority: int | None = None,
        blocked_only: bool = False,
        search: str | None = None,
        limit: int = 50,
        include_staged: bool = False,
        refresh: bool = False,
    ) -> dict[str, Any]:
        source = "local_cache"
        sync_warning: str | None = None

        if self.is_live_enabled and (refresh or self.mode == "live"):
            assert self.client is not None
            try:
                live_issues = self.client.list_issues(team_key=team, state=state, limit=limit)
                for issue in live_issues:
                    self.store.upsert_issue(issue)
                self.store.set_sync_meta("last_sync_at", utc_now_iso())
                source = "live_mirrored"
            except LinearAPIError as exc:
                if self.mode == "live":
                    raise
                sync_warning = f"Live fetch failed; fell back to local mirror ({exc})."

        flt = IssueFilter(
            team=team,
            state=state,
            assignee=assignee,
            cycle=cycle,
            label=label,
            priority=priority,
            blocked_only=blocked_only,
            search=search,
            limit=limit,
            include_staged=include_staged,
        )
        issues = self.store.list_issues(flt)
        result: dict[str, Any] = {
            "mode": self.mode,
            "source": source,
            "count": len(issues),
            "issues": [issue.to_dict() for issue in issues],
        }
        if sync_warning:
            result["warning"] = sync_warning
        return result

    # ------------------------------------------------------------------
    # Core Tool 2: get_issue
    # ------------------------------------------------------------------

    def get_issue(self, identifier: str, *, refresh: bool = False) -> dict[str, Any]:
        cleaned = identifier.strip()
        if not cleaned:
            raise ValueError("Issue identifier cannot be empty.")

        issue: Issue | None = None
        source = "local_cache"

        if self.is_live_enabled and (refresh or self.mode == "live"):
            assert self.client is not None
            live_issue = self.client.get_issue(cleaned)
            if live_issue is not None:
                issue = self.store.upsert_issue(live_issue)
                source = "live_mirrored"

        if issue is None:
            issue = self.store.get_issue(cleaned)

        if issue is None and self.is_live_enabled and not refresh:
            assert self.client is not None
            live_issue = self.client.get_issue(cleaned)
            if live_issue is not None:
                issue = self.store.upsert_issue(live_issue)
                source = "live_mirrored"

        if issue is None:
            raise KeyError(f"Issue not found: {cleaned}")

        state_map = self.store.get_issue_state_map()
        history = self.store.get_state_history(issue.identifier)
        cycle_obj = (
            self.store.resolve_cycle(issue.cycle_id, team_key=issue.team_key)
            if issue.cycle_id
            else None
        )

        return {
            "source": source,
            "issue": issue.to_dict(),
            "is_blocked": self.store.is_issue_blocked(issue, state_map),
            "cycle": cycle_obj.to_dict() if cycle_obj else None,
            "state_history": [h.to_dict() for h in history],
        }

    # ------------------------------------------------------------------
    # Core Tool 3: create_issue (with dry-run staging)
    # ------------------------------------------------------------------

    def create_issue(
        self,
        *,
        team: str,
        title: str,
        description: str = "",
        priority: int = 3,
        state: str = "Todo",
        assignee: str | None = None,
        cycle: str | None = None,
        labels: list[str] | None = None,
        estimate: float | None = None,
        blocked_by: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        team_key = team.strip().upper()
        if not team_key:
            raise ValueError("Team key cannot be empty.")
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Issue title cannot be empty.")
        norm_state = normalize_state(state)
        valid_priority = validate_priority(priority)
        if estimate is not None and estimate < 0:
            raise ValueError("Estimate must be non-negative.")

        resolved_cycle: Cycle | None = None
        cycle_id: str | None = None
        if cycle:
            resolved_cycle = self.store.resolve_cycle(cycle, team_key=team_key)
            if resolved_cycle is None:
                raise KeyError(f"Cycle not found for team {team_key}: {cycle}")
            cycle_id = resolved_cycle.id

        clean_labels = [lbl.strip() for lbl in (labels or []) if lbl.strip()]
        clean_blockers = [b.strip().upper() for b in (blocked_by or []) if b.strip()]

        if dry_run:
            preview_id = self.store.next_identifier(team_key, dry_run=True)
            now = utc_now_iso()
            preview_issue = Issue(
                identifier=preview_id,
                team_key=team_key,
                title=clean_title,
                description=description,
                state=norm_state,
                priority=valid_priority,
                assignee=assignee.strip() if assignee else None,
                cycle_id=cycle_id,
                labels=clean_labels,
                estimate=estimate,
                blocked_by=clean_blockers,
                created_at=now,
                updated_at=now,
                source="staged",
            )
            mutation_payload: dict[str, Any] = {
                "teamKey": team_key,
                "title": clean_title,
                "description": description,
                "priority": valid_priority,
                "state": norm_state,
                "assignee": assignee.strip() if assignee else None,
                "cycleId": resolved_cycle.remote_id if resolved_cycle else cycle_id,
                "labels": clean_labels,
                "estimate": estimate,
                "blockedBy": clean_blockers,
            }
            staged: StagedOperation = self.store.record_staged_operation(
                operation="create_issue",
                target=preview_id,
                payload=mutation_payload,
                preview=preview_issue.to_dict(),
            )
            return {
                "dry_run": True,
                "committed": False,
                "staged_id": staged.staged_id,
                "mutation_payload": mutation_payload,
                "issue": preview_issue.to_dict(),
                "message": f"Staged dry-run issue {preview_id} as {staged.staged_id} without committing.",
            }

        # Live execution path
        if self.is_live_enabled:
            assert self.client is not None
            self._ensure_remote_metadata()
            teams = {t.key: t for t in self.store.list_teams()}
            team_obj = teams.get(team_key)
            if team_obj is None or not team_obj.remote_id:
                raise KeyError(f"Remote Linear team not found for key: {team_key}")
            state_id = self._team_state_ids.get(team_key, {}).get(norm_state.lower())
            created = self.client.create_issue(
                team_id=team_obj.remote_id,
                title=clean_title,
                description=description,
                priority=valid_priority,
                state_id=state_id,
                estimate=estimate,
                cycle_remote_id=resolved_cycle.remote_id if resolved_cycle else None,
            )
            created.labels = clean_labels or created.labels
            created.blocked_by = clean_blockers or created.blocked_by
            saved = self.store.upsert_issue(created)
            return {
                "dry_run": False,
                "committed": True,
                "source": "live_mirrored",
                "issue": saved.to_dict(),
            }

        # Local-only commit path
        self.store.ensure_team(team_key)
        identifier = self.store.next_identifier(team_key, dry_run=False)
        now = utc_now_iso()
        issue = Issue(
            identifier=identifier,
            team_key=team_key,
            title=clean_title,
            description=description,
            state=norm_state,
            priority=valid_priority,
            assignee=assignee.strip() if assignee else None,
            cycle_id=cycle_id,
            labels=clean_labels,
            estimate=estimate,
            blocked_by=clean_blockers,
            created_at=now,
            updated_at=now,
            source="local",
        )
        saved = self.store.upsert_issue(issue)
        return {
            "dry_run": False,
            "committed": True,
            "source": "local_cache",
            "issue": saved.to_dict(),
        }

    # ------------------------------------------------------------------
    # Core Tool 4: update_state
    # ------------------------------------------------------------------

    def update_state(
        self,
        *,
        identifier: str,
        state: str,
        comment: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        cleaned_id = identifier.strip().upper()
        if not cleaned_id:
            raise ValueError("Issue identifier cannot be empty.")
        target_state = normalize_state(state)

        existing = self.store.get_issue(cleaned_id)
        if existing is None and self.is_live_enabled:
            assert self.client is not None
            fetched = self.client.get_issue(cleaned_id)
            if fetched is not None:
                existing = self.store.upsert_issue(fetched)
        if existing is None:
            raise KeyError(f"Issue not found: {cleaned_id}")

        if dry_run:
            payload = {
                "identifier": existing.identifier,
                "fromState": existing.state,
                "toState": target_state,
                "comment": comment,
            }
            preview = existing.to_dict()
            preview["state"] = target_state
            staged = self.store.record_staged_operation(
                operation="update_state",
                target=existing.identifier,
                payload=payload,
                preview=preview,
            )
            return {
                "dry_run": True,
                "committed": False,
                "staged_id": staged.staged_id,
                "from_state": existing.state,
                "to_state": target_state,
                "issue": preview,
                "message": (
                    f"Staged state change {existing.identifier}: "
                    f"{existing.state} -> {target_state} as {staged.staged_id}."
                ),
            }

        if self.is_live_enabled:
            assert self.client is not None
            self._ensure_remote_metadata()
            if not existing.remote_id:
                fetched = self.client.get_issue(existing.identifier)
                if fetched is None or not fetched.remote_id:
                    raise KeyError(f"Remote issue ID not found for {existing.identifier}")
                existing = self.store.upsert_issue(fetched)
            state_id = self._team_state_ids.get(existing.team_key, {}).get(target_state.lower())
            if not state_id:
                raise ValueError(
                    f"Remote workflow state {target_state!r} not found for team {existing.team_key}."
                )
            assert existing.remote_id is not None
            self.client.update_issue_state(
                issue_remote_id=existing.remote_id,
                state_id=state_id,
                comment=comment,
            )
            updated, transition = self.store.update_issue_state(
                existing.identifier, target_state, comment=comment
            )
            return {
                "dry_run": False,
                "committed": True,
                "source": "live_mirrored",
                "issue": updated.to_dict(),
                "transition": transition.to_dict(),
            }

        updated, transition = self.store.update_issue_state(
            existing.identifier, target_state, comment=comment
        )
        return {
            "dry_run": False,
            "committed": True,
            "source": "local_cache",
            "issue": updated.to_dict(),
            "transition": transition.to_dict(),
        }

    # ------------------------------------------------------------------
    # Core Tool 5: cycle_velocity
    # ------------------------------------------------------------------

    def cycle_velocity(
        self,
        *,
        cycle: str | None = None,
        team: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        resolved = self.store.resolve_cycle(cycle, team_key=team)
        if resolved is None:
            hint = f" ({cycle})" if cycle else ""
            raise KeyError(
                f"No cycle found{hint}. Run `seed` to populate sample cycles or `sync` from Linear."
            )

        issues = self.store.list_issues(
            IssueFilter(team=resolved.team_key, cycle=resolved.id, limit=500)
        )
        all_states = self.store.get_issue_state_map()
        report = compute_cycle_velocity(resolved, issues, all_states, now=now)
        return report.to_dict()

    # ------------------------------------------------------------------
    # Core Tool 6: export_digest
    # ------------------------------------------------------------------

    def export_digest(
        self,
        *,
        cycle: str | None = None,
        team: str | None = None,
        include_blocked: bool = True,
        include_carryover: bool = True,
        include_staged: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        resolved = self.store.resolve_cycle(cycle, team_key=team)
        if resolved is None:
            hint = f" ({cycle})" if cycle else ""
            raise KeyError(
                f"No cycle found{hint}. Run `seed` to populate sample cycles or `sync` from Linear."
            )

        issues = self.store.list_issues(
            IssueFilter(team=resolved.team_key, cycle=resolved.id, limit=500)
        )
        all_states = self.store.get_issue_state_map()
        report = compute_cycle_velocity(resolved, issues, all_states, now=now)
        staged_ops = self.store.list_staged() if include_staged else None
        markdown = render_markdown_digest(
            report,
            issues,
            include_blocked=include_blocked,
            include_carryover=include_carryover,
            staged_operations=staged_ops,
        )
        return {
            "cycle_id": resolved.id,
            "cycle_name": resolved.name,
            "team_key": resolved.team_key,
            "metrics": {
                "total_issues": report.total_issues,
                "completed_issues": report.completed_issues,
                "completion_rate_pct": report.completion_rate_pct,
                "carry_over_count": report.carry_over_count,
                "blocked_issues_count": report.blocked_issues_count,
            },
            "markdown": markdown,
        }
