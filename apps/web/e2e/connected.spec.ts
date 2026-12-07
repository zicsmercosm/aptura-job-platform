import { expect, test, type Page } from "@playwright/test";

// Connected expert and operations experience: application workspace, interview catalogue, interview library,
// job description preview and ops settings, on freshly seeded demo data (fixture AI mode).

async function login(page: Page, user: string, landing: RegExp) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(landing);
}

test("expert workspace and catalogue, ops interview library and settings", async ({ browser }) => {
  const expert = await (await browser.newContext()).newPage();
  const ops = await (await browser.newContext()).newPage();

  // Application workspace: advertised pay is labelled as advertised, with a next step and a timeline.
  await login(expert, "maya.chen@example.com", /\/expert/);
  await expert.goto("/expert/applications");
  await expert.locator("a[href^='/expert/applications/']").first().click();
  await expert.waitForURL(/\/expert\/applications\/.+/);
  const pay = expert.getByTestId("compensation");
  await expect(pay).toBeVisible();
  await expect(pay.getByText(/Advertised/i).first()).toBeVisible();
  await expect(expert.getByText("Timeline")).toBeVisible();

  // Interview catalogue: published catalogue interviews are listed; invitation-only ones are not.
  await expert.goto("/expert/interviews");
  await expect(expert.getByTestId("catalogue-item").filter({ hasText: "Python code review interview" })).toBeVisible();
  await expect(expert.getByText("Clinical safety judgement interview")).toHaveCount(0);

  // Ops interview library: versions are read-only once published.
  await login(ops, "ops@aptura.dev", /\/ops/);
  await ops.getByRole("link", { name: "Interview library" }).click();
  await ops.getByRole("link", { name: "Python code review interview" }).first().click();
  await expect(ops.getByText("This version is read-only")).toBeVisible();

  // Settings page exists and loads.
  await ops.getByRole("link", { name: "Settings" }).click();
  await expect(ops.getByRole("heading", { name: "Settings" })).toBeVisible();
});
