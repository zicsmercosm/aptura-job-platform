import { expect, test, type Browser, type Page } from "@playwright/test";

// PR 6, CodeRabbit round 16: a permission toggle revokes the grant on screen (grant_id), and a grant_changed refusal
// reloads the team page instead of revoking a replacement grant.
async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/ops/);
  return page;
}

test("unticking a permission revokes the grant shown, and a stale grant reloads the page", async ({ browser }) => {
  const admin = await login(browser, "ops@aptura.dev");
  let loads = 0;
  let shownId: string | null = null;
  admin.on("response", async (r) => {
    if (r.url().endsWith("/api/v1/admin/ops-users") && r.request().method() === "GET") {
      loads += 1;
      const u = (await r.json()).users.find((x: { email: string }) => x.email === "ops.unassigned@aptura.dev");
      shownId = u?.permissions.find((p: { permission: string; active: boolean }) => p.permission === "library.manage" && p.active)?.id ?? null;
    }
  });
  await admin.goto("/ops/team");
  const card = admin.getByTestId("ops-user-ops.unassigned@aptura.dev");
  const box = card.getByRole("checkbox", { name: /library\.manage/ });
  // The checkbox follows the server (it ticks once the grant is saved), so click rather than check().
  await expect(box).toBeEnabled();
  if (!(await box.isChecked())) await box.click();
  await expect(box).toBeChecked();
  await expect.poll(() => shownId).not.toBeNull();

  // A stale page: the server refuses with grant_changed; the page reloads its grants and shows the message.
  await admin.route("**/api/v1/admin/ops-users/*/permissions/library.manage*", (route) =>
    route.fulfill({ status: 409, json: { error: { code: "grant_changed", message: "This permission changed since the page loaded. Reload and try again",
      blocked_by: [], findings: [] } } }));
  const before = loads;
  const stale = admin.waitForRequest((r) => r.method() === "DELETE");
  await box.click();
  expect((await stale).url()).toContain(`grant_id=${shownId}`);
  await expect(admin.getByText("This permission changed since the page loaded")).toBeVisible();
  await expect.poll(() => loads).toBeGreaterThan(before);
  await expect(box).toBeChecked();

  // The real revocation sends the shown grant and succeeds.
  await admin.unroute("**/api/v1/admin/ops-users/*/permissions/library.manage*");
  const real = admin.waitForRequest((r) => r.method() === "DELETE");
  await box.click();
  expect((await real).url()).toContain(`grant_id=${shownId}`);
  await expect(box).not.toBeChecked();
});
