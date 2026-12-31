import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const DEV_JARGON = ["RFC 9457", "JSONB", "Alembic", "StubProvider"];

test("full EvalGate workflow with WCAG 2.2 AA light, dark, and 390px mobile", async ({ page }, testInfo) => {
  const suffix = `${Date.now()}-${testInfo.repeatEachIndex}`;
  const email = `web-e2e-${suffix}@example.com`;
  const orgSlug = `acme-eval-${suffix}`;

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Create workspace" })).toBeVisible();

  // Register workspace
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill("test-password-1234");
  await page.getByLabel("Workspace name").fill("Acme Eval");
  await page.getByLabel("Workspace URL slug").fill(orgSlug);
  await page.getByRole("button", { name: "Create workspace" }).last().click();

  // Empty state CTA visible
  await expect(page.getByText(/No projects yet/i)).toBeVisible();

  // Create project
  await page.getByLabel("Project name").fill("Support RAG");
  await page.getByLabel("Project slug").fill("support-rag");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByText("Project created.")).toBeVisible();

  // Create & revoke API key
  await page.getByRole("button", { name: "Create API key" }).click();
  await expect(page.getByText(/Save this key now/i)).toBeVisible();
  await page.getByRole("button", { name: "Dismiss key" }).click();
  await page.getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText("API key revoked.")).toBeVisible();

  // Datasets & Runs
  await page.getByRole("button", { name: "Datasets & Runs" }).click();
  await page.getByLabel("Dataset name").fill("golden-web");
  await page.getByRole("button", { name: "Create dataset" }).click();
  await expect(page.getByText(/Dataset "golden-web" created/i)).toBeVisible();

  for (const [label, repeats, seed] of [
    ["baseline-r2", "2", "42"],
    ["candidate-r2", "2", "42"],
    ["single-r1", "1", "43"],
  ] as const) {
    await page.getByLabel("Run label").fill(label);
    await page.getByLabel("Repeats (1–5)").fill(repeats);
    await page.getByLabel("Seed").fill(seed);
    await page.getByRole("button", { name: "Run evaluation" }).click();
    await expect(page.getByText(`Evaluation "${label}" completed.`)).toBeVisible();
  }

  // Ensure all 3 created runs are rendered before switching page size
  await expect(page.locator("table tbody tr")).toHaveCount(3);

  // Cursor pagination: page size 2 -> Next page shows 3rd run without overlap
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/v1/runs?limit=2") && !r.url().includes("cursor=") && r.status() === 200),
    page.getByLabel("Page size").selectOption("2"),
  ]);
  await expect(page.locator("table tbody tr")).toHaveCount(2);
  const page1Ids = await page.locator("table tbody tr td:first-child").allTextContents();
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/v1/runs?limit=2&cursor=") && r.status() === 200),
    page.getByRole("button", { name: "Next page" }).click(),
  ]);
  await expect(page.locator("table tbody tr")).toHaveCount(1);
  const page2Ids = await page.locator("table tbody tr td:first-child").allTextContents();
  expect(page1Ids.some((id) => page2Ids.includes(id))).toBe(false);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/v1/runs?limit=2") && !r.url().includes("cursor=") && r.status() === 200),
    page.getByRole("button", { name: "First page" }).click(),
  ]);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/v1/runs?limit=10") && r.status() === 200),
    page.getByLabel("Page size").selectOption("10"),
  ]);
  await expect(page.locator("table tbody tr")).toHaveCount(3);

  // Compare baseline-r2 vs candidate-r2 (Retrieval vs Generation separated)
  await page.getByRole("button", { name: "Compare" }).click();
  await page.getByLabel("Baseline (champion)").selectOption("baseline-r2");
  await page.getByLabel("Candidate (challenger)").selectOption("candidate-r2");
  await page.getByRole("button", { name: "Compare runs" }).click();
  await expect(page.getByRole("heading", { name: "Retrieval Metrics" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Generation & Latency Metrics" })).toBeVisible();
  await expect(page.locator('[data-status="PASS"]').first()).toBeVisible();

  // Compare baseline-r2 vs single-r1 -> NEVER false-green badge
  await page.getByLabel("Candidate (challenger)").selectOption("single-r1");
  await page.getByRole("button", { name: "Compare runs" }).click();
  const singleBadge = page.locator('[data-status="SINGLE_RUN_NO_NOISE_ESTIMATE"]').first();
  await expect(singleBadge).toBeVisible();
  await expect(singleBadge).toHaveAttribute("data-tone", "neutral");
  await expect(page.getByText("Global P95 delta (ms)")).toBeVisible();
  await expect(page.getByText("(mean per-repeat P95)")).toBeVisible();

  // Ensure zero dev jargon leaks into visible text
  const bodyText = await page.locator("body").innerText();
  for (const term of DEV_JARGON) {
    expect(bodyText).not.toContain(term);
  }

  // Light theme axe-core WCAG 2.2 AA + screenshot
  const lightAxe = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
  expect(lightAxe.violations).toEqual([]);
  await page.screenshot({ path: "test-results/screenshots/compare-desktop-light.png", fullPage: true });

  // Dark theme axe-core WCAG 2.2 AA + screenshot
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  const darkAxe = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
  expect(darkAxe.violations).toEqual([]);
  await page.screenshot({ path: "test-results/screenshots/compare-desktop-dark.png", fullPage: true });

  // Mobile 390px layout + axe-core + screenshot
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(overflow).toBe(false);

  const navBoxes = await page.locator(".nav-tab").evaluateAll((els) =>
    els.map((el) => {
      const rect = el.getBoundingClientRect();
      return { y: rect.y };
    }),
  );
  expect(navBoxes.length).toBe(4);
  for (const box of navBoxes) {
    expect(Math.abs(box.y - navBoxes[0].y)).toBeLessThanOrEqual(2);
  }

  const badgeBox = await singleBadge.boundingBox();
  expect(badgeBox).not.toBeNull();
  expect(badgeBox!.x).toBeGreaterThanOrEqual(0);
  expect(badgeBox!.x + badgeBox!.width).toBeLessThanOrEqual(390);

  const mobileAxe = await new AxeBuilder({ page }).withTags(WCAG_TAGS).analyze();
  expect(mobileAxe.violations).toEqual([]);
  await page.screenshot({ path: "test-results/screenshots/compare-mobile-dark.png", fullPage: true });

  // LGPD Account deletion blocked for sole owner (409 clear error)
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.getByRole("button", { name: "Account" }).click();
  await page.getByRole("button", { name: "Delete my account" }).click();
  await page.getByRole("button", { name: "Confirm delete" }).click();
  await expect(page.getByText(/only owner of this workspace/i)).toBeVisible();

  // Logout & Login roundtrip
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Create workspace" })).toBeVisible();
  await page.getByRole("button", { name: "Sign in" }).first().click();
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill("test-password-1234");
  await page.locator("form").getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Support RAG")).toBeVisible();
});
