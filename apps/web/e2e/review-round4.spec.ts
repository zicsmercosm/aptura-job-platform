import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6, CodeRabbit round 4: the opportunity card sends the terms it showed, and reloads when they changed.
async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/expert/);
  return page;
}

function mine(rate: string) {
  const id = "00000000-0000-4000-8000-0000000000c1";
  return {
    notice: "Interest is never a commitment.", illustrative_weekly_hours: 10,
    weeks: [{ week_start: "2026-12-12", starts_at: "2026-12-12T00:00:00Z", potential_earnings_by_currency: {},
      capacity: { confirmed: false, indicative_spare_minutes: null },
      opportunities: [{ id, title: "Python evaluation work", summary: null, is_member: false, role: null, skills: ["Python"], urgency: "normal",
        remaining_demand_minutes: 600, status: "awaiting_response", interested_minutes: null, rate, currency: "USD", rate_unit: "hour",
        rate_indicative: true, rate_basis: "advertised", potential_earnings: { amount: null, currency: null, method: "no_hours", note: "" },
        task_minutes: null, requirements: [], deadline: "2026-12-11T12:00:00Z", accepting_responses: true, can_update: true, can_withdraw: false }] }],
  };
}

test("a first answer sends the terms on screen, and a terms_changed refusal reloads the card", async ({ browser }) => {
  const page = await login(browser, "maya.chen@example.com");
  let rate = "50.00";
  let loads = 0;
  let sent: { shown_terms?: unknown } | null = null;
  await page.route("**/api/v1/me/staffing-opportunities", (route) => { loads += 1; return route.fulfill({ json: mine(rate) }); });
  await page.route("**/api/v1/me/staffing-opportunities/*/respond", async (route) => {
    sent = route.request().postDataJSON();
    rate = "75.00"; // ops changed the rate after the card loaded
    await route.fulfill({ status: 409, json: { error: { code: "terms_changed", message: "The pay for this opportunity changed since the page loaded",
      blocked_by: [{ code: "terms_changed", message: "Pay or task range updated" }], findings: [] } } });
  });
  await page.goto("/expert");
  const card = page.getByTestId("opportunity");
  await expect(card).toContainText("USD 50.00 per hour");
  const before = loads;
  await card.getByRole("button", { name: "Not this week" }).click();
  await expect.poll(() => sent?.shown_terms).toEqual({ rate: "50.00", currency: "USD", rate_unit: "hour", rate_basis: "advertised", task_minutes: null });
  await expect(card).toContainText("USD 75.00 per hour");
  expect(loads).toBeGreaterThan(before);
});
