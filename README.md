# Linear MCP Server

[![MCP](https://img.shields.io/badge/MCP-Compatible-blue)](https://modelcontextprotocol.io)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-blue)](https://www.typescriptlang.org)
[![Linear](https://img.shields.io/badge/Linear-SDK-purple)](https://linear.app)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

MCP server for Linear — smart search, velocity analysis, stale issue detection, priority suggestions, and workload reports.

## Features

- **Smart Search** — Natural language queries parsed into Linear filters (team, priority, type, date range, assignee)
- **Velocity Analysis** — Track weekly throughput, trend direction, and top contributors
- **Stale Issue Detection** — Find open issues with no activity for configurable periods
- **Priority Suggestions** — Analyze issue content for urgency signals and suggest priority levels
- **Workload Reports** — Group open issues by assignee with priority breakdowns
- **Full CRUD** — Create, read, update, and search Linear issues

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
| `smart_search` | Natural language query with intelligent filtering |
| `analyze_velocity` | Team velocity analysis over N weeks |
| `detect_stale_issues` | Find inactive issues |
| `suggest_priority` | AI-powered priority recommendations |
| `workload_report` | Team workload distribution |

## Installation

```bash
npm install linear-mcp-server
```

### From Source

```bash
git clone https://github.com/your-org/linear-mcp-server.git
cd linear-mcp-server
npm install
npm run build
```

## Usage

### MCP Server Configuration

```json
{
  "mcpServers": {
    "linear": {
      "command": "node",
      "args": ["path/to/linear-mcp-server/dist/index.js"],
      "env": {
        "LINEAR_API_KEY": "lin_api_your_key_here"
      }
    }
  }
}
```

### Smart Search

```typescript
const result = await client.callTool({
  name: "smart_search",
  arguments: {
    query: "urgent bugs in Auth team this week"
  }
});

// Returns:
// {
//   "query": "urgent bugs in Auth team this week",
//   "filters": {
//     "team": "Auth",
//     "priority": "urgent",
//     "type": "Bug",
//     "createdAfter": "2024-01-15"
//   },
//   "results": [...]
// }
```

### Analyze Team Velocity

```typescript
const result = await client.callTool({
  name: "analyze_velocity",
  arguments: {
    teamId: "team-uuid",
    weeks: 6
  }
});

// Returns weekly throughput, trend analysis, top contributors
```

### Detect Stale Issues

```typescript
const result = await client.callTool({
  name: "detect_stale_issues",
  arguments: {
    teamId: "team-uuid",
    staleDays: 7
  }
});

// Returns grouped stale issues with time-in-status data
```

### Suggest Priority

```typescript
const result = await client.callTool({
  name: "suggest_priority",
  arguments: {
    issueIds: ["issue-uuid-1", "issue-uuid-2"]
  }
});

// Returns priority suggestions with confidence scores and reasoning
```

### Workload Report

```typescript
const result = await client.callTool({
  name: "workload_report",
  arguments: { teamId: "team-uuid" }
});

// Returns per-person issue counts, priority breakdowns, overloaded members
```

## Architecture

```
┌─────────────────────────────────────────────┐
│             MCP Client (IDE/Agent)          │
└──────────────────┬──────────────────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────┐
│          Linear MCP Server                  │
│  ┌─────────────┐  ┌──────────────────────┐  │
│  │ Smart Search │  │ Velocity Analyzer    │  │
│  │ NL → Filters │  │ • Weekly throughput  │  │
│  └──────┬──────┘  │ • Trend detection    │  │
│         │         └──────────┬───────────┘  │
│  ┌──────┴──────┐  ┌─────────┴──────────┐   │
│  │   Stale     │  │  Priority           │   │
│  │  Detector   │  │  Suggester          │   │
│  └──────┬──────┘  └─────────┬──────────┘   │
│         │                   │              │
│         ▼                   ▼              │
│  ┌──────────────────────────────────────┐   │
│  │        Linear SDK (GraphQL)          │   │
│  │  • Issue CRUD                        │   │
│  │  • Team management                   │   │
│  │  • Workflow states                   │   │
│  └──────────────────────────────────────┘   │
└─────────────────────────────────────────────┘
```

## Smart Search Parsing

| Intent | Example | Filter Applied |
|--------|---------|----------------|
| Team | "in Auth team" | `team.name = "Auth"` |
| Priority | "urgent", "high priority" | `priority = urgent` |
| Type | "bugs", "features" | `type = Bug` |
| Date | "this week", "last 7 days" | `createdAt >= date` |
| Assignee | "assigned to Alice" | `assignee.name = "Alice"` |
| Status | "in progress", "done" | `state.name = "In Progress"` |

## Velocity Analysis

Calculates:
- **Weekly throughput**: Issues completed per week
- **Trend**: Improving, declining, or stable (based on linear regression slope)
- **Top contributors**: Engineers with highest completion rates
- **Created vs completed**: Balance of incoming vs outgoing work

## Priority Suggestion Algorithm

Analyzes issue titles and descriptions for urgency signals:

| Signal | Priority | Confidence |
|--------|----------|------------|
| "production down", "outage" | Urgent | 0.95 |
| "blocker", "critical" | Urgent | 0.90 |
| "security", "vulnerability" | Urgent | 0.85 |
| "regression", "broken" | High | 0.80 |
| "improvement", "enhancement" | Medium | 0.60 |
| "nice to have", "cosmetic" | Low | 0.50 |

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `LINEAR_API_KEY` | Linear API key (starts with `lin_api_`) | Yes |

### Generating a Linear API Key

1. Go to Linear → Settings → API
2. Click "Create Key"
3. Copy the key (format: `lin_api_...`)

## Create Issue Example

```typescript
const result = await client.callTool({
  name: "create_issue",
  arguments: {
    teamId: "team-uuid",
    title: "Fix login timeout on mobile devices",
    description: "Users on iOS are experiencing 30-second timeouts when logging in. Affects ~15% of mobile users.",
    priority: 2,
    assigneeId: "user-uuid"
  }
});
```

## Testing

```bash
npm test
```

## License

MIT
