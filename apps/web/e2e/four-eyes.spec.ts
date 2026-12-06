import { expect, test, type Page } from "@playwright/test";

// Four-eyes approval of a work record, in the browser: the ops user who imports a simulated week cannot approve its
// records; the second ops user (finance) can. No payment is executed: approval only marks the record payable.
async function login(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/ops/);
}

// The Saturday that starts the current operational week (weeks run Saturday to Friday).
function thisSaturday() {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 1) % 7));
  return d.toISOString().slice(0, 10);
}

test("the person who entered a work record cannot approve it; a second person can", async ({ browser }) => {
  const week = thisSaturday();
  const ops = await (await browser.newContext()).newPage();
  await login(ops, "ops@aptura.dev");
  await ops.goto("/ops/earnings");
  await ops.getByLabel("Week to import").fill(week);
  await ops.getByRole("button", { name: /Import week from task platform/ }).click();
  await expect(ops.getByText(/Simulated import: \d+ new/)).toBeVisible();

  const row = (p: Page) => p.getByRole("row").filter({ hasText: week }).filter({ has: p.getByRole("button", { name: /approve/i }) }).first();
  const expertName = (await row(ops).getByRole("cell").first().textContent())!.trim();
  await row(ops).getByRole("button", { name: /approve/i }).click();
  await expect(ops.getByText("Someone other than the person who entered this record must approve it")).toBeVisible();
  await expect(row(ops)).toBeVisible();

  const finance = await (await browser.newContext()).newPage();
  await login(finance, "finance@aptura.dev");
  await finance.goto("/ops/earnings");
  const target = finance.getByRole("row").filter({ hasText: week }).filter({ hasText: expertName }).first();
  await target.getByRole("button", { name: /approve/i }).click();
  await finance.getByLabel("Status").selectOption("approved");
  await expect(finance.getByRole("row").filter({ hasText: week }).filter({ hasText: expertName }).first()).toBeVisible();
});
