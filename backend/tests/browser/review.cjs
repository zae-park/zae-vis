const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(4500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const click = (text) => page.getByRole("button", { name: text, exact: true }).click();
    const confirm = async (text) => {
      await click(text);
      await page.locator("#confirm").click();
      await page.locator("#receipt").filter({ hasText: "영수증" }).waitFor();
      await page.locator("#desk:not([inert])").waitFor();
    };
    const login = async (route) => {
      await page.goto(process.env.REVIEW_URL + "/" + route + "/");
      await page.locator("#token").fill(process.env.REVIEW_TOKEN);
      await click("연결");
      await page.locator("#modes button").first().waitFor();
    };
    const first = () => page.locator("#list button").first().click();
    const capture = async (name) => {
      for (const width of [360, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await page.screenshot({
          path: path.join(process.env.PHASE1_BROWSER_SCREENSHOTS, name + width + ".png"),
          fullPage: true,
        });
      }
    };
    try {
      await login("review");
      await click("원본");
      await first();
      await page.getByText("전체 배치 검토").waitFor();
      await click("모델 후보 보기");
      await page.getByText("모델 후보 · 미확정").waitFor();
      assert.match(await page.innerText("blockquote"), /sample/);
      assert.equal(await page.getByRole("button", { name: "검토 요청" }).count(), 0);
      await click("수동 원본 다시 검토");
      await page.getByText("전체 배치 검토").waitFor();
      await capture("review");
      await confirm("검토 요청");
      await first();
      await click("승인");
      assert(await page.locator("#cancel").evaluate((n) => document.activeElement === n));
      await page.keyboard.press("Escape");
      await confirm("승인");
      assert.match(await page.innerText("#receipt"), /승인 완료.*버전 1/);
      assert.equal(await page.innerText("#detail small"), "제안 승인");
      await login("evolution");
      await click("새 제안");
      await first();
      await page.locator("#detail select").selectOption({ index: 1 });
      await page.locator("textarea").fill("실험 기록을 별도로 관리합니다.");
      await confirm("변경 제안 제출");
      await first();
      await click("영향 미리보기");
      await confirm("계획 저장");
      await confirm("실행 승인");
      await page.locator("#detail small").filter({ hasText: "적용 가능" }).waitFor();
      assert.equal(await page.locator("#list span").first().innerText(), "적용 가능");
      await page.route(
        "**/plans/*/apply",
        async (route) => {
          const result = await route.fetch();
          assert.equal(result.status(), 200);
          await route.abort();
        },
        { times: 1 },
      );
      await capture("evolution");
      await confirm("지금 적용");
      await page.locator("#detail small").filter({ hasText: "적용됨" }).waitFor();
      assert.equal(await page.getByRole("button", { name: "지금 적용" }).count(), 0);
      assert.deepEqual(errors, []);
    } catch (e) {
      console.error(errors, await page.locator("main").innerText());
      throw e;
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
