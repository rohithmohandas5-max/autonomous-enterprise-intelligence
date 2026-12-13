// Captures the README screenshots from a running app. Not part of the test suite (no .spec suffix):
//   npx playwright test --config e2e/screenshots.config.ts
import { test } from "@playwright/test";

const PAGES: [string, string][] = [
  ["/", "overview"], ["/sales", "sales"], ["/customers", "customers"], ["/operations", "operations"],
  ["/forecasts", "forecasts"], ["/churn", "churn"], ["/anomalies", "anomalies"], ["/analyst", "analyst"],
  ["/data-quality", "data-quality"],
];

for (const [path, name] of PAGES) {
  test(`screenshot ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(1200); // let charts finish their entry animation
    await page.screenshot({ path: `../docs/screenshots/${name}.png` });
  });
}
