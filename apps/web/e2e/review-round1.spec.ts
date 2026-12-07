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

test("?tab=matches opens Ranked matches, and a rejected filter keeps the controls", async ({ browser }) => {
  // #34: "Invite via Ranked matches" opened Team; #26: a failed query replaced the filters with an error.
  const page = await login(browser, "ops@aptura.dev");
  const ids = await projectIds(page);
  await page.goto(`/ops/projects/${ids[ATLAS]}?tab=matches`);
  await expect(page.getByRole("button", { name: "Ranked matches" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("Ranking preset")).toBeVisible();
  // Out of range: clamped before sending, so the ranking still loads and the controls stay.
  await page.getByLabel("Spare hours next week (min)").fill("150");
  await expect(page.getByLabel("Ranking preset")).toBeVisible();
  await expect(page.getByTestId("matches-error")).toHaveCount(0);
});
