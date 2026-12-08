import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6, CodeRabbit round 17: a refused or interrupted assignment change reloads Team access, so the admin sees the
// current assignments instead of a stale one they would retry.
async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/ops/);
  return page;
}

test("a refused assignment revocation reloads Team access", async ({ browser }) => {
  const admin = await login(browser, "ops@aptura.dev");
  let loads = 0;
  admin.on("request", (r) => { if (r.method() === "GET" && r.url().endsWith("/api/v1/admin/ops-users")) loads += 1; });
  await admin.route("**/api/v1/admin/ops-assignments/*/revoke", (route) =>
    route.fulfill({ status: 409, json: { error: { code: "already_revoked", message: "This access was already revoked",
      blocked_by: [], findings: [] } } }));
  await admin.goto("/ops/team");
  const card = admin.getByTestId("ops-user-ops.atlas@aptura.dev");
  const revoke = card.getByRole("button", { name: /^Revoke .* from / }).first();
  await expect(revoke).toBeVisible();
  await expect.poll(() => loads).toBeGreaterThan(0);
  const before = loads;
  await revoke.click();
  await admin.getByRole("textbox", { name: "Reason" }).fill("Browser test: refused revoke");
  await admin.getByRole("button", { name: "Revoke access" }).click();
  await expect(admin.getByText("This access was already revoked")).toBeVisible();
  await expect.poll(() => loads).toBeGreaterThan(before);
  await expect(admin.getByRole("textbox", { name: "Reason" })).toHaveCount(0);  // the stale dialog closes
});
