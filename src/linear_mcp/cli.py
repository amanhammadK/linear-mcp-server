"""Command-line interface for linear-mcp-server."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from linear_mcp import __version__
from linear_mcp.graphql_client import LinearAPIError
from linear_mcp.mcp_server import MCPServer
from linear_mcp.service import LinearService
from linear_mcp.store import DEFAULT_DB_PATH


def _parse_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _format_issues_table(result: dict[str, Any]) -> str:
    issues = result["issues"]
    if not issues:
        return "No issues matched the given filters."
    lines = [
        f"{'ID':<12} {'STATE':<13} {'PRI':<8} {'ASSIGNEE':<12} {'PTS':<5} TITLE",
        "-" * 86,
    ]
    for item in issues:
        ident = str(item["identifier"])
        state = str(item["state"])
        pri = str(item.get("priority_label", item["priority"]))[:7]
        assignee = str(item.get("assignee") or "-")[:11]
        pts = f"{item['estimate']:g}" if item.get("estimate") is not None else "-"
        title = str(item["title"])
        lines.append(f"{ident:<12} {state:<13} {pri:<8} {assignee:<12} {pts:<5} {title}")
    lines.append(f"\nTotal: {result['count']} issue(s) [source={result['source']}]")
    if result.get("warning"):
        lines.append(f"Warning: {result['warning']}")
    return "\n".join(lines)


def _format_issue_detail(result: dict[str, Any]) -> str:
    issue = result["issue"]
    lines = [
        f"{issue['identifier']}: {issue['title']}",
        f"Team:      {issue['team_key']}",
        f"State:     {issue['state']}",
        f"Priority:  {issue['priority']} ({issue.get('priority_label', '')})",
        f"Assignee:  {issue.get('assignee') or 'Unassigned'}",
        f"Cycle:     {issue.get('cycle_id') or '-'}",
        f"Estimate:  {issue['estimate']:g} pts"
        if issue.get("estimate") is not None
        else "Estimate:  -",
        f"Labels:    {', '.join(issue['labels']) if issue['labels'] else '-'}",
        f"Blocked:   {'yes' if result['is_blocked'] else 'no'}"
        + (f" (by {', '.join(issue['blocked_by'])})" if issue["blocked_by"] else ""),
        f"Source:    {result['source']}",
    ]
    if issue.get("description"):
        lines.extend(["", "Description:", issue["description"]])
    history = result.get("state_history") or []
    if history:
        lines.extend(["", "State History:"])
        for entry in history:
            note = f" - {entry['comment']}" if entry.get("comment") else ""
            lines.append(
                f"  [{entry['changed_at']}] {entry['from_state']} -> {entry['to_state']}{note}"
            )
    return "\n".join(lines)


def _format_velocity_text(report: dict[str, Any]) -> str:
    lines = [
        f"Cycle Velocity: {report['cycle_name']} ({report['cycle_id']})",
        f"Team:            {report['team_key']} | Status: {report['status']}",
        f"Window:          {report['starts_at'][:10]} to {report['ends_at'][:10]}",
        f"Issues Done:     {report['completed_issues']} / {report['total_issues'] - report['canceled_issues']} ({report['completion_rate_pct']}%)",
        f"Points Done:     {report['completed_points']:g} / {report['total_points']:g} ({report['points_completion_rate_pct']}%)",
        f"Carry-Over:      {report['carry_over_count']} issue(s), {report['carry_over_points']:g} pts",
        f"Blocked:         {report['blocked_issues_count']} issue(s)",
    ]
    if report.get("avg_cycle_time_hours") is not None:
        lines.append(f"Avg Cycle Time:  {report['avg_cycle_time_hours']} hours")
    if report["blocked_items"]:
        lines.append("\nBlocked Items:")
        for item in report["blocked_items"]:
            lines.append(
                f"  - {item['identifier']}: {item['title']} ({'; '.join(item['reasons'])})"
            )
    if report["carry_over_items"]:
        lines.append("\nCarry-Over Items:")
        for item in report["carry_over_items"]:
            lines.append(
                f"  - {item['identifier']} [{item['state']}]: {item['title']} ({item['reason']})"
            )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="linear-mcp-server",
        description=(
            "Local-cache and dry-run-safe Linear issue tracking MCP server "
            "with GraphQL client, SQLite mirror, and cycle analytics."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB_PATH),
        help=f"Path to local SQLite mirror database (default: {DEFAULT_DB_PATH}).",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "local", "live"),
        default="auto",
        help="Execution mode: auto (live if LINEAR_API_KEY set, else local), local, or live.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="CLI output format (default: text).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # serve
    subparsers.add_parser("serve", help="Run the stdio JSON-RPC 2.0 MCP server.")

    # seed
    subparsers.add_parser(
        "seed", help="Populate the local SQLite database with sample teams, cycles, and issues."
    )

    # sync
    p_sync = subparsers.add_parser(
        "sync", help="Mirror teams, cycles, and issues from live Linear GraphQL API into SQLite."
    )
    p_sync.add_argument("--team", help="Optional team key filter, e.g. ENG.")
    p_sync.add_argument("--limit", type=int, default=100, help="Max issues to pull (default: 100).")

    # staged
    p_staged = subparsers.add_parser("staged", help="Inspect or clear dry-run staged mutations.")
    p_staged.add_argument("--clear", action="store_true", help="Clear all staged dry-run records.")

    # list-issues
    p_list = subparsers.add_parser("list-issues", help="List issues with filtering.")
    p_list.add_argument("--team", help="Filter by team key.")
    p_list.add_argument("--state", help="Filter by workflow state.")
    p_list.add_argument("--assignee", help="Filter by assignee.")
    p_list.add_argument("--cycle", help="Filter by cycle ID, number, or name.")
    p_list.add_argument("--label", help="Filter by exact label.")
    p_list.add_argument(
        "--priority", type=int, choices=range(0, 5), help="Filter by priority (0-4)."
    )
    p_list.add_argument("--blocked-only", action="store_true", help="Only show blocked issues.")
    p_list.add_argument("--search", help="Substring search across identifier, title, description.")
    p_list.add_argument("--limit", type=int, default=50, help="Max results (default: 50).")
    p_list.add_argument(
        "--include-staged", action="store_true", help="Include staged dry-run issues."
    )
    p_list.add_argument(
        "--refresh", action="store_true", help="Refresh local cache from live API before listing."
    )

    # get-issue
    p_get = subparsers.add_parser("get-issue", help="Fetch full details for one issue.")
    p_get.add_argument("identifier", help="Issue identifier (e.g. ENG-101) or remote UUID.")
    p_get.add_argument("--refresh", action="store_true", help="Refresh from live API first.")

    # create-issue
    p_create = subparsers.add_parser(
        "create-issue", help="Create an issue (supports --dry-run local staging)."
    )
    p_create.add_argument("--team", required=True, help="Team key, e.g. ENG.")
    p_create.add_argument("--title", required=True, help="Issue title.")
    p_create.add_argument("--description", default="", help="Issue description.")
    p_create.add_argument(
        "--priority", type=int, default=3, choices=range(0, 5), help="Priority 0-4 (default: 3)."
    )
    p_create.add_argument("--state", default="Todo", help="Initial workflow state (default: Todo).")
    p_create.add_argument("--assignee", help="Assignee handle.")
    p_create.add_argument("--cycle", help="Cycle ID, number, or name.")
    p_create.add_argument("--labels", help="Comma-separated labels, e.g. backend,urgent.")
    p_create.add_argument("--estimate", type=float, help="Story point estimate.")
    p_create.add_argument("--blocked-by", help="Comma-separated blocking issue identifiers.")
    p_create.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and stage locally without committing to live or active issue store.",
    )

    # update-state
    p_update = subparsers.add_parser(
        "update-state", help="Transition an issue to a new workflow state."
    )
    p_update.add_argument("identifier", help="Issue identifier, e.g. ENG-104.")
    p_update.add_argument("state", help="Target state, e.g. 'In Progress', 'Blocked', 'Done'.")
    p_update.add_argument("--comment", help="Optional transition note.")
    p_update.add_argument(
        "--dry-run",
        action="store_true",
        help="Stage transition locally without mutating issue state.",
    )

    # cycle-velocity
    p_vel = subparsers.add_parser(
        "cycle-velocity", help="Compute completion rate, carry-over, and blocked item analytics."
    )
    p_vel.add_argument("--cycle", help="Cycle ID, name, or number (defaults to active cycle).")
    p_vel.add_argument("--team", help="Optional team key filter.")

    # export-digest
    p_dig = subparsers.add_parser(
        "export-digest", help="Export a Markdown sprint summary for a cycle."
    )
    p_dig.add_argument("--cycle", help="Cycle ID, name, or number (defaults to active cycle).")
    p_dig.add_argument("--team", help="Optional team key filter.")
    p_dig.add_argument("--no-blocked", action="store_true", help="Omit blocked items section.")
    p_dig.add_argument("--no-carryover", action="store_true", help="Omit carry-over section.")
    p_dig.add_argument(
        "--include-staged", action="store_true", help="Include pending staged dry-run operations."
    )
    p_dig.add_argument("--output", help="Optional file path to write the Markdown digest.")

    return parser


def _emit(data: Any, *, fmt: str, text_formatter: Any = None) -> None:
    if fmt == "json":
        print(json.dumps(data, indent=2))
    elif text_formatter is not None:
        print(text_formatter(data))
    else:
        print(json.dumps(data, indent=2))


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        service = LinearService(db_path=args.db, mode=args.mode)
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.command == "serve":
        server = MCPServer(service)
        return server.serve()

    try:
        if args.command == "seed":
            res = service.seed_workspace()
            _emit(
                res,
                fmt=args.output_format,
                text_formatter=lambda r: (
                    f"Seeded {r['seeded']['teams']} teams, {r['seeded']['cycles']} cycles, "
                    f"and {r['seeded']['issues']} issues in {r['db_path']}"
                ),
            )
            return 0

        if args.command == "sync":
            res = service.sync_from_live(team=args.team, limit=args.limit)
            _emit(
                res,
                fmt=args.output_format,
                text_formatter=lambda r: (
                    f"Synced {r['synced_teams']} teams, {r['synced_cycles']} cycles, "
                    f"{r['synced_issues']} issues into {r['db_path']}"
                ),
            )
            return 0

        if args.command == "staged":
            if args.clear:
                res = service.clear_staged()
                _emit(
                    res,
                    fmt=args.output_format,
                    text_formatter=lambda r: f"Cleared {r['cleared']} staged operation(s).",
                )
            else:
                ops = service.list_staged()
                _emit(
                    {"count": len(ops), "staged": ops},
                    fmt=args.output_format,
                    text_formatter=lambda r: (
                        "No staged dry-run operations."
                        if not r["staged"]
                        else "\n".join(
                            f"{op['staged_id']}  {op['operation']:<14} {op['target']:<14} {op['created_at']}"
                            for op in r["staged"]
                        )
                    ),
                )
            return 0

        if args.command == "list-issues":
            res = service.list_issues(
                team=args.team,
                state=args.state,
                assignee=args.assignee,
                cycle=args.cycle,
                label=args.label,
                priority=args.priority,
                blocked_only=args.blocked_only,
                search=args.search,
                limit=args.limit,
                include_staged=args.include_staged,
                refresh=args.refresh,
            )
            _emit(res, fmt=args.output_format, text_formatter=_format_issues_table)
            return 0

        if args.command == "get-issue":
            res = service.get_issue(args.identifier, refresh=args.refresh)
            _emit(res, fmt=args.output_format, text_formatter=_format_issue_detail)
            return 0

        if args.command == "create-issue":
            res = service.create_issue(
                team=args.team,
                title=args.title,
                description=args.description,
                priority=args.priority,
                state=args.state,
                assignee=args.assignee,
                cycle=args.cycle,
                labels=_parse_csv(args.labels),
                estimate=args.estimate,
                blocked_by=_parse_csv(args.blocked_by),
                dry_run=args.dry_run,
            )
            _emit(
                res,
                fmt=args.output_format,
                text_formatter=lambda r: (
                    r["message"]
                    if r.get("dry_run")
                    else f"Created {r['issue']['identifier']}: {r['issue']['title']} [{r['issue']['state']}]"
                ),
            )
            return 0

        if args.command == "update-state":
            res = service.update_state(
                identifier=args.identifier,
                state=args.state,
                comment=args.comment,
                dry_run=args.dry_run,
            )
            _emit(
                res,
                fmt=args.output_format,
                text_formatter=lambda r: (
                    r["message"]
                    if r.get("dry_run")
                    else (
                        f"Updated {r['issue']['identifier']}: "
                        f"{r['transition']['from_state']} -> {r['transition']['to_state']}"
                    )
                ),
            )
            return 0

        if args.command == "cycle-velocity":
            res = service.cycle_velocity(cycle=args.cycle, team=args.team)
            _emit(res, fmt=args.output_format, text_formatter=_format_velocity_text)
            return 0

        if args.command == "export-digest":
            res = service.export_digest(
                cycle=args.cycle,
                team=args.team,
                include_blocked=not args.no_blocked,
                include_carryover=not args.no_carryover,
                include_staged=args.include_staged,
            )
            if args.output:
                out_path = Path(args.output)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(res["markdown"], encoding="utf-8")
                if args.output_format == "json":
                    print(json.dumps({**res, "output_path": str(out_path)}, indent=2))
                else:
                    print(f"Wrote sprint digest for {res['cycle_id']} to {out_path}")
            else:
                _emit(res, fmt=args.output_format, text_formatter=lambda r: r["markdown"])
            return 0

    except ValueError as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"Not found: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 1
    except LinearAPIError as exc:
        print(f"Linear API error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
