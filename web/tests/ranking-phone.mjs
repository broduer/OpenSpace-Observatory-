import { chromium } from "playwright";

const baseUrl = process.env.BASE_URL || "http://127.0.0.1:3000";
const WIDTH = 390;
const HEIGHT = 844;
const TOL = 0.051;

function check(condition, message) {
  if (!condition) throw new Error(message);
}

const browser = await chromium.launch();
try {
  const context = await browser.newContext({
    viewport: { width: WIDTH, height: HEIGHT },
    deviceScaleFactor: 1,
    isMobile: true,
    hasTouch: true,
  });
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  await page.goto(baseUrl, { waitUntil: "networkidle" });

  const fetched = await page.evaluate(async () => {
    const [longRes, pixelRes] = await Promise.all([
      fetch("/data/longsearch.json"),
      fetch("/data/single_event_pixel.json"),
    ]);
    if (!longRes.ok) throw new Error(`longsearch payload fetch failed: ${longRes.status}`);
    if (!pixelRes.ok) throw new Error(`single-event pixel payload fetch failed: ${pixelRes.status}`);
    return { long: await longRes.json(), pixel: await pixelRes.json() };
  });
  const payload = fetched.long;
  const pixelPayload = fetched.pixel;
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
  check(pageErrors.length === 0, `page errors: ${pageErrors.join("; ")}`);

  console.log(`phone ranking test passed: ${ranking.length} candidates at ${WIDTH}x${HEIGHT}, no horizontal overflow`);
  await context.close();
} finally {
  await browser.close();
}
