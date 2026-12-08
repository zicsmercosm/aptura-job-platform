import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6: project-scoped operations in the browser. Ops see only their assigned projects; switching projects drops every
// cached answer from the previous project; an ops user with no projects gets an empty state; revocation takes effect on
// the next request; experts see staffing opportunities without the project's confidential details.
const headers = { "X-Requested-With": "fetch" };

async function login(browser: Browser, email: string, viewport?: { width: number; height: number }): Promise<Page> {
  const page = await (await browser.newContext(viewport ? { viewport } : {})).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/(ops|expert)/);
  return page;
}

const ATLAS = "Atlas: AI code evaluation";
const MERIDIAN = "Meridian: clinical answer review";

test("an ops user assigned to one project sees only that project", async ({ browser }) => {
  const page = await login(browser, "ops.atlas@aptura.dev");
  await page.goto("/ops/projects");
  await expect(page.getByRole("link", { name: ATLAS }).first()).toBeVisible();
  await expect(page.getByText(MERIDIAN)).toHaveCount(0);
  // A direct link to another project's record is refused by the API, not just hidden.
  const projects: { id: string; name: string }[] = await (await page.request.get("/api/v1/ops/projects", { headers })).json();
  expect(projects.map((p) => p.name)).toEqual([ATLAS]);
  const admin = await login(browser, "ops@aptura.dev");
  const all: { id: string; name: string }[] = await (await admin.request.get("/api/v1/ops/projects", { headers })).json();
  const meridian = all.find((p) => p.name === MERIDIAN)!;
  expect((await page.request.get(`/api/v1/ops/projects/${meridian.id}`, { headers })).status()).toBe(404);
  expect((await page.request.get("/api/v1/ops/projects", { headers: { ...headers, "X-Project-Scope": meridian.id } })).status()).toBe(403);
});

test("switching projects updates the page and never shows the previous project's data", async ({ browser }) => {
  const page = await login(browser, "ops.multi@aptura.dev");
  const switcher = page.getByTestId("project-switcher").first();
  await expect(switcher).toBeVisible();
  // Ordinary ops get their projects only (no "All projects").
  await expect(switcher.locator("option")).toHaveText([ATLAS, MERIDIAN, "Shared platform work"]);
  await switcher.selectOption({ label: ATLAS });
  await page.goto("/ops/projects");
  await expect(page.getByRole("link", { name: ATLAS }).first()).toBeVisible();
  await page.getByTestId("project-switcher").first().selectOption({ label: MERIDIAN });
  await expect(page.getByRole("link", { name: MERIDIAN }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: ATLAS })).toHaveCount(0);
  // The selection survives a reload (per user, in this browser) and is re-validated by the API.
  await page.reload();
  await expect(page.getByTestId("project-switcher").first()).toHaveValue(/.+/);
  await expect(page.getByRole("link", { name: MERIDIAN }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: ATLAS })).toHaveCount(0);
});

test("an ops user with no projects gets an empty state", async ({ browser }) => {
  const page = await login(browser, "ops.unassigned@aptura.dev");
  await expect(page.getByText("No projects assigned yet")).toBeVisible();
  const res = await page.request.get("/api/v1/ops/projects", { headers });
  expect(await res.json()).toEqual([]);
});

test("admins see every project, manage access, and revocation applies on the next request", async ({ browser }) => {
  const admin = await login(browser, "ops@aptura.dev");
  await expect(admin.getByTestId("project-switcher").first().locator("option").first()).toHaveText("All projects");
  await admin.goto("/ops/team");
  await expect(admin.getByRole("heading", { name: "Team access" })).toBeVisible();
  const card = admin.getByTestId("ops-user-ops.meridian@aptura.dev");
  await expect(card.getByRole("button", { name: `Revoke ${MERIDIAN} from Ben Hughes` })).toBeVisible();

  const target = await login(browser, "ops.meridian@aptura.dev");
  await target.goto("/ops/projects");
  await expect(target.getByRole("link", { name: MERIDIAN }).first()).toBeVisible();

  await card.getByRole("button", { name: `Revoke ${MERIDIAN} from Ben Hughes` }).click();
  await admin.getByRole("textbox", { name: "Reason" }).fill("Browser test: moved to another team");
  await admin.getByRole("button", { name: "Revoke access" }).click();
  try {
    await expect(card.getByText("No projects")).toBeVisible();
    await target.reload();
    await expect(target.getByText("No projects assigned yet")).toBeVisible();

    // Restore through the UI (the path under test).
    await card.getByLabel("Project to assign to Ben Hughes").selectOption({ label: MERIDIAN });
    await card.getByRole("button", { name: "Assign", exact: true }).click();
    await expect(card.getByRole("button", { name: `Revoke ${MERIDIAN} from Ben Hughes` })).toBeVisible();
    await target.reload();
    await expect(target.getByText("No projects assigned yet")).toHaveCount(0);
  } finally {
    // Whatever failed above, leave the demo assignment in place for later runs (already active is fine).
    const users: { users: { id: string; email: string; assignments: { project_name: string; active: boolean }[] }[] } =
      await (await admin.request.get("/api/v1/admin/ops-users", { headers })).json();
    const ben = users.users.find((u) => u.email === "ops.meridian@aptura.dev")!;
    if (!ben.assignments.some((a) => a.active && a.project_name === MERIDIAN)) {
      const all: { id: string; name: string }[] = await (await admin.request.get("/api/v1/ops/projects", { headers })).json();
      await admin.request.post(`/api/v1/admin/ops-users/${ben.id}/assignments`, {
        headers, data: { project_id: all.find((p) => p.name === MERIDIAN)!.id, note: "Restored by the browser test" } });
    }
  }
});

test("ordinary ops can't open the team access page or its API", async ({ browser }) => {
  const page = await login(browser, "ops.atlas@aptura.dev");
  await expect(page.getByRole("link", { name: "Team access" })).toHaveCount(0);
  expect((await page.request.get("/api/v1/admin/ops-users", { headers })).status()).toBe(403);
});

test("the project switcher is in the mobile menu", async ({ browser }) => {
  const page = await login(browser, "ops.multi@aptura.dev", { width: 390, height: 844 });
  await page.getByRole("button", { name: "Open navigation" }).click();
  await expect(page.locator("#project-switcher-mobile")).toBeVisible();
});

test("the compliance workspace shows locked safeguards and approved templates for the selected project", async ({ browser }) => {
  const page = await login(browser, "ops.atlas@aptura.dev");
  await page.goto("/ops/compliance");
  const ws = page.getByTestId("compliance-workspace");
  await expect(ws.getByRole("heading", { name: "Platform safeguards" })).toBeVisible();
  await expect(ws.getByText("Client confidentiality acknowledgement")).toBeVisible();
  await ws.getByLabel(/Client confidentiality acknowledgement/).check();
  await ws.getByRole("button", { name: "Save draft and preview" }).click();
  await expect(ws.getByTestId("policy-preview").first()).toContainText("What experts will see");
  await expect(ws.getByTestId("policy-preview").first()).toContainText("client's name");
  await ws.getByRole("button", { name: "Discard draft" }).click();
});

test("an expert sees additional work next to their availability, without the project's name", async ({ browser }) => {
  const page = await login(browser, "maya.chen@example.com");
  const card = page.getByTestId("additional-work");
  await expect(card).toBeVisible();
  const opp = card.getByTestId("opportunity").filter({ hasText: "Python code-evaluation sprint" });
  await expect(opp).toBeVisible();
  await expect(card).not.toContainText("Atlas");
  await expect(card).toContainText("not an assignment or a promise of work");
  await opp.getByLabel("Extra hours you could do").fill("10");
  await expect(opp).toContainText("USD 550.00");
  await opp.getByRole("button", { name: /I'm interested|Update/ }).click();
  await expect(opp).toContainText("Interest sent");
  await opp.getByRole("button", { name: "Withdraw interest" }).click();
  await expect(opp).toContainText("Withdrawn");
});

test("expert records open for project ops: a candidate summary for unlinked experts, contracts without hashes", async ({ browser }) => {
  // CodeRabbit #46/#47: the page read full-record fields (integrity signals, contract sha256) that project and summary
  // responses leave out, so it crashed for project ops.
  const page = await login(browser, "ops.atlas@aptura.dev");
  const found: { id: string }[] = await (await page.request.get("/api/v1/ops/talent", { headers })).json();
  let summaryId: string | undefined;
  let projectId: string | undefined;
  for (const x of found) {
    const rec = await (await page.request.get(`/api/v1/ops/experts/${x.id}`, { headers })).json();
    if (rec.access === "summary" && !summaryId) summaryId = x.id;
    if (rec.access === "project" && rec.contracts.length > 0 && !projectId) projectId = x.id;
    if (summaryId && projectId) break;
  }
  expect(summaryId, "an expert with no link to Atlas").toBeTruthy();
  expect(projectId, "an Atlas expert who signed the MSA").toBeTruthy();
  await page.goto(`/ops/experts/${summaryId}`);
  await expect(page.getByTestId("candidate-summary")).toBeVisible();
  await expect(page.getByText("Candidate summary for talent discovery")).toBeVisible();
  await page.goto(`/ops/experts/${projectId}`);
  await expect(page.getByTestId("contract-line").first()).toBeVisible();
  await expect(page.getByTestId("contract-line").first()).not.toContainText("sha256");
});
