import { expect, test, type Page } from "@playwright/test";

// Four-eyes approval of a work record, in the browser: the ops user who enters a work record cannot approve it; the
// second ops user (finance) can. No payment is executed: approval only marks the record payable.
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
  // Deterministic setup, independent of what the simulated task platform returns: ops enters one manual record for
  // this week on a membership that has none yet.
  const headers = { "X-Requested-With": "fetch" };
  const existing: { membership_id: string; expert_name: string; week_start: string }[] =
    await (await ops.request.get("/api/v1/ops/work-records", { headers })).json();
  // Finance only sees the projects it is assigned to. Specs running in parallel can add projects (and work records)
  // that only the admin sees, so pick a membership that finance can see too.
  const finance = await (await browser.newContext()).newPage();
  await login(finance, "finance@aptura.dev");
  const financeSees = new Set(
    ((await (await finance.request.get("/api/v1/ops/work-records", { headers })).json()) as { membership_id: string }[]).map((r) => r.membership_id),
  );
  let expertName = "";
  for (const m of new Map(existing.filter((r) => financeSees.has(r.membership_id)).map((r) => [r.membership_id, r])).values()) {
    if (existing.some((r) => r.membership_id === m.membership_id && r.week_start === week)) continue;
    const res = await ops.request.post("/api/v1/ops/work-records", { headers, data: { membership_id: m.membership_id, week_start: week, minutes: 120, units: 4, note: "Four-eyes browser test" } });
    if (res.status() === 201) { expertName = m.expert_name; break; }
  }
  expect(expertName, "a membership without a record this week").not.toBe("");

  await ops.goto("/ops/earnings");
  const row = (p: Page) => p.getByRole("row").filter({ hasText: week }).filter({ hasText: expertName }).filter({ has: p.getByRole("button", { name: /approve/i }) }).first();
  await row(ops).getByRole("button", { name: /approve/i }).click();
  await expect(ops.getByText("Someone other than the person who entered this record must approve it")).toBeVisible();
  await expect(row(ops)).toBeVisible();

  await finance.goto("/ops/earnings");
  const target = finance.getByRole("row").filter({ hasText: week }).filter({ hasText: expertName }).first();
  await target.getByRole("button", { name: /approve/i }).click();
  await finance.getByLabel("Status").selectOption("approved");
  await expect(finance.getByRole("row").filter({ hasText: week }).filter({ hasText: expertName }).first()).toBeVisible();
});
