import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// Full two-role journey on seeded data: a new expert applies with a CV, passes the quiz, is accepted,
// onboarded (offer, ID, MSA), invited from ranked matches to a project and assigned.
const SAMPLES = path.resolve(__dirname, "../../../backend/seed/samples/cvs");
const email = `alex.morgan+${Date.now()}@example.com`;

async function login(page: Page, user: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("expert applies, ops accepts, onboards and staffs them", async ({ browser }) => {
  const expert = await (await browser.newContext()).newPage();
  const ops = await (await browser.newContext()).newPage();

  // Expert: register, browse, upload CV, confirm extracted profile
  await expert.goto("/register");
  await expert.getByLabel("Full name").fill("Alex Morgan");
  await expert.getByLabel("Email").fill(email);
  await expert.getByLabel("Password").fill("demo1234");
  await expert.getByLabel(/I have read the privacy notice/).check();
  await expert.getByRole("button", { name: "Create profile" }).click();
  await expert.waitForURL(/\/expert/);
  await expert.goto("/expert/jobs");
  await expert.getByRole("link", { name: /Software Engineers: AI code evaluation/ }).first().click();
  await expert.getByRole("link", { name: "Set up my profile" }).click();
  await expert.getByTestId("cv-input").setInputFiles(path.join(SAMPLES, "alex-morgan-cv.pdf"));
  await expect(expert.getByText(/pre-checked extraction/i).first()).toBeVisible({ timeout: 30_000 });
  await expect(expert.getByText(/Leads code review of Python/).first()).toBeVisible();
  await expert.getByRole("button", { name: "Confirm profile" }).click();
  await expert.waitForURL(/\/jobs\//);

  // Apply and take the quiz
  await expert.getByRole("button", { name: /Apply with my profile/ }).click();
  await expert.waitForURL(/\/expert\/applications\//);
  await expert.getByRole("button", { name: "Start" }).click();
  await expert.waitForURL(/\/expert\/assessments\//);
  await expert.getByLabel("2", { exact: true }).check();
  await expert.getByLabel("tuple").check();
  await expert.getByLabel("str", { exact: true }).check();
  await expert.getByLabel("[0, 2, 4]").check();
  await expert.getByLabel("yield").check();
  await expert.getByLabel("Created once and shared between calls").check();
  await expert.getByRole("button", { name: "Review and submit" }).click();
  // Confirm step: every required declaration (independent work, confidentiality) is ticked before submitting.
  const confirm = expert.getByLabel("Review and confirm");
  for (const box of await confirm.getByRole("checkbox").all()) await box.check();
  await expert.getByRole("button", { name: "Confirm and submit" }).click();
  await expect(expert.getByText(/100%/).first()).toBeVisible();

  // Ops: accept and send an offer
  await login(ops, "ops@aptura.dev");
  await ops.waitForURL(/\/ops/);
  await ops.goto("/ops/jobs");
  await ops.getByRole("link", { name: "Software Engineers: AI code evaluation" }).click();
  await ops.getByTestId("applicant-row").filter({ hasText: "Alex Morgan" }).click();
  await expect(ops.getByTestId("applicant-panel").getByText("Evaluates LLM-generated code")).toBeVisible();
  await ops.getByTestId("accept-application").click();
  await ops.getByTestId("send-offer").click();
  await ops.getByTestId("confirm-offer").click();
  await expect(ops.getByText("Offer sent").first()).toBeVisible();

  // Expert: accept offer, upload ID
  await expert.goto("/expert/onboarding");
  await expert.getByRole("button", { name: "Accept offer" }).click();
  await expert.getByTestId("id-input").setInputFiles(path.join(SAMPLES, "alex-morgan-cv.pdf"));
  await expect(expert.getByText(/pending/i).first()).toBeVisible();

  // Ops: verify ID
  await ops.goto("/ops/onboarding");
  await ops.getByTestId("onboarding-card").filter({ hasText: "Alex Morgan" }).getByTestId("verify-id").click();
  await expect(ops.getByText("Identity verified").first()).toBeVisible();

  // Expert: sign MSA
  await expert.reload();
  await expert.getByRole("checkbox").check();
  await expert.getByLabel("Type your full name to sign").fill("Alex Morgan");
  await expert.getByRole("button", { name: "Sign agreement" }).click();
  await expect(expert.getByText(/Signed: Master Services Agreement/)).toBeVisible();

  // Ops: invite from ranked matches on Atlas
  await ops.goto("/ops/projects");
  await ops.getByRole("link", { name: "Atlas: AI code evaluation" }).first().click();  // the project switcher also lists the name
  await ops.getByRole("button", { name: "Ranked matches" }).click();
  const row = ops.getByTestId("match-row").filter({ hasText: "Alex Morgan" });
  await expect(row.getByText(/Code review/).first()).toBeVisible();
  await row.getByTestId("invite").click();
  await ops.getByTestId("confirm-invite").click();

  // Expert: accept terms (Python quiz carries over as the project test)
  await expert.goto("/expert/projects");
  await expect(expert.getByRole("button", { name: "Accept terms" })).toBeDisabled();  // declarations first
  for (const box of await expert.getByRole("checkbox").all()) await box.check();
  await expert.getByRole("button", { name: "Accept terms" }).click();

  // Ops: assign
  await ops.getByRole("button", { name: /^Team/ }).click();
  const member = ops.getByTestId("member-row").filter({ hasText: "Alex Morgan" });
  await member.getByTestId("assign").click();
  await expect(member.getByText("Assigned")).toBeVisible();

  // Expert sees the assignment
  await expert.reload();
  await expect(expert.getByText("Atlas: AI code evaluation").first()).toBeVisible();
});

test("experts cannot open the ops back-office", async ({ page }) => {
  await login(page, "maya.chen@example.com");
  await page.waitForURL(/\/expert/);
  await page.goto("/ops");
  await expect(page).toHaveURL(/\/expert(\/|$|\?|#)/);
  await expect(page).not.toHaveURL(/\/ops(\/|$|\?|#)/);
});
