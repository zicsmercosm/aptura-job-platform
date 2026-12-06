import { expect, test, type Page } from "@playwright/test";

// Admin assigns an expert who misses a mandatory skill: the API blocks it, the UI offers an override that needs a
// reason, and the recorded override is shown on the team list. Needs freshly seeded demo data (ops@aptura.dev is an admin).
async function login(page: Page, user: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/(ops|expert)/);
}

const H = { "X-Requested-With": "fetch" };

test("admin override of an eligibility blocker is explicit and recorded", async ({ browser }) => {
  const ops = await (await browser.newContext()).newPage();
  const expert = await (await browser.newContext()).newPage();
  await login(ops, "ops@aptura.dev");
  await login(expert, "maya.chen@example.com");

  const name = `Rust audit ${Date.now()}`;
  const project = await (await ops.request.post("/api/v1/ops/projects", { headers: H, data: { name, mandatory_skills: ["Rust"] } })).json();
  const me = await (await expert.request.get("/api/v1/auth/me", { headers: H })).json();
  const m = await (await ops.request.post(`/api/v1/ops/projects/${project.id}/invitations`, { headers: H, data: { expert_id: me.expert_id, rate: 50 } })).json();
  const decl = await (await expert.request.get(`/api/v1/me/memberships/${m.id}/declarations`, { headers: H })).json();
  const declarations = decl.map((d: { key: string }) => d.key);
  expect((await expert.request.post(`/api/v1/me/invitations/${m.id}/respond`, { headers: H, data: { accept: true, declarations } })).ok()).toBeTruthy();

  await ops.goto(`/ops/projects/${project.id}`);
  const member = ops.getByTestId("member-row").filter({ hasText: "Maya Chen" });
  await expect(member.getByText(/Missing mandatory skill\(s\): Rust/)).toBeVisible();
  await member.getByTestId("assign").click();
  const dialog = ops.getByRole("dialog");
  await expect(dialog.getByText(/despite eligibility blockers/)).toBeVisible();
  const confirm = dialog.getByRole("button", { name: "Assign with override" });
  await expect(confirm).toBeDisabled();
  await dialog.getByLabel(/Why should this expert be assigned/).fill("Client agreed Rust can be learned during the first week");
  await confirm.click();
  await expect(member.getByTestId("override-note")).toContainText("Client agreed Rust");
  await expect(member.getByText("Assigned")).toBeVisible();
});
