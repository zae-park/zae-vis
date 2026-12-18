const assert = require("node:assert/strict");
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    const page = await browser.newPage({ viewport: { width: 360, height: 900 } });
    page.setDefaultTimeout(6000);
    await page.goto(process.env.REVIEW_URL + "/review/");
    await page.fill("#token", process.env.REVIEW_TOKEN);
    await page.click("#login button");
    const click = (name) => page.getByRole("button", { name, exact: true }).click();
    await click("원본");
    await page.click("#list button");
    await click("모델 후보 보기");
    await page.getByText("모델 후보 · 미확정").waitFor();
    assert.equal(await page.innerText("blockquote"), "좌석 12개");
    assert.match(await page.innerText("#detail"), /보류/);
    assert.doesNotMatch(await page.innerText("#detail"), /승인 완료|검토 요청/);
    await click("수동 원본 다시 검토");
    let release, started;
    const wait = new Promise((resolve) => (release = resolve));
    const ready = new Promise((resolve) => (started = resolve));
    await page.route("**/review/llm-preview", async (route) => {
      const response = await route.fetch();
      started();
      await wait;
      await route.fulfill({ response });
    });
    await click("모델 후보 보기");
    await ready;
    await page.selectOption("#project", { index: 1 });
    const done = page.waitForResponse((r) => r.url().includes("llm-preview"));
    release();
    await done;
    await page.locator("#list p").waitFor();
    assert.doesNotMatch(await page.innerText("main"), /좌석|미확정/);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
