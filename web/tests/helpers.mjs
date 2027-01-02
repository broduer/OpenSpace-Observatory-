import fs from "node:fs";
import path from "node:path";

export function screenshotDir() {
  return process.env.SCREENSHOT_DIR || path.resolve(process.cwd(), "test-results");
}

// Save a full-page screenshot when a browser test fails, so a CI artifact
// shows a phone-width break even after the job ends. Never throws: a failed
// screenshot must not hide the original test error.
export async function captureFailureScreenshot(page, label) {
  if (!page) return null;
  try {
    if (typeof page.isClosed === "function" && page.isClosed()) return null;
    const dir = screenshotDir();
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, `${label}-failure.png`);
    await page.screenshot({ path: file, fullPage: true });
    const dims = await page
      .evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        url: window.location.href,
      }))
      .catch(() => null);
    console.error(
      `Failure screenshot saved: ${file}${dims ? ` (url ${dims.url}, scrollWidth ${dims.scrollWidth} vs innerWidth ${dims.innerWidth})` : ""}`,
    );
    return file;
  } catch (err) {
    console.error(`Could not save failure screenshot for ${label}: ${String(err)}`);
    return null;
  }
}

// Run a browser test body and save a screenshot when it throws.
export async function withFailureScreenshot(label, getPage, body) {
  try {
    await body();
  } catch (err) {
    await captureFailureScreenshot(getPage(), label);
    throw err;
  }
}
