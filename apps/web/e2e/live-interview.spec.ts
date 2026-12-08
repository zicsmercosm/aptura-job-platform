import { expect, test, type Page } from "@playwright/test";

// Experimental live AI interview, with the scripted fixture transport (LIVE_INTERVIEW_ENABLED=true,
// LIVE_INTERVIEW_TRANSPORT=fixture): no Daily room, no speech providers and no API keys. Covers the disclosure and
// consent gate, the server deadline, captions from the progressively saved transcript, finalisation for review and the
// ops reviewer's transcript. A real audio call is checked by hand on a machine with provider keys (docs/live-interviews.md).

const NAME = "FP&A live conversation (experimental)";
// Chromium's fake microphone and camera (a tone and a test pattern), so the device check has real devices to find.
// The full Chromium build (not the headless shell, which has no media devices).
test.use({ channel: "chromium", launchOptions: { args: ["--use-fake-device-for-media-stream"] } });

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
  // Device check: the camera is optional and off until the candidate turns it on; it is only ever a local preview.
  const check = setup.getByTestId("device-check");
  await expect(check.getByText("Camera off (optional)")).toBeVisible();
  await expect(check.getByTestId("camera-preview")).toHaveCount(0);
  await expect(check.getByText("Microphone allowed")).toBeVisible();
  await expect(check.getByRole("button", { name: "Play test sound" })).toBeVisible();
  await check.getByRole("button", { name: "Turn camera on (optional)" }).click();
  await expect(check.getByTestId("camera-preview")).toBeVisible();
  await check.getByRole("button", { name: "Turn camera off" }).click();
  await expect(check.getByTestId("camera-preview")).toHaveCount(0);
  const startBtn = setup.getByRole("button", { name: "Start live interview" });
  await expect(startBtn).toBeDisabled();
  await setup.getByRole("checkbox").check();
  await expect(startBtn).toBeEnabled();
  await startBtn.click();

  // The call: server countdown, captions from the saved transcript, end controls.
  const call = expert.getByTestId("live-call");
  await expect(call.getByTestId("interview-countdown")).toContainText(/\d+:\d\d/);
  await expect(call.getByTestId("live-captions")).toContainText("AI interviewer, not a person", { timeout: 15_000 });
  // Video-call layout: interviewer panel, own tile (camera off as chosen), call controls; captions can be hidden.
  await expect(call.getByTestId("ai-tile")).toContainText("AI interviewer");
  await expect(call.getByTestId("self-tile")).toContainText("You");
  await expect(call.getByTestId("self-tile").locator("video")).toHaveCount(0);
  const controls = call.getByRole("toolbar", { name: "Call controls" });
  await expect(controls.getByRole("button", { name: "Mute" })).toBeVisible();
  await controls.getByRole("button", { name: "Camera on" }).click();
  await expect(call.getByTestId("self-tile").locator("video")).toBeVisible();
  await controls.getByRole("button", { name: "Camera off" }).click();
  await controls.getByRole("button", { name: "Hide captions" }).click();
  await expect(call.getByTestId("live-captions")).toHaveCount(0);
  await controls.getByRole("button", { name: "Show captions" }).click();
  await expect(call.getByTestId("live-captions")).toBeVisible();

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
  // Transcript quality is its own card; each question shows its own part of the conversation.
  await expect(ops.getByTestId("transcript-quality")).toContainText("How it ended");
  await expect(ops.getByTestId("question-exchange").first()).toContainText("Candidate:");

  // Fixture mode: four dimension cards with no invented scores.
  await ops.getByRole("button", { name: "Evaluate" }).click();
  await expect(ops.getByTestId("dimension-card")).toHaveCount(4);
  await expect(ops.getByTestId("dimension-card").first()).toContainText("No basis to score");

  // With a real provider the evaluation also carries a per-question analysis, evidenced strengths and gaps and
  // follow-ups tied to a question. Shape it from this interview's own transcript and check how a reviewer sees it.
  const real = await (await ops.request.get(`/api/v1/ops/interviews/${id}`)).json();
  const q1 = real.questions[0].id as string;
  const said = (real.answers[q1].text as string).split("\n")[0];
  const quote = said.split(" ").slice(0, 4).join(" ");
  const v2 = { ...real.evaluation, source: "ai", model: "anthropic/claude-haiku-5.5", prompt_version: "interview-eval-v2",
    dimensions: real.evaluation.dimensions.map((d: { dimension: string }, i: number) => ({ ...d, score: i === 0 ? 4 : null, evidence: i === 0 ? [quote] : [], rationale: i === 0 ? "Accurate." : "" })),
    per_question: [{ question_id: q1, answered: true, key_points: ["Explains the variance drivers"], evidence: [quote], not_covered: ["Mix effect"] }],
    strengths: [{ question_id: q1, point: "Ties the variance to a driver", evidence: [quote] },
      // The same words appear in every scripted answer: a question-linked quote must point at its own question.
      { question_id: real.questions[1].id, point: "Structured second answer", evidence: ["describing the approach step by step"] }],
    knowledge_gaps: [{ question_id: q1, point: "Price and volume not separated", kind: "not_demonstrated", evidence: [] }],
    follow_up_questions: [{ question: "How would you split price from volume?", question_id: q1, probes: "Price/volume split" },
      { question: "Unbound suggestion", question_id: null, probes: "" }],
    removed_non_job_text: 1 };
  // From the first real-provider run: the call ended right after Q2 was asked, and the model id is lower case.
  // A candidate remark ("could you repeat that?") is not an answer: the label still shows.
  const q2Asked = { transcript_source: "live", text: "", exchange: [{ speaker: "interviewer", kind: "question", text: real.questions[1].prompt },
    { speaker: "candidate", kind: "remark", text: "Sorry, could you repeat that?" }] };
  const liveMock = real.live?.room ? { ...real.live, room: { ...real.live.room, telemetry: { ...(real.live.room.telemetry ?? {}), model: "anthropic/claude-haiku-5.5" } } } : real.live;
  await ops.route(`**/api/v1/ops/interviews/${id}`, async (r) => r.fulfill({ json: { ...real, status: "evaluated", evaluation: v2, live: liveMock,
    answers: { ...real.answers, [real.questions[1].id]: q2Asked } } }));
  await ops.reload();
  await expect(ops.locator(`#q-${real.questions[1].id}`).getByTestId("question-unanswered")).toBeVisible();
  expect(real.live?.room).toBeTruthy();
  await expect(ops.getByTestId("transcript-quality")).toContainText("anthropic/claude-haiku-5.5", { useInnerText: true });
  const analysis = ops.getByTestId("question-analysis");
  await expect(analysis).toContainText("Explains the variance drivers");
  await expect(analysis).toContainText("Mix effect");
  const points = ops.getByTestId("analysis-points");
  await expect(points).toContainText("Ties the variance to a driver");
  await expect(points).toContainText("Not demonstrated");
  await expect(points).toContainText("How would you split price from volume?");
  await expect(points).toContainText("Q1: Price/volume split");
  await expect(points).not.toContainText("Unbound suggestion"); // a v2 follow-up without its question is not shown
  await expect(ops.getByText("1 remark(s) removed")).toBeVisible();
  await expect(ops.getByText("AI suggested 4/5")).toBeVisible();
  // A quote shows where it was said in the transcript.
  // A dimension quote has no question: these words open every scripted answer, so it stays plain text, not a guess.
  await expect(ops.getByTestId("dimension-card").first().getByRole("button", { name: `“${quote}”` })).toHaveCount(0);
  await expect(ops.getByTestId("dimension-card").first().locator("blockquote")).toContainText(quote);
  await points.getByRole("button", { name: `“${quote}”` }).first().click();
  await expect(t.locator("li.ring-2")).toContainText(quote);
  await points.getByRole("button", { name: "“describing the approach step by step”" }).click();
  await expect(t.locator("li.ring-2")).toContainText("question 2");
  await expect(ops.getByTestId("advice-limit")).toContainText("not that it supports the note");
  // The assurance matches the actual control: text-only scoring and a word filter that can miss paraphrases.
  await expect(ops.getByTestId("content-limit")).toContainText("can miss a paraphrase");
  await expect(ops.getByText("are never analysed")).toHaveCount(0);
  // The same words said twice within one question: no single line is the source, so the jump goes to the question.
  const liveSeg = real.live?.transcript?.find((x: { speaker: string; question_id: string; text: string }) => x.speaker === "candidate" && x.question_id === real.questions[1].id && x.text.includes("describing the approach step by step"));
  expect(liveSeg).toBeTruthy();
  {
    const twice = { ...liveMock, transcript: [...real.live.transcript, { ...liveSeg, seq: 9999, text: `Later, describing the approach step by step again.` }] };
    await ops.unroute(`**/api/v1/ops/interviews/${id}`);
    await ops.route(`**/api/v1/ops/interviews/${id}`, async (r) => r.fulfill({ json: { ...real, status: "evaluated", evaluation: v2, live: twice } }));
    await ops.reload();
    await ops.getByTestId("analysis-points").getByRole("button", { name: "“describing the approach step by step”" }).click();
    await expect(ops.locator(`#q-${real.questions[1].id}`)).toHaveClass(/ring-2/);
    await expect(ops.getByTestId("live-transcript").locator("li.ring-2")).toHaveCount(0);
  }
  // Written interviews have no transcript: a dimension quote shows the question whose answer contains it.
  await ops.unroute(`**/api/v1/ops/interviews/${id}`);
  const q2 = real.questions[1].id as string;
  const written = { ...real, live: null, status: "evaluated",
    // q1 is a simulated transcript (never scored) that also contains the quoted words: it must not be the target.
    answers: Object.fromEntries(Object.entries(real.answers as Record<string, { text: string }>).map(([k, v]) =>
      [k, k === q1 ? { text: `${v.text} answer to question 2`, transcript_source: "simulated" } : { text: v.text }])),
    evaluation: { ...v2, dimensions: v2.dimensions.map((d: object, i: number) => (i === 0 ? { ...d, evidence: ["answer to question 2"] } : d)) } };
  await ops.route(`**/api/v1/ops/interviews/${id}`, async (r) => r.fulfill({ json: written }));
  await ops.reload();
  await ops.getByTestId("dimension-card").first().getByRole("button", { name: "“answer to question 2”" }).click();
  await expect(ops.locator(`#q-${q2}`)).toHaveClass(/ring-2/);
  // Evaluations from before this change (follow-ups as plain text, no per-question analysis) still render.
  await ops.unroute(`**/api/v1/ops/interviews/${id}`);
  await ops.route(`**/api/v1/ops/interviews/${id}`, async (r) => r.fulfill({ json: { ...real, status: "evaluated",
    evaluation: { ...real.evaluation, source: "ai", prompt_version: "interview-eval-v1", follow_up_questions: ["Walk me through the bridge."] } } }));
  await ops.reload();
  await expect(ops.getByTestId("analysis-points")).toContainText("Walk me through the bridge.");
  await expect(ops.getByTestId("question-analysis")).toHaveCount(0);
  await ctx.close();
});

test("live interview: ending early shows the outcome and the transcript in the order it was said", async ({ browser }) => {
  test.setTimeout(120_000);
  // Microphone allowed, camera not: the camera is optional, so refusing it must never block the interview.
  const ctx = await browser.newContext({ permissions: ["microphone"] });
  // A second microphone whose permission request never completes, to check that choosing it un-checks the microphone.
  await ctx.addInitScript(() => {
    const md = navigator.mediaDevices, enumerate = md.enumerateDevices.bind(md), gum = md.getUserMedia.bind(md);
    md.enumerateDevices = async () => [...(await enumerate()), { deviceId: "pending-mic", kind: "audioinput", label: "Pending microphone", groupId: "stub", toJSON: () => ({}) } as MediaDeviceInfo];
    md.getUserMedia = (c?: MediaStreamConstraints) => (JSON.stringify(c ?? {}).includes("pending-mic") ? new Promise<MediaStream>(() => undefined) : gum(c));
  });
  const expert = await ctx.newPage();
  await login(expert, "maya.chen@example.com", /\/expert/);
  const avail = await (await expert.request.get("/api/v1/interviews/live/availability")).json();
  test.skip(avail.transport !== "fixture", "Needs LIVE_INTERVIEW_ENABLED=true and LIVE_INTERVIEW_TRANSPORT=fixture");
  await expert.goto("/expert/interviews");
  await expert.getByTestId("catalogue-item").filter({ hasText: NAME }).getByRole("button", { name: /Start interview|Continue/ }).click();
  const setup = expert.getByTestId("live-setup");
  await expect(setup.getByText("Microphone allowed")).toBeVisible();
  const micPicker = setup.getByRole("combobox", { name: "Microphone" });
  await micPicker.selectOption("pending-mic");
  await expect(setup.getByText("Checking microphone…")).toBeVisible();
  await expect(setup.getByText("Microphone allowed")).toHaveCount(0);
  await micPicker.selectOption("");
  await expect(setup.getByText("Microphone allowed")).toBeVisible();
  await setup.getByRole("button", { name: "Turn camera on (optional)" }).click();
  await expect(setup.getByText(/couldn't use a camera/)).toBeVisible();
  await expect(setup.getByText("Microphone allowed")).toBeVisible();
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
