import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6: task-based projects (ops set a minimum and maximum time per task) and one-click demo logins.
const VELA = "Vela: per-task code review";

async function demoLogin(browser: Browser, name: string, home: RegExp): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByRole("button", { name: new RegExp(`^Use demo account ${name}`) }).click();
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(home);
  return page;
}

test("a demo account button fills the email and password; the person still presses Sign in", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByLabel("Email")).toHaveValue("");
  await page.getByRole("button", { name: /^Use demo account Carla Diaz/ }).click();
  await expect(page.getByLabel("Email")).toHaveValue("ops.multi@aptura.dev");
  await expect(page.getByLabel("Password")).toHaveValue("demo1234");
  await expect(page.getByRole("button", { name: /^Use demo account Carla Diaz/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/\/login/); // nothing is submitted until Sign in is pressed
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/ops/);
  await expect(page.getByTestId("project-switcher").first()).toBeVisible();
});

test("an expert sees a per-task opportunity as a range of tasks and earnings, without the project's name", async ({ browser }) => {
  const page = await demoLogin(browser, "Maya Chen", /\/expert/);
  const card = page.getByTestId("additional-work");
  const opp = card.getByTestId("opportunity").filter({ hasText: "Per-task Python review batch" });
  await expect(opp).toBeVisible();
  await expect(card).not.toContainText("Vela");
  await expect(opp).toContainText("8–15 min");
  await opp.getByLabel("Extra hours you could do").fill("6");
  // 6h = 360 min: 360/15 = 24 tasks at the slowest pace, 360/8 = 45 at the fastest; x USD 4.50.
  await expect(opp.getByTestId("task-estimate")).toContainText("24–45 tasks");
  await expect(opp.getByTestId("task-estimate")).toContainText("USD 108.00–202.50");
  await expect(opp.getByTestId("task-estimate")).toContainText("paid per accepted task");
  // The hourly opportunity next to it keeps its hourly estimate.
  const hourly = card.getByTestId("opportunity").filter({ hasText: "Python code-evaluation sprint" });
  await hourly.getByLabel("Extra hours you could do").fill("10");
  await expect(hourly).toContainText("USD 550.00");
});

test("ops see a task-based project's pay basis, demand in tasks and expected tasks per expert", async ({ browser }) => {
  const page = await demoLogin(browser, "Olivia Patel", /\/ops/);
  await page.goto("/ops/projects");
  await page.getByRole("link", { name: VELA }).first().click();
  await expect(page.getByTestId("pay-basis")).toContainText("Per task · 8–15 min each");
  await page.getByRole("button", { name: "Staffing" }).click();
  await expect(page.getByText("500 tasks").first()).toBeVisible();
  await expect(page.getByLabel("Demand in")).toHaveValue("tasks");
  await page.getByRole("button", { name: "Ranked matches" }).click();
  await expect(page.getByLabel("Tasks that fit next week (min)")).toBeVisible();
});

test("a new task-based project asks for the minimum and maximum minutes per task", async ({ browser }) => {
  const page = await demoLogin(browser, "Olivia Patel", /\/ops/);
  await page.goto("/ops/projects/new");
  await expect(page.getByLabel("Minimum minutes per task")).toHaveCount(0);
  await page.getByLabel("Pay basis").selectOption("task");
  await expect(page.getByLabel("Default rate per task")).toBeVisible();
  await page.getByLabel("Project name").fill(`Task batch ${Date.now()}`);
  await page.getByLabel("Minimum minutes per task").fill("5");
  await page.getByLabel("Maximum minutes per task").fill("12");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.waitForURL(/\/ops\/projects\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("pay-basis")).toContainText("Per task · 5–12 min each");
});
