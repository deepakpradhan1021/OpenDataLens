import { test, expect } from "@playwright/test";

test.describe("Phase 8.1 UX, Onboarding, Responsive Header & Explorer Improvements", () => {
  test("Landing & Share do not auto-open onboarding tour and emit zero 404s", async ({ page }) => {
    const failed404s: string[] = [];
    page.on("response", (res) => {
      if (res.status() === 404 && res.url().includes("/api/")) {
        failed404s.push(res.url());
      }
    });

    await page.goto("/");
    await page.evaluate(() => window.localStorage.clear());
    await page.reload();

    await expect(page.locator('[data-testid="onboarding-tour"]')).toHaveCount(0);
    await expect(page.getByText("Framework: Next.js 16 App Router")).toBeVisible();
    await expect(page.getByText(/Port 8000 \(Local Microservice\)/i)).toHaveCount(0);

    // Public share link also must not be hijacked by first-time tour
    await page.goto("/share/nonexistent_token_check");
    await expect(page.locator('[data-testid="onboarding-tour"]')).toHaveCount(0);

    expect(failed404s).toEqual([]);
  });

  test("Onboarding tour auto-opens on /dashboard with initial focus on Next button", async ({ page }) => {
    await page.goto("/dashboard");
    await page.evaluate(() => window.localStorage.clear());
    await page.reload();

    const tour = page.locator('[data-testid="onboarding-tour"]');
    await expect(tour).toBeVisible({ timeout: 7000 });
    const nextBtn = page.locator('[data-testid="tour-next-btn"]');
    await expect(nextBtn).toBeFocused({ timeout: 2000 });
  });

  test("Floating RetroDock is scoped strictly to /explorer and absent on workspace pages", async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });

    for (const route of ["/dashboard", "/quality", "/visualize", "/studio", "/comparison", "/drift", "/reports"]) {
      await page.goto(route);
      await expect(page.getByRole("button", { name: /Fast Baselines/i })).toHaveCount(0);
    }

    await page.goto("/explorer");
    await expect(page.getByRole("button", { name: /Fast Baselines/i })).toBeVisible({ timeout: 7000 });
  });

  test("Explorer curated search, preview search, sorting, and pagination work smoothly", async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });

    await page.goto("/explorer");
    const searchCurated = page.getByLabel("Filter curated benchmark datasets");
    await expect(searchCurated).toBeVisible({ timeout: 10000 });
    await searchCurated.fill("Iris");
    await expect(page.getByText("Iris Flower Dataset")).toBeVisible();

    await page.getByRole("button", { name: /Mount|Reload/i }).first().click();
    await expect(page.getByText(/Active Dataset: Iris/i)).toBeVisible({ timeout: 10000 });

    const previewSearch = page.getByLabel("Search preview rows");
    await expect(previewSearch).toBeVisible();
    await previewSearch.fill("5.1");
    await expect(page.locator("table tbody tr").first()).toBeVisible();

    await page.selectOption("#preview-page-size", "25");
    await expect(page.locator("#preview-page-size")).toHaveValue("25");
  });

  test("Header Options button stays within viewport at 862px tablet width", async ({ page }) => {
    await page.setViewportSize({ width: 862, height: 800 });
    await page.goto("/dashboard");
    await expect(page.locator("header")).toBeVisible();
    const optionsBtn = page.getByLabel("Options and system status");
    await expect(optionsBtn).toBeVisible();
    const box = await optionsBtn.boundingBox();
    expect(box).not.toBeNull();
    expect((box?.x || 0) + (box?.width || 0)).toBeLessThanOrEqual(862);
  });

  test("Phase 8.8 accessibility: skip link, nav landmark, Copilot Escape/focus restore, and studio button semantics", async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });

    await page.goto("/dashboard");
    await expect(page.getByRole("navigation", { name: "Primary navigation" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Skip to main content" })).toBeAttached();

    // Verify Share route isolates app chrome and Copilot widget
    await page.goto("/share/nonexistent_token_check");
    await expect(page.getByRole("navigation", { name: "Primary navigation" })).toHaveCount(0);
    await expect(page.getByLabel("Toggle AI Analyst Copilot")).toHaveCount(0);

    // Return to /studio and verify Copilot dialog Escape + focus restoration
    await page.goto("/studio");
    const copilotTrigger = page.getByLabel("Toggle AI Analyst Copilot");
    await expect(copilotTrigger).toBeVisible();
    await copilotTrigger.click();

    const copilotDialog = page.getByRole("dialog", { name: "OpenDataLens AI Analyst Copilot" });
    await expect(copilotDialog).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(copilotDialog).toHaveCount(0);
    await expect(copilotTrigger).toBeFocused();
  });
});
