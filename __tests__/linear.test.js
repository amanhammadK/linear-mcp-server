jest.mock("@linear/sdk", () => {
  const mockClient = {
    teams: jest.fn().mockResolvedValue({ nodes: [{ id: "t1", name: "Auth", key: "AUTH", description: "Auth team", issueCount: 10 }] }),
    team: jest.fn().mockResolvedValue({ id: "t1", name: "Auth", states: jest.fn().mockResolvedValue({ nodes: [{ id: "s1", name: "Todo", type: "unstarted", position: 0 }] }) }),
    issues: jest.fn().mockResolvedValue({ nodes: [] }),
    issue: jest.fn().mockResolvedValue(null),
    users: jest.fn().mockResolvedValue({ nodes: [{ id: "u1", name: "Alice", email: "a@b.com", displayName: "Alice Smith" }] }),
    issueSearch: jest.fn().mockResolvedValue({ nodes: [] }),
    createIssue: jest.fn().mockResolvedValue({ issue: null }),
    issueUpdate: jest.fn().mockResolvedValue({}),
  };
  return { LinearClient: jest.fn(() => mockClient) };
});

const { listTeams, listIssues, smartSearch } = require("../src/linear.ts");

describe("linear-mcp-server", () => {
  beforeEach(() => { process.env.LINEAR_API_KEY = "test"; });

  test("listTeams returns mapped teams", async () => {
    const teams = await listTeams();
    expect(teams).toHaveLength(1);
    expect(teams[0].name).toBe("Auth");
    expect(teams[0].key).toBe("AUTH");
  });

  test("listIssues returns array", async () => {
    const issues = await listIssues();
    expect(Array.isArray(issues)).toBe(true);
  });

  test("smartSearch parses team name", async () => {
    const result = await smartSearch("bugs in Auth team");
    expect(result.parsed.team).toBe("Auth");
    expect(result.parsed.teamId).toBe("t1");
  });

  test("smartSearch parses priority", async () => {
    const result = await smartSearch("urgent issues");
    expect(result.parsed.priority).toBe(1);
    expect(result.parsed.priorityLabel).toBe("Urgent");
  });

  test("smartSearch parses time range", async () => {
    const result = await smartSearch("issues this week");
    expect(result.parsed.dateRange).toBeDefined();
    expect(result.parsed.dateRange.label).toBe("this week");
  });
});
