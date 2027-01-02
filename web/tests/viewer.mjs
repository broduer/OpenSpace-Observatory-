import { chromium } from "playwright";
import { withFailureScreenshot } from "./helpers.mjs";

const baseUrl = process.env.BASE_URL || "http://127.0.0.1:3000";

function check(condition, message) {
  if (!condition) throw new Error(message);
}

function ppm(value) {
  return `${Math.round(Number(value)).toLocaleString("en-US")} ppm`;
}

const browser = await chromium.launch();
let testPage = null;
try {
  const context = await browser.newContext({ viewport: { width: 1100, height: 1000 } });
  const page = await context.newPage();
  testPage = page;
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  await withFailureScreenshot("viewer", () => testPage, async () => {
  await page.goto(baseUrl, { waitUntil: "networkidle" });
  const data = await page.evaluate(async () => {
    const [viewerRes, pixelRes] = await Promise.all([
      fetch("/data/single_event_viewer.json"),
      fetch("/data/single_event_pixel.json"),
    ]);
    if (!viewerRes.ok) throw new Error(`viewer payload fetch failed: ${viewerRes.status}`);
    if (!pixelRes.ok) throw new Error(`pixel payload fetch failed: ${pixelRes.status}`);
    return { viewer: await viewerRes.json(), pixel: await pixelRes.json() };
  });
  const events = data.viewer.events || [];
  check(events.length >= 2, `expected at least 2 viewer events, got ${events.length}`);
  check(data.viewer.not_confirmed_note.toLowerCase().includes("not confirmed"), "viewer payload missing not-confirmed note");

  const positiveConfirmation = /(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i;

  for (const id of ["OSO-273", "OSO-045"]) {
    const event = events.find((e) => e.id === id);
    check(event, `viewer payload has no event for ${id}`);
    check(event.planet_confirmation === false, `${id} event must set planet_confirmation=false`);
    const plan = event.follow_up_plan;
    check(plan.planet_confirmation === false, `${id} follow-up plan must set planet_confirmation=false`);
    check(plan.confirmation_note && plan.confirmation_note.toLowerCase().includes("not a planet confirmation"),
      `${id} follow-up plan missing explicit not-a-planet-confirmation note`);
    const px = event.pixel_check;
    check(px && px.verdict, `${id} viewer event has no pixel verdict`);

    await page.goto(`${baseUrl}/events/${event.id}?sector=${event.sector}`, { waitUntil: "networkidle" });
    await page.getByTestId("event-viewer-page").waitFor({ state: "visible" });
    const viewer = page.getByTestId("single-event-viewer");
    await viewer.scrollIntoViewIfNeeded();
    await viewer.waitFor({ state: "visible" });
    const readout = page.getByTestId("viewer-readout");
    const subtitle = viewer.locator("p").first();

    const initialReadout = (await readout.innerText()).trim();
    check(initialReadout.includes("Move the pointer over the light curve"), `${id} readout default text unexpected: ${initialReadout}`);
    const cadenceCount = async () => {
      const text = await subtitle.innerText();
      const match = text.match(/(\d+)\s+cadences in view/);
      check(match, `${id} subtitle has no cadence count: ${text}`);
      return Number(match[1]);
    };

    const svg = viewer.locator("svg").first();
    const box = await svg.boundingBox();
    check(box && box.width > 100 && box.height > 100, `${id} light-curve SVG has no usable box`);
    const hoverX = box.x + box.width * 0.42;
    const hoverY = box.y + box.height * 0.55;
    await page.mouse.move(hoverX, hoverY);
    await page.waitForTimeout(60);
    const hoverText = (await readout.innerText()).trim();
    check(/^Hover: t = /.test(hoverText), `${id} hover readout did not update: ${hoverText}`);
    check(hoverText.includes("long detrended") && hoverText.includes("ppm") && hoverText.includes("standard residual"),
      `${id} hover readout missing curve values: ${hoverText}`);

    // Curve type toggle: standard residual, hover again, then back to long detrended.
    const longBtn = viewer.getByRole("button", { name: "Long detrended (1.8 d)" });
    const residualBtn = viewer.getByRole("button", { name: "Standard residual (0.75 d)" });
    check((await longBtn.getAttribute("aria-pressed")) === "true", `${id} long detrended button should start pressed`);
    await residualBtn.click();
    check((await residualBtn.getAttribute("aria-pressed")) === "true", `${id} residual toggle did not press`);
    check((await longBtn.getAttribute("aria-pressed")) === "false", `${id} long detrended button stayed pressed`);
    await page.mouse.move(hoverX, hoverY);
    await page.waitForTimeout(60);
    const hoverResidual = (await readout.innerText()).trim();
    check(hoverResidual.includes("standard residual") && hoverResidual.includes("ppm"),
      `${id} residual hover readout unexpected: ${hoverResidual}`);
    await longBtn.click();
    check((await longBtn.getAttribute("aria-pressed")) === "true", `${id} long detrended toggle did not restore`);

    // Zoom toggles: close is default; full window shows at least as many cadences.
    const closeBtn = viewer.getByRole("button", { name: "Close" });
    const mediumBtn = viewer.getByRole("button", { name: "Medium" });
    const fullBtn = viewer.getByRole("button", { name: "Full window" });
    check((await closeBtn.getAttribute("aria-pressed")) === "true", `${id} Close zoom button should start pressed`);
    const closeCount = await cadenceCount();
    await fullBtn.click();
    check((await fullBtn.getAttribute("aria-pressed")) === "true", `${id} Full window toggle did not press`);
    check((await closeBtn.getAttribute("aria-pressed")) === "false", `${id} Close stayed pressed after Full window`);
    const fullCount = await cadenceCount();
    check(fullCount >= closeCount, `${id} full window has fewer cadences (${fullCount}) than close (${closeCount})`);
    await mediumBtn.click();
    check((await mediumBtn.getAttribute("aria-pressed")) === "true", `${id} Medium zoom toggle did not press`);
    const mediumCount = await cadenceCount();
    check(mediumCount >= closeCount && mediumCount <= fullCount, `${id} Medium cadence count ${mediumCount} outside close/full range`);
    await closeBtn.click();
    check((await closeBtn.getAttribute("aria-pressed")) === "true", `${id} Close zoom did not restore`);

    // Scatter toggle hides 2-minute points and shows them again.
    const hidePointsBtn = viewer.getByRole("button", { name: "Hide 2-min points" });
    const circlesBefore = await viewer.locator("svg circle").count();
    await hidePointsBtn.click();
    const showPointsBtn = viewer.getByRole("button", { name: "Show 2-min points" });
    check((await showPointsBtn.getAttribute("aria-pressed")) === "false", `${id} scatter toggle aria-pressed wrong`);
    const circlesAfter = await viewer.locator("svg circle").count();
    check(circlesAfter < circlesBefore, `${id} hiding 2-min points did not remove circles (${circlesBefore} -> ${circlesAfter})`);
    await showPointsBtn.click();
    const circlesRestored = await viewer.locator("svg circle").count();
    check(circlesRestored === circlesBefore, `${id} showing 2-min points did not restore circles (${circlesRestored} vs ${circlesBefore})`);

    // Other-detrending overlay toggle adds and removes the overlay path.
    const compareBtn = viewer.getByRole("button", { name: "Compare other detrending" });
    const pathsBefore = await viewer.locator("svg path").count();
    await compareBtn.click();
    const hideOtherBtn = viewer.getByRole("button", { name: "Hide other detrending" });
    check((await hideOtherBtn.getAttribute("aria-pressed")) === "true", `${id} compare toggle aria-pressed wrong`);
    const pathsAfter = await viewer.locator("svg path").count();
    check(pathsAfter > pathsBefore, `${id} compare toggle did not add the residual overlay path`);
    await hideOtherBtn.click();
    check((await viewer.getByRole("button", { name: "Compare other detrending" }).getAttribute("aria-pressed")) === "false",
      `${id} compare toggle did not turn off`);

    // Pixel verdict and numbers match the payload.
    const pxSection = page.getByTestId("viewer-pixel-check");
    await pxSection.waitFor({ state: "visible" });
    const pxText = await pxSection.innerText();
    const badgeText = (await page.getByTestId("viewer-pixel-verdict").innerText()).trim();
    check(badgeText.toLowerCase().includes(px.verdict.replace(/_/g, " ")), `${id} pixel badge text mismatch: ${badgeText}`);
    const ampText = `${Math.round(Number(px.amplitude_ppm)).toLocaleString("en-US")} ± ${Math.round(Number(px.amplitude_err_ppm)).toLocaleString("en-US")} ppm`;
    check(pxText.replace(/\s+/g, " ").includes(ampText), `${id} pixel amplitude ${ampText} not shown`);
    check(pxText.includes(Math.abs(Number(px.offset_px)).toFixed(3)), `${id} pixel offset px not shown`);
    check(pxText.includes(Number(px.offset_snr).toFixed(2)), `${id} pixel offset SNR not shown`);

    // Follow-up priority text and confirmation guard.
    const followUp = page.getByTestId("viewer-follow-up");
    await followUp.waitFor({ state: "visible" });
    const pixelPriority = (await page.getByTestId("followup-pixel-priority").innerText()).trim();
    const rvPriority = (await page.getByTestId("followup-rv-priority").innerText()).trim();
    check(pixelPriority === `priority: ${plan.pixel_centroid.priority}`, `${id} pixel priority text mismatch: ${pixelPriority}`);
    check(rvPriority === `priority: ${plan.radial_velocity.priority}`, `${id} RV priority text mismatch: ${rvPriority}`);
    const followText = await followUp.innerText();
    check(followText.includes(plan.order_note), `${id} follow-up order note not shown`);
    check(followText.includes(plan.confirmation_note), `${id} follow-up confirmation note not shown`);
    const confirmNote = (await page.getByTestId("followup-confirmation-note").innerText()).trim();
    check(confirmNote === plan.confirmation_note, `${id} follow-up confirmation-note testid mismatch: ${confirmNote}`);
    check((await page.getByTestId("followup-pixel-reason").innerText()).trim() === plan.pixel_centroid.reason,
      `${id} pixel reason text mismatch`);
    check((await page.getByTestId("followup-rv-reason").innerText()).trim() === plan.radial_velocity.reason,
      `${id} RV reason text mismatch`);
    const statusText = (await page.getByTestId("viewer-status").innerText()).trim();
    const pageText = await page.getByTestId("event-viewer-page").innerText();
    check(!positiveConfirmation.test(pageText), `${id} page contains a positive planet-confirmation phrase`);

    if (px.verdict === "off_target") {
      check(event.confirmation_status === "off_target_not_a_planet_confirmation",
        `${id} off-target event has wrong confirmation_status: ${event.confirmation_status}`);
      check(plan.confirmation_status === "off_target_not_a_planet_confirmation",
        `${id} off-target follow-up has wrong confirmation_status`);
      check(statusText.toLowerCase().includes("off target") && statusText.toLowerCase().includes("not a planet confirmation"),
        `${id} off-target status header wrong: ${statusText}`);
      check(pxText.toLowerCase().includes("off target"), `${id} pixel section does not say off target`);
      check(pxText.toLowerCase().includes("not a planet confirmation"), `${id} pixel section does not reject confirmation`);
      check(pixelPriority.toLowerCase().includes("low"), `${id} off-target pixel priority should be low: ${pixelPriority}`);
      check(rvPriority.includes("hold until imaging rules out the off-target source"),
        `${id} off-target RV priority should be on hold: ${rvPriority}`);
      check(followText.toLowerCase().includes("off target") && followText.toLowerCase().includes("not a planet confirmation"),
        `${id} follow-up text does not warn off target / not a planet confirmation`);
      check(event.confirmation_status !== "confirmed" && event.planet_confirmation === false,
        `${id} off-target event must never be a confirmation`);
    } else {
      check(statusText.toLowerCase().includes("not confirmed"), `${id} status header should say not confirmed: ${statusText}`);
      check(pixelPriority === "priority: high", `${id} on-target pixel priority should be high: ${pixelPriority}`);
      check(rvPriority === "priority: high", `${id} on-target RV priority should be high: ${rvPriority}`);
      check(pxText.toLowerCase().includes("on target"), `${id} pixel section does not say on target`);
    }

    // Moving the pointer off the chart returns the readout to its default hint.
    await page.mouse.move(6, 6);
    await page.waitForTimeout(60);
    check((await readout.innerText()).trim().includes("Move the pointer over the light curve"),
      `${id} readout did not reset after pointer leave`);
    check(pageErrors.length === 0, `${id} page errors: ${pageErrors.join("; ")}`);
    console.log(`${id} viewer passed: hover readout, curve and zoom toggles, scatter, overlay, pixel verdict ${px.verdict}, follow-up priorities`);
  }
  });
  await context.close();
} finally {
  await browser.close();
}
console.log("viewer test passed: 2 viewer pages checked against payloads");
