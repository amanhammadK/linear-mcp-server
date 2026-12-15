# linear-mcp-server

Local-cache and dry-run-safe Linear issue tracking MCP server and CLI, implemented with pure Python 3.10+ standard library modules (zero runtime dependencies).

`linear-mcp-server` speaks stdio JSON-RPC 2.0 (Model Context Protocol) and provides direct CLI subcommands for querying issues, staging mutations with `--dry-run`, transitioning workflow states with an audit log, computing cycle velocity analytics, and exporting Markdown sprint digests. It runs both live against the Linear GraphQL API (when `LINEAR_API_KEY` is set) and offline against a local SQLite workspace mirror.

## Architecture

```text
+----------------------+        stdio JSON-RPC 2.0        +------------------------+
| MCP Client / Agent   | <------------------------------> | linear_mcp.mcp_server  |
+----------------------+                                  +-----------+------------+
                                                                      |
+----------------------+           CLI subcommands                    v
| Developer Terminal   | ------------------------------> +-------------------------+
+----------------------+                                 |   linear_mcp.service    |
                                                         +-----+-------------+-----+
                                                               |             |
                                    live GraphQL (urllib)      |             |  local-first cache
                                                               v             v  & dry-run staging
                                                  +-----------------+   +--------------------+
                                                  | Linear GraphQL  |   | Local SQLite Store |
                                                  | api.linear.app  |   | issues, cycles,    |
                                                  +-----------------+   | history, staged    |
                                                                        +---------+----------+
                                                                                  |
                                                                                  v
                                                                        +--------------------+
                                                                        | Analytics & Digest |
                                                                        | velocity, blockers,|
                                                                        | Markdown summary   |
                                                                        +--------------------+
```

## Installation

Requires Python 3.10 or newer. No external runtime packages are needed.

```bash
pip install git+https://github.com/amanhammadK/linear-mcp-server.git
```

For local development:

```bash
git clone https://github.com/amanhammadK/linear-mcp-server.git
cd linear-mcp-server
pip install -e ".[dev]"
```

## Quick Start

### 1. Offline / Local-First Triage

Seed a local SQLite workspace to test queries, dry-run staging, and sprint analytics without touching production Linear:

```bash
linear-mcp-server --db ./workspace.db --mode local seed
linear-mcp-server --db ./workspace.db --mode local list-issues --team ENG
```

Sample output:

```text
ID           STATE         PRI      ASSIGNEE     PTS   TITLE
--------------------------------------------------------------------------------------
ENG-104      Blocked       Urgent   priya        2     Rotate webhook signing keys for Linear sync worker
ENG-102      Done          Urgent   omar         5     Implement dry-run staging queue for issue mutations
ENG-103      In Progress   High     nina         3     Migrate GraphQL pagination to cursor-based batching
ENG-101      Done          High     nina         3     Add SQLite WAL mode and index coverage for mirror queries
ENG-105      In Review     Medium   omar         2     Generate Markdown sprint digest with carry-over metrics
ENG-106      Todo          Low      priya        1     Document offline triage workflow for release engineers

Total: 6 issue(s) [source=local_cache]
```

### 2. Dry-Run Mutation Staging

Validate and stage issue creation or state transitions locally without committing to the active issue table or live Linear workspace:

```bash
linear-mcp-server --db ./workspace.db --mode local create-issue \
  --team ENG \
  --title "Add cursor-based sync checkpointing" \
  --priority 2 \
  --cycle ENG-C12 \
  --labels "sync,storage" \
  --estimate 3 \
  --dry-run
```

Sample output:

```text
Staged dry-run issue ENG-DRY-001 as STAGE-0001 without committing.
```

Inspect or clear pending staged operations:

```bash
linear-mcp-server --db ./workspace.db staged
linear-mcp-server --db ./workspace.db staged --clear
```

### 3. Cycle Velocity and Markdown Digest

```bash
linear-mcp-server --db ./workspace.db --mode local cycle-velocity --cycle ENG-C12
```

Sample output:

```text
Cycle Velocity: Cycle 12 - Local Mirror & Analytics (ENG-C12)
Team:            ENG | Status: active
Window:          2026-12-01 to 2026-12-15
Issues Done:     2 / 6 (33.3%)
Points Done:     8 / 16 (50%)
Carry-Over:      2 issue(s), 5 pts
Blocked:         1 issue(s)
Avg Cycle Time:  78.0 hours

Blocked Items:
  - ENG-104: Rotate webhook signing keys for Linear sync worker (state=Blocked; label=blocked; depends on OPS-21 (In Progress))

Carry-Over Items:
  - ENG-103 [In Progress]: Migrate GraphQL pagination to cursor-based batching (carried over from ENG-C11)
  - ENG-104 [Blocked]: Rotate webhook signing keys for Linear sync worker (carried over from ENG-C11)
```

Export a Markdown sprint summary to stdout or a file:

```bash
linear-mcp-server --db ./workspace.db --mode local export-digest \
  --cycle ENG-C12 \
  --include-staged \
  --output sprint-12-digest.md
```

### 4. Live Linear Sync

Set `LINEAR_API_KEY` to mirror live Linear teams, cycles, and issues into SQLite and execute live GraphQL mutations:

```bash
export LINEAR_API_KEY="lin_api_..."
linear-mcp-server --db ./workspace.db sync --team ENG
```

In `--mode auto` (the default), live reads mirror into SQLite and automatically fall back to the local cache with a warning if the Linear API is unreachable.

## MCP Server Configuration

Run the stdio JSON-RPC 2.0 server directly:

```bash
linear-mcp-server --db ~/.linear-mcp/workspace.db serve
```

Example MCP client configuration (Claude Desktop, Cursor, or any stdio MCP host):

```json
{
  "mcpServers": {
    "linear": {
      "command": "linear-mcp-server",
      "args": ["--db", "/path/to/workspace.db", "serve"],
      "env": {
        "LINEAR_API_KEY": "lin_api_..."
      }
    }
  }
}
```

### Exposed MCP Tools

| Tool | Read-Only | Destructive | Description |
| --- | --- | --- | --- |
| `list_issues` | `true` | `false` | Filter issues by team, state, assignee, cycle, label, priority, search text, or blocker status. |
| `get_issue` | `true` | `false` | Return full issue details, blocker status, cycle metadata, and state transition history. |
| `create_issue` | `false` | `false` | Create an issue locally or in live Linear; pass `dry_run: true` to validate and stage safely. |
| `update_state` | `false` | `false` | Transition workflow state with audit logging; pass `dry_run: true` to stage safely. |
| `cycle_velocity` | `true` | `false` | Compute issue/point completion rates, carry-over items, blocked items, and average cycle time. |
| `export_digest` | `true` | `false` | Generate a structured Markdown sprint summary for a cycle. |

## CLI Reference

Global flags:

| Flag | Default | Description |
| --- | --- | --- |
| `--db PATH` | `~/.linear-mcp/workspace.db` | Path to the local SQLite mirror database. |
| `--mode {auto,local,live}` | `auto` | `auto` uses live API when `LINEAR_API_KEY` is set, `local` stays offline, `live` requires API access. |
| `--format {text,json}` | `text` | Output format for CLI subcommands. |
| `--version` | - | Print installed package version. |

Subcommands:

| Subcommand | Key Flags | Description |
| --- | --- | --- |
| `serve` | - | Start the stdio JSON-RPC 2.0 MCP server. |
| `seed` | - | Populate SQLite with sample teams, cycles, and issues. |
| `sync` | `--team`, `--limit` | Mirror teams, cycles, and issues from live Linear GraphQL API. |
| `staged` | `--clear` | List or clear locally staged `--dry-run` operations. |
| `list-issues` | `--team`, `--state`, `--assignee`, `--cycle`, `--label`, `--priority`, `--blocked-only`, `--search`, `--limit`, `--include-staged`, `--refresh` | Query issues from local mirror or live API. |
| `get-issue` | `IDENTIFIER`, `--refresh` | Show full issue detail, blocker state, and transition history. |
| `create-issue` | `--team`, `--title`, `--description`, `--priority`, `--state`, `--assignee`, `--cycle`, `--labels`, `--estimate`, `--blocked-by`, `--dry-run` | Create a new issue or stage a dry-run draft. |
| `update-state` | `IDENTIFIER`, `STATE`, `--comment`, `--dry-run` | Transition workflow state and append an audit entry. |
| `cycle-velocity` | `--cycle`, `--team` | Compute completion rate, carry-over, blocked items, and cycle time. |
| `export-digest` | `--cycle`, `--team`, `--no-blocked`, `--no-carryover`, `--include-staged`, `--output` | Generate a Markdown sprint digest. |

Exit codes: `0` on success, `1` on not-found or Linear API error, `2` on validation or configuration error.

## Development

```bash
ruff format --check src tests
ruff check src tests
pytest
```

## License

MIT License. See [LICENSE](LICENSE).
