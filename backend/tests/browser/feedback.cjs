const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const scenario = process.env.CASE;
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    await page.goto(process.env.REVIEW_URL + "/review/");
    await page.fill("#token", process.env.REVIEW_TOKEN);
    await page.click("#login button");
    await page.click("#list button");
    const conflict = scenario === "conflict";
    await page.getByRole("button", { name: conflict ? "승인" : "반려", exact: true }).click();
    let writes = 0;
    page.on("request", (req) => {
      if (req.method() === "POST") writes++;
    });
    if (!conflict) {
      const route = scenario === "list" ? "**/review/proposals" : "**/review/proposals/*";
      await page.route(route, (r) => r.abort(), { times: 1 });
    }
    const result = page.waitForResponse((r) => r.url().endsWith("/review"));
    await page.click("#confirm");
    const receipt = await (await result).json();
    assert.equal(receipt.outcome, conflict ? "conflict" : "rejected");
    assert.equal(receipt.after_revision, null);
    await page.locator("#desk:not([inert])").waitFor();
    const screen = await page.innerText("main");
    assert.ok(screen.includes(receipt.id), "confirmed receipt disappeared");
    assert.doesNotMatch(screen, /승인 완료/);
    if (conflict) {
      assert.match(screen, /정본.*변경되지/);
      assert.equal(await page.innerText("#detail small"), "충돌");
      assert.match(await page.innerText("#detail"), /기존 값.*재검토/);
    } else {
      assert.match(screen, /반려 완료/);
      if (scenario === "denied") {
        await page.route("**/review/proposals/*", (r) =>
          r.fulfill({ status: 403, json: { error: { code: "PERMISSION_DENIED" } } }),
        );
      }
      await page.getByRole("button", { name: "조회만 다시 시도" }).click();
      if (scenario === "denied") {
        await page.getByText(/권한이 없습니다/).waitFor();
        assert.equal(await page.innerText("#list"), "");
      } else {
        await page.locator("#detail small").filter({ hasText: "반려됨" }).waitFor();
        assert.ok((await page.innerText("main")).includes(receipt.id));
        await page.selectOption("#project", { index: 1 });
      }
      assert.ok(!(await page.innerText("main")).includes(receipt.id));
    }
    assert.equal(writes, 1);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
