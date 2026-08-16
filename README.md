# Linear MCP Server

MCP server for [Linear](https://linear.app) with 13 tools including smart NL search, velocity analysis, stale issue detection, priority suggestions, and workload reports.

## Features

- **13 tools** — list_teams, list_issues, get_issue, create_issue, update_issue_status, search_issues, list_users, list_workflow_states, smart_search, analyze_velocity, detect_stale_issues, suggest_priority, workload_report
- **Smart Search** — parse natural language like "urgent bugs in Auth team this week" into Linear filters
- **Velocity Analysis** — weekly throughput, trend detection, top contributors
- **Stale Issue Detection** — find stuck issues grouped by assignee
- **Priority Suggestions** — urgency signal detection with confidence scores
- **Workload Reports** — per-person breakdown with overload detection

## Install

```bash
npm install
npm run build
```

## Configure

```bash
cp .env.example .env
# Add your Linear API key (https://linear.app/settings/api)
```

## Usage

### With Claude Desktop

Add to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "linear": {
      "command": "node",
      "args": ["/path/to/linear-mcp-server/dist/index.js"],
      "env": { "LINEAR_API_KEY": "lin_api_xxx" }
    }
  }
}
```

### With opencode

Add to your `opencode.json`:

```json
{
  "mcp": {
    "linear": {
      "command": "node",
      "args": ["./dist/index.js"],
      "env": { "LINEAR_API_KEY": "lin_api_xxx" }
    }
  }
}
```

## Tools

| Tool | Description |
|------|-------------|
| `list_teams` | List all Linear teams |
| `list_issues` | List issues with optional filters |
| `get_issue` | Get full details of a specific issue |
| `create_issue` | Create a new issue |
| `update_issue_status` | Move an issue to a different workflow state |
| `search_issues` | Full-text search across all issues |
| `list_users` | List all workspace users |
| `list_workflow_states` | List workflow states for a team |
| `smart_search` | Natural language search with extracted filters |
| `analyze_velocity` | Team velocity over N weeks |
| `detect_stale_issues` | Find issues with no activity for N days |
| `suggest_priority` | Analyze issues for urgency signals |
| `workload_report` | Per-assignee breakdown with overload detection |

## License

MIT
