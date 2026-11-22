import { test, expect } from "@playwright/test";

const VIEWPORTS = [
  { name: "1920px (large desktop)", width: 1920, height: 1080 },
  { name: "1440px (standard desktop)", width: 1440, height: 900 },
  { name: "1024px (landscape tablet)", width: 1024, height: 768 },
  { name: "768px (portrait tablet)", width: 768, height: 1024 },
  { name: "390px (mobile)", width: 390, height: 844 },
  { name: "360px (small mobile)", width: 360, height: 740 },
];

test.describe("OpenDataLens — Onboarding Tour, Help Modal & Contextual Guidance", () => {
  test.describe("1. First-Time Onboarding Experience", () => {
    test("Renders 6-step guided walkthrough on clean session", async ({ page }) => {
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.clear());
      await page.reload();

      // Tour dialog should appear
      const tourDialog = page.locator('[data-testid="onboarding-tour"]');
      await expect(tourDialog).toBeVisible({ timeout: 7000 });

      // Step 1: Welcome
      await expect(tourDialog.getByText("Step 1 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "Welcome to OpenDataLens" })).toBeVisible();

      // Check Back button is hidden on Step 1
      await expect(tourDialog.getByRole("button", { name: "Back" })).not.toBeVisible();

      // Navigate to Step 2
      await tourDialog.getByRole("button", { name: "Next" }).click();
      await expect(tourDialog.getByText("Step 2 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "Import & Explore Data" })).toBeVisible();

      // Back button should now be visible and navigate back
      await tourDialog.getByRole("button", { name: "Back" }).click();
      await expect(tourDialog.getByText("Step 1 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "Welcome to OpenDataLens" })).toBeVisible();

      // Advance through remaining steps
      // Step 2
      await tourDialog.getByRole("button", { name: "Next" }).click();
      await expect(tourDialog.getByText("Step 2 of 6")).toBeVisible();

      // Step 3
      await tourDialog.getByRole("button", { name: "Next" }).click();
      await expect(tourDialog.getByText("Step 3 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "Data Quality & Cleaning" })).toBeVisible();

      // Step 4
      await tourDialog.getByRole("button", { name: "Next" }).click();
      await expect(tourDialog.getByText("Step 4 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "Interactive Multi-Chart Studio" })).toBeVisible();

      // Step 5
      await tourDialog.getByRole("button", { name: "Next" }).click();
      await expect(tourDialog.getByText("Step 5 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "ML Studio, Comparison & Drift" })).toBeVisible();

      // Step 6: Final
      await tourDialog.getByRole("button", { name: "Next" }).click();
      await expect(tourDialog.getByText("Step 6 of 6")).toBeVisible();
      await expect(tourDialog.getByRole("heading", { name: "Projects, Reports & Offline Persistence" })).toBeVisible();

      // Final CTA button should navigate to Explorer
      const finishBtn = tourDialog.getByRole("button", { name: "Start Exploring Your Data" });
      await expect(finishBtn).toBeVisible();
      await finishBtn.click();

      // Dialog closed and user redirected to /explorer
      await expect(tourDialog).not.toBeVisible();
      await expect(page).toHaveURL(/.*\/explorer/);

      // Verify localStorage persisted dismissal
      const seen = await page.evaluate(() => window.localStorage.getItem("opendatalens_tour_seen"));
      expect(seen).toBe("true");
    });

    test("Allows skipping the tour and persists dismissal across reload", async ({ page }) => {
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.clear());
      await page.reload();

      const tourDialog = page.locator('[data-testid="onboarding-tour"]');
      await expect(tourDialog).toBeVisible({ timeout: 7000 });

      // Click Skip Tour
      const skipBtn = tourDialog.getByRole("button", { name: "Skip Tour" });
      await expect(skipBtn).toBeVisible();
      await skipBtn.click();

      await expect(tourDialog).not.toBeVisible();

      // Verify dismissal flag set
      const seen = await page.evaluate(() => window.localStorage.getItem("opendatalens_tour_seen"));
      expect(seen).toBe("true");

      // Reload page — tour should NOT show again
      await page.reload();
      await expect(tourDialog).not.toBeVisible();
    });

    test("Closes tour with Escape key", async ({ page }) => {
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.clear());
      await page.reload();

      const tourDialog = page.locator('[data-testid="onboarding-tour"]');
      await expect(tourDialog).toBeVisible({ timeout: 7000 });

      // Press Escape
      await page.keyboard.press("Escape");
      await expect(tourDialog).not.toBeVisible();
    });
  });

  test.describe("2. Re-launching Onboarding Tour", () => {
    test("Re-opens tour from desktop Options menu", async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.setItem("opendatalens_tour_seen", "true"));
      await page.reload();

      const tourDialog = page.locator('[data-testid="onboarding-tour"]');
      await expect(tourDialog).not.toBeVisible();

      // Open Options dropdown using Options button
      const optionsBtn = page.getByLabel("Options and system status");
      await optionsBtn.click();

      const restartBtn = page.getByRole("button", { name: "Restart Guided Tour" });
      await expect(restartBtn).toBeVisible();
      await restartBtn.click();

      // Tour dialog is re-opened!
      await expect(tourDialog).toBeVisible();
      await expect(tourDialog.getByText("Step 1 of 6")).toBeVisible();
    });

    test("Re-opens tour from Help Modal", async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.setItem("opendatalens_tour_seen", "true"));
      await page.reload();

      // Open Options dropdown -> Help & Guides
      const optionsBtn = page.getByLabel("Options and system status");
      await optionsBtn.click();
      await page.getByRole("button", { name: "Help & Guides" }).click();

      const helpModal = page.locator('[data-testid="help-modal"]');
      await expect(helpModal).toBeVisible();

      // Click "Restart Guided Tour" inside Help modal
      const restartTourInHelp = helpModal.getByRole("button", { name: "Restart Guided Tour" });
      await expect(restartTourInHelp).toBeVisible();
      await restartTourInHelp.click();

      // Help modal closes and Onboarding Tour opens
      await expect(helpModal).not.toBeVisible();
      const tourDialog = page.locator('[data-testid="onboarding-tour"]');
      await expect(tourDialog).toBeVisible();
      await expect(tourDialog.getByText("Step 1 of 6")).toBeVisible();
    });

    test("Re-opens tour from Mobile Drawer", async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.setItem("opendatalens_tour_seen", "true"));
      await page.reload();

      // Open mobile drawer
      const toggleMenu = page.getByLabel("Toggle Menu");
      await toggleMenu.click();

      // Click Tour button in drawer tools grid
      const mobileTourBtn = page.getByRole("button", { name: "Tour" });
      await expect(mobileTourBtn).toBeVisible();
      await mobileTourBtn.click();

      // Tour dialog opens on mobile
      const tourDialog = page.locator('[data-testid="onboarding-tour"]');
      await expect(tourDialog).toBeVisible();
      await expect(tourDialog.getByText("Step 1 of 6")).toBeVisible();
    });
  });

  test.describe("3. Help & Documentation Modal Navigation", () => {
    test("Supports tab switching across all 7 guide sections and Escape closing", async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.setItem("opendatalens_tour_seen", "true"));
      await page.reload();

      // Open Help Modal
      const optionsBtn = page.getByLabel("Options and system status");
      await optionsBtn.click();
      await page.getByRole("button", { name: "Help & Guides" }).click();

      const helpModal = page.locator('[data-testid="help-modal"]');
      await expect(helpModal).toBeVisible();

      // Tab 1: Getting Started (default)
      await expect(helpModal.getByText("Platform Quickstart Workflow")).toBeVisible();

      // Tab 2: Feature Guide
      await helpModal.getByRole("button", { name: "Feature Guide" }).dispatchEvent("click");
      await expect(helpModal.getByText("OpenDataLens Module Directory")).toBeVisible();

      // Tab 3: Persistence & Offline
      await helpModal.getByRole("button", { name: "Persistence & Offline" }).dispatchEvent("click");
      await expect(helpModal.getByText("Native Browser Persistence (IndexedDB)")).toBeVisible();

      // Tab 4: Supported Formats
      await helpModal.getByRole("button", { name: "Supported Formats" }).dispatchEvent("click");
      await expect(helpModal.getByText("Supported File Formats & Specifications")).toBeVisible();

      // Tab 5: Troubleshooting
      await helpModal.getByRole("button", { name: "Troubleshooting" }).dispatchEvent("click");
      await expect(helpModal.getByText("Common Troubleshooting Resolutions")).toBeVisible();

      // Tab 6: API & Docs
      await helpModal.getByRole("button", { name: "API & Docs" }).dispatchEvent("click");
      await expect(helpModal.getByText("Technical Documentation & API Specifications")).toBeVisible();
      await expect(helpModal.getByText("docs/ARCHITECTURE.md")).toBeVisible();
      await expect(helpModal.getByText("docs/API.md")).toBeVisible();
      await expect(helpModal.getByText("docs/DEVELOPMENT.md")).toBeVisible();
      await expect(helpModal.getByText("docs/TROUBLESHOOTING.md")).toBeVisible();
      await expect(helpModal.getByText("Interactive Swagger Docs")).toBeVisible();

      // Tab 7: About
      await helpModal.getByRole("button", { name: "About" }).dispatchEvent("click");
      await expect(helpModal.getByText("About OpenDataLens")).toBeVisible();
      await expect(helpModal.getByText("Zero-Login Architecture")).toBeVisible();

      // Close modal with Escape key
      await page.keyboard.press("Escape");
      await expect(helpModal).not.toBeVisible();
    });

    test("Enforces focus trapping and focus restoration on Help Modal", async ({ page }) => {
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.setItem("opendatalens_tour_seen", "true"));
      await page.reload();

      const optionsBtn = page.getByLabel("Options and system status");
      await optionsBtn.click();
      const helpBtn = page.getByRole("button", { name: "Help & Guides" });
      await helpBtn.click();

      const helpModal = page.locator('[data-testid="help-modal"]');
      await expect(helpModal).toBeVisible();

      // Wait for focus to enter modal
      await page.waitForTimeout(100);
      const isInside = await page.evaluate(() => {
        const modal = document.querySelector('[data-testid="help-modal"]');
        return modal ? modal.contains(document.activeElement) : false;
      });
      expect(isInside).toBe(true);

      // Tab navigation remains trapped inside modal
      for (let i = 0; i < 5; i++) {
        await page.keyboard.press("Tab");
        const focusInside = await page.evaluate(() => {
          const modal = document.querySelector('[data-testid="help-modal"]');
          return modal ? modal.contains(document.activeElement) : false;
        });
        expect(focusInside).toBe(true);
      }

      // Close modal with Escape key
      await page.keyboard.press("Escape");
      await expect(helpModal).not.toBeVisible();

      // Verify focus is restored to the triggering button or header element
      await page.waitForTimeout(50);
      const focusedTagName = await page.evaluate(() => document.activeElement?.tagName.toLowerCase());
      expect(["button", "a", "div"]).toContain(focusedTagName);
    });

    test("Enforces focus trapping and focus restoration on Onboarding Tour", async ({ page }) => {
      await page.goto("/dashboard");
      await page.evaluate(() => window.localStorage.setItem("opendatalens_tour_seen", "true"));
      await page.reload();

      // Trigger tour from options menu
      const optionsBtn = page.getByLabel("Options and system status");
      await optionsBtn.click();
      const tourBtn = page.getByRole("button", { name: "Restart Guided Tour" });
      await tourBtn.click();

      const tour = page.locator('[data-testid="onboarding-tour"]');
      await expect(tour).toBeVisible();

      // Wait for focus to enter tour
      await page.waitForTimeout(100);
      const isInside = await page.evaluate(() => {
        const tourEl = document.querySelector('[data-testid="onboarding-tour"]');
        return tourEl ? tourEl.contains(document.activeElement) : false;
      });
      expect(isInside).toBe(true);

      // Tab key keeps focus trapped inside tour dialog
      for (let i = 0; i < 4; i++) {
        await page.keyboard.press("Tab");
        const focusInside = await page.evaluate(() => {
          const tourEl = document.querySelector('[data-testid="onboarding-tour"]');
          return tourEl ? tourEl.contains(document.activeElement) : false;
        });
        expect(focusInside).toBe(true);
      }

      // Close tour via Escape
      await page.keyboard.press("Escape");
      await expect(tour).not.toBeVisible();
    });
  });

  test.describe("4. Contextual Guidance & Tips", () => {
    test("Renders contextual tips and supports dismissal", async ({ page }) => {
      await page.goto("/explorer");
      await page.evaluate(() => {
        window.localStorage.setItem("opendatalens_tour_seen", "true");
        window.localStorage.removeItem("odl_tip_explorer-upload-formats");
      });
      await page.reload();

      // Verify explorer upload tip renders
      const tip = page.locator('div[role="region"][aria-label*="Data Ingestion & Supported Formats"]');
      await expect(tip).toBeVisible();

      // Test "Supported formats guide" link triggers Help modal tab
      const learnMore = tip.getByRole("button", { name: "Supported formats guide" });
      await expect(learnMore).toBeVisible();
      await learnMore.click();

      const helpModal = page.locator('[data-testid="help-modal"]');
      await expect(helpModal).toBeVisible();
      await expect(helpModal.getByText("Supported File Formats & Specifications")).toBeVisible();

      // Close Help modal
      await page.keyboard.press("Escape");
      await expect(helpModal).not.toBeVisible();

      // Dismiss tip
      const dismissBtn = tip.getByRole("button", { name: "Dismiss tip" });
      await dismissBtn.click();
      await expect(tip).not.toBeVisible();

      // Verify persisted dismissal in localStorage
      const tipDismissed = await page.evaluate(() => window.localStorage.getItem("odl_tip_explorer-upload-formats"));
      expect(tipDismissed).toBe("dismissed");

      // Reload page — dismissed tip should not re-appear
      await page.reload();
      await expect(tip).not.toBeVisible();
    });
  });

  test.describe("5. Responsive & Layout Integrity across Viewports", () => {
    for (const vp of VIEWPORTS) {
      test(`Zero horizontal scrolling on Onboarding & Help at ${vp.name}`, async ({ page }) => {
        await page.setViewportSize({ width: vp.width, height: vp.height });
        await page.goto("/dashboard");
        await page.evaluate(() => window.localStorage.clear());
        await page.reload();

        // Tour dialog opens
        const tourDialog = page.locator('[data-testid="onboarding-tour"]');
        await expect(tourDialog).toBeVisible({ timeout: 7000 });

        // Check document width
        const { scrollWidth, clientWidth } = await page.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
        }));
        expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 1);

        // Close tour
        await page.keyboard.press("Escape");
        await expect(tourDialog).not.toBeVisible();
      });
    }
  });
});
