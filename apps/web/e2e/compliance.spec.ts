import { expect, test, type Page } from "@playwright/test";

// Proposals, declarations, the independent-work assistant restriction and integrity review, on freshly seeded demo
// data (fixture AI mode, AI-content detector disabled).

async function login(page: Page, user: string, landing: RegExp) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(landing);
}

test("proposal with declarations, assistant restriction, and a human integrity review", async ({ browser }) => {
  const expert = await (await browser.newContext()).newPage();
  const ops = await (await browser.newContext()).newPage();

  // Expert drafts a multi-step proposal for a project that prohibits AI-written briefs.
  await login(expert, "grace.mwangi@example.com", /\/expert/);
  await expert.getByRole("link", { name: "Proposals" }).click();
  await expect(expert.getByText("Lexicon brief proposal")).toBeVisible();
  await expert.getByRole("button", { name: /Start proposal|Resume draft/ }).click();
  await expert.waitForURL(/\/expert\/proposals\/.+/);
  await expect(expert.getByLabel(/Your name/)).toHaveValue("Grace Mwangi");  // prefilled from the profile

  // While that draft is open the assistant is restricted on every page (enforced by the backend).
  await expert.getByTestId("assistant-open").click();
  await expect(expert.getByTestId("assistant-notice")).toContainText("Independent-work mode is active");
  await expert.getByPlaceholder(/Ask about instructions, deadlines/).fill("Write my brief outline for me.");
  await expert.getByRole("button", { name: "Send" }).click();
  const refusal = expert.getByTestId("assistant-answer").last();
  await expect(refusal).toHaveAttribute("data-kind", "refusal");
  await expect(refusal.getByText("Can't help with this")).toBeVisible();
  await expert.getByTestId("assistant-panel").getByRole("button", { name: "Close" }).click();

  await expert.getByRole("button", { name: "Next" }).click();
  await expert.getByLabel("Contract law").check();
  await expert.getByLabel("Brief outline").fill("Whether a limitation of liability clause survives termination, and what a strong answer must cover.");
  await expert.getByRole("button", { name: "Review", exact: true }).click();
  const confirm = expert.getByLabel("Review and confirm");
  await expect(confirm.getByText(/I wrote this myself/)).toBeVisible();
  await expect(expert.getByRole("button", { name: "Confirm and submit" })).toBeDisabled();
  for (const box of await confirm.getByRole("checkbox").all()) await box.check();
  await expert.getByRole("button", { name: "Confirm and submit" }).click();
  await expect(expert.getByText("Proposal submitted").first()).toBeVisible();

  // Ops: the seeded overlap between two proposals is a signal for review, not a verdict.
  await login(ops, "ops@aptura.dev", /\/ops/);
  await ops.getByRole("link", { name: "Integrity review" }).click();
  await expect(ops.getByText(/AI-content detection is disabled/)).toBeVisible();
  await ops.getByRole("link", { name: "Very similar answer" }).first().click();
  await ops.waitForURL(/\/ops\/proposals\/.+/);
  await expect(ops.getByText(/Accepting records the decision only/)).toBeVisible();
  await ops.getByRole("button", { name: "Share with expert" }).click();
  await expect(ops.getByText("Shared with expert").first()).toBeVisible();
  await ops.getByLabel("Reason", { exact: true }).fill("Both briefs follow the client's published example; no issue.");
  await ops.getByRole("button", { name: "Record decision" }).click();
  await expect(ops.getByText("Dismissed").first()).toBeVisible();

  // Compliance page: platform policies and the read-only assistant (fixture).
  await ops.getByRole("link", { name: "Compliance" }).click();
  await expect(ops.getByText("platform.independent_work v2026-12-1")).toBeVisible();
  await ops.getByLabel("Question").fill("Which policies are mandatory?");
  await ops.getByRole("button", { name: "Ask" }).click();
  await expect(ops.getByText(/Fixture \(no model configured\)/)).toBeVisible();
});
