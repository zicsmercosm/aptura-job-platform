import { expect, test, type Page } from "@playwright/test";

// Experimental live AI interview, with the scripted fixture transport (LIVE_INTERVIEW_ENABLED=true,
// LIVE_INTERVIEW_TRANSPORT=fixture): no Daily room, no speech providers and no API keys. Covers the disclosure and
// consent gate, the server deadline, captions from the progressively saved transcript, finalisation for review and the
// ops reviewer's transcript. A real audio call is checked by hand on a machine with provider keys (docs/live-interviews.md).

const NAME = "FP&A live conversation (experimental)";

async function login(page: Page, user: string, landing: RegExp) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(landing);
}

test("live interview: consent, scripted conversation, review transcript", async ({ browser }) => {
  test.setTimeout(180_000);
  const ctx = await browser.newContext({ permissions: ["microphone", "camera"] });
  const expert = await ctx.newPage();
  await login(expert, "tom.becker@example.com", /\/expert/);
  // Only meaningful with the scripted fixture transport; with real providers (or the feature off) this is a manual check.
  const avail = await (await expert.request.get("/api/v1/interviews/live/availability")).json();
  test.skip(avail.transport !== "fixture", "Needs LIVE_INTERVIEW_ENABLED=true and LIVE_INTERVIEW_TRANSPORT=fixture");
  await expert.goto("/expert/interviews");
  const item = expert.getByTestId("catalogue-item").filter({ hasText: NAME });
  await item.getByRole("button", { name: /Start interview|Continue/ }).click();
  await expect(expert).toHaveURL(/\/expert\/interviews\/.+/);
  const url = expert.url();

  // Disclosure first; joining needs consent. The written format stays available.
  const setup = expert.getByTestId("live-setup");
  await expect(setup.getByText(/This is an AI interview/)).toBeVisible();
  await expect(setup.getByRole("button", { name: "Use the written format instead" })).toBeVisible();
  const startBtn = setup.getByRole("button", { name: "Start live interview" });
  await expect(startBtn).toBeDisabled();
  await setup.getByRole("checkbox").check();
  await expect(startBtn).toBeEnabled();
  await startBtn.click();

  // The call: server countdown, captions from the saved transcript, end controls.
  const call = expert.getByTestId("live-call");
  await expect(call.getByTestId("interview-countdown")).toContainText(/\d+:\d\d/);
  await expect(call.getByTestId("live-captions")).toContainText("AI interviewer, not a person", { timeout: 15_000 });

  // A refresh keeps the attempt and the deadline: the page offers to rejoin, it never restarts the timer.
  await expert.reload();
  await expect(expert.getByText("Your interview is in progress")).toBeVisible();
  await expert.getByTestId("live-setup").getByRole("checkbox").check();
  await expert.getByRole("button", { name: "Rejoin live interview" }).click();
  await expect(expert.getByTestId("live-call")).toBeVisible();

  // The scripted interview completes and is finalised for human review.
  await expect(expert.getByTestId("live-ended")).toBeVisible({ timeout: 90_000 });
  await expect(expert.getByText("The interview is complete.")).toBeVisible();
  await expect(expert.getByTestId("live-ended")).toContainText("[Fixture transcript]");

  // Ops sees the speaker-attributed transcript; a person decides.
  const ops = await (await browser.newContext()).newPage();
  await login(ops, "ops@aptura.dev", /\/ops/);
  const id = url.split("/").pop();
  await ops.goto(`/ops/interviews/${id}`);
  const t = ops.getByTestId("live-transcript");
  await expect(t).toBeVisible();
  await expect(t).toContainText("Candidate");
  await expect(t).toContainText("Test transport (scripted)");
  await ctx.close();
});

test("live interview: ending early shows the outcome and the transcript in the order it was said", async ({ browser }) => {
  test.setTimeout(120_000);
  const ctx = await browser.newContext({ permissions: ["microphone", "camera"] });
  const expert = await ctx.newPage();
  await login(expert, "maya.chen@example.com", /\/expert/);
  const avail = await (await expert.request.get("/api/v1/interviews/live/availability")).json();
  test.skip(avail.transport !== "fixture", "Needs LIVE_INTERVIEW_ENABLED=true and LIVE_INTERVIEW_TRANSPORT=fixture");
  await expert.goto("/expert/interviews");
  await expert.getByTestId("catalogue-item").filter({ hasText: NAME }).getByRole("button", { name: /Start interview|Continue/ }).click();
  const setup = expert.getByTestId("live-setup");
  await setup.getByRole("checkbox").check();
  await setup.getByRole("button", { name: "Start live interview" }).click();
  const call = expert.getByTestId("live-call");
  // Wait until the scripted candidate has answered once, so the transcript has both speakers.
  await expect(call.getByTestId("live-captions")).toContainText("You:", { timeout: 20_000 });

  await call.getByRole("button", { name: "End interview" }).click();
  await expert.getByRole("dialog").getByRole("button", { name: "End interview" }).click();
  const ended = expert.getByTestId("live-ended");
  await expect(ended).toBeVisible({ timeout: 15_000 });
  await expect(ended.getByText("You ended the interview.")).toBeVisible();
  // Chronological: the interviewer's opening comes before the candidate's first answer.
  const lines = await ended.getByTestId("live-captions").locator("p").allInnerTexts();
  const first = lines.findIndex((l) => l.startsWith("Interviewer:"));
  const answer = lines.findIndex((l) => l.startsWith("You:"));
  expect(first).toBeGreaterThanOrEqual(0);
  expect(answer).toBeGreaterThan(first);
  // A refresh keeps the ended state: no rejoin is offered.
  await expert.reload();
  await expect(expert.getByTestId("live-ended")).toBeVisible();
  await expect(expert.getByRole("button", { name: /Rejoin live interview/ })).toHaveCount(0);
  await ctx.close();
});
