import { expect, test, type Page } from "@playwright/test";

// Regressions found by hand on 2026-12-07: a pilot reviewer's page crashed when the draft's policy had structured
// rules (React can't render an object), and opening ops Settings switched a light screen to dark.
const H = { "X-Requested-With": "fetch" };

async function login(page: Page, email: string, landing: RegExp) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(landing);
}

test("a pilot reviewer can open a draft whose policy has structured rules and declarations", async ({ browser }) => {
  const reviewer = await (await browser.newContext()).newPage();
  const errors: string[] = [];
  reviewer.on("pageerror", (e) => errors.push(e.message));
  await login(reviewer, "maya.chen@example.com", /\/expert/);
  const me = await (await reviewer.request.get("/api/v1/auth/me", { headers: H })).json();

  const ops = await (await browser.newContext()).newPage();
  await login(ops, "ops@aptura.dev", /\/ops/);
  const draft = await (await ops.request.post("/api/v1/ops/assessments", { headers: H, data: {
    name: `System design pilot ${Date.now()}`, skill_tags: ["System design"], draft: true,
    version: {
      passing_score: 60, max_attempts: 1, time_limit_minutes: 20,
      questions: [{ id: "q1", type: "mcq", prompt: "Which store suits a write-heavy event log?",
        options: [{ id: "a", text: "An append-only log" }, { id: "b", text: "A single SQL row" }], correct: ["a"] }],
      policy: { permitted_tools: "Your own notes only.", rules: { max_sources: 3, ai_tools_allowed: false },
        declarations: [{ id: "own_work", text: "I answered these questions on my own, without help." }] },
    },
  } })).json();
  expect(draft.versions?.[0]?.id, JSON.stringify(draft)).toBeTruthy();
  const pilot = await ops.request.post(`/api/v1/ops/assessment-versions/${draft.versions[0].id}/pilots`, { headers: H, data: { expert_id: me.expert_id } });
  expect(pilot.status()).toBe(201);
  const { id } = await pilot.json();

  await reviewer.goto(`/expert/pilot-reviews/${id}`);
  await expect(reviewer.getByText("Which store suits a write-heavy event log?")).toBeVisible();
  await expect(reviewer.getByText(/max sources/i)).toBeVisible();
  await expect(reviewer.getByText("I answered these questions on my own, without help.")).toBeVisible();
  await expect(reviewer.getByText(/couldn.t load/i)).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("opening ops Settings keeps the theme the person is using", async ({ browser }) => {
  // The operating system prefers dark and the stored account theme follows the system, but the person switched this
  // browser to light with the header toggle: Settings must not flip it.
  const ctx = await browser.newContext({ colorScheme: "dark" });
  const page = await ctx.newPage();
  await login(page, "ops@aptura.dev", /\/ops/);
  await page.evaluate(() => localStorage.setItem("theme", "light"));
  await page.reload();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await page.goto("/ops/settings");
  await expect(page.locator("#s-theme")).toHaveValue("light");
  await page.waitForTimeout(500);
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await ctx.close();
});
