import { chromium } from "playwright";
import fs from "node:fs";
import { withFailureScreenshot } from "./helpers.mjs";

const baseUrl = process.env.BASE_URL || "http://127.0.0.1:3000";
const WIDTH = 390;
const HEIGHT = 844;
const TOL = 0.051;

function check(condition, message) {
  if (!condition) throw new Error(message);
}

const browser = await chromium.launch();
let testPage = null;
try {
  const context = await browser.newContext({
    viewport: { width: WIDTH, height: HEIGHT },
    deviceScaleFactor: 1,
    isMobile: true,
    hasTouch: true,
  });
  const page = await context.newPage();
  testPage = page;
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  await withFailureScreenshot("ranking-phone", () => testPage, async () => {
  await page.goto(baseUrl, { waitUntil: "networkidle" });

  const fetched = await page.evaluate(async () => {
    const [longRes, pixelRes, secondRes] = await Promise.all([
      fetch("/data/longsearch.json"),
      fetch("/data/single_event_pixel.json"),
      fetch("/data/secondlook.json"),
    ]);
    if (!longRes.ok) throw new Error(`longsearch payload fetch failed: ${longRes.status}`);
    if (!pixelRes.ok) throw new Error(`single-event pixel payload fetch failed: ${pixelRes.status}`);
    if (!secondRes.ok) throw new Error(`secondlook payload fetch failed: ${secondRes.status}`);
    return { long: await longRes.json(), pixel: await pixelRes.json(), second: await secondRes.json() };
  });
  const payload = fetched.long;
  const pixelPayload = fetched.pixel;
  const secondPayload = fetched.second;
  const ranking = payload.candidate_ranking || [];
  check(ranking.length > 0, "ranking payload has no candidates");

  const panel = page.getByTestId("candidate-ranking");
  await panel.waitFor({ state: "visible" });
  await panel.scrollIntoViewIfNeeded();

  const rows = panel.getByTestId("ranking-row");
  check((await rows.count()) === ranking.length, `ranking panel row count mismatch: ${await rows.count()} vs ${ranking.length}`);

  for (let i = 0; i < ranking.length; i += 1) {
    const expected = ranking[i];
    const row = rows.nth(i);
    check(await row.isVisible(), `rank #${expected.rank} row is not visible`);
    const key = await row.getAttribute("data-candidate-id");
    check(key === expected.id, `rank #${expected.rank} id mismatch: ${key} vs ${expected.id}`);

    const box = await row.boundingBox();
    check(box !== null, `rank #${expected.rank} has no bounding box`);
    check(box.x >= -1, `rank #${expected.rank} overflows left edge: x=${box.x}`);
    check(box.x + box.width <= WIDTH + 1, `rank #${expected.rank} overflows right edge: ${box.x + box.width} > ${WIDTH}`);

    const scoreEl = row.getByTestId("ranking-score");
    const rangeEl = row.getByTestId("ranking-score-range");
    check(await scoreEl.isVisible(), `rank #${expected.rank} point score is not visible`);
    check(await rangeEl.isVisible(), `rank #${expected.rank} score range is not visible`);
    const scoreText = (await scoreEl.innerText()).trim();
    const rangeText = (await rangeEl.innerText()).trim();
    const scoreMatch = scoreText.match(/^score\s+([\d.]+)$/);
    const rangeMatch = rangeText.match(/^range\s+([\d.]+)–([\d.]+)$/);
    check(scoreMatch, `rank #${expected.rank} point score text unexpected: ${scoreText}`);
    check(rangeMatch, `rank #${expected.rank} score range text unexpected: ${rangeText}`);
    const score = Number(scoreMatch[1]);
    const low = Number(rangeMatch[1]);
    const high = Number(rangeMatch[2]);
    check(Math.abs(score - expected.score) <= TOL, `rank #${expected.rank} score mismatch: ${score} vs ${expected.score}`);
    check(Math.abs(low - expected.score_low) <= TOL, `rank #${expected.rank} range low mismatch: ${low} vs ${expected.score_low}`);
    check(Math.abs(high - expected.score_high) <= TOL, `rank #${expected.rank} range high mismatch: ${high} vs ${expected.score_high}`);
    check(low <= score + TOL && score <= high + TOL, `rank #${expected.rank} score ${score} outside range ${low}-${high}`);
    check(low >= 0 && high <= 100, `rank #${expected.rank} range outside 0-100`);

    const rangeBox = await rangeEl.boundingBox();
    const scoreBox = await scoreEl.boundingBox();
    check(rangeBox && scoreBox, `rank #${expected.rank} score badges have no box`);
    check(rangeBox.x + rangeBox.width <= WIDTH + 1, `rank #${expected.rank} range badge overflows viewport`);
    check(scoreBox.x + scoreBox.width <= WIDTH + 1, `rank #${expected.rank} score badge overflows viewport`);

    const detail = expected.kind === "single_transit"
      ? payload.single_transit_candidates.find((s) => s.id === expected.id && s.sector === expected.sector)
      : payload.long_period_candidates.find((c) => c.id === expected.id);
    check(detail, `rank #${expected.rank} has no matching candidate detail`);
    const coverage = detail.multi_sector?.coverage_map || [];
    check(coverage.length > 0, `rank #${expected.rank} ${expected.id} has no sector coverage map`);
    const coverageEl = row.getByTestId(`ranking-coverage-${expected.id}`);
    check(await coverageEl.isVisible(), `rank #${expected.rank} coverage map is not visible`);
    const coverageBox = await coverageEl.boundingBox();
    check(coverageBox && coverageBox.x >= -1 && coverageBox.x + coverageBox.width <= WIDTH + 1,
      `rank #${expected.rank} coverage map overflows the phone viewport`);
    for (const sectorRow of coverage) {
      const chip = row.getByTestId(`coverage-chip-${expected.id}-s${sectorRow.sector}`);
      check(await chip.isVisible(), `rank #${expected.rank} missing coverage chip for Sector ${sectorRow.sector}`);
      const state = sectorRow.missing ? "missing" : sectorRow.short ? "short" : "covered";
      check((await chip.getAttribute("data-coverage-state")) === state,
        `rank #${expected.rank} Sector ${sectorRow.sector} coverage state mismatch`);
      const chipBox = await chip.boundingBox();
      check(chipBox && chipBox.x >= -1 && chipBox.x + chipBox.width <= WIDTH + 1,
        `rank #${expected.rank} Sector ${sectorRow.sector} coverage chip overflows viewport`);
      const chipText = await chip.innerText();
      if (sectorRow.missing) check(chipText.toLowerCase().includes("missing"), `Sector ${sectorRow.sector} chip should say missing`);
      if (sectorRow.short) check(chipText.toLowerCase().includes("short"), `Sector ${sectorRow.sector} chip should say short`);
    }
    const rowText = await row.innerText();
    const pxEvent = expected.kind === "single_transit"
      ? pixelPayload.candidates?.find((p) => p.id === expected.id && p.sector === expected.sector) ?? null
      : null;
    if (pxEvent) {
      const verdictText = (await row.getByTestId(`ranking-pixel-verdict-${expected.id}`).innerText()).trim();
      check(verdictText.toLowerCase().includes(pxEvent.verdict.replace(/_/g, " ")),
        `rank #${expected.rank} pixel verdict text mismatch: ${verdictText}`);
      if (pxEvent.verdict === "off_target") {
        check(verdictText.toLowerCase().includes("not a planet confirmation"),
          `rank #${expected.rank} off-target row must state it is not a planet confirmation`);
      }
    }
    check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(rowText),
      `rank #${expected.rank} row contains a positive planet-confirmation phrase`);
  }

  // Cross-star common-mode maps, extended validation and pixel verdict for every new dip.
  const mapsPanel = page.getByTestId("secondlook-common-mode-maps");
  await mapsPanel.scrollIntoViewIfNeeded();
  check(await mapsPanel.isVisible(), "common-mode maps panel is not visible");
  const mapCards = mapsPanel.locator('[data-testid^="common-mode-map-"]');
  const expectedMaps = secondPayload.common_mode_maps || [];
  check(expectedMaps.length > 0, "secondlook payload has no common-mode maps");
  check((await mapCards.count()) === expectedMaps.length,
    `expected ${expectedMaps.length} common-mode maps, got ${await mapCards.count()}`);
  const expectedMismatches = expectedMaps.filter((m) => !m.matches_n_coincident).length;
  const mismatchCount = await mapsPanel.locator('[data-matches="false"]').count();
  check(mismatchCount === expectedMismatches,
    `common-mode mismatch cards ${mismatchCount} vs payload ${expectedMismatches}`);
  const extPanel = page.getByTestId("secondlook-extended-validation");
  await extPanel.scrollIntoViewIfNeeded();
  const extText = await extPanel.innerText();
  const ext = secondPayload.extended_validation;
  const extStatus = ext.accepted ? `Passed: ${ext.selected}` : "Not passed";
  check(extText.includes(extStatus), `extended validation panel does not show expected status ${extStatus}: ${extText.slice(0, 200)}`);
  check(extText.includes(`${ext.grid.n_sectors} sectors`),
    `extended validation panel does not show ${ext.grid.n_sectors} sectors`);
  const pixelCells = page.locator('[data-testid^="secondlook-pixel-"]');
  const expectedEvents = (secondPayload.unflagged_search?.new_events || []).length;
  check((await pixelCells.count()) === expectedEvents,
    `expected ${expectedEvents} pixel verdict cells, got ${await pixelCells.count()}`);
  for (let i = 0; i < (await pixelCells.count()); i += 1) {
    const text = (await pixelCells.nth(i).innerText()).toLowerCase();
    check(text.includes("not a planet confirmation"), `new dip pixel cell ${i} lacks the confirmation guard: ${text}`);
  }

  const overflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
    panelWidth: document.querySelector('[data-testid="candidate-ranking"]')?.scrollWidth ?? 0,
    panelClientWidth: document.querySelector('[data-testid="candidate-ranking"]')?.clientWidth ?? 0,
  }));
  check(overflow.documentWidth <= overflow.viewportWidth + 1,
    `page scrolls sideways at 390 px: scrollWidth=${overflow.documentWidth}, innerWidth=${overflow.viewportWidth}`);
  check(overflow.panelWidth <= overflow.panelClientWidth + 1,
    `ranking panel scrolls sideways: ${overflow.panelWidth} > ${overflow.panelClientWidth}`);
  // What changed since last run page: no payload error banner and no phone overflow.
  await page.goto(`${baseUrl}/changes`, { waitUntil: "networkidle" });
  const changesText = await page.locator("main").innerText();
  check(changesText.includes("What changed since last run"), "changes page heading is missing");
  check(!(await page.getByTestId("payload-error-banner").count()), "changes page shows a payload error banner");
  check(!(await page.getByTestId("history-alert").count()),
    "history alert is shown although canonical payload hashes match the newest history snapshot");
  check((await page.getByTestId("changes-all-hashes").count()) > 0,
    "changes page has no full payload-hash list");
  const manifestRes = await page.evaluate(async () => {
    const res = await fetch("/data/manifest.json");
    return { ok: res.ok, body: await res.json() };
  });
  check(manifestRes.ok, "manifest.json fetch failed");
  const manifestSection = page.getByTestId("provenance-manifest");
  check(await manifestSection.isVisible(), "changes page has no provenance manifest section");
  const shownBundle = (await page.getByTestId("manifest-bundle-hash").innerText()).trim();
  check(shownBundle === manifestRes.body.bundle_sha256,
    `manifest bundle hash mismatch: ${shownBundle} vs ${manifestRes.body.bundle_sha256}`);
  check((await page.getByTestId("manifest-status").innerText()).includes("Manifest matches visible payloads"),
    "manifest section does not report a match with visible payloads");
  const footerHash = (await page.getByTestId("footer-manifest-hash").innerText()).trim();
  check(footerHash.includes(manifestRes.body.bundle_sha256),
    "dashboard footer does not show the provenance bundle hash");
  const backToTop = page.getByTestId("back-to-top");
  check(await backToTop.isVisible(), "dashboard footer has no Back to top link");
  check((await backToTop.getAttribute("href")) === "#main",
    "Back to top link does not target the main content");
  check((await backToTop.innerText()).toLowerCase().includes("back to top"),
    "Back to top link has no accessible label");
  const changesMeta = page.getByTestId("changes-meta");
  check((await changesMeta.count()) > 0, "changes page has no run-history snapshot cards");
  const changesOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(changesOverflow.documentWidth <= changesOverflow.viewportWidth + 1,
    `changes page scrolls sideways at 390 px: scrollWidth=${changesOverflow.documentWidth}, innerWidth=${changesOverflow.viewportWidth}`);
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(changesText),
    "changes page contains a positive planet-confirmation phrase");

  // Guarded review queue page (canonical payload has zero queued entries this run).
  await page.goto(`${baseUrl}/review`, { waitUntil: "networkidle" });
  check(!(await page.getByTestId("payload-error-banner").count()), "review page shows a payload error banner");
  check(!(await page.getByTestId("history-alert").count()),
    "history alert is shown on /review although canonical payload hashes match the newest history snapshot");
  const reviewGuard = page.getByTestId("review-guard");
  check(await reviewGuard.isVisible(), "review page does not show the not-a-confirmation guard");
  check((await reviewGuard.innerText()).toLowerCase().includes("not a planet confirmation"),
    "review guard does not state it is not a planet confirmation");
  const reviewCounts = page.getByTestId("review-counts");
  check(await reviewCounts.isVisible(), "review page has no queue counts");
  const reviewExport = page.getByTestId("review-export-json");
  check(await reviewExport.isVisible(), "review page has no JSON export link");
  const canonicalQueueRes = await page.evaluate(async () => {
    const res = await fetch("/data/review_queue.json");
    return { ok: res.ok, body: await res.json() };
  });
  check(canonicalQueueRes.ok, "review_queue.json fetch failed");
  const canonicalQueue = canonicalQueueRes.body;
  check(canonicalQueue.planet_confirmation === false && canonicalQueue.counts.n_planet_confirmations === 0,
    "canonical review queue must report zero planet confirmations");
  check((await page.locator('[data-testid^="review-triage-status-"]').count()) === canonicalQueue.entries.length,
    "canonical review queue cards do not show triage state");
  const reviewText = await page.locator("main").innerText();
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(reviewText),
    "review queue page contains a positive planet-confirmation phrase");
  const reviewOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(reviewOverflow.documentWidth <= reviewOverflow.viewportWidth + 1,
    `review page scrolls sideways at 390 px: scrollWidth=${reviewOverflow.documentWidth}, innerWidth=${reviewOverflow.viewportWidth}`);

  // Served real single-transit fixture (real OSO-045 Sector 32 records). No
  // page.route mock is installed here. The page must load the fixture JSON and
  // must not request the canonical review queue.
  const fixtureKey = "OSO-045-32-2183.132";
  const fixtureTpf = "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits";
  const fixtureRequests = [];
  const captureFixtureRequests = (request) => {
    const url = request.url();
    if (url.includes("/fixtures/") || url.includes("/data/review_queue.json")) fixtureRequests.push(url);
  };
  page.on("request", captureFixtureRequests);
  await page.goto(`${baseUrl}/review?fixture=single-transit`, { waitUntil: "networkidle" });
  const servedFixtureText = await page.locator("main").innerText();
  const fixtureBanner = page.getByTestId("review-fixture-banner");
  check(await fixtureBanner.isVisible(), "served fixture page has no fixture banner");
  check((await fixtureBanner.innerText()).toLowerCase().includes("not part of the canonical review queue"),
    "served fixture banner does not say it is separate from the canonical queue");
  check(servedFixtureText.includes("real OSO-045"), "served fixture banner does not name the real OSO-045 source");
  check((await page.locator('[data-testid^="review-triage-status-"]').count()) === 1,
    "served fixture list should show one guarded entry");
  const fixtureCard = page.getByTestId(`review-entry-${fixtureKey}`);
  await fixtureCard.waitFor({ state: "visible" });
  check((await fixtureCard.innerText()).toLowerCase().includes("on target"),
    "served fixture list card does not show the on_target pixel verdict");
  const fixtureExportHref = await page.getByTestId("review-export-json").getAttribute("href");
  check(fixtureExportHref === "/fixtures/single_transit/review_queue.json",
    `served fixture JSON export link is not the fixture URL: ${fixtureExportHref}`);
  check(fixtureRequests.some((url) => url.includes("/fixtures/single_transit/review_queue.json")),
    "served fixture list did not request the fixture JSON");
  check(!fixtureRequests.some((url) => url.includes("/data/review_queue.json")),
    "served fixture list requested the canonical review queue");
  const servedFixtureFetch = await page.evaluate(async () => {
    const res = await fetch("/fixtures/single_transit/review_queue.json");
    return { ok: res.ok, status: res.status, body: await res.json() };
  });
  check(servedFixtureFetch.ok, `served fixture fetch failed: HTTP ${servedFixtureFetch.status}`);
  check(servedFixtureFetch.body?.fixture?.canonical_queue === false,
    "served fixture is not labeled non-canonical");
  check(servedFixtureFetch.body?.entries?.[0]?.pixel_check?.tpf_source === "cache"
    && servedFixtureFetch.body?.entries?.[0]?.pixel_check?.tpf_file === fixtureTpf,
    "served fixture does not carry the real cached TPF fields");

  await page.getByTestId(`review-link-${fixtureKey}`).click();
  await page.getByTestId("review-detail").waitFor({ state: "visible" });
  await page.getByTestId("review-pixel-verdict").waitFor({ state: "visible" });
  check(page.url().includes(`/review/${fixtureKey}?fixture=single-transit`),
    `served fixture detail URL lost the fixture parameter: ${page.url()}`);
  check(await page.getByTestId("review-fixture-banner").isVisible(),
    "served fixture detail has no fixture banner");
  check(await page.getByTestId("review-guard").isVisible(), "served fixture detail lacks the guard");
  const fixtureBadge = (await page.getByTestId("review-pixel-verdict").innerText()).toLowerCase();
  check(fixtureBadge.includes("on target"), `served fixture pixel badge mismatch: ${fixtureBadge}`);
  check((await page.getByTestId("review-pixel-verdict-heading").innerText()).toLowerCase().includes("on target"),
    "served fixture detail heading does not show the pixel verdict");
  check((await page.getByTestId("review-pixel-verdict-value").innerText()).trim() === "on_target",
    "served fixture detail raw pixel verdict is not on_target");
  const fixturePanel = (await page.getByTestId("review-pixel-panel").innerText());
  check(fixturePanel.toLowerCase().includes("not a planet confirmation"),
    "served fixture pixel panel lacks the guard");
  check(fixturePanel.includes("3,333") && fixturePanel.includes("835"),
    `served fixture pixel panel does not show the real amplitude: ${fixturePanel}`);
  check(fixturePanel.includes("0.053") && fixturePanel.includes("0.65"),
    `served fixture pixel panel does not show the real centroid offset: ${fixturePanel}`);
  check(fixturePanel.includes("61 / 61"),
    `served fixture pixel panel does not show 61 / 61 in-transit cadences: ${fixturePanel}`);
  check((await page.getByTestId("review-tpf-source").innerText()).trim() === "cache",
    "served fixture detail TPF source is not cache");
  check((await page.getByTestId("review-tpf-file").innerText()).trim() === fixtureTpf,
    "served fixture detail TPF file is not the real Sector 32 file");
  check((await page.getByTestId("review-promoted").innerText()).trim() === "false",
    "served fixture detail promoted flag is not false");
  check((await page.getByTestId("review-planet-confirmation").innerText()).trim() === "false",
    "served fixture detail planet_confirmation flag is not false");
  const detailSourceHref = await page.getByTestId("review-detail-source-json").getAttribute("href");
  check(detailSourceHref === "/fixtures/single_transit/review_queue.json",
    `served fixture detail source JSON link is not the fixture URL: ${detailSourceHref}`);
  check(fixtureRequests.some((url) => url.includes("/fixtures/single_transit/review_queue.json")),
    "served fixture detail did not load fixture data");
  check(!fixtureRequests.some((url) => url.includes("/data/review_queue.json")),
    "served fixture detail requested the canonical review queue");
  page.off("request", captureFixtureRequests);

  const [fixtureJsonDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("triage-export-json").click(),
  ]);
  const fixtureJsonText = fs.readFileSync(await fixtureJsonDownload.path(), "utf8");
  const fixtureExport = JSON.parse(fixtureJsonText);
  const fixtureRow = fixtureExport.entries?.[0] ?? {};
  check(fixtureExport.source_payload === "review_queue.json" && fixtureRow.key === fixtureKey,
    "served fixture triage JSON export lost the source or entry key");
  check(fixtureRow.pixel_verdict === "on_target" && fixtureRow.pixel_status === "ok",
    "served fixture triage JSON export changed the pixel verdict or status");
  check(fixtureRow.pixel_tpf_source === "cache" && fixtureRow.pixel_tpf_file === fixtureTpf,
    "served fixture triage JSON export lost the TPF source or file");
  check(Math.abs(fixtureRow.pixel_amplitude_ppm - 3332.8296440547806) < 0.01,
    `served fixture triage JSON export amplitude mismatch: ${fixtureRow.pixel_amplitude_ppm}`);
  check(Math.abs(fixtureRow.pixel_offset_px - 0.05321480895054191) < 1e-5,
    `served fixture triage JSON export offset mismatch: ${fixtureRow.pixel_offset_px}`);
  check(fixtureRow.promoted === false && fixtureRow.planet_confirmation === false
    && fixtureExport.counts.n_planet_confirmations === 0,
    "served fixture triage JSON export carries a confirmation flag or count");
  check(fixtureExport.guard_text.toLowerCase().includes("never confirms")
    && fixtureRow.guard === "not a planet confirmation",
    "served fixture triage JSON export lost the guard text or row guard");
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(fixtureJsonText),
    "served fixture triage JSON export contains a positive confirmation phrase");

  const [fixtureCsvDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("triage-export-csv").click(),
  ]);
  const fixtureCsv = fs.readFileSync(await fixtureCsvDownload.path(), "utf8");
  const fixtureCsvLines = fixtureCsv.trim().split(/\r?\n/);
  const fixtureCsvHeader = fixtureCsvLines[0].split(",");
  const fixtureCsvCells = fixtureCsvLines[1].split(",");
  const fixtureCell = (name) => fixtureCsvCells[fixtureCsvHeader.indexOf(name)];
  check(fixtureCsvHeader.includes("pixel_tpf_source") && fixtureCsvHeader.includes("pixel_tpf_file"),
    "served fixture triage CSV header lacks TPF fields");
  check(fixtureCell("pixel_verdict") === "on_target" && fixtureCell("pixel_status") === "ok",
    "served fixture triage CSV changed the pixel verdict or status");
  check(fixtureCell("pixel_tpf_source") === "cache" && fixtureCell("pixel_tpf_file") === fixtureTpf,
    "served fixture triage CSV lost the TPF source or file");
  check(fixtureCell("pixel_amplitude_ppm") === "3332.8296440547806"
    && fixtureCell("pixel_offset_px") === "0.05321480895054191",
    "served fixture triage CSV lost the pixel amplitude or offset");
  check(fixtureCell("promoted") === "False" && fixtureCell("planet_confirmation") === "False",
    "served fixture triage CSV carries a confirmation flag");
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(fixtureCsv),
    "served fixture triage CSV contains a positive confirmation phrase");
  const fixtureDetailText = await page.locator("main").innerText();
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(fixtureDetailText),
    "served fixture detail contains a positive planet-confirmation phrase");
  const fixtureOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(fixtureOverflow.documentWidth <= fixtureOverflow.viewportWidth + 1,
    `served fixture detail scrolls sideways at 390 px: scrollWidth=${fixtureOverflow.documentWidth}, innerWidth=${fixtureOverflow.viewportWidth}`);

  // Fixture failure paths at 390x844. An unknown ?fixture= value is not on
  // the allowlist, so both the list and detail pages ignore it and load the
  // canonical queue. A missing entry under the valid fixture keeps the fixture
  // banner and shows the not-found banner without a crash.
  const canonicalDetailKey = canonicalQueue.entries[0]?.key;
  check(canonicalDetailKey, "canonical review queue has no entry to test the detail page");
  const failureRequests = [];
  const captureFailureRequests = (request) => {
    const url = request.url();
    if (url.includes("/fixtures/") || url.includes("/data/review_queue.json")) failureRequests.push(url);
  };
  page.on("request", captureFailureRequests);

  failureRequests.length = 0;
  await page.goto(`${baseUrl}/review?fixture=not-on-allowlist`, { waitUntil: "networkidle" });
  check(await page.getByTestId("review-counts").isVisible(),
    "unknown fixture on the list page did not load the canonical review queue");
  check((await page.getByTestId("review-fixture-banner").count()) === 0,
    "unknown fixture on the list page showed a fixture banner");
  check((await page.getByTestId("review-error").count()) === 0,
    "unknown fixture on the list page showed an error");
  check(failureRequests.some((url) => url.includes("/data/review_queue.json")),
    "unknown fixture on the list page did not request the canonical queue");
  check(!failureRequests.some((url) => url.includes("/fixtures/")),
    "unknown fixture on the list page requested a fixture file");

  failureRequests.length = 0;
  await page.goto(`${baseUrl}/review/${encodeURIComponent(canonicalDetailKey)}?fixture=not-on-allowlist`, { waitUntil: "networkidle" });
  await page.getByTestId("review-detail").waitFor({ state: "visible" });
  check(await page.getByTestId("review-pixel-panel").isVisible(),
    "unknown fixture on the detail page did not render the canonical entry");
  check((await page.getByTestId("review-fixture-banner").count()) === 0,
    "unknown fixture on the detail page showed a fixture banner");
  check((await page.getByTestId("review-error").count()) === 0,
    "unknown fixture on the detail page showed an error");
  check((await page.getByTestId("review-detail-source-json").getAttribute("href")) === "/data/review_queue.json",
    "unknown fixture on the detail page did not use the canonical source link");
  check(failureRequests.some((url) => url.includes("/data/review_queue.json")),
    "unknown fixture on the detail page did not request the canonical queue");
  check(!failureRequests.some((url) => url.includes("/fixtures/")),
    "unknown fixture on the detail page requested a fixture file");

  failureRequests.length = 0;
  await page.goto(`${baseUrl}/review/OSO-999-32-9999.999?fixture=single-transit`, { waitUntil: "networkidle" });
  const notFound = page.getByTestId("review-not-found");
  await notFound.waitFor({ state: "visible" });
  const notFoundText = await notFound.innerText();
  check(notFoundText.toLowerCase().includes("not found"),
    "missing fixture entry has no not-found banner");
  check(notFoundText.includes("OSO-999-32-9999.999"),
    "not-found banner does not name the missing key");
  check(await page.getByTestId("review-fixture-banner").isVisible(),
    "missing fixture entry dropped the fixture banner");
  check(await page.getByTestId("review-guard").isVisible(),
    "missing fixture entry dropped the guard");
  check((await page.getByTestId("review-error").count()) === 0,
    "missing fixture entry rendered an error instead of the not-found banner");
  check(failureRequests.some((url) => url.includes("/fixtures/single_transit/review_queue.json")),
    "missing fixture entry did not load the fixture data");
  check(!failureRequests.some((url) => url.includes("/data/review_queue.json")),
    "missing fixture entry requested the canonical queue");
  const notFoundOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(notFoundOverflow.documentWidth <= notFoundOverflow.viewportWidth + 1,
    `review not-found page scrolls sideways at 390 px: scrollWidth=${notFoundOverflow.documentWidth}, innerWidth=${notFoundOverflow.viewportWidth}`);
  page.off("request", captureFailureRequests);

  // Synthetic fallback and hostile-payload checks use a route mock because the
  // canonical review queue has no single-transit candidate.
  // Route-mock a synthetic single-transit candidate so the whole guard path is
  // rendered even though the canonical run has no new candidate.
  const reviewKey = "OSO-999-108-4300.000";
  const syntheticMap = {
    key: reviewKey, id: "OSO-999", kind: "new_lower_threshold_dip", tic: 999,
    sector: 108, tc_btjd: 4300.0, depth_ppm: 520.0, snr: 7.7,
    n_coincident: 1, n_stars_mapped: 1, matches_n_coincident: true,
    window_days: 2.4, min_stars: 3, max_depth_fraction: 0.25,
    pool: "unflagged_secondlook_refined_events", summary: "Synthetic cross-star map",
    stars: [{ id: "OSO-999", tic: 999, sector: 108, tc_btjd: 4300.0, offset_hours: 0.0,
      depth_ppm: 520.0, snr: 7.7, event_origin: "unflagged_secondlook_refined_event", is_target: true }],
  };
  const syntheticEntry = {
    key: reviewKey, id: "OSO-999", tic: 999, star_label: "inconsistent_signal",
    sector: 108, tc_btjd: 4300.0, duration_hours: 2.4, t14_days: 0.1,
    depth_ppm: 520.0, depth_err_ppm: 80.0, snr: 7.7, resid_snr: 1.1, resid_ok: true,
    coverage: 0.9, centroid_hard: false, common_mode: true, n_coincident: 1,
    flags: ["new_event"], classification: "single_transit_candidate", diagnostic_only: false,
    promoted: false, planet_confirmation: false, confirmation_status: "not_a_planet_confirmation",
    pixel_check: { verdict: "on_target", status: "ok", amplitude_ppm: 430.0,
      amplitude_err_ppm: 120.0, amplitude_snr: 3.6, offset_px: 0.12, offset_err_px: 0.08,
      offset_snr: 0.7, pixel_scale_arcsec: 21.0, in_transit_used: 22, in_transit_expected: 23,
      error: null, planet_confirmation: false, note: "Single-event pixel check; not a planet confirmation." },
    common_mode_map: syntheticMap, common_mode_map_key: reviewKey,
    common_mode_map_attached: true, common_mode_star_count: 1,
    common_mode_matches_n_coincident: true, follow_up_status: "review_queue_only_not_promoted",
    guard: "not a planet confirmation",
  };
  const syntheticQueue = {
    schema_version: 1, generated_at: "2027-01-02T12:00:00Z",
    planet_confirmation: false, not_confirmed_note: "Not a planet confirmation.",
    guard_text: "This queue is not a planet confirmation. No entry is a planet confirmation.",
    counts: { n_entries: 1, n_single_transit_candidates: 1,
      n_single_transit_candidates_pixel_checked: 1, n_pixel_checked: 1,
      n_pixel_not_applicable: 0, n_pixel_not_checked: 0,
      n_entries_with_common_mode_map: 1, n_common_mode_map_mismatches: 0,
      n_maps_not_attached: 0, n_entries_truncated_in_source: 0, n_planet_confirmations: 0 },
    entries: [syntheticEntry], unmatched_maps: [],
  };
  const hostileQueue = JSON.parse(JSON.stringify(syntheticQueue));
  hostileQueue.entries[0].promoted = true;
  hostileQueue.entries[0].id = "Planet confirmed";
  hostileQueue.entries[0].star_label = "Planet confirmed";
  hostileQueue.entries[0].pixel_check.amplitude_ppm = "Planet confirmed";
  hostileQueue.entries[0].common_mode_map.id = "Planet confirmed";
  hostileQueue.entries[0].common_mode_map.summary = "Planet confirmed";
  hostileQueue.entries[0].common_mode_map.pool = "confirmed as a planet";
  hostileQueue.entries[0].common_mode_map.stars[0].id = "Planet confirmed";
  hostileQueue.entries[0].common_mode_map.stars[0].event_origin = "planet confirmed";
  hostileQueue.entries[0].planet_confirmation = true;
  hostileQueue.entries[0].confirmation_status = "confirmed_planet";
  hostileQueue.entries[0].classification = "planet confirmed";
  hostileQueue.entries[0].pixel_check.verdict = "planet_confirmed";
  hostileQueue.entries[0].pixel_check.planet_confirmation = true;
  hostileQueue.entries[0].pixel_check.note = "Planet confirmed; confirmed as a planet.";
  hostileQueue.entries[0].flags = ["confirmed_planet"];
  hostileQueue.entries[0].guard = "planet confirmed";
  hostileQueue.guard_text = "Planet confirmed.";
  hostileQueue.planet_confirmation = true;
  hostileQueue.counts.n_planet_confirmations = 3;
  const pixelErrorQueue = JSON.parse(JSON.stringify(syntheticQueue));
  pixelErrorQueue.entries[0].pixel_check = {
    verdict: "not_checked", status: "error", tpf_source: "error",
    tpf_file: syntheticEntry.pixel_check.tpf_file ?? "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits",
    error: "cached TPF has a corrupt or truncated FITS header",
    planet_confirmation: false,
    note: "Single-event pixel check; this candidate is not a planet confirmation.",
  };
  let reviewMode = "normal";
  await page.route("**/data/review_queue.json", async (route) => {
    const body = reviewMode === "normal" ? syntheticQueue
      : reviewMode === "pixel-error" ? pixelErrorQueue : hostileQueue;
    await route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
  await page.goto(`${baseUrl}/review`, { waitUntil: "networkidle" });
  const entryCard = page.getByTestId(`review-entry-${reviewKey}`);
  await entryCard.waitFor({ state: "visible" });
  const entryText = (await entryCard.innerText()).toLowerCase();
  check(entryText.includes("on target"), "synthetic candidate list card does not show the pixel verdict");
  check(entryText.includes("not a planet confirmation"), "synthetic candidate list card lacks the guard");
  await page.getByTestId(`review-link-${reviewKey}`).click();
  await page.getByTestId("review-detail").waitFor({ state: "visible" });
  await page.getByTestId("review-pixel-verdict").waitFor({ state: "visible" });
  check(await page.getByTestId("review-guard").isVisible(), "candidate review page lacks the guard");
  const pixelBadge = (await page.getByTestId("review-pixel-verdict").innerText()).toLowerCase();
  check(pixelBadge.includes("on target"), `candidate review page pixel verdict mismatch: ${pixelBadge}`);
  check((await page.getByTestId("review-pixel-verdict-heading").innerText()).toLowerCase().includes("on target"),
    "candidate review page heading does not show the pixel verdict");
  check((await page.getByTestId("review-pixel-panel").innerText()).toLowerCase().includes("not a planet confirmation"),
    "pixel verdict panel lacks the not-a-confirmation guard");
  check((await page.getByTestId("review-promoted").innerText()).trim() === "false",
    "candidate review page promoted flag is not false");
  check((await page.getByTestId("review-planet-confirmation").innerText()).trim() === "false",
    "candidate review page planet_confirmation flag is not false");
  check((await page.getByTestId("review-common-mode-map").innerText()).length > 0,
    "candidate review page has no common-mode map block");
  check(await page.getByTestId(`review-map-${reviewKey}`).isVisible(),
    "candidate review page did not render the attached common-mode map");
  // Guarded triage state: every status keeps the pixel verdict unchanged.
  const triagePanel = page.getByTestId("review-triage-panel");
  check(await triagePanel.isVisible(), "candidate review page has no triage panel");
  check((await page.getByTestId("triage-guard").innerText()).toLowerCase().includes("not a planet confirmation"),
    "triage panel lacks the not-a-confirmation guard");
  const basePixelBadge = (await page.getByTestId("review-pixel-verdict").innerText()).trim();
  const basePixelHeading = (await page.getByTestId("review-pixel-verdict-heading").innerText()).trim();
  for (const status of ["unreviewed", "follow_up", "needs_data", "not_a_candidate"]) {
    await page.getByTestId("triage-status-select").selectOption(status);
    check((await page.getByTestId("triage-status-value").innerText()).trim() === status,
      `triage status ${status} was not saved in the panel`);
    check((await page.getByTestId("review-pixel-verdict").innerText()).trim() === basePixelBadge
      && (await page.getByTestId("review-pixel-verdict-heading").innerText()).trim() === basePixelHeading,
      `triage status ${status} changed the pixel verdict`);
  }
  await page.getByTestId("triage-note-input").fill("Follow up with imaging");
  await page.getByTestId("triage-note-save").click();
  check((await page.getByTestId("triage-note-saved").innerText()).includes("Follow up with imaging"),
    "triage note was not saved");
  await page.reload({ waitUntil: "networkidle" });
  await page.getByTestId("review-triage-panel").waitFor({ state: "visible" });
  check((await page.getByTestId("triage-status-value").innerText()).trim() === "not_a_candidate",
    "triage status did not persist across reload");
  check((await page.getByTestId("triage-note-saved").innerText()).includes("Follow up with imaging"),
    "triage note did not persist across reload");
  await page.getByTestId("triage-note-clear").click();
  check((await page.getByTestId("triage-note-saved").innerText()).includes("(empty)"),
    "cleared triage note still shows old text");
  await page.getByTestId("triage-note-input").fill("We confirm a planet");
  await page.getByTestId("triage-note-save").click();
  check((await page.getByTestId("triage-note-input").inputValue()) === "",
    "rejected claim note stayed in the triage textarea");
  check((await page.getByTestId("triage-note-saved").innerText()).includes("(empty)"),
    "claim triage note was stored instead of cleared");
  check((await page.getByTestId("review-pixel-verdict").innerText()).trim() === basePixelBadge,
    "rejected triage claim note changed the pixel verdict");
  const [triageJsonDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("triage-export-json").click(),
  ]);
  const triageJsonPath = await triageJsonDownload.path();
  const triageJson = JSON.parse(fs.readFileSync(triageJsonPath, "utf8"));
  check(triageJson.entries[0].status === "not_a_candidate", "triage JSON export lost the status");
  check(triageJson.entries[0].note === "", "triage JSON export kept a cleared note");
  check(triageJson.entries[0].pixel_verdict === "on_target",
    "triage JSON export changed the pixel verdict");
  check(triageJson.entries[0].promoted === false && triageJson.entries[0].planet_confirmation === false,
    "triage JSON export carries a confirmation flag");
  check(triageJson.counts.n_planet_confirmations === 0, "triage JSON export reports a confirmation");
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(
    JSON.stringify(triageJson)), "triage JSON export contains a positive confirmation phrase");
  await page.getByTestId("triage-note-input").fill('=HYPERLINK("http://example.invalid","x")');
  await page.getByTestId("triage-note-save").click();
  const [triageCsvDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("triage-export-csv").click(),
  ]);
  const triageCsvPath = await triageCsvDownload.path();
  const triageCsv = fs.readFileSync(triageCsvPath, "utf8");
  check(triageCsv.includes("'=HYPERLINK"), "triage CSV did not guard a formula-leading note");
  check(triageCsv.includes("on_target"), "triage CSV lost the on_target pixel verdict");
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(triageCsv),
    "triage CSV contains a positive confirmation phrase");
  await page.getByTestId("triage-note-clear").click();
  check((await page.getByTestId("review-pixel-verdict").innerText()).trim() === basePixelBadge,
    "triage export changed the rendered pixel verdict");
  const detailText = await page.locator("main").innerText();
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(detailText),
    "candidate review page contains a positive planet-confirmation phrase");
  const detailOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(detailOverflow.documentWidth <= detailOverflow.viewportWidth + 1,
    `candidate review page scrolls sideways at 390 px: scrollWidth=${detailOverflow.documentWidth}, innerWidth=${detailOverflow.viewportWidth}`);
  // A malformed hostile payload still cannot render a confirmation.
  reviewMode = "hostile";
  await page.reload({ waitUntil: "networkidle" });
  await page.getByTestId("review-pixel-verdict").waitFor({ state: "visible" });
  check((await page.getByTestId("review-promoted").innerText()).trim() === "false",
    "hostile review payload rendered promoted true");
  check((await page.getByTestId("review-planet-confirmation").innerText()).trim() === "false",
    "hostile review payload rendered planet_confirmation true");
  const hostileBadge = (await page.getByTestId("review-pixel-verdict").innerText()).toLowerCase();
  check(hostileBadge.includes("inconclusive") && !hostileBadge.includes("planet confirmed"),
    `hostile review payload rendered an unguarded pixel verdict: ${hostileBadge}`);
  const hostileText = await page.locator("main").innerText();
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(hostileText),
    "hostile review payload rendered a positive planet-confirmation phrase");
  check((await page.getByTestId("review-guard").innerText()).toLowerCase().includes("not a planet confirmation"),
    "hostile review payload dropped the guard");
  check(!/planet confirmed|confirmed as a planet/i.test(hostileText),
    "hostile review payload rendered a hostile id, label or map string");
  check(/review-target|review target|follow_up_target|follow up target/i.test(hostileText),
    "hostile review payload did not fall back to a safe id");
  // A corrupt cached TPF entry shows a plain error state and no pixel verdict.
  reviewMode = "pixel-error";
  await page.reload({ waitUntil: "networkidle" });
  const pixelError = page.getByTestId("review-pixel-error");
  await pixelError.waitFor({ state: "visible" });
  const pixelErrorText = (await pixelError.innerText()).toLowerCase();
  check(pixelErrorText.includes("pixel check unavailable")
    && pixelErrorText.includes("corrupt or truncated fits header"),
    `corrupt TPF pixel error state is unclear: ${pixelErrorText}`);
  const errorBadge = (await page.getByTestId("review-pixel-verdict").innerText()).toLowerCase();
  check(errorBadge.includes("not checked") && !errorBadge.includes("on target")
    && !errorBadge.includes("off target") && !errorBadge.includes("no data"),
    `corrupt TPF entry rendered a localization verdict: ${errorBadge}`);
  check((await page.getByTestId("review-promoted").innerText()).trim() === "false",
    "corrupt TPF entry rendered promoted true");
  check((await page.getByTestId("review-planet-confirmation").innerText()).trim() === "false",
    "corrupt TPF entry rendered planet_confirmation true");

  // Candidate page: "what would qualify" panel uses stored rule data.
  await page.unroute("**/data/review_queue.json");
  const queuePayload = await page.evaluate(async () => {
    const res = await fetch("/data/review_queue.json");
    if (!res.ok) throw new Error(`review queue fetch failed: ${res.status}`);
    return res.json();
  });
  await page.goto(`${baseUrl}/candidates/OSO-001`, { waitUntil: "networkidle" });
  const qualifyPanel = page.getByTestId("what-would-qualify");
  await qualifyPanel.scrollIntoViewIfNeeded();
  await qualifyPanel.waitFor({ state: "visible" });
  const qualifyRule = await page.getByTestId("qualify-rule-text").innerText();
  check(/secondlook\.json/.test(qualifyRule) && /single_transit_candidate/.test(qualifyRule)
    && /review_queue\.json/.test(qualifyRule), `qualify rule text lacks documented rule: ${qualifyRule}`);
  check((await page.getByTestId("qualify-queue-entries").innerText()).trim() === String(queuePayload.counts.n_entries),
    "qualify panel queue entry count does not match stored review_queue.json");
  check((await page.getByTestId("qualify-queue-single").innerText()).trim() === String(queuePayload.counts.n_single_transit_candidates),
    "qualify panel queue single-transit count does not match stored review_queue.json");
  check((await page.getByTestId("qualify-new-dips").innerText()).trim() === String(secondPayload.unflagged_search.n_new_events_vs_canonical),
    "qualify panel new dip count does not match stored secondlook.json");
  check((await page.getByTestId("qualify-new-single").innerText()).trim() === String(secondPayload.unflagged_search.n_new_single_transit_candidates),
    "qualify panel new single-transit count does not match stored secondlook.json");
  check(await page.getByTestId("qualify-row-OSO-045").isVisible(), "qualify panel lacks the OSO-045 row");
  check(await page.getByTestId("qualify-row-OSO-273").isVisible(), "qualify panel lacks the OSO-273 row");
  const row045Text = await page.getByTestId("qualify-row-OSO-045").innerText();
  const row273Text = await page.getByTestId("qualify-row-OSO-273").innerText();
  check(row045Text.includes("on_target") && /not a new lower-threshold dip/.test(row045Text),
    `qualify row OSO-045 lacks stored verdict or shortfall: ${row045Text}`);
  check(row273Text.includes("off_target") && /not in review_queue\.json/.test(row273Text),
    `qualify row OSO-273 lacks stored verdict or shortfall: ${row273Text}`);
  check(/not a promise/i.test(await page.getByTestId("qualify-not-promise").innerText()),
    "qualify panel does not say it is not a promise");
  check((await page.locator('a[href="/candidates/OSO-273/evidence"]').count()) === 0,
    "qualify panel links OSO-273 to a missing evidence page");
  check((await page.locator('[data-testid="qualify-row-OSO-045"] a[href="/candidates/OSO-045/evidence"]').count()) === 1,
    "qualify panel lacks the OSO-045 evidence link");
  check((await page.locator('[data-testid="qualify-row-OSO-273"]').innerText()).includes("no candidate evidence page"),
    "qualify panel does not mark OSO-273 as having no candidate evidence page");
  const qualifyText = await qualifyPanel.innerText();
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(qualifyText),
    "qualify panel contains a positive planet-confirmation phrase");
  const candidateOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
    panelWidth: document.querySelector('[data-testid="what-would-qualify"]')?.scrollWidth ?? 0,
    panelClientWidth: document.querySelector('[data-testid="what-would-qualify"]')?.clientWidth ?? 0,
  }));
  check(candidateOverflow.documentWidth <= candidateOverflow.viewportWidth + 1,
    `candidate page scrolls sideways at 390 px: ${candidateOverflow.documentWidth} > ${candidateOverflow.viewportWidth}`);
  check(candidateOverflow.panelWidth <= candidateOverflow.panelClientWidth + 1,
    `qualify panel scrolls sideways: ${candidateOverflow.panelWidth} > ${candidateOverflow.panelClientWidth}`);
  const evidenceHref = await page.locator('a[href="/candidates/OSO-001/evidence"]').first().getAttribute("href");
  check(evidenceHref === "/candidates/OSO-001/evidence", "candidate page lacks the evidence page link");
  check((await page.locator('a[href="/data/evidence/OSO-001.json"]').count()) > 0,
    "candidate page lacks the evidence JSON download link");

  // Evidence page: readable sections, download, missing markers and no overflow.
  await page.goto(`${baseUrl}/candidates/OSO-001/evidence`, { waitUntil: "networkidle" });
  await page.getByTestId("evidence-page").waitFor({ state: "visible" });
  const evidenceText = await page.getByTestId("evidence-page").innerText();
  for (const heading of ["Exact inputs", "Light-curve summary", "Pixel check", "Validation stage and reasons", "Triage notes", "Archive comparison", "Missing markers"]) {
    check(evidenceText.includes(heading), `evidence page lacks section: ${heading}`);
  }
  check(/not a planet confirmation/i.test(evidenceText), "evidence page lacks the not-a-planet-confirmation guard");
  check(evidenceText.includes("planet_confirmation: false"), "evidence page does not show planet_confirmation: false");
  check(evidenceText.includes("0c762519") === false, "OSO-001 evidence page shows the wrong TPF checksum block");
  const o1Packet = await page.evaluate(async () => {
    const res = await fetch("/data/evidence/OSO-001.json");
    if (!res.ok) throw new Error(`evidence packet fetch failed: ${res.status}`);
    return res.json();
  });
  const o1Checksum = o1Packet.pixel_check.sectors.find((row) => row.sector === 5)?.tpf_checksum?.sha256;
  check(Boolean(o1Checksum) && (await page.getByTestId("evidence-pixel").innerText()).includes(o1Checksum),
    "evidence page does not show the stored OSO-001 TPF checksum");
  check((await page.getByTestId("evidence-pixel").innerText()).includes("TPF source: cache")
    || (await page.getByTestId("evidence-pixel").innerText()).includes("TPF source:"),
    "evidence page pixel section lacks the TPF source");
  check((await page.getByTestId("evidence-schema-link").getAttribute("href")) === "/data/evidence_packet.schema.json",
    "evidence page schema link is wrong");
  const [packetDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("evidence-json-download").click(),
  ]);
  check(packetDownload.suggestedFilename() === "OSO-001.json",
    `evidence JSON download has wrong file name: ${packetDownload.suggestedFilename()}`);
  const downloadedText = fs.readFileSync(await packetDownload.path(), "utf8");
  const downloadedPacket = JSON.parse(downloadedText);
  check(downloadedPacket.planet_confirmation === false && downloadedPacket.schema_version === 1
    && downloadedPacket.packet_type === "candidate_evidence_packet"
    && downloadedPacket.candidate.id === "OSO-001", "downloaded evidence packet lost guard or identity fields");
  check(JSON.stringify(downloadedPacket) === JSON.stringify(o1Packet),
    "downloaded evidence packet differs from the served JSON");
  const evidenceOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(evidenceOverflow.documentWidth <= evidenceOverflow.viewportWidth + 1,
    `evidence page scrolls sideways at 390 px: ${evidenceOverflow.documentWidth} > ${evidenceOverflow.viewportWidth}`);
  check(!/(planet is confirmed|confirmed as a planet|planet confirmed|confirmed planet candidate|confirmed as an exoplanet)/i.test(evidenceText),
    "evidence page contains a positive planet-confirmation phrase");

  // Missing pixel check and triage are marked missing / not applicable, never invented.
  await page.goto(`${baseUrl}/candidates/OSO-010/evidence`, { waitUntil: "networkidle" });
  await page.getByTestId("evidence-page").waitFor({ state: "visible" });
  await page.getByTestId("evidence-pixel-missing").waitFor({ state: "visible" });
  const missingPixelText = await page.getByTestId("evidence-pixel-missing").innerText();
  check(/missing/i.test(missingPixelText), "missing pixel check is not marked missing");
  check((await page.getByTestId("evidence-missing").innerText()).includes("pixel_check"),
    "missing markers do not list pixel_check");
  const noPixelTriage = await page.getByTestId("evidence-triage").innerText();
  check(noPixelTriage.includes("not_applicable"), "candidate without queue entry did not show triage not_applicable");
  const noPixelOverflow = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  check(noPixelOverflow.documentWidth <= noPixelOverflow.viewportWidth + 1,
    `missing-evidence page scrolls sideways at 390 px: ${noPixelOverflow.documentWidth} > ${noPixelOverflow.viewportWidth}`);

  check(pageErrors.length === 0, `page errors: ${pageErrors.join("; ")}`);

  console.log(`phone ranking test passed: ${ranking.length} candidates at ${WIDTH}x${HEIGHT}, no horizontal overflow; changes and review pages checked`);
  });
  await context.close();
} finally {
  await browser.close();
}
