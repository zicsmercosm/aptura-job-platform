import path from "node:path";
import { expect, test } from "@playwright/test";

// QA-001 regression: a newly registered expert uploads a CV, fills contact details with a decimal hourly rate and
// confirms the profile. Before the fix the browser's own number validation (step 1) rejected "45.50" and the form
// did nothing at all. Works with fixture and live AI extraction: it waits for whichever source label appears.
const SAMPLES = path.resolve(__dirname, "../../../backend/seed/samples/cvs");
const email = `qa.profile+${Date.now()}@example.com`;

test("a new expert sees field errors, then confirms the profile and can apply", async ({ page }) => {
  let puts = 0;
  page.on("request", (r) => { if (r.method() === "PUT" && r.url().endsWith("/me/profile")) puts += 1; });

  await page.goto("/register");
  await page.getByLabel("Full name").fill("Quinn Avery");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("demo1234");
  await page.getByLabel(/I have read the privacy notice/).check();
  await page.getByRole("button", { name: "Create profile" }).click();
  await page.waitForURL(/\/expert/);

  await page.goto("/expert/profile");
  await expect(page.getByText("Not confirmed yet")).toBeVisible();
  await page.getByTestId("cv-input").setInputFiles(path.join(SAMPLES, "alex-morgan-cv.pdf"));
  await expect(page.getByText(/pre-checked extraction|AI extraction/i).first()).toBeVisible({ timeout: 90_000 });
  await expect(page.getByLabel("Headline")).not.toHaveValue("", { timeout: 30_000 });

  await page.getByLabel("Phone").fill("+44 20 7946 0000");
  await page.getByLabel("Country").fill("United Kingdom");
  await page.getByLabel("Hours / week").fill("20");

  // Invalid values: nothing is sent, each field says what to change, and the entries are kept.
  await page.getByLabel("Time zone").fill("London time");
  await page.getByLabel("Hourly rate (USD)").fill("45.555");
  await page.getByRole("button", { name: "Confirm profile" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Check 2 fields before confirming" })).toBeVisible();
  await expect(page.getByText("Use a time zone name such as Europe/London").first()).toBeVisible();
  await expect(page.getByText("Enter an amount such as 45 or 45.50").first()).toBeVisible();
  await expect(page.getByLabel("Time zone")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByLabel("Time zone")).toBeFocused();
  await expect(page.getByLabel("Phone")).toHaveValue("+44 20 7946 0000");
  await expect(page.getByText("Not confirmed yet")).toBeVisible();
  expect(puts).toBe(0);

  // The manual QA values: Europe/London and a decimal hourly rate.
  await page.getByLabel("Time zone").fill("Europe/London");
  await page.getByLabel("Hourly rate (USD)").fill("45.50");
  await page.getByRole("button", { name: "Confirm profile" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Profile confirmed" })).toBeVisible();
  await expect(page.getByText(/Confirmed · v1/)).toBeVisible();
  expect(puts).toBe(1);

  // It is persisted, not just shown: reload and read it back.
  await page.reload();
  await expect(page.getByText(/Confirmed · v1/)).toBeVisible();
  await expect(page.getByLabel("Hourly rate (USD)")).toHaveValue(/^45\.50?$/);
  await expect(page.getByLabel("Time zone")).toHaveValue("Europe/London");

  // The dashboard no longer asks for confirmation and the expert can apply.
  await page.goto("/expert");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading your home page")).toHaveCount(0);
  await expect(page.getByText("Confirm your profile")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Review profile" })).toHaveCount(0);
  await page.goto("/expert/jobs");
  await page.getByRole("link", { name: /Software Engineers: AI code evaluation/ }).first().click();
  await page.getByRole("button", { name: /Apply with my profile/ }).click();
  await page.waitForURL(/\/expert\/applications\//);
  await expect(page.getByRole("button", { name: "Start" })).toBeVisible();
});
