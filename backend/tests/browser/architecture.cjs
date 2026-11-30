// Browser smoke for a running synthetic demo. Playwright and Chromium are local tooling.
const assert = require("node:assert/strict");
const { readFile, mkdir } = require("node:fs/promises");
const { join } = require("node:path");
const { chromium } = require("playwright");

async function run() {
  const { ARCH_URL, ARCH_DEMO, ARCH_SCREENSHOTS, CHROMIUM_PATH } = process.env;
  assert.ok(ARCH_URL && ARCH_DEMO && ARCH_SCREENSHOTS);
  const ids = JSON.parse(await readFile(ARCH_DEMO, "utf8"));
  const credential = (await readFile(ids.token_file, "utf8")).trim();
  await mkdir(ARCH_SCREENSHOTS, { recursive: true });
  const browser = await chromium.launch({ executablePath: CHROMIUM_PATH });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 980 },
    });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(ARCH_URL);
    const text = (selector) => page.locator(selector).innerText();
    const waitText = (selector, value) =>
      page.waitForFunction(
        ([query, label]) =>
          document.querySelector(query)?.textContent.includes(label),
        [selector, value],
      );
    const shot = (name) =>
      page.screenshot({ path: join(ARCH_SCREENSHOTS, name), fullPage: true });
    const width = () =>
      page.evaluate(() => ({
        body: document.documentElement.scrollWidth,
        window: window.innerWidth,
        canvas: document.querySelector(".canvas-scroll").scrollWidth,
        inner: document.querySelector(".canvas-scroll").clientWidth,
      }));
    await page.locator("[data-view=working]").waitFor();
    assert.equal(await page.locator("[data-view]").count(), 6);
    assert.equal(await text(".stage-label"), "L0 System");
    await shot("architecture-desktop.png");
    for (const [name, landmark] of [
      ["Knowledge Flow", "evidence"],
      ["Data Model", "asset"],
      ["Task Handoff", "task"],
      ["Capabilities", "local-api"],
      ["Structure", "system"],
    ]) {
      await page.getByRole("button", { name: new RegExp(name) }).click();
      await page.locator(`[data-node="${landmark}"]`).waitFor();
      assert.equal(await page.locator("#modes [aria-pressed=true]").count(), 1);
      const overlap = await page.evaluate(() =>
        [...document.querySelectorAll(".graph-row")].some((row) => {
          const nodes = [...row.querySelectorAll(".node")].map((node) =>
            node.getBoundingClientRect(),
          );
          return [...row.querySelectorAll(".edge")]
            .map((edge) => edge.getBoundingClientRect())
            .some((edge) =>
              nodes.some(
                (node) =>
                  edge.left < node.right &&
                  edge.right > node.left &&
                  edge.top < node.bottom &&
                  edge.bottom > node.top,
              ),
            );
        }),
      );
      assert.equal(overlap, false);
    }
    await page.locator("[data-node=system] .drill").focus();
    await page.keyboard.press("Enter");
    assert.equal(await text(".stage-label"), "L1 Layer");
    assert.equal(await page.locator(".node").count(), 6);
    await page.locator("[data-node=domain] .drill").click();
    assert.equal(await text(".stage-label"), "L2 Component");
    await page.locator("[data-node=knowledge] .drill").click();
    assert.equal(await text(".stage-label"), "L3 Detail");
    await page.locator("[data-node=revision] .node-button").click();
    assert.match(await text("#inspector-body"), /AssetRevision/);
    await page.locator("#zoom").click();
    assert.equal(await text(".stage-label"), "L3 Detail");
    await page.locator("#fit").click();
    await shot("architecture-detail.png");
    for (const [name, expected] of [
      ["Knowledge Flow", "데이터 흐름"],
      ["Data Model", "참조 관계"],
      ["Task Handoff", "상태 전이"],
      ["Capabilities", "지원 상태"],
      ["Structure", "구조"],
    ]) {
      await page.getByRole("button", { name: new RegExp(name) }).click();
      assert.match(await text("#inspector-body"), /AssetRevision/);
      assert.match(await text("#legend"), new RegExp(expected));
    }
    const deep = page.url();
    await page.reload();
    assert.match(await text("#inspector-body"), /AssetRevision/);
    assert.equal(page.url(), deep);
    await page.locator("#back").click();
    assert.equal(await text(".stage-label"), "L2 Component");
    await page.locator("#search").fill("SourceRef");
    await page.locator("#search").press("Enter");
    await page.keyboard.press("Enter");
    assert.match(await text("#inspector-body"), /SourceRef/);
    assert.equal(await page.locator("[data-node=source-ref].match").count(), 1);
    await page.goto(`${ARCH_URL}?node=unrecognized&mode=obsolete`);
    assert.equal(await text(".stage-label"), "L0 System");
    await page.getByRole("button", { name: /Task Handoff/ }).click();
    await shot("architecture-handoff.png");

    await page.setViewportSize({ width: 820, height: 1040 });
    await page.locator("#reset").click();
    assert.equal((await width()).body, (await width()).window);
    await shot("architecture-tablet.png");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("#inspector-close").click();
    assert.equal(await page.locator("#inspector").isVisible(), false);
    await page.locator("#inspector-open").click();
    assert.equal(await page.locator("#inspector").isVisible(), true);
    const mobile = await width();
    assert.equal(mobile.body, mobile.window);
    assert.equal(mobile.canvas, mobile.inner);
    assert.equal(
      await page
        .locator(".canvas-scroll")
        .evaluate((item) => item.scrollHeight > item.clientHeight),
      false,
    );
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot("architecture-mobile.png");

    await page.setViewportSize({ width: 1440, height: 980 });
    const login = async (value) => {
      await page.locator("#top-connect").click();
      await page.locator("#connect-form input").fill(value);
      await page.locator("#connect-form button[type=submit]").click();
    };
    await login(credential);
    await waitText("#registry-status", "정본 Registry v");
    await page.waitForFunction(() =>
      Boolean(document.querySelector("[name=workspace]").value),
    );
    await page.locator(".live-controls summary").click();
    await page.locator("[name=resource]").selectOption("task");
    await page.locator("#load-projects").click();
    await page.waitForFunction(() =>
      Boolean(document.querySelector("[name=project]").value),
    );
    await page.locator("[name=task]").fill(ids.task);
    await page.locator("#lookup button[type=submit]").click();
    await waitText("#live-result", "정본 · API 응답");
    assert.match(await text("#live-result"), /합성 테스트 결과 검토/);
    if (ids.expected_task_status) {
      await page.locator("#live-result summary").click();
      assert.match(
        await text("#live-result"),
        new RegExp(`"status": "${ids.expected_task_status}"`),
      );
      await page.locator("#live-result summary").click();
    }
    await shot("architecture-connected.png");
    await page
      .locator("[name=workspace]")
      .fill("11111111-1111-4111-8111-111111111111");
    await page.locator("[name=project]").fill(ids.project);
    await page.locator("#lookup button[type=submit]").click();
    await waitText("#live-result", "권한 부족");
    assert.doesNotMatch(await text("#live-result"), /합성 테스트 결과 검토/);
    await shot("architecture-denied.png");

    const oldId = "11111111-1111-4111-8111-111111111112";
    const newId = "11111111-1111-4111-8111-111111111113";
    const submit = () => page.locator("#lookup button[type=submit]").click();
    const prepareEvent = async (id) => {
      await page.locator("[name=resource]").selectOption("event");
      await page.locator("[name=workspace]").fill(ids.workspace);
      await page.locator("[name=id]").fill(id);
    };
    const newRoute = new RegExp(`/events/${newId}(?:[?]|$)`);
    await page.route(newRoute, (route) =>
      route.fulfill({ json: { event_kind: "최신 응답" } }),
    );
    async function verifyStale(action, expected) {
      let release, notify;
      const tagged = new RegExp(`/events/${oldId}(?:[?]|$)`);
      const blocked = new Promise((resolve) => {
        release = resolve;
      });
      const started = new Promise((resolve) => {
        notify = resolve;
      });
      await page.route(tagged, async (route) => {
        notify();
        await blocked;
        await route.fulfill({ json: { event_kind: "오래된 응답" } });
      });
      await prepareEvent(oldId);
      await submit();
      await started;
      await action();
      const response = page.waitForResponse((reply) =>
        reply.url().includes(`/events/${oldId}`),
      );
      release();
      await response;
      await page.evaluate(
        () =>
          new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(resolve)),
          ),
      );
      assert.doesNotMatch(await text("#live-result"), /오래된 응답/);
      if (expected) assert.match(await text("#live-result"), expected);
      await page.unroute(tagged);
    }
    await verifyStale(async () => {
      await page.locator("[name=id]").fill(newId);
      await submit();
      await waitText("#live-result", "최신 응답");
    }, /최신 응답/);
    await verifyStale(() =>
      page.locator("[name=resource]").selectOption("workspace"),
    );
    await verifyStale(async () => {
      await login("synthetic-invalid-identity-used-only-in-race-test");
      await waitText("#registry-status", "권한 부족");
    });
    await login(credential);
    await waitText("#registry-status", "정본 Registry v");
    await verifyStale(async () => {
      await page.locator("#top-connect").click();
      await page.locator("#disconnect").click();
      await waitText("#registry-status", "합성 Registry");
    });
    await page.unroute(newRoute);

    const original = await page.request
      .get(new URL("/v2/taxonomy", ARCH_URL).href, {
        headers: { Authorization: `Bearer ${credential}` },
      })
      .then((reply) => reply.json());
    await page.route("**/v2/taxonomy", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 250));
      await route.fulfill({
        json: {
          ...original,
          types: [
            ...original.types,
            {
              type_id: "demo." + "long_name_".repeat(12),
              schema_version: 42,
              facets: ["semantic"],
            },
          ],
        },
      });
    });
    await login(credential);
    await waitText("#registry-status", "불러오는 중");
    await waitText("#registry-status", "정본 Registry v");
    await page.locator("[data-view=semantic] summary").click();
    assert.match(await text("[data-view=semantic]"), /Schema v42/);
    assert.equal((await width()).body, (await width()).window);
    await page.unroute("**/v2/taxonomy");
    await page.route("**/v2/taxonomy", (route) =>
      route.fulfill({ json: { views: [], types: [] } }),
    );
    await login(credential);
    await waitText("#taxonomy-grid", "표시할 Registry View가 없습니다");
    await shot("architecture-empty.png");
    await page.unroute("**/v2/taxonomy");
    await page.route("**/v2/taxonomy", (route) => route.abort());
    await login(credential);
    await waitText("#registry-status", "연결 실패");
    assert.equal(await page.locator("[data-view]").count(), 6);
    await shot("architecture-offline.png");
    assert.deepEqual(errors, []);
    console.log(
      "Chromium: responsive layout, navigation, taxonomy and authenticated Inspector verified.",
    );
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
