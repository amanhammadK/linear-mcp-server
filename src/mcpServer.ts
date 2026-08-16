// @ts-nocheck
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";
import {
  listTeams, listIssues, getIssue, createIssue,
  updateIssueStatus, searchIssues, listUsers, listWorkflowStates,
  smartSearch, analyzeVelocity, detectStaleIssues, suggestPriority, workloadReport,
} from "./linear.js";

const server = new Server(
  { name: "linear-mcp-server", version: "2.0.0" },
  { capabilities: { tools: {} } }
);

// ─── Schemas ────────────────────────────────────────────────────────────────

const ListIssuesSchema = z.object({
  teamId: z.string().optional().describe("Filter by team ID"),
  statusName: z.string().optional().describe("Filter by status name (e.g. 'In Progress')"),
  assigneeId: z.string().optional().describe("Filter by assignee user ID"),
  limit: z.number().min(1).max(100).default(25).describe("Max issues to return"),
});

const GetIssueSchema = z.object({
  issueId: z.string().describe("Issue ID (e.g. 'b3f1a2c4-...' or identifier like 'ENG-123')"),
});

const CreateIssueSchema = z.object({
  teamId: z.string().describe("Team ID to create the issue in"),
  title: z.string().min(1).describe("Issue title"),
  description: z.string().optional().describe("Issue description in markdown"),
  priority: z.number().int().min(0).max(4).optional().describe("Priority (0=none, 1=urgent, 2=high, 3=medium, 4=low)"),
  assigneeId: z.string().optional().describe("Assignee user ID"),
  stateId: z.string().optional().describe("Initial workflow state ID"),
});

const UpdateStatusSchema = z.object({
  issueId: z.string().describe("Issue ID to update"),
  stateId: z.string().describe("Target workflow state ID"),
});

const SearchIssuesSchema = z.object({
  query: z.string().min(1).describe("Search query text"),
  limit: z.number().min(1).max(50).default(10).describe("Max results"),
});

const ListStatesSchema = z.object({
  teamId: z.string().describe("Team ID to list states for"),
});

const SmartSearchSchema = z.object({
  query: z.string().min(1).describe(
    "Natural language query. Examples: 'urgent bugs in Auth team this week', " +
    "'high priority features for Alice in the past 7 days', " +
    "'open tasks in the Platform team'"
  ),
  limit: z.number().min(1).max(100).default(25).describe("Max results"),
});

const AnalyzeVelocitySchema = z.object({
  teamId: z.string().describe("Team ID to analyze"),
  weeks: z.number().min(2).max(12).default(4).describe("Number of weeks to analyze (2-12)"),
});

const DetectStaleIssuesSchema = z.object({
  teamId: z.string().describe("Team ID to check for stale issues"),
  staleDays: z.number().min(1).max(90).default(5).describe("Days of inactivity before an issue is considered stale"),
});

const SuggestPrioritySchema = z.object({
  issueIds: z.array(z.string()).min(1).max(10).describe("Array of issue IDs (UUIDs) to analyze"),
});

const WorkloadReportSchema = z.object({
  teamId: z.string().describe("Team ID to generate workload report for"),
});

// ─── Tool Definitions ───────────────────────────────────────────────────────

server.setRequestHandler("tools/list", async () => ({
  tools: [
    {
      name: "list_teams",
      description: "List all Linear teams",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "list_issues",
      description: "List issues with optional filters by team, status, or assignee",
      inputSchema: { type: "object", properties: { teamId: { type: "string" }, statusName: { type: "string" }, assigneeId: { type: "string" }, limit: { type: "number" } } },
    },
    {
      name: "get_issue",
      description: "Get full details of a specific issue",
      inputSchema: { type: "object", properties: { issueId: { type: "string" } }, required: ["issueId"] },
    },
    {
      name: "create_issue",
      description: "Create a new issue in a team",
      inputSchema: { type: "object", properties: { teamId: { type: "string" }, title: { type: "string" }, description: { type: "string" }, priority: { type: "number" }, assigneeId: { type: "string" }, stateId: { type: "string" } }, required: ["teamId", "title"] },
    },
    {
      name: "update_issue_status",
      description: "Move an issue to a different workflow state",
      inputSchema: { type: "object", properties: { issueId: { type: "string" }, stateId: { type: "string" } }, required: ["issueId", "stateId"] },
    },
    {
      name: "search_issues",
      description: "Full-text search across all issues",
      inputSchema: { type: "object", properties: { query: { type: "string" }, limit: { type: "number" } }, required: ["query"] },
    },
    {
      name: "list_users",
      description: "List all users in the workspace",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "list_workflow_states",
      description: "List all workflow states (statuses) for a team",
      inputSchema: { type: "object", properties: { teamId: { type: "string" } }, required: ["teamId"] },
    },
    {
      name: "smart_search",
      description:
        "Parse natural language queries into intelligent Linear filters. " +
        "Extracts team, priority, issue type, date range, assignee, and status from free text. " +
        'Example: "urgent bugs in Auth team this week" → filters by priority=urgent, type=Bug, team=Auth, created this week.',
      inputSchema: {
        type: "object",
        properties: {
          query: { type: "string", description: "Natural language query (e.g. 'urgent bugs in Auth team this week')" },
          limit: { type: "number", description: "Max results (default 25)" },
        },
        required: ["query"],
      },
    },
    {
      name: "analyze_velocity",
      description:
        "Calculate team velocity over N weeks. Shows weekly throughput, trend (improving/declining/stable), " +
        "top contributors, and completed vs created issue counts.",
      inputSchema: {
        type: "object",
        properties: {
          teamId: { type: "string", description: "Team ID to analyze" },
          weeks: { type: "number", description: "Number of weeks to analyze (2-12, default 4)" },
        },
        required: ["teamId"],
      },
    },
    {
      name: "detect_stale_issues",
      description:
        "Find open issues with no activity for more than N days. Groups by assignee, " +
        "shows average time-in-status, and lists the oldest stuck issues.",
      inputSchema: {
        type: "object",
        properties: {
          teamId: { type: "string", description: "Team ID to check" },
          staleDays: { type: "number", description: "Days before considering stale (default 5)" },
        },
        required: ["teamId"],
      },
    },
    {
      name: "suggest_priority",
      description:
        "Analyzes issue titles and descriptions for urgency signals (e.g. 'production down', 'blocker', 'critical') " +
        "and suggests priority levels with confidence scores and reasoning.",
      inputSchema: {
        type: "object",
        properties: {
          issueIds: { type: "array", items: { type: "string" }, description: "Issue UUIDs to analyze (1-10)" },
        },
        required: ["issueIds"],
      },
    },
    {
      name: "workload_report",
      description:
        "Groups all open issues by assignee with priority breakdowns. " +
        "Identifies overloaded team members and surfaces unassigned work.",
      inputSchema: {
        type: "object",
        properties: {
          teamId: { type: "string", description: "Team ID to generate report for" },
        },
        required: ["teamId"],
      },
    },
  ]
}));

// ─── Tool Call Handler ──────────────────────────────────────────────────────

server.setRequestHandler("tools/call", async (req) => {
  const { name, arguments: args } = req.params;

  switch (name) {
    case "list_teams":
      return { content: [{ type: "text", text: JSON.stringify(await listTeams(), null, 2) }] };

    case "list_issues": {
      const { teamId, statusName, assigneeId, limit } = ListIssuesSchema.parse(args);
      return { content: [{ type: "text", text: JSON.stringify(await listIssues(teamId, statusName, assigneeId, limit), null, 2) }] };
    }

    case "get_issue": {
      const { issueId } = GetIssueSchema.parse(args);
      return { content: [{ type: "text", text: JSON.stringify(await getIssue(issueId), null, 2) }] };
    }

    case "create_issue": {
      const { teamId, title, description, priority, assigneeId, stateId } = CreateIssueSchema.parse(args);
      return { content: [{ type: "text", text: JSON.stringify(await createIssue(teamId, title, description, priority, assigneeId, stateId), null, 2) }] };
    }

    case "update_issue_status": {
      const { issueId, stateId } = UpdateStatusSchema.parse(args);
      return { content: [{ type: "text", text: JSON.stringify(await updateIssueStatus(issueId, stateId), null, 2) }] };
    }

    case "search_issues": {
      const { query, limit } = SearchIssuesSchema.parse(args);
      return { content: [{ type: "text", text: JSON.stringify(await searchIssues(query, limit), null, 2) }] };
    }

    case "list_users":
      return { content: [{ type: "text", text: JSON.stringify(await listUsers(), null, 2) }] };

    case "list_workflow_states": {
      const { teamId } = ListStatesSchema.parse(args);
      return { content: [{ type: "text", text: JSON.stringify(await listWorkflowStates(teamId), null, 2) }] };
    }

    case "smart_search": {
      const { query, limit } = SmartSearchSchema.parse(args);
      const result = await smartSearch(query, limit);
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    }

    case "analyze_velocity": {
      const { teamId, weeks } = AnalyzeVelocitySchema.parse(args);
      const result = await analyzeVelocity(teamId, weeks);
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    }

    case "detect_stale_issues": {
      const { teamId, staleDays } = DetectStaleIssuesSchema.parse(args);
      const result = await detectStaleIssues(teamId, staleDays);
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    }

    case "suggest_priority": {
      const { issueIds } = SuggestPrioritySchema.parse(args);
      const result = await suggestPriority(issueIds);
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    }

    case "workload_report": {
      const { teamId } = WorkloadReportSchema.parse(args);
      const result = await workloadReport(teamId);
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    }

    default:
      throw new Error(`Unknown tool: ${name}`);
  }
});

export { server };
