import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6, CodeRabbit round 1: browser regressions for the ops shell and the project page.
const headers = { "X-Requested-With": "fetch" };
const ATLAS = "Atlas: AI code evaluation";
const MERIDIAN = "Meridian: clinical answer review";

async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/(ops|expert)/);
  return page;
}

async function projectIds(page: Page): Promise<Record<string, string>> {
  const all: { id: string; name: string }[] = await (await page.request.get("/api/v1/ops/projects", { headers })).json();
  return Object.fromEntries(all.map((p) => [p.name, p.id]));
}

test("an ops user with no projects can still open account settings", async ({ browser }) => {
  // #6: the empty-project gate replaced every page, including password and accessibility settings.
  const page = await login(browser, "ops.unassigned@aptura.dev");
  await page.goto("/ops/settings");
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await page.goto("/ops/projects");
  await expect(page.getByText("No projects assigned yet")).toBeVisible();
});

test("switching project on a project's page opens the newly selected project", async ({ browser }) => {
  // #7: the header changed but the page kept showing (and acting on) the previous project.
  const page = await login(browser, "ops.multi@aptura.dev");
  const ids = await projectIds(page);
  await page.goto(`/ops/projects/${ids[ATLAS]}`);
  await expect(page.getByRole("heading", { name: ATLAS })).toBeVisible();
  await page.getByTestId("project-switcher").first().selectOption({ label: MERIDIAN });
  await page.waitForURL(`**/ops/projects/${ids[MERIDIAN]}`);
  await expect(page.getByRole("heading", { name: MERIDIAN })).toBeVisible();
});

test("?tab=matches opens Ranked matches", async ({ browser }) => {
  // #34: "Invite via Ranked matches" opened Team; #26: a failed query replaced the filters with an error.
  const page = await login(browser, "ops@aptura.dev");
  const ids = await projectIds(page);
  await page.goto(`/ops/projects/${ids[ATLAS]}?tab=matches`);
  await expect(page.getByRole("button", { name: "Ranked matches" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("Ranking preset")).toBeVisible();
});

// PR 6, CodeRabbit round 2.
test("a failed ranking request keeps the filters, and the next request brings the results back", async ({ browser }) => {
  const page = await login(browser, "ops@aptura.dev");
  const ids = await projectIds(page);
  await page.goto(`/ops/projects/${ids[ATLAS]}?tab=matches`);
  await expect(page.getByLabel("Ranking preset")).toBeVisible();
  // The API refuses this one filter value (422, so no automatic retries).
  await page.route("**/api/v1/ops/projects/*/matches?*min_coverage=0.8*", (route) =>
    route.fulfill({ status: 422, contentType: "application/json", body: JSON.stringify({ detail: { code: "invalid_filter", message: "Rejected for the test" } }) }));
  const failed = page.waitForResponse((r) => r.url().includes("min_coverage=0.8") && r.status() === 422);
  await page.getByLabel("Minimum evidence coverage").selectOption("0.8");
  await failed;
  await expect(page.getByTestId("matches-error")).toBeVisible();
  await expect(page.getByLabel("Ranking preset")).toBeEnabled();
  await expect(page.getByLabel("Minimum evidence coverage")).toBeEnabled();
  await page.unroute("**/api/v1/ops/projects/*/matches?*min_coverage=0.8*");
  const ok = page.waitForResponse((r) => r.url().includes("min_coverage=0.5") && r.ok());
  await page.getByLabel("Minimum evidence coverage").selectOption("0.5");
  await ok;
  await expect(page.getByTestId("matches-error")).toHaveCount(0);
});

test("clamped spare hours still load the ranking", async ({ browser }) => {
  const page = await login(browser, "ops@aptura.dev");
  const ids = await projectIds(page);
  await page.goto(`/ops/projects/${ids[ATLAS]}?tab=matches`);
  const loaded = page.waitForResponse((r) => r.url().includes("/matches?") && r.url().includes("min_spare_hours=80") && r.ok());
  await page.getByLabel("Spare hours next week (min)").fill("150");
  await loaded;
  await expect(page.getByLabel("Ranking preset")).toBeVisible();
  await expect(page.getByTestId("matches-error")).toHaveCount(0);
});

test("switching project on an expert's record goes back to the talent list", async ({ browser }) => {
  const page = await login(browser, "ops.multi@aptura.dev");
  const found: { id: string }[] = await (await page.request.get("/api/v1/ops/talent", { headers })).json();
  expect(found.length).toBeGreaterThan(0);
  await page.goto(`/ops/experts/${found[0].id}`);
  await page.getByTestId("project-switcher").first().selectOption({ label: MERIDIAN });
  await page.waitForURL("**/ops/talent");
  await expect(page).toHaveURL(/\/ops\/talent$/);
});

test("an attempt that counts for another project shows as evidence, without a review link", async ({ browser }) => {
  const page = await login(browser, "ops.atlas@aptura.dev");
  const found: { id: string }[] = await (await page.request.get("/api/v1/ops/talent", { headers })).json();
  let expertId: string | undefined;
  for (const x of found) {
    const rec = await (await page.request.get(`/api/v1/ops/experts/${x.id}`, { headers })).json();
    if (rec.access === "project") { expertId = x.id; break; }
  }
  expect(expertId, "an expert linked to Atlas").toBeTruthy();
  // Add an evidence-only attempt to the real project record, in the shape the API returns for project access.
  await page.route(`**/api/v1/ops/experts/${expertId}`, async (route) => {
    const res = await route.fetch();
    const rec = await res.json();
    rec.attempts = [...rec.attempts, { id: "00000000-0000-4000-8000-000000000001", assessment: "Elsewhere screen", version: 2, status: "passed", final_score: 88, valid_until: null, evidence_only: true }];
    await route.fulfill({ response: res, json: rec });
  });
  await page.goto(`/ops/experts/${expertId}`);
  const row = page.getByTestId("attempt-evidence");
  await expect(row).toContainText("Elsewhere screen v2");
  await expect(row).toContainText("Result from another project");
  await expect(row).not.toContainText("Attempt");
  await expect(row.getByRole("link")).toHaveCount(0);
  await expect(page.locator('a[href="/ops/reviews/00000000-0000-4000-8000-000000000001"]')).toHaveCount(0);
});

test("an interview under a project policy for interviews asks for its declarations before Start", async ({ browser }) => {
  const page = await login(browser, "maya.chen@example.com");
  const id = "00000000-0000-4000-8000-0000000000aa";
  const key = "project:p1@2#clinical_judgement";
  const base = { id, name: "Clinical screen", description: "", status: "invited", due_at: null, questions: [], answers: {},
    outcome: null, feedback: null, answer_formats: ["text"], duration_minutes: null, format: "async", mode: null,
    declarations: [{ key, text: "I will use my own clinical judgement.", policy_id: "project:p1", declared: false }] };
  let sent: unknown = null;
  await page.route(`**/api/v1/me/interviews/${id}`, (route) => route.fulfill({ json: base }));
  await page.route(`**/api/v1/me/interviews/${id}/start`, async (route) => {
    sent = route.request().postDataJSON();
    await route.fulfill({ json: { ...base, status: "in_progress", declarations: [{ ...base.declarations[0], declared: true }] } });
  });
  await page.goto(`/expert/interviews/${id}`);
  const box = page.getByTestId("interview-declarations");
  await expect(box).toContainText("I will use my own clinical judgement.");
  const start = page.getByRole("button", { name: "Start interview" });
  await expect(start).toBeDisabled();
  await box.getByRole("checkbox").check();
  await expect(start).toBeEnabled();
  await start.click();
  await expect.poll(() => sent).toEqual({ declarations: [key] });
});

test("rejoining a live interview already in progress isn't blocked by declarations made at Start", async ({ browser }) => {
  const page = await login(browser, "maya.chen@example.com");
  const id = "00000000-0000-4000-8000-0000000000ab";
  // Declarations are only asked before Start; an interview in progress shows them unticked (e.g. made on another
  // device), and the expert must still be able to rejoin the call.
  const view = { id, name: "Clinical live screen", description: "", status: "in_progress", due_at: null, questions: [], answers: {},
    outcome: null, feedback: null, answer_formats: ["text"], duration_minutes: 20, format: "live", mode: "live",
    declarations: [{ key: "project:p1@2#clinical_judgement", text: "I will use my own clinical judgement.", policy_id: "project:p1", declared: false }] };
  const live = { format: "live", mode: "live", status: "in_progress", disclosure: "AI interviewer.",
    availability: { available: true, transport: "fixture", reason: null }, deadline_at: null, server_now: new Date().toISOString(),
    room: { status: "active", end_reason: null, transport: "fixture" }, transcript: [] };
  await page.route(`**/api/v1/me/interviews/${id}`, (route) => route.fulfill({ json: view }));
  await page.route(`**/api/v1/me/interviews/${id}/live`, (route) => route.fulfill({ json: live }));
  await page.goto(`/expert/interviews/${id}`);
  const rejoin = page.getByRole("button", { name: "Rejoin live interview" });
  await expect(rejoin).toBeVisible();
  await page.getByLabel(/I understand this is an AI interviewer/).check();
  await expect(rejoin).toBeEnabled();
});
