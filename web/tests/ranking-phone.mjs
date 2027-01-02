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

  const payload = await page.evaluate(async () => {
    const res = await fetch("/data/longsearch.json");
    if (!res.ok) throw new Error(`longsearch payload fetch failed: ${res.status}`);
    return res.json();
  });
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
