// @ts-nocheck
import { LinearClient, Issue, Team, User, WorkflowState } from "@linear/sdk";

let client: LinearClient | null = null;

function getClient(): LinearClient {
  if (!client) {
    const key = process.env.LINEAR_API_KEY;
    if (!key) throw new Error("LINEAR_API_KEY environment variable is required (get one at https://linear.app/settings/api)");
    client = new LinearClient({ apiKey: key });
  }
  return client;
}

export interface LinearTeam {
  id: string;
  name: string;
  key: string;
  description?: string;
  issueCount?: number;
}

export interface LinearIssue {
  id: string;
  identifier: string;
  title: string;
  description?: string;
  priority: number;
  status: string;
  assignee?: string;
  assigneeId?: string;
  team: string;
  teamId: string;
  url: string;
  createdAt: string;
  updatedAt: string;
}

export interface LinearUser {
  id: string;
  name: string;
  email: string;
  displayName: string;
}

export async function listTeams(): Promise<LinearTeam[]> {
  const c = getClient();
  const teams = await c.teams();
  return (teams.nodes || []).map((t: any) => ({
    id: t.id,
    name: t.name,
    key: t.key,
    description: t.description,
    issueCount: t.issueCount,
  }));
}

export async function listIssues(teamId?: string, statusName?: string, assigneeId?: string, limit = 25): Promise<LinearIssue[]> {
  const c = getClient();
  const filter: any = {};
  if (teamId) filter.team = { id: { eq: teamId } };
  if (statusName) filter.state = { name: { eq: statusName } };
  if (assigneeId) filter.assignee = { id: { eq: assigneeId } };
  const issues = await c.issues({ filter: Object.keys(filter).length ? filter : undefined, first: limit });
  return (issues.nodes || []).map((i: any) => ({
    id: i.id,
    identifier: i.identifier,
    title: i.title,
    description: i.description,
    priority: i.priority,
    status: i.state?.name || "Unknown",
    assignee: i.assignee?.displayName || i.assignee?.name,
    assigneeId: i.assignee?.id,
    team: i.team?.name || "",
    teamId: i.team?.id || "",
    url: i.url,
    createdAt: i.createdAt,
    updatedAt: i.updatedAt,
  }));
}

export async function getIssue(issueId: string): Promise<LinearIssue | null> {
  const c = getClient();
  const i = await c.issue(issueId);
  if (!i) return null;
  const [state, assignee, team] = await Promise.all([i.state, i.assignee, i.team]);
  return {
    id: i.id,
    identifier: i.identifier,
    title: i.title,
    description: i.description,
    priority: i.priority,
    status: state?.name || "Unknown",
    assignee: assignee?.displayName || assignee?.name,
    assigneeId: assignee?.id,
    team: team?.name || "",
    teamId: team?.id || "",
    url: i.url,
    createdAt: i.createdAt,
    updatedAt: i.updatedAt,
  };
}

export async function createIssue(
  teamId: string,
  title: string,
  description?: string,
  priority?: number,
  assigneeId?: string,
  stateId?: string,
): Promise<LinearIssue> {
  const c = getClient();
  const i = await c.createIssue({ teamId, title, description, priority, assigneeId, stateId });
  const issue = await i.issue;
  if (!issue) throw new Error("Failed to create issue");
  const [state, assignee, team] = await Promise.all([issue.state, issue.assignee, issue.team]);
  return {
    id: issue.id,
    identifier: issue.identifier,
    title: issue.title,
    description: issue.description,
    priority: issue.priority,
    status: state?.name || "Unknown",
    assignee: assignee?.displayName || assignee?.name,
    assigneeId: assignee?.id,
    team: team?.name || "",
    teamId: team?.id || "",
    url: issue.url,
    createdAt: issue.createdAt,
    updatedAt: issue.updatedAt,
  };
}

export async function updateIssueStatus(issueId: string, stateId: string): Promise<LinearIssue> {
  const c = getClient();
  await c.issueUpdate(issueId, { stateId });
  const updated = await getIssue(issueId);
  if (!updated) throw new Error("Issue not found after update");
  return updated;
}

export async function searchIssues(query: string, limit = 10): Promise<LinearIssue[]> {
  const c = getClient();
  const issues = await c.issueSearch(query, { first: limit });
  return (issues.nodes || []).map((i: any) => ({
    id: i.id,
    identifier: i.identifier,
    title: i.title,
    description: i.description,
    priority: i.priority,
    status: i.state?.name || "Unknown",
    assignee: i.assignee?.displayName || i.assignee?.name,
    assigneeId: i.assignee?.id,
    team: i.team?.name || "",
    teamId: i.team?.id || "",
    url: i.url,
    createdAt: i.createdAt,
    updatedAt: i.updatedAt,
  }));
}

export async function listUsers(): Promise<LinearUser[]> {
  const c = getClient();
  const users = await c.users();
  return (users.nodes || []).map((u: any) => ({
    id: u.id,
    name: u.name,
    email: u.email,
    displayName: u.displayName,
  }));
}

export async function listWorkflowStates(teamId: string): Promise<{ id: string; name: string; type: string; position: number }[]> {
  const c = getClient();
  const team = await c.team(teamId);
  if (!team) throw new Error(`Team ${teamId} not found`);
  const states = await team.states();
  return (states.nodes || []).map((s: any) => ({
    id: s.id,
    name: s.name,
    type: s.type,
    position: s.position,
  }));
}

// ─── Smart Search ───────────────────────────────────────────────────────────

const PRIORITY_KEYWORDS: Record<string, number> = {
  urgent: 1, critical: 1, blocker: 1, emergency: 1, "production down": 1, p0: 1, hotfix: 1,
  high: 2, important: 2, needed: 2, must: 2, blocking: 2, p1: 2,
  medium: 3, normal: 3, moderate: 3, p2: 3,
  low: 4, minor: 4, nice: 4, backlog: 4, p3: 4, trivial: 4,
};

const TYPE_KEYWORDS: Record<string, string> = {
  bug: "Bug",
  defect: "Bug",
  error: "Bug",
  crash: "Bug",
  broken: "Bug",
  feature: "Feature",
  enhancement: "Feature",
  improvement: "Feature",
  new: "Feature",
  add: "Feature",
  task: "Task",
  chore: "Task",
  refactor: "Task",
  techdebt: "Task",
  "tech debt": "Task",
  story: "Story",
  epic: "Epic",
  spike: "Spike",
  investigation: "Spike",
  research: "Spike",
};

const TIME_RANGES: Record<string, number> = {
  today: 1,
  "this week": 7,
  "this month": 30,
  yesterday: 1,
  "last week": 14,
  "last month": 60,
  "past week": 7,
  "past month": 30,
  "past 7 days": 7,
  "past 14 days": 14,
  "past 30 days": 30,
};

interface SmartSearchResult {
  parsed: {
    team?: string;
    teamId?: string;
    priority?: number;
    priorityLabel?: string;
    issueType?: string;
    dateRange?: { from: string; label: string };
    assignee?: string;
    statusFilter?: string;
    rawQuery: string;
  };
  results: LinearIssue[];
  count: number;
}

export async function smartSearch(query: string, limit = 25): Promise<SmartSearchResult> {
  const lowerQuery = query.toLowerCase();
  const teams = await listTeams();
  const users = await listUsers();

  const parsed: SmartSearchResult["parsed"] = { rawQuery: query };

  // Extract team
  for (const team of teams) {
    if (lowerQuery.includes(team.name.toLowerCase()) || lowerQuery.includes(team.key.toLowerCase())) {
      parsed.team = team.name;
      parsed.teamId = team.id;
      break;
    }
  }

  // Extract priority
  for (const [keyword, priority] of Object.entries(PRIORITY_KEYWORDS)) {
    if (lowerQuery.includes(keyword)) {
      parsed.priority = priority;
      parsed.priorityLabel = ["", "Urgent", "High", "Medium", "Low"][priority];
      break;
    }
  }

  // Extract issue type
  for (const [keyword, type] of Object.entries(TYPE_KEYWORDS)) {
    if (lowerQuery.includes(keyword)) {
      parsed.issueType = type;
      break;
    }
  }

  // Extract time range
  for (const [keyword, days] of Object.entries(TIME_RANGES)) {
    if (lowerQuery.includes(keyword)) {
      const from = new Date();
      from.setDate(from.getDate() - days);
      parsed.dateRange = { from: from.toISOString(), label: keyword };
      break;
    }
  }

  // Extract assignee from "for <name>" or "assigned to <name>"
  const assigneeMatch = lowerQuery.match(/(?:for|assigned\s+to|by)\s+([a-z\s]+?)(?:\s+(?:this|last|in|with|and|,|$))/i)
    || lowerQuery.match(/(?:for|assigned\s+to|by)\s+(.+)$/i);
  if (assigneeMatch) {
    const nameHint = assigneeMatch[1].trim().toLowerCase();
    const matched = users.find(u =>
      u.name.toLowerCase().includes(nameHint) ||
      u.displayName.toLowerCase().includes(nameHint)
    );
    if (matched) {
      parsed.assignee = matched.displayName || matched.name;
    }
  }

  // Status keywords
  if (lowerQuery.includes("open") || lowerQuery.includes("active")) parsed.statusFilter = "Active";
  else if (lowerQuery.includes("done") || lowerQuery.includes("completed") || lowerQuery.includes("closed")) parsed.statusFilter = "Done";
  else if (lowerQuery.includes("in progress") || lowerQuery.includes("working")) parsed.statusFilter = "In Progress";
  else if (lowerQuery.includes("backlog")) parsed.statusFilter = "Backlog";
  else if (lowerQuery.includes("todo") || lowerQuery.includes("to do") || lowerQuery.includes("todo")) parsed.statusFilter = "Todo";

  // Build Linear filter
  const filter: any = {};
  if (parsed.teamId) filter.team = { id: { eq: parsed.teamId } };
  if (parsed.issueType) filter.type = { eq: parsed.issueType };
  if (parsed.priority) filter.priority = { eq: parsed.priority };
  if (parsed.assignee) {
    const assigneeUser = users.find(u =>
      (u.displayName || u.name).toLowerCase() === parsed.assignee!.toLowerCase()
    );
    if (assigneeUser) filter.assignee = { id: { eq: assigneeUser.id } };
  }
  if (parsed.dateRange) {
    filter.createdAt = { gte: parsed.dateRange.from };
  }

  const c = getClient();
  const issues = await c.issues({
    filter: Object.keys(filter).length ? filter : undefined,
    first: limit,
  });

  const results = (issues.nodes || []).map((i: any) => ({
    id: i.id,
    identifier: i.identifier,
    title: i.title,
    description: i.description,
    priority: i.priority,
    status: i.state?.name || "Unknown",
    assignee: i.assignee?.displayName || i.assignee?.name,
    assigneeId: i.assignee?.id,
    team: i.team?.name || "",
    teamId: i.team?.id || "",
    url: i.url,
    createdAt: i.createdAt,
    updatedAt: i.updatedAt,
  })) as LinearIssue[];

  return { parsed, results, count: results.length };
}

// ─── Velocity Analysis ──────────────────────────────────────────────────────

interface VelocityResult {
  teamId: string;
  teamName: string;
  weeks: number;
  weeklyThroughput: { week: string; completed: number; created: number }[];
  averageVelocity: number;
  trend: "improving" | "declining" | "stable";
  trendDelta: number;
  topContributors: { name: string; userId: string; completed: number }[];
  totalCompleted: number;
  totalCreated: number;
}

export async function analyzeVelocity(teamId: string, weeks = 4): Promise<VelocityResult> {
  const c = getClient();
  const team = await c.team(teamId);
  if (!team) throw new Error(`Team ${teamId} not found`);

  const teamName = team.name;
  const weeklyThroughput: VelocityResult["weeklyThroughput"] = [];
  const contributorMap = new Map<string, { name: string; userId: string; completed: number }>();

  const now = new Date();

  for (let w = weeks - 1; w >= 0; w--) {
    const weekEnd = new Date(now);
    weekEnd.setDate(weekEnd.getDate() - (w * 7));
    const weekStart = new Date(weekEnd);
    weekStart.setDate(weekStart.getDate() - 7);

    const weekLabel = `${weekStart.toISOString().slice(0, 10)} → ${weekEnd.toISOString().slice(0, 10)}`;

    // Completed issues in this week
    const completedIssues = await c.issues({
      filter: {
        team: { id: { eq: teamId } },
        state: { type: { eq: "completed" } },
        completedAt: { gte: weekStart.toISOString(), lte: weekEnd.toISOString() },
      },
      first: 200,
    });

    // Created issues in this week
    const createdIssues = await c.issues({
      filter: {
        team: { id: { eq: teamId } },
        createdAt: { gte: weekStart.toISOString(), lte: weekEnd.toISOString() },
      },
      first: 200,
    });

    const completedCount = (completedIssues.nodes || []).length;
    const createdCount = (createdIssues.nodes || []).length;

    weeklyThroughput.push({ week: weekLabel, completed: completedCount, created: createdCount });

    // Track contributors
    for (const issue of (completedIssues.nodes || [])) {
      if (issue.assignee?.id) {
        const existing = contributorMap.get(issue.assignee.id);
        const name = issue.assignee.displayName || issue.assignee.name || "Unknown";
        if (existing) {
          existing.completed++;
        } else {
          contributorMap.set(issue.assignee.id, { name, userId: issue.assignee.id, completed: 1 });
        }
      }
    }
  }

  // Calculate averages and trend
  const velocities = weeklyThroughput.map(w => w.completed);
  const averageVelocity = velocities.length > 0
    ? velocities.reduce((a, b) => a + b, 0) / velocities.length
    : 0;

  let trend: "improving" | "declining" | "stable" = "stable";
  let trendDelta = 0;

  if (velocities.length >= 2) {
    const recentHalf = velocities.slice(Math.floor(velocities.length / 2));
    const olderHalf = velocities.slice(0, Math.floor(velocities.length / 2));
    const recentAvg = recentHalf.reduce((a, b) => a + b, 0) / recentHalf.length;
    const olderAvg = olderHalf.reduce((a, b) => a + b, 0) / olderHalf.length;
    trendDelta = olderAvg > 0 ? ((recentAvg - olderAvg) / olderAvg) * 100 : 0;

    if (trendDelta > 10) trend = "improving";
    else if (trendDelta < -10) trend = "declining";
  }

  const topContributors = [...contributorMap.values()]
    .sort((a, b) => b.completed - a.completed)
    .slice(0, 5);

  const totalCompleted = velocities.reduce((a, b) => a + b, 0);
  const totalCreated = weeklyThroughput.reduce((a, w) => a + w.created, 0);

  return {
    teamId,
    teamName,
    weeks,
    weeklyThroughput,
    averageVelocity: Math.round(averageVelocity * 10) / 10,
    trend,
    trendDelta: Math.round(trendDelta * 10) / 10,
    topContributors,
    totalCompleted,
    totalCreated,
  };
}

// ─── Stale Issue Detection ──────────────────────────────────────────────────

interface StaleIssue extends LinearIssue {
  daysSinceUpdate: number;
  daysSinceCreation: number;
  timeInCurrentStatus: string;
}

interface StaleIssuesResult {
  teamId: string;
  teamName: string;
  staleDaysThreshold: number;
  totalStale: number;
  byAssignee: {
    assignee: string;
    assigneeId: string;
    issues: StaleIssue[];
    averageDaysStale: number;
  }[];
  oldestIssues: StaleIssue[];
}

export async function detectStaleIssues(teamId: string, staleDaysThreshold = 5): Promise<StaleIssuesResult> {
  const c = getClient();
  const team = await c.team(teamId);
  if (!team) throw new Error(`Team ${teamId} not found`);

  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - staleDaysThreshold);

  const issues = await c.issues({
    filter: {
      team: { id: { eq: teamId } },
      state: { type: { not: { eq: "completed" } } },
      updatedAt: { lte: cutoff.toISOString() },
    },
    first: 200,
  });

  const now = new Date();
  const staleIssues: StaleIssue[] = (issues.nodes || []).map((i: any) => {
    const updatedAt = new Date(i.updatedAt);
    const createdAt = new Date(i.createdAt);
    const daysSinceUpdate = Math.floor((now.getTime() - updatedAt.getTime()) / (1000 * 60 * 60 * 24));
    const daysSinceCreation = Math.floor((now.getTime() - createdAt.getTime()) / (1000 * 60 * 60 * 24));

    return {
      id: i.id,
      identifier: i.identifier,
      title: i.title,
      description: i.description,
      priority: i.priority,
      status: i.state?.name || "Unknown",
      assignee: i.assignee?.displayName || i.assignee?.name || "Unassigned",
      assigneeId: i.assignee?.id || "unassigned",
      team: team.name,
      teamId,
      url: i.url,
      createdAt: i.createdAt,
      updatedAt: i.updatedAt,
      daysSinceUpdate,
      daysSinceCreation,
      timeInCurrentStatus: formatDuration(daysSinceUpdate),
    };
  });

  // Group by assignee
  const byAssigneeMap = new Map<string, { assignee: string; assigneeId: string; issues: StaleIssue[] }>();
  for (const issue of staleIssues) {
    const key = issue.assigneeId || "unassigned";
    const existing = byAssigneeMap.get(key);
    if (existing) {
      existing.issues.push(issue);
    } else {
      byAssigneeMap.set(key, {
        assignee: issue.assignee,
        assigneeId: issue.assigneeId,
        issues: [issue],
      });
    }
  }

  const byAssignee = [...byAssigneeMap.values()]
    .map(group => ({
      ...group,
      averageDaysStale: Math.round(
        group.issues.reduce((sum, i) => sum + i.daysSinceUpdate, 0) / group.issues.length
      ),
    }))
    .sort((a, b) => b.issues.length - a.issues.length);

  const oldestIssues = [...staleIssues]
    .sort((a, b) => b.daysSinceUpdate - a.daysSinceUpdate)
    .slice(0, 5);

  return {
    teamId,
    teamName: team.name,
    staleDaysThreshold,
    totalStale: staleIssues.length,
    byAssignee,
    oldestIssues,
  };
}

function formatDuration(days: number): string {
  if (days === 0) return "today";
  if (days === 1) return "1 day";
  if (days < 7) return `${days} days`;
  if (days < 30) return `${Math.floor(days / 7)} weeks`;
  return `${Math.floor(days / 30)} months`;
}

// ─── Priority Suggestion ────────────────────────────────────────────────────

const URGENCY_SIGNALS: Record<number, string[]> = {
  1: [
    "production down", "outage", "data loss", "security", "breach", "critical",
    "blocker", "emergency", "hotfix", "p0", "sev0", "sev1", "all users affected",
    "cannot access", "completely broken", "service unavailable", "incident",
    "urgent", "immediately", "asap", "right now",
  ],
  2: [
    "high priority", "important", "blocking", "blocks other", "needed for",
    "customer impact", "affects multiple", "regression", " degraded",
    "workaround needed", "p1", "sev2", "significant",
  ],
  3: [
    "medium", "should", "would be nice", "improve", "enhancement",
    "moderate", "p2", "sev3", "reasonable",
  ],
  4: [
    "low", "minor", "cosmetic", "nice to have", "someday", "backlog",
    "trivial", "p3", "nit", "polish", "cleanup",
  ],
};

interface PrioritySuggestion {
  issueId: string;
  identifier: string;
  title: string;
  currentPriority: number;
  currentPriorityLabel: string;
  suggestedPriority: number;
  suggestedPriorityLabel: string;
  confidence: "high" | "medium" | "low";
  signalsFound: string[];
  reasoning: string;
}

export async function suggestPriority(issueIds: string[]): Promise<PrioritySuggestion[]> {
  const c = getClient();
  const results: PrioritySuggestion[] = [];

  const PRIORITY_LABELS = ["", "Urgent", "High", "Medium", "Low"];

  for (const issueId of issueIds) {
    const issue = await c.issue(issueId);
    if (!issue) {
      results.push({
        issueId,
        identifier: issueId,
        title: "Issue not found",
        currentPriority: 0,
        currentPriorityLabel: "None",
        suggestedPriority: 3,
        suggestedPriorityLabel: "Medium",
        confidence: "low",
        signalsFound: [],
        reasoning: `Issue ${issueId} not found`,
      });
      continue;
    }

    const text = `${issue.title || ""} ${issue.description || ""}`.toLowerCase();
    const signalsFound: string[] = [];
    const signalScores: number[] = [];

    for (const [priority, keywords] of Object.entries(URGENCY_SIGNALS)) {
      for (const keyword of keywords) {
        if (text.includes(keyword)) {
          signalsFound.push(keyword);
          signalScores.push(parseInt(priority));
        }
      }
    }

    // Weighted scoring: lower number = higher urgency
    let suggestedPriority = issue.priority || 3;
    let confidence: "high" | "medium" | "low" = "low";
    let reasoning = "No urgency signals detected in description.";

    if (signalScores.length > 0) {
      // Weighted average favoring urgency
      const weights = signalScores.map(s => 1 / s);
      const totalWeight = weights.reduce((a, b) => a + b, 0);
      const weightedSum = signalScores.reduce((sum, s, i) => sum + s * weights[i], 0);
      suggestedPriority = Math.round(weightedSum / totalWeight);
      suggestedPriority = Math.max(1, Math.min(4, suggestedPriority));

      confidence = signalsFound.length >= 3 ? "high" : signalsFound.length >= 2 ? "medium" : "low";

      if (suggestedPriority < (issue.priority || 3)) {
        reasoning = `Found ${signalsFound.length} urgency signal(s): ${signalsFound.slice(0, 3).join(", ")}. Recommend higher priority.`;
      } else if (suggestedPriority > (issue.priority || 3)) {
        reasoning = `Found ${signalsFound.length} signal(s) but they suggest lower urgency. Recommend lower priority.`;
      } else {
        reasoning = `Found ${signalsFound.length} signal(s) that confirm current priority level.`;
      }
    }

    results.push({
      issueId: issue.id,
      identifier: issue.identifier,
      title: issue.title,
      currentPriority: issue.priority || 0,
      currentPriorityLabel: PRIORITY_LABELS[issue.priority || 0] || "None",
      suggestedPriority,
      suggestedPriorityLabel: PRIORITY_LABELS[suggestedPriority],
      confidence,
      signalsFound,
      reasoning,
    });
  }

  return results;
}

// ─── Workload Report ────────────────────────────────────────────────────────

interface WorkloadEntry {
  assignee: string;
  assigneeId: string;
  totalOpen: number;
  urgent: number;
  high: number;
  medium: number;
  low: number;
  none: number;
  overloaded: boolean;
  oldestUnassignedDays: number | null;
}

interface WorkloadReport {
  teamId: string;
  teamName: string;
  totalOpenIssues: number;
  assignees: WorkloadEntry[];
  overloadedMembers: WorkloadEntry[];
  unassignedIssues: number;
  priorityDistribution: { urgent: number; high: number; medium: number; low: number; none: number };
}

export async function workloadReport(teamId: string): Promise<WorkloadReport> {
  const c = getClient();
  const team = await c.team(teamId);
  if (!team) throw new Error(`Team ${teamId} not found`);

  const issues = await c.issues({
    filter: {
      team: { id: { eq: teamId } },
      state: { type: { not: { eq: "completed" } } },
    },
    first: 200,
  });

  const now = new Date();
  const workloadMap = new Map<string, {
    assignee: string;
    assigneeId: string;
    issues: { priority: number; updatedAt: string }[];
  }>();

  let unassignedCount = 0;
  let totalOpen = 0;
  const priorityDist = { urgent: 0, high: 0, medium: 0, low: 0, none: 0 };

  for (const issue of (issues.nodes || [])) {
    totalOpen++;
    const p = issue.priority || 0;
    if (p === 1) priorityDist.urgent++;
    else if (p === 2) priorityDist.high++;
    else if (p === 3) priorityDist.medium++;
    else if (p === 4) priorityDist.low++;
    else priorityDist.none++;

    const assigneeId = issue.assignee?.id;
    const assigneeName = issue.assignee?.displayName || issue.assignee?.name;

    if (!assigneeId || !assigneeName) {
      unassignedCount++;
      continue;
    }

    const existing = workloadMap.get(assigneeId);
    if (existing) {
      existing.issues.push({ priority: p, updatedAt: issue.updatedAt });
    } else {
      workloadMap.set(assigneeId, {
        assignee: assigneeName,
        assigneeId,
        issues: [{ priority: p, updatedAt: issue.updatedAt }],
      });
    }
  }

  const HIGH_PRIORITY_THRESHOLD = 3;
  const HIGH_TOTAL_THRESHOLD = 8;

  const assignees: WorkloadEntry[] = [...workloadMap.values()]
    .map(entry => {
      const counts = { urgent: 0, high: 0, medium: 0, low: 0, none: 0 };
      let oldestDays: number | null = null;

      for (const issue of entry.issues) {
        if (issue.priority === 1) counts.urgent++;
        else if (issue.priority === 2) counts.high++;
        else if (issue.priority === 3) counts.medium++;
        else if (issue.priority === 4) counts.low++;
        else counts.none++;

        const daysSince = Math.floor(
          (now.getTime() - new Date(issue.updatedAt).getTime()) / (1000 * 60 * 60 * 24)
        );
        if (oldestDays === null || daysSince > oldestDays) oldestDays = daysSince;
      }

      const overloaded =
        counts.urgent >= HIGH_PRIORITY_THRESHOLD ||
        (counts.urgent + counts.high) >= HIGH_TOTAL_THRESHOLD ||
        entry.issues.length >= HIGH_TOTAL_THRESHOLD;

      return {
        assignee: entry.assignee,
        assigneeId: entry.assigneeId,
        totalOpen: entry.issues.length,
        urgent: counts.urgent,
        high: counts.high,
        medium: counts.medium,
        low: counts.low,
        none: counts.none,
        overloaded,
        oldestUnassignedDays: oldestDays,
      };
    })
    .sort((a, b) => b.urgent - a.urgent || b.totalOpen - a.totalOpen);

  return {
    teamId,
    teamName: team.name,
    totalOpenIssues: totalOpen,
    assignees,
    overloadedMembers: assignees.filter(a => a.overloaded),
    unassignedIssues: unassignedCount,
    priorityDistribution: priorityDist,
  };
}
