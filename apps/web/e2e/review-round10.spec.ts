import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6, CodeRabbit rounds 10 and 12: a withdrawal names the offer and the card version it showed, and an offer_changed refusal reloads the card.
async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/expert/);
  return page;
}

const OFFER = "00000000-0000-4000-8000-0000000000f1";

function mine() {
  return {
    notice: "Interest is never a commitment.", illustrative_weekly_hours: 10,
    weeks: [{ week_start: "2026-12-12", starts_at: "2026-12-12T00:00:00Z", potential_earnings_by_currency: {},
      capacity: { confirmed: false, indicative_spare_minutes: null },
      opportunities: [{ id: "00000000-0000-4000-8000-0000000000c2", title: "Python evaluation work", summary: null, is_member: false,
        role: null, skills: ["Python"], urgency: "normal", remaining_demand_minutes: 600, status: "offer_issued", interested_minutes: 300,
        rate: "50.00", currency: "USD", rate_unit: "hour", rate_indicative: true, rate_basis: "advertised",
        potential_earnings: { amount: null, currency: null, method: "no_hours", note: "" }, task_minutes: null, requirements: [],
        deadline: "2026-12-11T12:00:00Z", accepting_responses: true, can_update: false, can_withdraw: true, offer_id: OFFER, version: 3 }] }],
  };
}

test("withdrawing sends the offer on screen, and an offer_changed refusal reloads the card", async ({ browser }) => {
  const page = await login(browser, "maya.chen@example.com");
  let loads = 0;
  let sent: { shown_offer_id?: unknown; shown_version?: unknown } | null = null;
  await page.route("**/api/v1/me/staffing-opportunities", (route) => { loads += 1; return route.fulfill({ json: mine() }); });
  await page.route("**/api/v1/me/staffing-opportunities/*/respond", async (route) => {
    sent = route.request().postDataJSON();
    await route.fulfill({ status: 409, json: { error: { code: "offer_changed", message: "The offer for this opportunity changed since the page loaded",
      blocked_by: [{ code: "offer_changed", message: "A different offer is linked now" }], findings: [] } } });
  });
  await page.goto("/expert");
  const card = page.getByTestId("opportunity");
  await expect(card).toBeVisible();
  const before = loads;
  await card.getByRole("button", { name: "Withdraw interest" }).click();
  await expect.poll(() => sent?.shown_offer_id).toBe(OFFER);
  expect(sent!.shown_version).toBe(3); // round 12: the card's version, so a replay can't undo a later answer
  await expect.poll(() => loads).toBeGreaterThan(before);
});
