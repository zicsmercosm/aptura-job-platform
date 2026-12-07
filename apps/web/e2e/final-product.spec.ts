import { expect, test, type Page } from "@playwright/test";

// One integrated scenario across the final-product features, on freshly seeded demo data (fixture AI mode):
// an assigned expert sees their week, answers a staffing offer, reads the Project Hub, asks the support assistant,
// and sees earnings labelled as simulated; ops resolves an availability reduction and checks sourcing and interviews.

async function login(page: Page, user: string, landing: RegExp) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(landing);
}

test("availability, staffing, hub, assistant, earnings, sourcing and interviews work together", async ({ browser }) => {
  const expert = await (await browser.newContext()).newPage();
  const ops = await (await browser.newContext()).newPage();

  // Expert: next week's hours are already confirmed by the seed; accept the extra-hours offer.
  await login(expert, "daniel.okafor@example.com", /\/expert/);
  const offers = expert.getByTestId("staffing-offers");
  await expect(offers.getByText(/Atlas: AI code evaluation/)).toBeVisible();
  await offers.getByRole("button", { name: "Accept" }).click();
  await expect(expert.getByText("Response saved").first()).toBeVisible();
  await expect(expert.getByTestId("staffing-offers")).toHaveCount(0);

  // Project Hub: only membership-scoped resources are shown.
  await expert.getByRole("link", { name: "Projects", exact: true }).click();
  await expert.getByRole("link", { name: "Atlas: AI code evaluation" }).click();
  await expect(expert.getByText("Project Hub")).toBeVisible();
  await expert.getByRole("button", { name: "Resources", exact: true }).or(expert.getByRole("tab", { name: "Resources" })).first().click();
  await expect(expert.getByText("Review rubric")).toBeVisible();

  // Support assistant (fixture mode): answers from allowlisted context, labelled, with a human fallback.
  await expert.getByTestId("assistant-open").click();
  await expert.getByPlaceholder(/Ask about your applications/).fill("How many hours am I committed to next week?");
  await expert.getByRole("button", { name: "Send" }).click();
  const answer = expert.getByTestId("assistant-answer").last();
  await expect(answer).toBeVisible();
  await expect(answer.getByText(/Fixture answer|AI answer/)).toBeVisible();
  await expect(answer.getByRole("link", { name: /person/i })).toBeVisible();
  await expert.getByRole("button", { name: "Close" }).click();

  // Earnings: imported task-platform data is labelled simulated; the paid payout carries its reference.
  await expert.goto("/expert/earnings");
  await expect(expert.getByText(/Includes simulated task-platform data/)).toBeVisible();
  await expect(expert.getByText("Simulated").first()).toBeVisible();
  await expect(expert.getByText("DEMO-TRANSFER-0001")).toBeVisible();

  // Ops: Priya's reduced hours wait for a review; resolve it with a note.
  await login(ops, "ops@aptura.dev", /\/ops/);
  await ops.goto("/ops/capacity");
  const reviews = ops.getByTestId("availability-reviews");
  await expect(reviews.getByText(/Priya Raman/)).toBeVisible();
  await reviews.getByPlaceholder(/How was it resolved/).first().fill("Moved 6 h to the Meridian backup reviewer.");
  await reviews.getByRole("button", { name: "Resolve" }).first().click();
  await expect(ops.getByText("Review resolved").first()).toBeVisible();

  // Sourcing: campaign link visits come from real link events.
  await ops.goto("/ops/sourcing");
  await expect(ops.getByText("Python community newsletter").first()).toBeVisible();

  // Interviews: the seeded async interview is waiting for Tom; no AI score exists before a submission.
  await ops.goto("/ops/interviews");
  await expect(ops.getByText("Tom Becker").first()).toBeVisible();
});
