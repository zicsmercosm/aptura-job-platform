import { expect, test, type Browser, type Page } from "@playwright/test";

// Defects found in the final release audit (docs/FINAL_HANDOVER.md), each with the check that would have caught it.
const headers = { "X-Requested-With": "fetch" };

async function login(browser: Browser, email: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/(ops|expert)/);
  return page;
}

type PublicJob = { id: string; project_id: string | null; project_name: string | null };

test("the public job page links staff to ops only for jobs they manage", async ({ browser }) => {
  const page = await login(browser, "ops.atlas@aptura.dev");
  const jobs: PublicJob[] = await (await page.request.get("/api/v1/jobs", { headers })).json();
  const atlas = jobs.find((j) => j.project_name?.startsWith("Atlas"));
  // An evergreen (talent-pool) job: ops.atlas has neither its project nor the talent.manage permission.
  const other = jobs.find((j) => j.project_id === null);
  expect(atlas, "seeded public Atlas job").toBeTruthy();
  expect(other, "seeded public evergreen job").toBeTruthy();

  await page.goto(`/jobs/${other!.id}`);
  const note = page.getByTestId("staff-job-note");
  await expect(note).toContainText("a project you don't manage");
  await expect(note.getByRole("link", { name: "Manage this job" })).toHaveCount(0);

  await page.goto(`/jobs/${atlas!.id}`);
  await note.getByRole("link", { name: "Manage this job" }).click();
  await expect(page).toHaveURL(new RegExp(`/ops/jobs/${atlas!.id}`));
  await expect(page.getByText("Job not found")).toHaveCount(0);

  // An admin, and an ops user holding talent.manage, manage evergreen jobs.
  for (const email of ["ops@aptura.dev", "ops.multi@aptura.dev"]) {
    const staff = await login(browser, email);
    await staff.goto(`/jobs/${other!.id}`);
    await expect(staff.getByTestId("staff-job-note").getByRole("link", { name: "Manage this job" })).toBeVisible();
  }
});

test("the new-job AI draft takes its commitment from the hours entered on the form", async ({ browser }) => {
  // CodeRabbit on the audit PR: the new-job page sent weekly_hours: null to the draft, so the commitment was always empty.
  const page = await login(browser, "ops@aptura.dev");
  await page.goto("/ops/jobs/new");
  await page.getByLabel("Title").fill("Release audit reviewer");
  await page.getByLabel("Hours").fill("10-20 h/week");
  await page.getByRole("button", { name: "Draft with AI" }).click();
  await expect(page.getByLabel("Commitment")).toHaveValue("10-20 h/week");
});
