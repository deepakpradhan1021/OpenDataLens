import { test, expect } from "@playwright/test";

const SAMPLE_CSV_ROWS = Array.from({ length: 30 }, (_, i) => {
  const seg = i % 3 === 0 ? "Enterprise" : i % 3 === 1 ? "SMB" : "Consumer";
  const tenure = 2 + i * 2;
  const spend = i < 3 ? "" : (tenure * 12.5 + (i % 3)).toFixed(1);
  const churn = i % 2 === 0 ? "Yes" : "No";
  return `cust_${i + 1},${seg},${spend},${tenure},${churn}`;
}).join("\n");

const SAMPLE_CSV_CONTENT = `customer_id,segment,monthly_spend,tenure_months,churn\n${SAMPLE_CSV_ROWS}\n`;

test.describe("Phase 9 Complete 12-Journey Product Quality Verification", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("opendatalens_tour_seen", "true");
    });
  });

  test("End-to-end 11 desktop user journeys: Landing, Upload, Quality+Clean, Charts, Copilot, ML+XAI+Predict, Drift, Reports, Projects, Share+Revoke, Error Recovery", async ({ page }) => {
    test.setTimeout(180000);
    const consoleErrors: string[] = [];
    const server500s: string[] = [];
    page.on("pageerror", (err) => consoleErrors.push(err.message));
    page.on("response", (res) => {
      if (res.status() >= 500) {
        server500s.push(`${res.status()} ${res.url()}`);
      }
    });

    // Journey 1: New guest opens landing page and understands value prop
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(/Visual Analytics Studio/i)).toBeVisible();

    // Journey 2 & 11: Upload valid custom CSV + verify invalid .exe error recovery
    await page.goto("/explorer");
    await page.locator('[data-testid="tab-upload"]').click();

    const uploadInput = page.locator('input[type="file"]');
    await uploadInput.setInputFiles({
      name: "bad_payload.exe",
      mimeType: "application/octet-stream",
      buffer: Buffer.from("MZ_INVALID_BINARY"),
    });
    await expect(page.getByText(/Unsupported format/i)).toBeVisible({ timeout: 10000 });

    await uploadInput.setInputFiles({
      name: "customer_churn_phase9.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(SAMPLE_CSV_CONTENT),
    });
    await expect(page.getByText(/Active Dataset:\s*customer_churn_phase9\.csv/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/30 rows × 5 columns/i)).toBeVisible();

    // Verify Explorer Visualize CTA links cleanly
    await expect(page.locator("#dataset-preview").getByRole("link", { name: "Visualize" })).toBeVisible();

    // Journey 3 & 4: Quality Intelligence -> Dry-Run Preview -> Apply Imputation -> Export Python Pipeline
    await page.goto("/quality");
    await expect(page.getByRole("heading", { name: "Data Quality Intelligence" })).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Automated Statistical Insights/i)).toBeVisible({ timeout: 10000 });

    const imputeSelect = page.locator("select").filter({ hasText: "monthly_spend" }).first();
    await imputeSelect.selectOption("monthly_spend");
    await page.getByRole("button", { name: "Preview Imputation" }).click();
    await expect(page.getByText(/Dry-Run Transformation Preview/i)).toBeVisible({ timeout: 10000 });

    await page.getByRole("button", { name: "Apply Imputation" }).click();
    await expect(page.getByText(/Imputed \d+ missing values/i)).toBeVisible({ timeout: 15000 });
    await page.locator('button[title="View transformation history"]').click();
    await expect(page.getByRole("button", { name: /Export Python \(\.py\)/i })).toBeVisible({ timeout: 10000 });
    await page.getByRole("button", { name: "Close", exact: true }).click();

    // Journey 5: Visualizations (Bar, Boxplot, Histogram with server Pandas engine, Heatmap)
    await page.goto("/visualize");
    await expect(page.getByRole("heading", { name: "Interactive Multi-Chart Studio" })).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Box Plot", exact: true }).click();
    await expect(page.getByRole("img", { name: /boxplot chart visualization/i })).toBeVisible({ timeout: 10000 });

    await page.getByRole("button", { name: "Histogram", exact: true }).click();
    await expect(page.getByText(/Pandas Engine Active/i)).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(/computed over 30 observations/i)).toBeVisible();

    await page.getByRole("button", { name: "Heatmap", exact: true }).click();
    await expect(page.getByText(/Pairwise Feature Correlation Heatmap/i)).toBeVisible({ timeout: 10000 });

    // Journey 6: AI Copilot asks grounded question about dataset columns
    await page.getByLabel("Toggle AI Analyst Copilot").click();
    const dialog = page.getByRole("dialog", { name: "OpenDataLens AI Analyst Copilot" });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: /Which columns contain the most missing values/i }).click();
    await expect(dialog.getByText(/monthly_spend|0 missing|completeness/i).last()).toBeVisible({ timeout: 15000 });
    await page.keyboard.press("Escape");

    // Journey 7: ML Studio Training (100% progress check) + K-Means + Comparison XAI & Live Inference
    await page.goto("/studio");
    await expect(page.getByRole("heading", { name: /ML Training Studio/i })).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Start Training Run" }).click();
    await expect(page.getByText("100% Complete")).toBeVisible({ timeout: 45000 });
    await expect(page.getByText("10000%")).toHaveCount(0);

    await page.getByRole("button", { name: /Run K-Means \+ PCA/i }).click();
    await expect(page.getByText(/Silhouette Score/i)).toBeVisible({ timeout: 15000 });

    await page.getByRole("link", { name: /View Comparison & XAI/i }).click();
    await expect(page.getByRole("heading", { name: /Model Comparison & Intelligence/i })).toBeVisible({ timeout: 15000 });

    await page.getByRole("button", { name: /Explainable AI/i }).click();
    await expect(page.getByText(/Permutation Feature Importance/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Single-Row Perturbation Attribution/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Predicted Output:/i)).toBeVisible({ timeout: 15000 });

    await page.getByRole("button", { name: "Run Inference" }).click();
    await expect(page.getByText(/Live Prediction:/i).first()).toBeVisible({ timeout: 15000 });

    // Drift verification (initial split + target CSV comparison -> real PSI/KS chart)
    await page.goto("/drift");
    await expect(page.getByRole("heading", { name: /Data Drift & Stability Monitor/i })).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Overall Drift Status/i)).toBeVisible({ timeout: 15000 });
    await page.locator('input[type="file"]').setInputFiles({
      name: "target_eval_phase9.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(SAMPLE_CSV_CONTENT),
    });
    await expect(page.getByText(/Uploaded Target Comparison/i)).toBeVisible({ timeout: 15000 });
    await expect(page.getByText(/Population Stability Index \(PSI\) by Feature/i)).toBeVisible({ timeout: 15000 });

    // Journey 8, 9 & 10: Reports Preview + Save/Rename/Duplicate Project + Password Share + Revoke
    await page.goto("/reports");
    await expect(page.getByRole("heading", { name: "Analytics Reports & Export Depot" })).toBeVisible({ timeout: 15000 });

    // Save Project
    await page.getByRole("button", { name: "Save Project" }).click();
    const saveDialog = page.getByRole("dialog", { name: "Save Analysis Project" });
    await saveDialog.locator('input[type="text"]').fill("Phase9 Churn Study");
    await saveDialog.getByRole("button", { name: "Save Project", exact: true }).click();
    await expect(page.getByText(/Project saved successfully/i)).toBeVisible({ timeout: 10000 });

    // Open Projects Drawer, rename & duplicate
    await page.getByRole("button", { name: /Saved Projects/i }).click();
    const drawer = page.getByRole("dialog", { name: "Saved Projects Drawer" });
    await expect(drawer.getByText("Phase9 Churn Study")).toBeVisible({ timeout: 10000 });
    await drawer.getByLabel("Duplicate Phase9 Churn Study").click();
    await expect(drawer.getByRole("heading", { name: "Phase9 Churn Study (Copy)" })).toBeVisible({ timeout: 10000 });
    await drawer.getByLabel("Close saved projects drawer").click();

    // Share Link -> Password Unlock -> Revoke Link -> 404
    await page.getByRole("button", { name: "Share Analysis" }).click();
    const shareDialog = page.getByRole("dialog", { name: "Share Report Link" });
    await shareDialog.locator('input[placeholder*="Executive"]').fill("Phase9 Verified Share");
    await shareDialog.locator('input[type="password"]').fill("Phase9Pass!2026");
    await shareDialog.getByRole("button", { name: "Generate Secure Link" }).click();
    await expect(shareDialog.getByRole("button", { name: /Revoke Link/i })).toBeVisible({ timeout: 10000 });

    const shareUrlText = await shareDialog.locator('a[href*="/share/"], input[readonly], code').first().textContent().catch(() => null);
    const shareHref = await shareDialog.locator('a[href*="/share/"]').first().getAttribute("href").catch(() => null);
    const targetPath = shareHref || (shareUrlText?.match(/\/share\/[^\s]+/)?.[0] ?? "");
    expect(targetPath).toContain("/share/");

    // Open share page in clean second page context
    const page2 = await page.context().newPage();
    await page2.goto(targetPath);
    await expect(page2.getByRole("navigation", { name: "Primary navigation" })).toHaveCount(0);
    await page2.locator('input[type="password"]').fill("Phase9Pass!2026");
    await page2.getByRole("button", { name: /Unlock|Access Report/i }).click();
    await expect(page2.getByText("Phase9 Verified Share")).toBeVisible({ timeout: 10000 });

    // Revoke link back on Reports page and verify page2 reloads into revoked state
    await shareDialog.getByRole("button", { name: /Revoke Link/i }).click();
    await expect(shareDialog).toHaveCount(0, { timeout: 10000 });
    await page2.reload();
    await expect(page2.getByRole("heading", { name: /Report Not Found/i })).toBeVisible({ timeout: 10000 });
    await page2.close();

    expect(server500s).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });

  test("Journey 12: Multi-viewport responsiveness (320x700, 390x844, 768x1024, 1366x768, 1920x1080) & SEO/404 metadata", async ({ page }) => {
    test.setTimeout(90000);
    const viewports = [
      { width: 320, height: 700 },
      { width: 390, height: 844 },
      { width: 768, height: 1024 },
      { width: 1366, height: 768 },
      { width: 1920, height: 1080 },
    ];
    for (const vp of viewports) {
      await page.setViewportSize(vp);
      const routes =
        vp.width <= 390
          ? ["/", "/explorer", "/quality", "/visualize", "/studio", "/comparison", "/drift", "/reports"]
          : ["/", "/explorer", "/studio", "/reports"];
      for (const route of routes) {
        await page.goto(route);
        await page.waitForLoadState("networkidle");
        const overflow = await page.evaluate(() => ({
          scrollW: document.documentElement.scrollWidth,
          clientW: document.documentElement.clientWidth,
        }));
        expect(overflow.scrollW, `Horizontal overflow on ${route} at ${vp.width}x${vp.height}`).toBeLessThanOrEqual(overflow.clientW + 1);
      }
    }

    // Verify SEO & public website metadata endpoints and branded 404
    const iconRes = await page.request.get("/icon.svg");
    expect(iconRes.status()).toBe(200);
    const robotsRes = await page.request.get("/robots.txt");
    expect(robotsRes.status()).toBe(200);
    const robotsTxt = await robotsRes.text();
    expect(robotsTxt).toContain("Disallow: /admin");
    const sitemapRes = await page.request.get("/sitemap.xml");
    expect(sitemapRes.status()).toBe(200);
    expect(await sitemapRes.text()).toContain("https://opendatalens-app.vercel.app");

    await page.setViewportSize({ width: 390, height: 844 });
    const notFoundRes = await page.goto("/nonexistent-phase10-check");
    expect(notFoundRes?.status()).toBe(404);
    await expect(page.getByRole("heading", { name: "Page Not Found" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Return Home" })).toBeVisible();
  });
});
