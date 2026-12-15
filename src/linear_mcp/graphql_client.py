"""Pure-stdlib GraphQL client for the Linear API."""

from __future__ import annotations

import contextlib
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from linear_mcp.models import Cycle, Issue, Team, normalize_state, utc_now_iso

LINEAR_API_URL = "https://api.linear.app/graphql"

TransportFn = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


class LinearAPIError(RuntimeError):
    """Raised when the Linear GraphQL API returns an HTTP or GraphQL error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.errors = errors or []


LIST_ISSUES_QUERY = """
query ListIssues($first: Int!, $filter: IssueFilter) {
  issues(first: $first, filter: $filter) {
    nodes {
      id
      identifier
      title
      description
      priority
      estimate
      url
      createdAt
      updatedAt
      completedAt
      team { id key name }
      state { id name type }
      assignee { name email }
      cycle { id number name startsAt endsAt }
      labels { nodes { name } }
      relations {
        nodes {
          type
          relatedIssue { identifier }
        }
      }
    }
  }
}
"""

GET_ISSUE_QUERY = """
query GetIssue($id: String!) {
  issue(id: $id) {
    id
    identifier
    title
    description
    priority
    estimate
    url
    createdAt
    updatedAt
    completedAt
    team { id key name }
    state { id name type }
    assignee { name email }
    cycle { id number name startsAt endsAt }
    labels { nodes { name } }
    relations {
      nodes {
        type
        relatedIssue { identifier }
      }
    }
  }
}
"""

LIST_TEAMS_AND_CYCLES_QUERY = """
query ListTeamsAndCycles($first: Int!) {
  teams(first: $first) {
    nodes {
      id
      key
      name
      states {
        nodes { id name type }
      }
      cycles(first: 20) {
        nodes {
          id
          number
          name
          startsAt
          endsAt
          completedAt
        }
      }
    }
  }
}
"""

CREATE_ISSUE_MUTATION = """
mutation IssueCreate($input: IssueCreateInput!) {
  issueCreate(input: $input) {
    success
    issue {
      id
      identifier
      title
      description
      priority
      estimate
      url
      createdAt
      updatedAt
      completedAt
      team { id key name }
      state { id name type }
      assignee { name email }
      cycle { id number name startsAt endsAt }
      labels { nodes { name } }
    }
  }
}
"""

UPDATE_ISSUE_MUTATION = """
mutation IssueUpdate($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) {
    success
    issue {
      id
      identifier
      title
      description
      priority
      estimate
      url
      createdAt
      updatedAt
      completedAt
      team { id key name }
      state { id name type }
      assignee { name email }
      cycle { id number name startsAt endsAt }
      labels { nodes { name } }
    }
  }
}
"""

CREATE_COMMENT_MUTATION = """
mutation CommentCreate($input: CommentCreateInput!) {
  commentCreate(input: $input) {
    success
    comment { id body }
  }
}
"""


def _default_transport(
    url: str,
    headers: dict[str, str],
    body: bytes,
    timeout: float,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()
    except urllib.error.URLError as exc:
        raise LinearAPIError(f"Network error contacting Linear API: {exc.reason}") from exc


def _parse_issue_node(node: dict[str, Any]) -> Issue:
    team_obj = node.get("team") or {}
    state_obj = node.get("state") or {}
    assignee_obj = node.get("assignee") or {}
    cycle_obj = node.get("cycle") or {}
    labels_nodes = (node.get("labels") or {}).get("nodes") or []
    rel_nodes = (node.get("relations") or {}).get("nodes") or []

    team_key = str(team_obj.get("key") or "").upper()
    cycle_id: str | None = None
    if cycle_obj:
        cycle_number = cycle_obj.get("number")
        cycle_id = (
            f"{team_key}-C{cycle_number}"
            if team_key and cycle_number is not None
            else str(cycle_obj.get("id"))
        )

    blocked_by: list[str] = []
    for rel in rel_nodes:
        rel_type = str(rel.get("type") or "").lower()
        related = (rel.get("relatedIssue") or {}).get("identifier")
        if rel_type in {"blocked_by", "blockedby"} and related:
            blocked_by.append(str(related).upper())

    raw_state = str(state_obj.get("name") or "Todo")
    try:
        state_name = normalize_state(raw_state)
    except ValueError:
        state_name = "Todo"

    return Issue(
        identifier=str(node["identifier"]).upper(),
        team_key=team_key or str(node["identifier"]).split("-")[0].upper(),
        title=str(node.get("title") or ""),
        description=str(node.get("description") or ""),
        state=state_name,
        priority=int(node.get("priority") or 0),
        assignee=assignee_obj.get("name") or assignee_obj.get("email"),
        cycle_id=cycle_id,
        labels=[str(lbl["name"]) for lbl in labels_nodes if lbl.get("name")],
        estimate=float(node["estimate"]) if node.get("estimate") is not None else None,
        blocked_by=blocked_by,
        remote_id=str(node.get("id")) if node.get("id") else None,
        url=node.get("url"),
        created_at=str(node.get("createdAt") or utc_now_iso()),
        updated_at=str(node.get("updatedAt") or utc_now_iso()),
        completed_at=node.get("completedAt"),
        source="live",
    )


class LinearGraphQLClient:
    """Thin GraphQL client for live Linear API operations using stdlib urllib."""

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str = LINEAR_API_URL,
        timeout: float = 20.0,
        transport: TransportFn | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Linear API key must be non-empty.")
        self.api_key = api_key.strip()
        self.endpoint = endpoint
        self.timeout = timeout
        self._transport = transport or _default_transport

    def execute(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": self.api_key,
            "User-Agent": "linear-mcp-server/0.1.0",
        }
        status, raw = self._transport(self.endpoint, headers, payload, self.timeout)
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LinearAPIError(
                f"Invalid JSON response from Linear API (HTTP {status}).",
                status_code=status,
            ) from exc

        if status >= 400:
            msg = body.get("message") or f"Linear API HTTP error {status}"
            raise LinearAPIError(msg, status_code=status, errors=body.get("errors"))

        if body.get("errors"):
            first = body["errors"][0].get("message", "Unknown GraphQL error")
            raise LinearAPIError(
                f"Linear GraphQL error: {first}",
                status_code=status,
                errors=body["errors"],
            )

        data = body.get("data")
        if not isinstance(data, dict):
            raise LinearAPIError("Linear API response missing 'data' object.", status_code=status)
        return data

    def fetch_teams_and_cycles(
        self, first: int = 50
    ) -> tuple[list[Team], list[Cycle], dict[str, dict[str, str]]]:
        """Fetch teams, cycles, and per-team workflow state name->id mapping."""
        data = self.execute(LIST_TEAMS_AND_CYCLES_QUERY, {"first": first})
        teams: list[Team] = []
        cycles: list[Cycle] = []
        state_ids: dict[str, dict[str, str]] = {}

        now = utc_now_iso()
        for tnode in (data.get("teams") or {}).get("nodes") or []:
            tkey = str(tnode["key"]).upper()
            teams.append(Team(key=tkey, name=str(tnode["name"]), remote_id=str(tnode["id"])))

            t_states: dict[str, str] = {}
            for snode in (tnode.get("states") or {}).get("nodes") or []:
                sname = str(snode["name"])
                t_states[sname.lower()] = str(snode["id"])
                with contextlib.suppress(ValueError):
                    t_states[normalize_state(sname).lower()] = str(snode["id"])
            state_ids[tkey] = t_states

            for cnode in (tnode.get("cycles") or {}).get("nodes") or []:
                cnum = int(cnode["number"])
                starts = str(cnode.get("startsAt") or now)
                ends = str(cnode.get("endsAt") or now)
                if cnode.get("completedAt") or ends < now:
                    status = "completed"
                elif starts > now:
                    status = "upcoming"
                else:
                    status = "active"
                cycles.append(
                    Cycle(
                        id=f"{tkey}-C{cnum}",
                        team_key=tkey,
                        number=cnum,
                        name=str(cnode.get("name") or f"Cycle {cnum}"),
                        starts_at=starts,
                        ends_at=ends,
                        status=status,
                        remote_id=str(cnode["id"]),
                    )
                )
        return teams, cycles, state_ids

    def list_issues(
        self,
        *,
        team_key: str | None = None,
        state: str | None = None,
        limit: int = 50,
    ) -> list[Issue]:
        gql_filter: dict[str, Any] = {}
        if team_key:
            gql_filter["team"] = {"key": {"eq": team_key.strip().upper()}}
        if state:
            gql_filter["state"] = {"name": {"eqIgnoreCase": normalize_state(state)}}

        variables: dict[str, Any] = {"first": max(1, min(limit, 100))}
        if gql_filter:
            variables["filter"] = gql_filter

        data = self.execute(LIST_ISSUES_QUERY, variables)
        nodes = (data.get("issues") or {}).get("nodes") or []
        return [_parse_issue_node(node) for node in nodes]

    def get_issue(self, issue_id: str) -> Issue | None:
        data = self.execute(GET_ISSUE_QUERY, {"id": issue_id})
        node = data.get("issue")
        return _parse_issue_node(node) if node else None

    def create_issue(
        self,
        *,
        team_id: str,
        title: str,
        description: str = "",
        priority: int = 3,
        state_id: str | None = None,
        estimate: float | None = None,
        cycle_remote_id: str | None = None,
    ) -> Issue:
        input_payload: dict[str, Any] = {
            "teamId": team_id,
            "title": title,
            "description": description,
            "priority": priority,
        }
        if state_id:
            input_payload["stateId"] = state_id
        if estimate is not None:
            input_payload["estimate"] = estimate
        if cycle_remote_id:
            input_payload["cycleId"] = cycle_remote_id

        data = self.execute(CREATE_ISSUE_MUTATION, {"input": input_payload})
        result = data.get("issueCreate") or {}
        if not result.get("success") or not result.get("issue"):
            raise LinearAPIError("Linear issueCreate mutation did not succeed.")
        return _parse_issue_node(result["issue"])

    def update_issue_state(
        self,
        *,
        issue_remote_id: str,
        state_id: str,
        comment: str | None = None,
    ) -> Issue:
        data = self.execute(
            UPDATE_ISSUE_MUTATION,
            {"id": issue_remote_id, "input": {"stateId": state_id}},
        )
        result = data.get("issueUpdate") or {}
        if not result.get("success") or not result.get("issue"):
            raise LinearAPIError("Linear issueUpdate mutation did not succeed.")
        if comment:
            self.execute(
                CREATE_COMMENT_MUTATION,
                {"input": {"issueId": issue_remote_id, "body": comment}},
            )
        return _parse_issue_node(result["issue"])
